# SPDX-License-Identifier: Apache-2.0
"""The full-size tests: what counts as passed, and which commit they belong to."""

import json
from pathlib import Path
from typing import Any

import pytest
from conftest import Git

import rig_check
import tool_compare
from varidex import config

COMMIT = "a" * 40


def fake_bcftools(folder: Path, rows: list[list[str]]) -> Path:
    """Write a program that prints the rows that bcftools would print."""
    text = "##made up\n" + "".join("\t".join(row) + "\n" for row in rows)
    (folder / "rows").write_text(text, encoding="utf-8")
    path = folder / "bcftools"
    path.write_text(f"#!/bin/sh\ncat '{folder}/rows'\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def test_places(person: Path, truth: dict[str, Any], tmp_path: Path) -> None:
    """A reference block is no change, and the test sees one wrong place."""
    right = tool_compare.right_places(truth)
    rows = [[place[0], str(place[1]), ".", *place[2:]] for place in sorted(right)]
    block = ["chr21", "1", ".", "A", "<*>"]
    assert (
        tool_compare.bcftools_places(fake_bcftools(tmp_path, [block, *rows]), person)
        == right
    )
    rows[0][1] = "1"
    assert tool_compare.bcftools_places(fake_bcftools(tmp_path, rows), person) != right


@pytest.fixture
def public(tmp_path: Path) -> Path:
    """Return a folder with the index of a reference."""
    path = tmp_path / "public" / rig_check.INDEX
    path.parent.mkdir(parents=True)
    lines = [f"{name}\t1\t1\t1\t1\n" for name in rig_check.MAIN_CONTIGS]
    path.write_text("".join(lines), encoding="ascii")
    return tmp_path / "public"


@pytest.fixture
def settings(tmp_path: Path) -> Path:
    """Return a config file."""
    example = rig_check.ROOT / "config.example.toml"
    path = tmp_path / "config.toml"
    path.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
    return path


def start(settings: Path, public: Path, out: Path) -> int:
    """Run the tool."""
    words = ["--config", str(settings), "--public", str(public), "--out", str(out)]
    return rig_check.main(words)


def test_result_file(
    settings: Path, public: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The file says passed only when each test passed."""
    monkeypatch.setattr(rig_check, "clean_commit", lambda: COMMIT)
    monkeypatch.setattr(rig_check, "TESTS", (rig_check.check_reference,))
    out = tmp_path / "out"
    assert start(settings, public, out) == 0
    facts = json.loads((out / f"{COMMIT}.json").read_text(encoding="utf-8"))
    assert (facts["commit"], facts["passed"]) == (COMMIT, True)
    index = public / rig_check.INDEX
    index.write_text(index.read_text("ascii").replace("chr7\t", "x\t"), "ascii")
    assert start(settings, public, out) == 1
    facts = json.loads((out / f"{COMMIT}.json").read_text(encoding="utf-8"))
    assert facts["passed"] is False
    monkeypatch.setattr(rig_check, "TESTS", ())
    assert start(settings, public, out) == 1


def test_nothing_examined_is_not_passed() -> None:
    """Zero faults in zero places is no pass."""
    assert rig_check.Result("a", 1, 0).passed
    assert not rig_check.Result("a", 0, 0).passed
    assert not rig_check.Result("a", 5, 1).passed


def test_tool_that_cannot_look(
    settings: Path, public: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A changed tree, a wrong config and an absent file give no result file."""
    out = tmp_path / "out"
    monkeypatch.setattr(rig_check, "clean_commit", lambda: None)
    assert start(settings, public, out) == 2
    monkeypatch.setattr(rig_check, "clean_commit", lambda: COMMIT)
    monkeypatch.setattr(rig_check, "TESTS", (rig_check.check_reference,))
    assert start(tmp_path / "none", public, out) == 2
    assert start(settings, tmp_path / "none", out) == 2
    assert not out.exists()


def test_clean_commit(repo: Path, git: Git) -> None:
    """A result belongs to a commit, so a changed tree has none."""
    assert rig_check.clean_commit(repo) == git("rev-parse", "HEAD").stdout.strip()
    (repo / "new.txt").write_text("x", encoding="utf-8")
    assert rig_check.clean_commit(repo) is None


def test_made_up_persons(
    fastvep: Path, settings: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The comparison counts what it looked at, and a silent bcftools is a fault."""
    monkeypatch.setattr(rig_check, "SEEDS", range(1, 3))
    text = settings.read_text(encoding="utf-8")
    text = text.replace("/opt/made-up/bin/fastvep", str(fastvep))
    fake = str(fake_bcftools(tmp_path, []))
    text = text.replace("/opt/made-up/bin/bcftools", fake)
    places, effects = rig_check.check_person(config.parse(text), tmp_path)
    assert places.examined == places.faults > 0
    assert effects.passed


def test_jobs_of_a_step(tmp_path: Path) -> None:
    """The result keeps the number of jobs, so a slow run explains itself."""
    path = tmp_path / "step.json"
    path.write_text(json.dumps({"jobs": {"number": 1, "reason": "a busy rig"}}))
    found = rig_check.jobs_of(path, "sample, annotate")
    assert (found.name, found.examined) == ("sample, annotate: jobs", 1)
    assert found.passed


def test_answers_on_each_chromosome(tmp_path: Path) -> None:
    """A table that lost one chromosome, or a chromosome that is absent, is a fault."""
    path = tmp_path / "step.json"
    full = {"alphamissense": 1, "gnomad-exomes-an": 1}
    counts = {chrom: dict(full) for chrom in rig_check.EACH}
    for change, faults in (
        ({}, 0),
        ({"chr7": full | {"alphamissense": 0}}, 1),
        ({"chrX": {}}, 2),
    ):
        facts = {"facts": {"counts": {"by_chromosome": counts | change}}}
        path.write_text(json.dumps(facts))
        found = rig_check.check_each(path, "sample")
        assert (found.examined, found.faults) == (46, faults)
