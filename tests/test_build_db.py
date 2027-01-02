# SPDX-License-Identifier: Apache-2.0
"""The databases are built complete, or they are not there."""

import gzip
import json
import shutil
import tarfile
from pathlib import Path

import duckdb
import pytest

import build_db
import made_up_setup
from varidex import config, databases, reader


def start(*words: str | Path) -> int:
    """Run the tool."""
    return build_db.main([str(word) for word in words])


def regions(folder: Path) -> list[tuple[object, ...]]:
    """Return the rows of the region table."""
    with duckdb.connect() as connection:
        question = "FROM read_parquet(?) ORDER BY ALL"
        place = str(folder / "regions.parquet")
        return connection.execute(question, [place]).fetchall()


def test_regions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Positions count from 1. Regions that touch or overlap are one, others not."""
    rows = {
        "low_mappability": [("a", 0, 5), ("a", 5, 7), ("a", 8, 9), ("b", 6, 8)],
        "segmental_duplication": [
            ("a", 0, 90),
            ("a", 3, 4),
            ("a", 50, 95),
            ("b", 0, 9),
            ("b", 2, 3),
        ],
        "tandem_repeat": [("a", 4, 4), ("a", 6, 7)],
        "extreme_gc": [("a", 1, 2)],
    }
    monkeypatch.setattr(made_up_setup, "HARD_REGIONS", rows)
    made_up_setup.write_regions(tmp_path / "x.tar")
    words = ("--input", tmp_path / "x.tar", "--version", "3.6", "--out", tmp_path)
    assert start("regions", *words) == 0
    folder = tmp_path / "giab-stratifications-3.6"
    assert regions(folder) == [
        ("extreme_gc", "a", 2, 2),
        ("low_mappability", "a", 1, 7),
        ("low_mappability", "a", 9, 9),
        ("low_mappability", "b", 7, 8),
        ("segmental_duplication", "a", 1, 95),
        ("segmental_duplication", "b", 1, 9),
        ("tandem_repeat", "a", 7, 7),
    ]
    facts = json.loads((folder / "SOURCE.json").read_text())
    assert facts["rows"] == 7
    assert facts["input_file"] == "x.tar"
    assert start("regions", *words) == 1


def test_absent_region_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A file without one of the four kinds gives no database."""
    rows = {"extreme_gc": [("a", 1, 2)]}
    monkeypatch.setattr(made_up_setup, "HARD_REGIONS", rows)
    made_up_setup.write_regions(tmp_path / "x.tar")
    out = tmp_path / "db"
    out.mkdir()
    words = ("--input", tmp_path / "x.tar", "--version", "3.6", "--out", out)
    assert start("regions", *words) == 1
    assert "low_mappability, segmental_duplication" in capsys.readouterr().err
    assert list(out.iterdir()) == []


def test_empty_regions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A database without a row is not a database."""
    rows: dict[str, list[tuple[str, int, int]]] = {
        kind: [] for kind in build_db.REGION_FILES
    }
    monkeypatch.setattr(made_up_setup, "HARD_REGIONS", rows)
    made_up_setup.write_regions(tmp_path / "x.tar")
    words = ("--input", tmp_path / "x.tar", "--version", "3.6", "--out", tmp_path)
    assert start("regions", *words) == 1


def test_reference_from_a_packed_file(person: Path, tmp_path: Path) -> None:
    """The packed public file gives the same letters as the plain one."""
    packed = tmp_path / "public.fa.gz"
    packed.write_bytes(gzip.compress((person / "reference.fa").read_bytes()))
    words = ("--input", packed, "--version", "1", "--out", tmp_path)
    assert start("reference", *words, "--index", person / "reference.fa.fai") == 0
    built = tmp_path / "reference-grch38-1" / "reference.fa"
    assert built.read_bytes() == (person / "reference.fa").read_bytes()


def test_index_of_another_file(
    person: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The tool refuses an index that does not belong to the file."""
    text = (person / "reference.fa.fai").read_text().splitlines()
    fields = text[1].split("\t")
    fields[2] = str(int(fields[2]) + 1)
    index = tmp_path / "other.fai"
    index.write_text("\n".join([text[0], "\t".join(fields), *text[2:]]) + "\n")
    words = ("--input", person / "reference.fa", "--version", "1", "--out", tmp_path)
    assert start("reference", *words, "--index", index) == 1
    assert "the index does not belong to the file" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        start("reference", *words)


def test_made_up_setup(tmp_path: Path, bcftools: Path) -> None:
    """The tool writes a setup that the program accepts."""
    words = ["--seed", "3", "--out", str(tmp_path / "a"), "--bcftools", str(bcftools)]
    assert made_up_setup.main(words) == 0
    settings = config.load(str(tmp_path / "a" / "config.toml"))
    found = databases.find(settings, (reader.REFERENCE, reader.REGIONS))
    assert (found.folders[reader.REGIONS] / "regions.parquet").is_file()
    with tarfile.open(tmp_path / "a" / "regions.tar") as packed:
        assert len(packed.getnames()) == len(build_db.REGION_FILES)
    shutil.rmtree(tmp_path / "a")
