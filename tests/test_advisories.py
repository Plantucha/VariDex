# SPDX-License-Identifier: Apache-2.0
"""A package with a known fault is red. An answer that is not complete is no answer."""

import json
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

import advisories
from land import CannotLookError

ROOT = Path(__file__).resolve().parents[1]


def _fault(name: str, package: str, withdrawn: str | None = None) -> dict[str, Any]:
    """Return one known fault, as GitHub gives it."""
    return {
        "ghsa_id": name,
        "severity": "high",
        "summary": "made up",
        "withdrawn_at": withdrawn,
        "vulnerabilities": [{"package": {"name": package}}],
    }


class FakeList:
    """Answers like the public list, and remembers each question."""

    def __init__(self) -> None:
        """Know the faults of the controls, and no other one."""
        self.faults = {
            (one.ecosystem, one.kind, one.package): [_fault(one.fault, one.package)]
            for one in advisories.CONTROLS
        }
        self.asked: list[tuple[str, str, list[str]]] = []

    def __call__(self, path: str) -> list[dict[str, Any]]:
        """Give each fault of the packages in the question."""
        words = {name: one[0] for name, one in parse_qs(urlsplit(path).query).items()}
        where = (words["ecosystem"], words["type"])
        names = words["affects"].split(",")
        self.asked.append((*where, names))
        return [one for name in names for one in self.faults.get((*where, name), [])]


def test_this_repository(capsys: pytest.CaptureFixture[str]) -> None:
    """Each package of each list is in a question of both kinds."""
    github = FakeList()
    assert advisories.main(["locks"], github) == 0
    assert "; 0 known faults" in capsys.readouterr().out
    packages = advisories.read_packages(ROOT)
    assert any(one.startswith("duckdb@") for one in packages["pip"])
    assert any(one.startswith("@biomejs/biome@") for one in packages["npm"])
    assert any(one.startswith("actions/checkout@") for one in packages["actions"])
    for control in advisories.CONTROLS:
        asked = [control.package, *sorted(packages[control.ecosystem])]
        assert (control.ecosystem, control.kind, asked) in github.asked


def test_each_package_is_read() -> None:
    """The reader of the lists misses no line."""
    packages = advisories.read_packages(ROOT)
    locked = (ROOT / "requirements.lock").read_text(encoding="utf-8")
    assert len(packages["pip"]) == locked.count("==")
    page = json.loads((ROOT / "package-lock.json").read_text(encoding="utf-8"))
    assert len(packages["npm"]) == len(page["packages"]) - 1
    flows = (ROOT / ".github" / "workflows").glob("*.y*ml")
    used = {
        line.split("uses: ")[1]
        for file in flows
        for line in file.read_text(encoding="utf-8").splitlines()
        if "uses: " in line
    }
    assert len(packages["actions"]) == len(used)


@pytest.mark.parametrize(
    ("withdrawn", "code"), [(None, 1), ("2027-01-01T00:00:00Z", 0)]
)
@pytest.mark.parametrize("kind", ["reviewed", "malware"])
def test_a_known_fault(
    kind: str, withdrawn: str | None, code: int, capsys: pytest.CaptureFixture[str]
) -> None:
    """A fault of one package is red, until GitHub takes the fault back."""
    github = FakeList()
    package = min(advisories.read_packages(ROOT)["pip"])
    github.faults["pip", kind, package] = [_fault("GHSA-made-up", package, withdrawn)]
    assert advisories.main(["locks"], github) == code
    told = f"RED GHSA-made-up (high) in {package}: made up"
    assert (told in capsys.readouterr().out) is bool(code)


@pytest.mark.parametrize("control", advisories.CONTROLS, ids=lambda one: one.package)
def test_answer_without_the_control(
    control: advisories.Control, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without the fault of the control nobody knows if GitHub looked."""
    github = FakeList()
    del github.faults[control.ecosystem, control.kind, control.package]
    assert advisories.main(["locks"], github) == 2
    assert "the answer is not complete" in capsys.readouterr().out


def test_another_fault_of_the_control() -> None:
    """A second fault of the control is no fault of ours."""
    github = FakeList()
    control = advisories.CONTROLS[0]
    github.faults[control.ecosystem, control.kind, control.package].append(
        _fault("GHSA-second", control.package)
    )
    assert advisories.find(control, {"one@1"}, github) == []


def test_a_fault_of_the_control_and_of_ours() -> None:
    """One fault can belong to two packages, and then it is ours too."""
    github = FakeList()
    control = advisories.CONTROLS[2]
    github.faults[control.ecosystem, control.kind, "lodash-es@4.17.15"] = [
        _fault(control.fault, "lodash-es")
    ]
    found = advisories.find(control, {"lodash-es@4.17.15"}, github)
    assert [line.split()[0] for line in found] == [control.fault]


def test_two_answers_that_differ() -> None:
    """The answer for our packages alone must hold what the first answer held."""
    github = FakeList()
    control = advisories.CONTROLS[0]
    github.faults[control.ecosystem, control.kind, "one@1"] = [_fault("GHSA-1", "one")]

    def ask(path: str) -> list[dict[str, Any]]:
        return github(path) if control.package in path else []

    with pytest.raises(CannotLookError, match="not complete"):
        advisories.find(control, {"one@1"}, ask)


def test_both_endings_of_a_workflow(tmp_path: Path) -> None:
    """GitHub starts a workflow with each of the two endings."""
    for name in ("requirements.lock", "package-lock.json"):
        (tmp_path / name).write_bytes((ROOT / name).read_bytes())
    folder = tmp_path / ".github" / "workflows"
    folder.mkdir(parents=True)
    for ending in ("yml", "yaml"):
        line = f"uses: made-up/{ending}@{'a' * 40} # v1.0\n"
        (folder / f"x.{ending}").write_text(line, encoding="utf-8")
    found = advisories.read_packages(tmp_path)["actions"]
    assert found == {"made-up/yml@1.0", "made-up/yaml@1.0"}


def test_a_full_answer() -> None:
    """GitHub cuts a long answer, so a full one is no answer."""
    github = FakeList()
    control = advisories.CONTROLS[0]
    github.faults[control.ecosystem, control.kind, "one@1"] = [
        _fault(f"GHSA-{number}", "one") for number in range(advisories.PAGE - 1)
    ]
    with pytest.raises(CannotLookError, match="not complete"):
        advisories.find(control, {"one@1"}, github)


@pytest.mark.parametrize(
    ("packages", "reason"),
    [(set(), "no package to look at"), ({"Jinja2@3.1.0"}, "is a package of ours")],
)
def test_question_that_proves_nothing(packages: set[str], reason: str) -> None:
    """An empty list is red, and so is a control that we use."""
    with pytest.raises(CannotLookError, match=reason):
        advisories.find(advisories.CONTROLS[0], packages, FakeList())


def test_lock_file_holds_each_pin() -> None:
    """A new version in `requirements.in` needs a new lock file."""
    wanted = advisories.PINNED.findall(
        (ROOT / "requirements.in").read_text(encoding="utf-8")
    )
    locked = advisories.read_packages(ROOT)["pip"]
    assert wanted
    assert {f"{name}@{version}" for name, version in wanted} <= locked
