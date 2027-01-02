# SPDX-License-Identifier: Apache-2.0
"""Tests for the comparison of a finished run with `bcftools csq`."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import duckdb
import pytest

import csq_compare
import rig_check
from varidex import databases, reader
from varidex.annotate import annotate_genome
from varidex.config import Config
from varidex.read_source import ReadError
from varidex.run_folder import RunFolder


@pytest.fixture(scope="module")
def finished(whole_rig: Config) -> Path:
    """Return the folder of a run on the made-up person."""
    run = RunFolder(whole_rig.results_folder, "compared")
    assert reader.read_genome(whole_rig, run)
    assert annotate_genome(whole_rig, run)
    return run.folder


@pytest.fixture
def reference(whole_rig: Config) -> Path:
    """Return the made-up reference."""
    found = databases.find(whole_rig, (reader.REFERENCE,))
    return found.folders[reader.REFERENCE] / "reference.fa"


def _with_terms(finished: Path, target: Path, values: dict[str, Any]) -> Path:
    """Copy a run, and give other effects to the row at one position."""
    shutil.copytree(finished, target)
    part = target / "annotate" / "effects" / "chrom=chr21" / "part.parquet"
    with duckdb.connect() as connection:
        connection.execute(
            "CREATE TABLE effects AS SELECT * REPLACE ("
            " CASE WHEN pos = $pos AND gene = $gene THEN $terms ELSE terms END"
            " AS terms) FROM read_parquet($part)",
            {**values, "part": str(part)},
        )
        part.unlink()
        connection.table("effects").write_parquet(str(part))
    return target


def test_equal_effects(
    whole_rig: Config, finished: Path, reference: Path, truth: dict[str, Any]
) -> None:
    """The test takes each single letter that changes a protein or a splice site."""
    result = rig_check.check_effects(whole_rig, finished, reference, "made up")
    known = [
        effect
        for change in truth["changes"]
        if change["state"] == "carried" and change["kind"] == "snv"
        for effect in change["effects"].values()
        if effect in csq_compare.WORDS.values()
    ]
    assert (result.examined, result.faults) == (len(known), 0)
    assert len(set(known)) >= 4


@pytest.mark.parametrize(
    ("terms", "faults", "listed"),
    [
        (["synonymous_variant"], 1, "synonymous_variant, csq missense_variant: 1"),
        (["intron_variant"], 1, "fastVEP -, csq missense_variant: 1"),
        (["missense_variant", "splice_region_variant"], 0, None),
    ],
)
def test_other_effect_of_a_single_letter(
    whole_rig: Config,
    finished: Path,
    reference: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    terms: list[str],
    faults: int,
    listed: str | None,
) -> None:
    """Another or an absent effect is a fault. A word that csq does not have is none."""
    values = {"pos": 3381, "gene": "MADEUP1", "terms": terms}
    run = _with_terms(finished, tmp_path / "run", values)
    result = rig_check.check_effects(whole_rig, run, reference, "made up")
    assert result.faults == faults
    if listed:
        assert listed in capsys.readouterr().out


@pytest.mark.parametrize(
    ("terms", "faults"),
    [
        (["missense_variant"], 1),
        (["coding_sequence_variant"], 0),
        (["splice_donor_variant", "non_coding_transcript_variant"], 0),
    ],
)
def test_effect_that_only_fastvep_has(
    whole_rig: Config,
    finished: Path,
    reference: Path,
    tmp_path: Path,
    terms: list[str],
    faults: int,
) -> None:
    """A codon that is not complete and a transcript with no protein stay out."""
    values = {"pos": 1001, "gene": "MADEUP1", "terms": terms}
    run = _with_terms(finished, tmp_path / "run", values)
    result = rig_check.check_effects(whole_rig, run, reference, "made up")
    assert result.faults == faults


def test_other_effect_of_an_insertion(
    whole_rig: Config,
    finished: Path,
    reference: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Another word for an insertion stands in the list and is no fault."""
    values = {"pos": 3337, "gene": "MADEUP1", "terms": ["stop_gained"]}
    run = _with_terms(finished, tmp_path / "run", values)
    result = rig_check.check_effects(whole_rig, run, reference, "made up")
    assert result.faults == 0
    assert "fastVEP stop_gained, csq frameshift_variant: 1" in capsys.readouterr().out


def test_share_of_differences() -> None:
    """One of 10,000 keeps the limit, and two do not. A longer change does not count."""

    def faults(number: int) -> tuple[int, int]:
        equal = csq_compare.Kind(True, "stop_gained", "stop_gained", 10_000 - number)
        other = csq_compare.Kind(True, "stop_gained", "-", number)
        longer = csq_compare.Kind(False, "stop_gained", "-", 500)
        return csq_compare.too_many([equal, other, longer])

    assert faults(1) == (10_000, 0)
    assert faults(2) == (10_000, 2)


def test_csq_that_stops(whole_rig: Config, finished: Path, tmp_path: Path) -> None:
    """A stop of bcftools is an error, and not an empty answer."""
    absent = tmp_path / "absent.fa"
    Path(f"{absent}.fai").write_text("chr21\t12000\t7\t60\t61\n", encoding="ascii")
    with pytest.raises(ReadError, match="bcftools csq did not work: "):
        rig_check.check_effects(whole_rig, finished, absent, "made up")
