# SPDX-License-Identifier: Apache-2.0
"""Tests for the table of the protein changes of ClinVar."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import duckdb
import pytest

import clinvar_protein
from varidex import databases, reader
from varidex.config import Config

Row = dict[str, Any]
UPDATES = {
    "significance": "UPDATE new SET significance = $value WHERE pos = $pos",
    "alt": "UPDATE new SET alt = $value WHERE pos = $pos",
    "chrom": "UPDATE new SET chrom = $value WHERE pos = $pos",
}
SOURCES = ("clinvar", "genes-ensembl", reader.REFERENCE)


def _rows(file: Path) -> list[Row]:
    with duckdb.connect() as connection:
        rows = connection.read_parquet(str(file))
        return [dict(zip(rows.columns, r, strict=True)) for r in rows.fetchall()]


class Table:
    """A builder with its own copy of the ClinVar table of the made-up person."""

    def __init__(self, settings: Config, folder: Path) -> None:
        """Copy the table."""
        found = databases.find(settings, SOURCES).folders
        self.settings, self.out = settings, folder / "out"
        self.genes, self.reference = found["genes-ensembl"], found[reader.REFERENCE]
        self.clinvar, self.work = folder / "clinvar-made-up", folder / "work"
        for place in (self.clinvar, self.work, self.out):
            place.mkdir()
        self.file = self.clinvar / "clinvar.parquet"
        self.file.write_bytes((found["clinvar"] / "clinvar.parquet").read_bytes())

    def change(self, pos: int, column: str, value: str | None) -> None:
        """Write another value into the row at one position."""
        with duckdb.connect() as connection:
            connection.read_parquet(str(self.file)).create("new")
            connection.execute(UPDATES[column], {"value": value, "pos": pos})
            self.file.unlink()
            connection.table("new").write_parquet(str(self.file))

    def build(self) -> int:
        """Run the command."""
        words = ["--clinvar", self.clinvar, "--genes", self.genes]
        words += ["--reference", self.reference, "--work", self.work]
        words += ["--fastvep", self.settings.tools.fastvep, "--out", self.out]
        return clinvar_protein.main([str(word) for word in words])

    def result(self) -> tuple[list[Row], dict[int, str]]:
        """Return the protein changes, and the reason for each other position."""
        assert self.build() == 0
        place = self.out / "clinvar-protein-made-up"
        others = _rows(place / "no_protein_change.parquet")
        return _rows(place / "protein_changes.parquet"), {
            row["pos"]: row["reason"] for row in others
        }


@pytest.fixture
def table(whole_rig: Config, tmp_path: Path) -> Table:
    """Return a builder."""
    return Table(whole_rig, tmp_path)


def test_protein_changes(table: Table) -> None:
    """Each pathogenic row has its protein change, or a reason."""
    changes, others = table.result()
    found = {row["pos"]: row for row in changes}
    assert len(found) == len(changes)
    assert set(found) == {2046, 3046, 3076, 3381, 3382, 6675}
    assert others == {6630: "splice_site"}
    first = found[3381]
    assert (first["chrom"], first["ref"], first["alt"]) == ("chr21", "G", "A")
    assert (first["gene"], first["transcript"]) == ("MADEUP1", "ENST90000000001")
    assert (first["amino_acid"], first["protein_position"]) == ("A", "51")
    assert first["other_amino_acid"] == "T"
    assert (first["terms"], first["stars"]) == (["missense_variant"], 2)
    assert first["hgvsp"] == "ENSP90000000001.1:p.Ala51Thr"
    assert first["classes"] == ["Pathogenic", "Likely_pathogenic"]
    assert found[6675]["terms"] == ["stop_gained"]
    assert found[6675]["other_amino_acid"] == "*"
    source = table.out / "clinvar-protein-made-up" / "SOURCE.json"
    facts = json.loads(source.read_text(encoding="utf-8"))
    assert facts["rows"] == 6
    assert set(facts["checksum"]) == {"clinvar.parquet", "genes.gff3", "reference.fa"}


@pytest.mark.parametrize(
    ("text", "classes"),
    [
        ("Pathogenic", ["Pathogenic"]),
        ("Likely_pathogenic|drug_response", ["Likely_pathogenic"]),
        ("Pathogenic,_low_penetrance", ["Pathogenic,_low_penetrance"]),
        ("risk_factor|Pathogenic/Likely_risk_allele", ["Pathogenic"]),
        ("Conflicting_classifications_of_pathogenicity", None),
        ("Conflicting_classifications_of_pathogenicity|Pathogenic", None),
        ("Pathogenic/Likely_benign", None),
        ("Likely_risk_allele", None),
        ("not_pathogenic", None),
        (None, None),
    ],
)
def test_classes(table: Table, text: str | None, classes: list[str] | None) -> None:
    """Whole words count. A row with a conflict stays out."""
    table.change(3381, "significance", text)
    changes, others = table.result()
    found = [row for row in changes if row["pos"] == 3381]
    assert [row["classes"] for row in found] == ([classes] if classes else [])
    assert [row["significance"] for row in found] == ([text] if classes else [])
    assert 3381 not in others


@pytest.mark.parametrize(
    ("pos", "column", "value", "reason"),
    [
        (3381, "alt", None, "no_other_allele"),
        (3381, "alt", "N", "open_letters"),
        (3381, "chrom", "chr1_made_up", "other_contig"),
        (3063, "significance", "Pathogenic", "silent"),
    ],
)
def test_reasons(
    table: Table, pos: int, column: str, value: str | None, reason: str
) -> None:
    """A row that has no protein change is there with its reason."""
    table.change(pos, column, value)
    changes, others = table.result()
    assert others[pos] == reason
    assert pos not in {row["pos"] for row in changes}


def test_row_that_fastvep_does_not_answer(
    table: Table, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A row that gets lost stops the build, and no folder stays."""
    nothing = clinvar_protein.REASON_SQL + " AND false"
    monkeypatch.setattr(clinvar_protein, "REASON_SQL", nothing)
    assert table.build() == 1
    assert "7 rows went in, 6 + 0 came out" in capsys.readouterr().err
    assert list(table.out.iterdir()) == []


def test_database_that_is_there(
    table: Table, capsys: pytest.CaptureFixture[str]
) -> None:
    """A finished database is never replaced."""
    assert table.build() == 0
    assert table.build() == 1
    assert "is there already" in capsys.readouterr().err
