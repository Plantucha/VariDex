# SPDX-License-Identifier: Apache-2.0
"""Made-up genome files: the reader keeps each sequence, or it gives a named error."""

import re
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from hostile import tries
from hypothesis import assume, given
from hypothesis import strategies as st
from made_genome import Genome, table

from person import bgzf
from varidex import reader
from varidex.config import Config
from varidex.run_folder import RunFolder, StepError

CHROM = "chr21"
# Each odd cell holds this word, so a message that repeats a cell shows itself.
MARK = "qzq"
LETTERS = st.text("ACGT", min_size=1, max_size=6)
GENOTYPES = ["0/1", "1/1", "1|0", "0/0", "./.", "1/.", "1", "0", "."]
WITH_TWO_FORMS = ["1/2", "2|1", "0/2", "2/2", "./2"]
ODD = st.one_of(
    st.text(st.characters(codec="utf-8"), max_size=6).map(lambda text: MARK + text),
    st.text("ACGTN*.<>[]:,/|0123456789-eE+", max_size=8),
    st.integers().map(str),
    st.sampled_from(["", "\t", "\n", "\r", "\0", "1e9", "nan", "-1", "9" * 40]),
)


@dataclass(frozen=True)
class Row:
    """One made-up row. The letters of REF come from the reference."""

    pos: int
    size: int
    alts: tuple[str, ...]
    gt: str


@st.composite
def rows(draw: st.DrawFn) -> list[Row]:
    """Make some rows in order, near to each other and on top of each other."""
    found, place = [], draw(st.integers(1, 11_000))
    for _ in range(draw(st.integers(1, 6))):
        place += draw(st.integers(0, 12))
        alts = tuple(draw(st.lists(LETTERS, min_size=1, max_size=2, unique=True)))
        words = GENOTYPES + (WITH_TWO_FORMS if len(alts) > 1 else [])
        gt = draw(st.sampled_from(words))
        found.append(Row(place, draw(st.integers(1, 6)), alts, gt))
    return found


def cells(genome: Genome, row: Row) -> list[str]:
    """Write a row as its cells."""
    ref = genome.letters[CHROM][row.pos - 1 : row.pos - 1 + row.size]
    depths = ",".join(["9"] * (len(row.alts) + 1))
    text = genome.row(
        CHROM, row.pos, ",".join(row.alts), row.gt, ref, cells=f"30:99:{depths}"
    )
    # The program refuses a change to the same letters.
    assume(ref not in row.alts)
    return text.split("\t")


def sequence(genome: Genome, pos: int, ref: str, alt: str) -> str:
    """Give the chromosome with one change. REF must stand in the reference."""
    letters = genome.letters[CHROM]
    assert letters[pos - 1 : pos - 1 + len(ref)] == ref
    return letters[: pos - 1] + alt + letters[pos - 1 + len(ref) :]


def same_sequences(genome: Genome, changes: list[dict[str, Any]]) -> None:
    """Compare each change of the table with the form of its row in the file."""
    for row in changes:
        source = row["src_pos"], row["src_ref"].upper(), row["src_alt"].upper()
        if "N" in source[1] + source[2]:
            continue
        found = sequence(genome, row["pos"], row["ref"], row["alt"])
        assert found == sequence(genome, *source)


def read(settings: Config) -> RunFolder | None:
    """Read a file. Give None for the named error, which repeats nothing of it."""
    run = RunFolder(settings.results_folder, "small")
    try:
        is_new = reader.read_genome(settings, run)
    except StepError as error:
        words = str(error)
    else:
        assert is_new
        return run
    assert MARK not in words
    assert not re.search(r"\d[/|]\d", words)
    assert run.step_facts("read") is None
    return None


@tries(40)
@given(rows())
def test_right_rows(rig: Config, made: list[Row]) -> None:
    """Each form of each row comes out one time, with the same sequence."""
    with TemporaryDirectory() as name:
        genome = Genome(rig, Path(name))
        run = read(genome.write(*("\t".join(cells(genome, row)) for row in made)))
        assert run is not None
        changes = table(run, "changes")
    forms = {
        (number, place)
        for number, row in enumerate(made, 1)
        for place in range(1, len(row.alts) + 1)
    }
    assert {(row["src_row"], row["allele_no"]) for row in changes} == forms
    assert len(changes) == len(forms)
    same_sequences(genome, changes)
    for row in changes:
        source = made[row["src_row"] - 1]
        copies = re.split(r"[/|]", source.gt)
        place = str(row["allele_no"])
        state = "not_read" if "." in copies else "not_carried"
        assert row["state"] == ("carried" if place in copies else state)
        assert row["gt_text"] == source.gt
        assert row["src_alt"] == source.alts[row["allele_no"] - 1]


@tries(60)
@given(rows(), st.integers(0, 5), st.integers(0, 9), ODD)
def test_odd_cell(
    rig: Config, made: list[Row], number: int, column: int, odd: str
) -> None:
    """One odd cell gives a named error, or the sequences still agree."""
    with TemporaryDirectory() as name:
        genome = Genome(rig, Path(name))
        lines = [cells(genome, row) for row in made]
        lines[number % len(lines)][column] = odd
        run = read(genome.write(*("\t".join(line) for line in lines)))
        if run is not None:
            same_sequences(genome, table(run, "changes"))


@tries(60)
@given(ODD, st.one_of(ODD, st.just("12000")), st.booleans())
def test_odd_header(rig: Config, name_odd: str, length: str, known: bool) -> None:
    """One odd contig in the header gives a named error, or changes nothing."""
    with TemporaryDirectory() as name:
        genome = Genome(rig, Path(name))
        settings = genome.write(genome.row(CHROM, 500), packed=False)
        head, line, rest = settings.genome_file.read_text().partition("##contig")
        odd = f"{line}=<ID={CHROM if known else name_odd},length={length}>\n"
        text = head + odd + line + rest
        settings.genome_file.write_bytes(bgzf.pack(text.encode()))
        run = read(settings)
        if run is not None:
            assert len(table(run, "changes")) == 1


@tries(60)
@given(rows(), st.floats(0, 1, exclude_max=True), st.binary(max_size=4))
def test_damaged_file(rig: Config, made: list[Row], share: float, other: bytes) -> None:
    """Other bytes at one place give a named error, or the sequences agree."""
    with TemporaryDirectory() as name:
        genome = Genome(rig, Path(name))
        settings = genome.write(*("\t".join(cells(genome, row)) for row in made))
        content = settings.genome_file.read_bytes()
        place = int(share * len(content))
        content = content[:place] + other + content[place + len(other) :]
        settings.genome_file.write_bytes(content)
        run = read(settings)
        if run is not None:
            same_sequences(genome, table(run, "changes"))


@tries(40)
@given(rows(), st.floats(0, 1, exclude_max=True))
def test_cut_file(rig: Config, made: list[Row], share: float) -> None:
    """A file with a lost end is never read as a complete one."""
    with TemporaryDirectory() as name:
        genome = Genome(rig, Path(name))
        settings = genome.write(*("\t".join(cells(genome, row)) for row in made))
        content = settings.genome_file.read_bytes()
        settings.genome_file.write_bytes(content[: int(share * len(content))])
        assert read(settings) is None
