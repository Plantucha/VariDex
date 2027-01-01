# SPDX-License-Identifier: Apache-2.0
"""The comparisons of the rig see one wrong row, and the meter sees the memory."""

import shutil
import sys
from pathlib import Path
from typing import Any

import duckdb
import pytest

import measure
import reader_compare
import rig_check
from varidex import databases, reader
from varidex.config import Config
from varidex.read_source import ReadError
from varidex.run_folder import RunFolder


@pytest.fixture(scope="module")
def step(rig: Config) -> Path:
    """Return the tables of the made-up person."""
    run = RunFolder(rig.results_folder, "compare")
    reader.read_genome(rig, run)
    return run.folder / "read"


def spoil(step: Path, out: Path, name: str, columns: str) -> Path:
    """Copy the tables and change one column of one row of a table."""
    shutil.copytree(step, out)
    part = out / name / "chrom=chr21" / "part.parquet"
    with duckdb.connect() as connection:
        rows = connection.sql(
            "SELECT *, row_number() OVER () AS line FROM read_parquet($part)",
            params={"part": str(part)},
        )
        names = [name for name in rows.columns if name != "line"]
        changed = columns.rpartition(" AS ")[2]
        rows.project(
            ", ".join(columns if name == changed else f'"{name}"' for name in names)
        ).create("t")
        connection.table("t").write_parquet(str(part))
    return out


@pytest.mark.parametrize(
    ("name", "columns", "faults"),
    [
        ("changes", "pos AS pos", 0),
        ("changes", "pos + (line = 3)::INT AS pos", 2),
        ("changes", "CASE WHEN line = 3 THEN NULL ELSE depth END AS depth", 2),
        ("coverage", "start + (line = 2)::INT AS start", 2),
    ],
)
def test_truth_faults(
    step: Path,
    truth: dict[str, Any],
    tmp_path: Path,
    name: str,
    columns: str,
    faults: int,
) -> None:
    """One wrong cell is one absent row and one row too much."""
    other = spoil(step, tmp_path / "x", name, columns)
    examined, found = reader_compare.truth_faults(other, truth)
    assert examined > len(truth["changes"])
    assert found == faults


@pytest.mark.parametrize(
    ("columns", "faults"),
    [
        ("pos AS pos", 0),
        ("pos + (line = 3)::INT AS pos", 2),
        ("CASE WHEN line = 1 THEN '9/9' ELSE gt_text END AS gt_text", 2),
    ],
)
def test_hand_faults(
    rig: Config,
    step: Path,
    truth: dict[str, Any],
    tmp_path: Path,
    columns: str,
    faults: int,
) -> None:
    """Plain bcftools agrees with the reader, and a wrong place or copy is seen."""
    other = spoil(step, tmp_path / "x", "changes", columns)
    reference = databases.find(rig, [reader.REFERENCE]).folders[reader.REFERENCE]
    reference /= "reference.fa"
    bcftools = rig.tools.bcftools
    result = reader_compare.hand_faults(
        bcftools, rig.genome_file, reference, other, tmp_path
    )
    assert result == (len(truth["changes"]), faults)


def test_absent_tables(truth: dict[str, Any], tmp_path: Path) -> None:
    """No table at all is a fault for each row and not an empty success."""
    examined, faults = reader_compare.truth_faults(tmp_path, truth)
    assert examined > 0
    assert faults > 0


def test_measure(tmp_path: Path) -> None:
    """The memory of a child counts, and exit code and output come back."""
    code = (
        "import subprocess, sys; print('made up', flush=True);"
        "subprocess.run([sys.executable, '-c', 'import time;"
        " x = bytearray(150_000_000); x[::4096] = bytes(len(x[::4096]));"
        " time.sleep(1)']);"
        "sys.exit(3)"
    )
    found = measure.run([sys.executable, "-c", code], tmp_path / "log")
    assert found.code == 3
    assert found.output == "made up\n"
    assert 0.9 < found.seconds < 60
    assert 0.14 < found.peak_gb < 0.4
    assert measure.private_bytes(2**30) == 0


@pytest.fixture
def small(monkeypatch: pytest.MonkeyPatch, rig: Config) -> Path:
    """Let the rig check use the made-up person as its public sample."""
    monkeypatch.setattr(rig_check, "SEEDS", range(1, 3))
    monkeypatch.setattr(rig_check, "SAMPLES", {"made up": rig.genome_file.name})
    monkeypatch.setattr(rig_check, "STEPS", {"made up": ("read", "annotate")})
    monkeypatch.setattr(rig_check, "EACH", ("chr21", "chrX"))
    folder = str(rig_check.ROOT / "src")
    monkeypatch.setenv("PYTHONPATH", folder)
    return rig.genome_file.parent


def test_rig_check_of_the_steps(
    whole_rig: Config, small: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each check examines rows and passes. A limit that is not kept is a fault."""
    (rows,) = rig_check.check_reader(whole_rig, small)
    assert rows.passed
    results = rig_check.check_public_sample(whole_rig, small)
    assert [result.passed for result in results] == [True] * 9
    monkeypatch.setattr(rig_check, "STEPS", {"made up": ("read",)})
    for limits, passed in (
        ((0, 4.0), [False, True, True, True]),
        ((900, 0.0), [True, False, True, True]),
    ):
        monkeypatch.setattr(rig_check, "LIMITS", {"read": limits})
        results = rig_check.check_public_sample(whole_rig, small)
        assert [result.passed for result in results] == passed


def test_rig_check_when_the_command_stops(
    rig: Config, small: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sample that the program refuses is an error."""
    monkeypatch.setattr(rig_check, "SAMPLES", {"made up": "truth.json"})
    with pytest.raises(ReadError, match="made up, read: "):
        rig_check.check_public_sample(rig, small)
