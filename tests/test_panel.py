# SPDX-License-Identifier: Apache-2.0
"""The test against the expert panels, on the made-up person's databases."""

import json
import shutil
from dataclasses import replace
from pathlib import Path
from typing import Any

import duckdb
import pytest
from judged import rewrite, table

import database_folder
import made_up_setup
import panel_check
import panel_compare
from varidex import judge
from varidex.config import Config
from varidex.run_folder import RunFolder


def three_stars(whole_rig: Config, place: Path) -> Path:
    """Make a database folder where each record of ClinVar comes from a panel."""
    folder = place / "three-stars"
    folder.mkdir()
    for source in whole_rig.database_folder.iterdir():
        if source.name.startswith("clinvar-2"):
            shutil.copytree(source, folder / source.name)
            rewrite(
                folder / source.name / panel_check.TABLE,
                "SELECT * REPLACE (3 AS stars, CASE WHEN significance = 'Pathogenic'"
                " THEN 'nonsense' END AS effects) FROM old",
            )
            database_folder.write_list(folder / source.name)
        else:
            (folder / source.name).symlink_to(source)
    return folder


@pytest.fixture(scope="module")
def checked(
    whole_rig: Config, tmp_path_factory: pytest.TempPathFactory
) -> tuple[Path, dict[str, Any]]:
    """Run the whole test one time."""
    folder = three_stars(whole_rig, tmp_path_factory.mktemp("panel-databases"))
    out = tmp_path_factory.mktemp("panel")
    return out, panel_check.check(replace(whole_rig, database_folder=folder), out)


def test_whole(checked: tuple[Path, dict[str, Any]]) -> None:
    """The set is small, so the first limit fails and the floor cannot tell."""
    _, facts = checked
    assert facts["proved with"] == {"cut": 2, "other": 3}
    states = [(row["found"], row["examined"], row["state"]) for row in facts["limits"]]
    assert states == [(7, 7, "failed"), (0, 7, "passed")] + [(0, 0, "cannot tell")] * 2
    assert facts["groups"]["harmful"]["classes"] == {"no_class": 1, "uncertain": 6}
    assert facts["groups"]["harmless"]["classes"] == {"benign": 1}
    assert facts["no class"] == {"gene_without_a_proven_disease_link": 1}


def test_own_record_is_gone(checked: tuple[Path, dict[str, Any]]) -> None:
    """The second run lost the records of the sample, and the first one has them."""
    out, _ = checked
    with duckdb.connect() as connection:
        full, less = (
            {
                row[0]
                for row in connection.read_parquet(
                    f"{out}/{name}/annotate/clinvar/*/*.parquet"
                )
                .project("variation_id")
                .fetchall()
            }
            for name in ("panel", "without-other")
        )
    assert less < full
    assert len(full - less) == 3
    # The counts of ClinVar read the database, so it must lose the same records.
    with duckdb.connect() as connection:
        database = next(out.glob("databases-other/clinvar-*/clinvar.parquet"))
        kept = connection.read_parquet(str(database)).project("variation_id")
        assert not {row[0] for row in kept.fetchall()} & (full - less)


def test_blind_run(checked: tuple[Path, dict[str, Any]]) -> None:
    """It hides the own record from BA1, and its facts say so."""
    out, _ = checked
    told = {}
    for name in ("panel", "without-cut"):
        run = RunFolder(out, name)
        facts = run.step_facts("rules") or {}
        told[name] = facts["depends_on"]["rules_version"].endswith(judge.BLIND)
        guards = [row["clinvar_harmful"] for row in table(run, "verdicts")]
        assert any(guards) is (name == "without-cut")
    assert told == {"panel": True, "without-cut": False}


def test_difference_stops_the_test(
    checked: tuple[Path, dict[str, Any]], tmp_path: Path
) -> None:
    """One other answer is a difference. An empty sample proves nothing."""
    out, _ = checked
    rules = tmp_path / "rules"
    shutil.copytree(out / "panel" / "rules", rules)
    with duckdb.connect() as connection:
        verdicts = connection.read_parquet(f"{rules}/verdicts/*/*.parquet")
        verdicts.filter("class <> 'no_class'").project("chrom, pos, ref, alt").create(
            "sample"
        )
        same = panel_check.differences(connection, rules, out / "panel" / "rules")
        assert same == {"criteria": 0, "verdicts": 0}
        for part in rules.glob("criteria/*/*.parquet"):
            rewrite(part, "SELECT * REPLACE ('other' AS reason) FROM old")
        wrong = panel_check.differences(connection, rules, out / "panel" / "rules")
        assert wrong["criteria"] > 0
        assert wrong["verdicts"] == 0
        connection.execute("DELETE FROM sample")
        with pytest.raises(panel_compare.CompareError, match="no change"):
            panel_check.differences(connection, rules, rules)


def test_no_proof_no_result(
    whole_rig: Config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One difference stops the test before it compares with the panels."""
    monkeypatch.setattr(
        panel_check, "differences", lambda *_words: {"criteria": 0, "verdicts": 1}
    )
    settings = replace(whole_rig, database_folder=three_stars(whole_rig, tmp_path))
    with pytest.raises(panel_compare.CompareError, match="own record"):
        panel_check.check(settings, tmp_path)


def test_program(
    whole_rig: Config,
    checked: tuple[Path, dict[str, Any]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The result goes to a file, and the exit code tells the state."""
    facts = checked[1]
    settings = tmp_path / "config.toml"
    made_up_setup.write_config(
        settings,
        whole_rig.genome_file,
        tmp_path,
        whole_rig.database_folder,
        whole_rig.tools.bcftools,
        whole_rig.tools.fastvep,
    )
    words = ["--config", str(settings), "--out"]
    for name, states, code in (
        ("a", ["passed", "failed"], 1),
        ("b", ["passed", "cannot tell"], 2),
        ("c", ["passed", "passed"], 0),
    ):
        rows = [{**facts["limits"][0], "state": state} for state in states]
        answer = {**facts, "limits": rows}
        monkeypatch.setattr(panel_check, "check", lambda *_words, a=answer: a)
        assert panel_check.main([*words, str(tmp_path / name)]) == code
        result = json.loads((tmp_path / name / "result.json").read_text("utf-8"))
        assert [row["state"] for row in result["limits"]] == states
    assert "passed: changes compared: 7 of 7" in capsys.readouterr().out
    assert panel_check.main([*words, str(tmp_path / "a")]) == 2
    assert "could not look" in capsys.readouterr().err
