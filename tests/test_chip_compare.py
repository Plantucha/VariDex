# SPDX-License-Identifier: Apache-2.0
"""The comparison with a chip file places each row and counts each wrong genotype."""

import gzip
import hashlib
import json
import stat
from pathlib import Path
from typing import Any

import duckdb
import pytest
from made_genome import Genome, watch_databases

import chip_compare
import private_compare
from varidex.run_folder import RunFolder

TURN = str.maketrans("ACGT", "TGCA")
# GRCh37 to GRCh38: 1-1,000 moves by 100; 1,001-1,050 has no place; 1,051-2,050 moves by
# 200; and 3,001-4,000 is turned round on 4,001-5,000 of a chromosome of 12,000.
CHAIN = """chain 1 21 9000 + 0 2050 21 12000 + 100 2250 1
1000 50 150
1000

chain 1 21 9000 + 3000 4000 21 12000 - 7000 8000 2
1000

chain 1 chr21 9000 + 0 500 21 12000 + 0 500 3
500
chain 1 21 9000 + 8000 8500 CHR_HSCHR21_1 900 + 0 500 4
500
chain 1 MT 16569 + 0 16569 MT 16569 + 0 16569 5
16569
"""

NONE = dict.fromkeys(
    ("read_pass", "read_fail", "not_read", "in_another_change", "in_no_block"), 0
)


@pytest.fixture
def chain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Write a made-up chain file and take it for the pinned one."""
    path = tmp_path / "made-up.chain.gz"
    path.write_bytes(gzip.compress(CHAIN.encode(), mtime=0))
    found = hashlib.sha256(path.read_bytes()).hexdigest()
    monkeypatch.setattr(chip_compare, "CHAIN_SHA256", found)
    monkeypatch.setattr(chip_compare, "MIN_COMPARED", 1)
    return path


def run_tool(
    capsys: pytest.CaptureFixture[str], run: RunFolder, chain: Path, *rows: str
) -> tuple[int, str]:
    """Write a chip file, run the command, and return its exit code and its line."""
    chip = run.folder.parent / "chip.txt"
    chip.write_text("# made-up\n# rsid\tchromosome\n" + "".join(f"{r}\n" for r in rows))
    words = ["--run", str(run.folder), "--chip", str(chip), "--chain", str(chain)]
    capsys.readouterr()
    code = private_compare.main(["chip", *words])
    answer = capsys.readouterr()
    assert answer.err == ""
    return code, answer.out.rstrip("\n")


def report(run: RunFolder) -> dict[str, Any]:
    """Return the counts of the private file."""
    path = run.folder / "compare-chip.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    return dict(json.loads(path.read_text()))


def test_blocks_of_the_chain() -> None:
    """Only chains between main chromosomes stay, each with its first and last place."""
    blocks = [
        (b.chrom, b.first, b.last, b.new_chrom, b.new_first, b.forward)
        for b in chip_compare.read_chain(CHAIN)
    ]
    assert blocks == [
        ("21", 1, 1_000, "chr21", 101, True),
        ("21", 1_051, 2_050, "chr21", 1_251, True),
        ("21", 3_001, 4_000, "chr21", 5_000, False),
        ("MT", 1, 16_569, "chrM", 1, True),
    ]


def test_places_and_letters(
    genome: Genome, chain: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Each block moves its rows, and a turned block turns the letters too."""
    ref = {pos: genome.letter("chr21", pos) for pos in (101, 1100, 1251, 2250, 4001)}
    alt = {pos: genome.other("chr21", pos) for pos in ref}
    run = genome.read(
        *(genome.row("chr21", pos) for pos in (101, 1_100, 1_251, 2_250)),
        genome.row("chr21", 4_001, gt="1/1", cells="30:99:0,30"),
    )
    rows = [
        f"r\t21\t1\t{ref[101]}{alt[101]}",
        f"r\t21\t1000\t{alt[1100]}{ref[1100]}",
        f"r\t21\t1051\t{ref[1251]}{alt[1251]}",
        f"r\t21\t2050\t{ref[2250]}{alt[2250]}",
        f"r\t21\t4000\t{alt[4001].translate(TURN) * 2}",
    ]
    assert run_tool(capsys, run, chain, *rows) == (
        0,
        "100.00 % of the clear places agree",
    )
    found_rows = {"rows": 5, "rows_with_letters": 5, "rows_placed": 5}
    found: dict[str, Any] = found_rows | {
        "rows_with_two_letters": 4,
        "two_letters_but_no_change": NONE,
    }
    assert report(run) == {**found, "compared": 5, "equal": 5}
    # The same letter on the other strand is no agreement: the tool repairs no strand.
    rows[4] = f"r\t21\t4000\t{alt[4001] * 2}"
    rows[0] = f"r\t21\t1\t{ref[101] * 2}"
    assert run_tool(capsys, run, chain, *rows) == (
        1,
        "60.00 % of the clear places agree",
    )
    assert report(run)["equal"] == 3


def test_what_takes_part(
    genome: Genome, chain: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Only clear changes of one letter count, and only rows with letters."""
    other, letter = genome.other, genome.letter
    third = next(x for x in "ACGT" if x not in letter("chr21", 700) + "AC")
    run = genome.read(
        genome.row("chr21", 200, cells="3:99:15,15"),
        genome.row("chr21", 300, other("chr21", 300) * 3),
        genome.row("chr21", 400, gt="0/0"),
        genome.row("chr21", 500),
        genome.row("chr21", 600, f"{other('chr21', 600)},*", "1/2",
                   cells="30:99:0,9,9"),
        genome.row("chr21", 700, f"{other('chr21', 700)},{third}", "1/2",
                   cells="30:99:0,9,9"),
        genome.row("chr21", 800),
        genome.row("chr21", 900, gt="1", cells="30:99:0,30"),
    )  # fmt: skip
    rows = [f"r\t21\t{pos}\tCC" for pos in (100, 200, 300, 500)]
    rows += [
        f"r\t21\t400\t{other('chr21', 500).lower()}{letter('chr21', 500)}",
        f"r\t21\t600\t{third}{other('chr21', 700)}",
        "r\t21\t700\t--",
        "r\t21\t700\tDI",
        f"r\t21\t800\t{other('chr21', 900)}",
    ]
    assert run_tool(capsys, run, chain, *rows) == (
        0,
        "100.00 % of the clear places agree",
    )
    found_rows = {"rows": 9, "rows_with_letters": 7, "rows_placed": 7}
    found: dict[str, Any] = found_rows | {
        "rows_with_two_letters": 2,
        "two_letters_but_no_change": NONE,
    }
    assert report(run) == {**found, "compared": 3, "equal": 3}


def remove_rows(run: RunFolder, table: str, rows: str) -> None:
    """Take rows of chr21 out of a table, as a fault of the reader would."""
    part = run.folder / "read" / table / "chrom=chr21" / "part.parquet"
    left = part.with_name("left")
    with duckdb.connect() as connection:
        connection.execute(
            f"COPY (FROM read_parquet('{part}', hive_partitioning = false)"
            f" WHERE NOT ({rows})) TO '{left}' (FORMAT parquet)"
        )
    left.replace(part)


def test_two_letters_but_no_change(
    genome: Genome, chain: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Each place with two letters and no change is counted by what the tables hold."""

    def block(chrom: str, first: int, last: int, **more: str) -> str:
        return genome.row(chrom, first, ".", "0/0", info=f"END={last}", **more)

    def letters(chrom: str, first: int, last: int) -> str:
        return "".join(genome.letter(chrom, pos) for pos in range(first, last + 1))

    run = genome.read(
        genome.row("chr21", 200),
        block("chr21", 300, 400),
        block("chr21", 500, 600, mark="FAIL"),
        block("chr21", 700, 800),
        genome.row("chr21", 750),
        genome.row("chr21", 801, letters("chr21", 801, 801),
                   ref=letters("chr21", 801, 820)),
        genome.row("chr21", 805, letters("chr21", 805, 805),
                   ref=letters("chr21", 805, 806)),
        # One more of the letter at 825. The reader moves it to 824 or before.
        genome.row("chr21", 825, letters("chr21", 825, 825) * 2),
        genome.row("chr21", 826),
        # The change is at 852 only, and the row covers 850 and 851 too.
        genome.row("chr21", 850,
                   letters("chr21", 850, 851) + genome.other("chr21", 852),
                   ref=letters("chr21", 850, 852)),
        genome.row("chr22", 350),
        block("chr22", 410, 802),
        genome.row("chr22", 803, letters("chr22", 803, 803),
                   ref=letters("chr22", 803, 842)),
        genome.row("chr22", 826, letters("chr22", 826, 826),
                   ref=letters("chr22", 826, 830)),
    )  # fmt: skip
    good = f"r\t21\t100\t{genome.letter('chr21', 200)}{genome.other('chr21', 200)}"
    # Places 750 and 826 have a change. One letter needs none.
    rows = ["r\t21\t650\tAG", "r\t21\t726\tAG", "r\t21\t250\tCC", "r\t21\t250\tC"]
    screen = run_tool(capsys, run, chain, good, *rows)
    found = report(run)
    assert found["rows_with_two_letters"] == 3
    assert found["two_letters_but_no_change"] == NONE
    places = {
        "read_pass": (300, 350, 400),
        "read_fail": (500, 600),
        "not_read": (299, 401, 415, 499, 601),
        "in_another_change": (806, 807, 815, 820, 825, 850, 851),
    }
    for kind in places.values():
        rows += [f"r\t21\t{pos - 100}\tAG" for pos in kind]
    assert run_tool(capsys, run, chain, good, *rows) == screen
    found = report(run)
    assert found["rows_with_two_letters"] == 20
    right = NONE | {kind: len(group) for kind, group in places.items()}
    assert found["two_letters_but_no_change"] == right
    remove_rows(run, "changes", "pos = 826")
    run_tool(capsys, run, chain, good, *rows)
    assert report(run)["two_letters_but_no_change"] == right | {"in_no_block": 1}
    # Now 299 is before the first block of the chromosome. It is counted too.
    remove_rows(run, "coverage", '"end" < 300')
    run_tool(capsys, run, chain, good, *rows)
    lost = {"not_read": 4, "in_no_block": 2}
    assert report(run)["two_letters_but_no_change"] == right | lost


def test_rows_stay_in_the_run_folder(
    genome: Genome,
    chain: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """What does not fit into memory goes into the private folder, and leaves it."""
    run = genome.read(genome.row("chr21", 500))
    before = set(run.folder.iterdir())
    folders = watch_databases(monkeypatch)
    good = f"r\t21\t400\t{genome.letter('chr21', 500)}{genome.other('chr21', 500)}"
    assert run_tool(capsys, run, chain, good)[0] == 0
    assert [folder.parent for folder in folders] == [run.folder]
    assert set(run.folder.iterdir()) - before == {run.folder / "compare-chip.json"}


def test_too_little_to_say(
    genome: Genome,
    chain: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without enough rows there is no percentage and no file."""
    run = genome.read(genome.row("chr21", 500))
    good = f"r\t21\t400\t{genome.letter('chr21', 500)}{genome.other('chr21', 500)}"
    few = "not compared: too few rows of the chip file can be compared"
    lost = "not compared: too few rows of the chip file have a place on GRCh38"
    assert run_tool(capsys, run, chain, "r\t21\t401\tAA") == (2, few)
    nowhere = ["r\t21\t1001\tAA", "r\t21\t1050\tAA", "r\t21\t8001\tAA", "r\t0\t1\tAA"]
    for row in nowhere:
        assert run_tool(capsys, run, chain, *[good] * 8, row) == (2, lost)
    assert not (run.folder / "compare-chip.json").exists()
    assert run_tool(capsys, run, chain, *[good] * 9, nowhere[0])[0] == 0
    monkeypatch.setattr(chip_compare, "MIN_COMPARED", 3)
    assert run_tool(capsys, run, chain, *[good] * 2) == (2, few)
    assert run_tool(capsys, run, chain, *[good] * 3)[0] == 0


def test_percentage_is_cut() -> None:
    """A share just below the limit never looks like the limit."""

    def agreement(compared: int, equal: int) -> chip_compare.Agreement:
        return chip_compare.Agreement(1, 1, 1, compared, equal, 0, {})

    below = agreement(100_000, 98_999)
    assert (below.percent, below.passed) == ("98.99", False)
    limit = agreement(100_000, 99_000)
    assert (limit.percent, limit.passed) == ("99.00", True)
    assert agreement(1_000, 990 + 5).percent == "99.50"
    assert agreement(10_000, 9_905).percent == "99.05"


def test_wrong_files(
    genome: Genome, chain: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Another chain file, a broken row and an absent step stop without their text."""
    run = genome.read(genome.row("chr21", 500))
    code, line = run_tool(capsys, run, chain, "secret\t21\tno number\tAA")
    assert (code, line) == (2, "not compared: stopped with ConversionException")
    chain.write_bytes(gzip.compress(b"secret"))
    words = "not compared: the chain file is not the pinned one"
    assert run_tool(capsys, run, chain, "r\t21\t400\tAA") == (2, words)
    empty = RunFolder(genome.folder / "results", "empty")
    words = "not compared: the run has no step `read`"
    assert run_tool(capsys, empty, chain, "r\t21\t400\tAA") == (2, words)
