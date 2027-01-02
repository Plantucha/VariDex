# SPDX-License-Identifier: Apache-2.0
"""The one case in which our rules read the ClinVar entry of the change itself."""

import shutil
from dataclasses import replace
from pathlib import Path

import pytest
from judged import rewrite, table
from page_reader import Shown

from database_folder import write_list
from varidex import reader
from varidex.annotate import annotate_genome
from varidex.config import Config
from varidex.judge import judge_genome
from varidex.page import book as page_book
from varidex.page import one, texts
from varidex.run_folder import RunFolder

TEXTS = texts.load()
OWN = (
    "Our rules give no points for the entry of this change itself. They read it in one"
    " case only. When the change is frequent (rule BA1) and ClinVar calls it harmful"
    " with 2 stars or more, we do not call it harmless."
)
# The benign entry of the frequent change becomes a harmful one.
HARMFUL = """
SELECT * REPLACE (
    CASE WHEN significance = 'Benign' THEN 'Pathogenic' ELSE significance END
        AS significance,
    CASE WHEN significance = 'Benign' THEN $stars ELSE stars END AS stars
)
FROM old
"""


def _frequent(rig: Config, place: Path, stars: int) -> tuple[str, list[str]]:
    """Judge a person whose frequent change has a harmful entry with these stars.

    Returns:
        The class of the change, and the texts of its page.
    """
    folder = place / "databases"
    folder.mkdir()
    for source in rig.database_folder.iterdir():
        if source.name.startswith("clinvar-2"):
            shutil.copytree(source, folder / source.name)
            rewrite(
                folder / source.name / "clinvar.parquet",
                HARMFUL.replace("$stars", str(stars)),
            )
            write_list(folder / source.name)
        else:
            (folder / source.name).symlink_to(source)
    results = place / "results"
    results.mkdir(mode=0o700)
    made = replace(rig, database_folder=folder, results_folder=results)
    run = RunFolder(made.results_folder, "own-entry")
    assert reader.read_genome(made, run)
    assert annotate_genome(made, run)
    assert judge_genome(made, run)
    [row] = [row for row in table(run, "verdicts") if "BA1" in (row["harmless"] or [])]
    book = page_book.load(made, run.folder.name, TEXTS)
    [shown] = book.results.ask(
        "SELECT id FROM visible WHERE pos = $pos", pos=row["pos"]
    )
    return row["class"], Shown(one.view(book, {"id": str(shown["id"])})).parts


@pytest.mark.parametrize(
    ("stars", "name"), [(1, "benign"), (2, "uncertain"), (3, "uncertain")]
)
def test_own_entry(whole_rig: Config, tmp_path: Path, stars: int, name: str) -> None:
    """A harmful entry with enough stars takes the class away, and the page says it."""
    found, seen = _frequent(whole_rig, tmp_path, stars)
    assert found == name
    assert seen.count(TEXTS(f"class.{name}")) >= 1
    assert OWN in seen
    conflict = TEXTS("verdict.conflict_of_frequency_and_clinvar")
    assert (conflict in seen) is (name == "uncertain")
