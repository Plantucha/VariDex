# SPDX-License-Identifier: Apache-2.0
"""The model of a transcript agrees with the names of fastVEP, or the check says so."""

from pathlib import Path
from typing import Any

import duckdb
import pytest

import rig_check
import transcript_compare
from person.genome import EXON_CDS, GENES
from varidex import databases, reader, transcripts
from varidex.config import Config
from varidex.rules import rulebook
from varidex.rules import transcript as model
from varidex.rules.transcript import Loss


def _folders(settings: Config) -> dict[str, Path]:
    names = ("clinvar-protein", "genes-ensembl", reader.REFERENCE)
    return dict(databases.find(settings, names).folders)


def test_exons(whole_rig: Config) -> None:
    """Each transcript has its exons and its coding part, on both strands."""
    exons = _folders(whole_rig)["genes-ensembl"] / "exons.parquet"
    with duckdb.connect() as connection:
        found = transcripts.of_chromosome(connection, exons, "chr21")
        assert set(found) == {gene.id("T") for gene in GENES if gene.chrom == "chr21"}
        for gene in GENES[:2]:
            ends = [gene.coding_offset(0), gene.coding_offset(sum(EXON_CDS) - 1)]
            coding = sorted(gene.place(offset) for offset in ends)
            pairs = [map(gene.place, pair) for pair in gene.exon_offsets()]
            places = tuple(sorted((min(a, b), max(a, b)) for a, b in pairs))
            assert found[gene.id("T")] == model.Transcript(
                gene.id("T"), gene.strand == "+", places, *coding
            )
        assert transcripts.of_chromosome(connection, exons, "chr1") == {}


def test_reference(tmp_path: Path) -> None:
    """The letters come across the ends of the lines, and in capitals."""
    file = tmp_path / "small.fa"
    file.write_text(">one\nACGTA\nccggt\nTT\n>two\nGGGGG\n", "ascii")
    index = "one\t12\t5\t5\t6\ntwo\t5\t25\t5\t6\n"
    Path(f"{file}.fai").write_text(index, "ascii")
    with transcripts.Reference(file) as reference:
        assert reference.letters("one", 1, 12) == "ACGTACCGGTTT"
        assert reference.letters("one", 5, 6) == "AC"
        assert reference.letters("one", 10, 10) == "T"
        assert reference.letters("two", 1, 5) == "GGGGG"
        for first, last in ((0, 1), (12, 13), (3, 2)):
            with pytest.raises(ValueError, match="no places"):
                reference.letters("one", first, last)
        near = reference.near("one", 4, 8)
        whole = "ACGTACCGGTTT"
        for first in range(1, 13):
            for last in range(first, 13):
                assert near(first, last) == whole[first - 1 : last]
    with pytest.raises(OSError, match="descriptor"):
        reference.letters("one", 1, 2)


@pytest.mark.parametrize(
    ("effect", "name", "loss", "right"),
    [
        ("frameshift_variant", "P.1:p.Ala9ProfsTer3", ("frameshift", 11, None), True),
        ("frameshift_variant", "P.1:p.Ala9ProfsTer3", ("frameshift", 12, None), False),
        ("frameshift_variant", "P.1:p.Ala9ProfsTer?", ("frameshift", 12, None), True),
        ("frameshift_variant", "P.1:p.Ala9ProfsTer3", ("splice", 11, None), False),
        ("stop_gained", "P.1:p.Ala9Ter", ("stop_gained", 9, None), True),
        ("stop_gained", "P.1:p.Ala9Ter", ("stop_gained", 8, None), False),
        ("stop_lost", "P.1:p.Ter9GlnextTer4", ("stop_lost", None, 4), True),
        ("stop_lost", "P.1:p.Ter9delextTer4", ("stop_lost", None, 5), False),
    ],
)
def test_fits(effect: str, name: str, loss: tuple[Any, ...], right: bool) -> None:
    """The kind and each number of the name must agree."""
    kind, stop, longer = loss
    answer = Loss(kind, new_stop=stop, length_change=longer)
    assert transcript_compare.fits(effect, name, answer) is right


@pytest.mark.parametrize(
    ("name", "changed", "right"),
    [
        ("P.1:p.Ala9Gly", ((9, "A", "G"),), True),
        ("P.1:p.Ala9Gly", ((8, "A", "G"),), False),
        ("P.1:p.Ala9Gly", ((9, "A", "V"),), False),
        ("P.1:p.Ala9Gly", ((9, "V", "G"),), False),
        ("P.1:p.Ala9Gly", ((9, "A", "G"), (10, "A", "G")), False),
    ],
)
def test_fits_amino_acid(
    name: str, changed: tuple[tuple[int, str, str], ...], right: bool
) -> None:
    """The number, the old and the new amino acid must agree."""
    answer = Loss(model.MISSENSE, amino_acids=changed)
    assert transcript_compare.fits("missense_variant", name, answer) is right


def _compare(
    settings: Config, changes: Path, size: int = 9
) -> transcript_compare.Found:
    folders = _folders(settings)
    with duckdb.connect() as connection:
        return transcript_compare.compare(
            connection,
            changes,
            folders["genes-ensembl"] / "exons.parquet",
            folders[reader.REFERENCE] / "reference.fa",
            int(rulebook.load().limits["pvs1.nmd_escape_bases"].value),
            size,
        )


def test_compare(whole_rig: Config, tmp_path: Path) -> None:
    """A right name passes. A wrong one is a fault with an example."""
    changes = _folders(whole_rig)["clinvar-protein"] / "protein_changes.parquet"
    found = _compare(whole_rig, changes)
    assert found.examined == {"stop_gained": 2, "missense_variant": 4}
    assert not found.faults
    assert not found.examples
    with duckdb.connect() as connection:
        rows = connection.read_parquet(str(changes))
        stops = rows.filter("terms = ['stop_gained']")
        wrong = stops.select("* REPLACE (hgvsp[:-4] || '7Ter' AS hgvsp)")
        wrong.write_parquet(str(tmp_path / "wrong.parquet"))
        edge = GENES[0].place(GENES[0].exon_offsets()[1][0])
        insertion = rows.filter("pos = 3046").select(
            f"* REPLACE ({edge} AS pos, '' AS ref, 'T' AS alt,"
            " ['frameshift_variant'] AS terms)"
        )
        insertion.write_parquet(str(tmp_path / "edge.parquet"))
    found = _compare(whole_rig, tmp_path / "wrong.parquet")
    assert found.faults == {"stop_gained": 2}
    assert any("chr21-6675-" in name for name in found.examples)
    assert not _compare(whole_rig, changes, 0).examined
    found = _compare(whole_rig, tmp_path / "edge.parquet")
    assert (found.not_clear, found.examined) == ({"frameshift_variant": 1}, {})


def test_rig_check(whole_rig: Config, tmp_path: Path) -> None:
    """The rig check has one row for each effect, and an empty one does not pass."""
    results = {
        row.name: row for row in rig_check.check_transcripts(whole_rig, tmp_path)
    }
    assert len(results) == len(transcript_compare.KINDS)
    assert results["transcript model: stop_gained"].passed
    assert not results["transcript model: start_lost"].passed
