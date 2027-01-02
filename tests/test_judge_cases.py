# SPDX-License-Identifier: Apache-2.0
"""The question that makes the cases of the step `rules`."""

import shutil
from pathlib import Path
from typing import Any

import duckdb
import pytest
from judged import PART, rewrite

from varidex import annotate, judge_sql
from varidex.annotate_sql import IMPACTS
from varidex.config import Config
from varidex.rules import rulebook
from varidex.run_folder import RunFolder

Key = tuple[str, int, str, str]
BOOK = rulebook.load()
LINKED = ("MADEUP1", "MADEUP2")


def _transcripts(settings: Config) -> Path:
    folder = next(settings.database_folder.glob("genes-ensembl-*"))
    return folder / "transcripts.parquet"


def cases(
    settings: Config,
    run: RunFolder,
    folder: Path,
    sites: str,
    transcripts: Path | None = None,
    effects: Path | None = None,
) -> list[dict[str, Any]]:
    """Ask for the cases of chr21, with the evidence of a folder and our own sites."""
    step = run.folder / "annotate"
    with duckdb.connect() as connection:
        connection.execute(f"CREATE VIEW sites AS {sites}")
        genes = connection.read_parquet(str(step / "gene_facts" / PART))
        linked = [
            row[0]
            for row in genes.project("gene_id, gene").fetchall()
            if row[1] in LINKED
        ]
        values: dict[str, object] = {
            "impacts": IMPACTS,
            "effects": str(effects or step / "effects" / PART),
            "evidence": str(folder / "evidence.parquet"),
            "reports": str(step / "clinvar" / PART),
            "linked": linked,
            "transcripts": str(transcripts or _transcripts(settings)),
        }
        annotate.ask(connection, judge_sql.CASES_SQL, values)
        found = connection.table("cases")
        return [dict(zip(found.columns, row, strict=True)) for row in found.fetchall()]


NON_PAR = {
    7: "SELECT * REPLACE (7 AS ac_xy, true AS non_par) FROM old",
    0: "SELECT * REPLACE (7 AS ac_xy, false AS non_par) FROM old",
    None: "SELECT * REPLACE (7 AS ac_xy, NULL::BOOLEAN AS non_par) FROM old",
}
NO_SITES = "SELECT 0 AS pos, 'A' AS ref, 'C' AS alt, 1.0 AS phylop WHERE false"


MARKS = {
    "mane_select": "SELECT * REPLACE (true AS mane_select) FROM old",
    "mane_plus_clinical": "SELECT * REPLACE (false AS mane_select,"
    " false AS canonical, true AS mane_plus_clinical) FROM old",
    "canonical": "SELECT * REPLACE (false AS mane_select, true AS canonical) FROM old",
    "none": "SELECT * REPLACE (false AS mane_select, false AS canonical) FROM old",
    # The canonical transcript does not count beside a MANE Select one.
    "canonical beside another": "SELECT * REPLACE (false AS mane_select,"
    " true AS canonical) FROM old UNION ALL"
    " SELECT * REPLACE ('T2' AS transcript, true AS mane_select) FROM old",
}


@pytest.mark.parametrize("mark", MARKS)
def test_main_transcript(
    whole_rig: Config, done: RunFolder, tmp_path: Path, mark: str
) -> None:
    """A change that stands only in a side transcript gets no case."""
    evidence = done.folder / "annotate" / "evidence" / PART
    shutil.copy(evidence, tmp_path / "evidence.parquet")
    own = tmp_path / "transcripts.parquet"
    shutil.copy(_transcripts(whole_rig), own)
    rewrite(own, MARKS[mark])
    found = cases(whole_rig, done, tmp_path, NO_SITES, own)
    assert len(found) == (
        9 if mark.replace("_", "").isalpha() and mark != "none" else 0
    )


@pytest.mark.parametrize(
    ("in_select", "in_clinical", "counts"),
    [
        ("MODIFIER", "HIGH", "A2"),
        ("LOW", "MODERATE", "A2"),
        ("HIGH", "HIGH", "ENST"),
        ("HIGH", "MODIFIER", "ENST"),
    ],
)
def test_two_main_transcripts(
    whole_rig: Config,
    done: RunFolder,
    tmp_path: Path,
    in_select: str,
    in_clinical: str,
    counts: str,
) -> None:
    """An exon that only MANE Plus Clinical has is no intron of MANE Select."""
    step = done.folder / "annotate"
    shutil.copy(step / "evidence" / PART, tmp_path / "evidence.parquet")
    own, effects = tmp_path / "transcripts.parquet", tmp_path / "effects.parquet"
    shutil.copy(_transcripts(whole_rig), own)
    # "A2" comes first in the alphabet, so the name alone cannot give the answer.
    rewrite(
        own,
        "SELECT * REPLACE (true AS mane_select, false AS mane_plus_clinical) FROM old"
        " UNION ALL SELECT * REPLACE ('A2' || transcript AS transcript,"
        " false AS mane_select, true AS mane_plus_clinical) FROM old",
    )
    shutil.copy(step / "effects" / PART, effects)
    rewrite(
        effects,
        f"SELECT * REPLACE ('{in_select}' AS impact) FROM old UNION ALL SELECT *"  # noqa: S608
        f" REPLACE ('A2' || transcript AS transcript, '{in_clinical}' AS impact)"
        " FROM old",
    )
    found = cases(whole_rig, done, tmp_path, NO_SITES, own, effects)
    assert len(found) == 9
    assert all(row["transcript"].startswith(counts) for row in found)


@pytest.mark.parametrize("right", [7, 0, None])
def test_people_with_one_copy(
    whole_rig: Config,
    done: RunFolder,
    tmp_path: Path,
    right: int | None,
) -> None:
    """In the shared ends of X a man has two copies, so `ac_xy` counts no person."""
    own = tmp_path / "evidence.parquet"
    shutil.copy(done.folder / "annotate" / "evidence" / PART, own)
    rewrite(own, NON_PAR[right])
    found = cases(whole_rig, done, tmp_path, NO_SITES)
    assert {row["hemizygotes"] for row in found} == {right}


def test_conserved_letters(whole_rig: Config, done: RunFolder, tmp_path: Path) -> None:
    """A deletion reads the letters that go. One letter with no value gives none."""
    shutil.copy(
        done.folder / "annotate" / "evidence" / PART, tmp_path / "evidence.parquet"
    )
    row = next(
        row
        for row in cases(whole_rig, done, tmp_path, NO_SITES)
        if len(row["ref"]) > len(row["alt"]) == 1
    )
    assert (row["phylop_highest"], row["phylop_mean"]) == (None, None)
    places = list(range(row["pos"] + 1, row["pos"] + len(row["ref"])))
    # The letter before the deletion has the highest value, and it does not count.
    scores = {row["pos"]: 9.0, **{place: n for n, place in enumerate(places, 1)}}

    def ask(values: dict[int, float], alt: str = "C") -> tuple[Any, Any]:
        sites = " UNION ALL ".join(
            f"SELECT {place} AS pos, 'A' AS ref, '{alt}' AS alt, {score} AS phylop"
            for place, score in values.items()
        )
        for found in cases(whole_rig, done, tmp_path, sites):
            if found["id"] == row["id"]:
                return found["phylop_highest"], found["phylop_mean"]
        raise AssertionError

    mean = sum(range(1, len(places) + 1)) / len(places)
    assert ask(scores) == (len(places), mean)
    # An insertion has the value of the letter before it.
    assert ask(scores, "CC") == (None, None)
    del scores[places[-1]]
    assert ask(scores) == (None, None)


def test_a_change_with_no_shared_letter(
    whole_rig: Config, done: RunFolder, tmp_path: Path
) -> None:
    """The first letter stays in a deletion only when both forms start with it."""
    step = done.folder / "annotate"
    own, effects = tmp_path / "evidence.parquet", tmp_path / "effects.parquet"
    shutil.copy(step / "evidence" / PART, own)
    shutil.copy(step / "effects" / PART, effects)
    for path in (own, effects):
        rewrite(
            path, "SELECT * REPLACE (translate(ref[1], 'ACGT', 'CATG') AS alt) FROM old"
        )
    places = {
        row["pos"]
        for row in cases(whole_rig, done, tmp_path, NO_SITES, effects=effects)
        if len(row["ref"]) > 1
    }
    # Only the first letter has the high value.
    sites = " UNION ALL ".join(
        f"SELECT {place + n} AS pos, 'A' AS ref, 'C' AS alt, {[9, 1][n > 0]} AS phylop"
        for place in places
        for n in range(60)
    )
    rows = [
        row
        for row in cases(whole_rig, done, tmp_path, sites, effects=effects)
        if len(row["ref"]) > 1
    ]
    assert rows
    assert {row["phylop_highest"] for row in rows} == {9.0}


@pytest.mark.parametrize(
    ("side", "stronger"), [("HIGH", True), ("MODERATE", False), ("LOW", False)]
)
def test_stronger_elsewhere(
    whole_rig: Config, done: RunFolder, tmp_path: Path, side: str, stronger: bool
) -> None:
    """A note tells when a side transcript has a stronger effect, not an equal one."""
    step = done.folder / "annotate"
    shutil.copy(step / "evidence" / PART, tmp_path / "evidence.parquet")
    effects = tmp_path / "effects.parquet"
    shutil.copy(step / "effects" / PART, effects)
    both = (
        "SELECT * REPLACE ('MODERATE' AS impact) FROM old UNION ALL SELECT *"
        " REPLACE ('side' AS transcript, 'SIDE' AS impact) FROM old"
    )
    rewrite(effects, both.replace("SIDE", side))
    found = cases(whole_rig, done, tmp_path, NO_SITES, effects=effects)
    assert len(found) == 9
    assert {row["stronger_elsewhere"] for row in found} == {stronger}
