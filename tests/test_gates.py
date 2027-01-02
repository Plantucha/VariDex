# SPDX-License-Identifier: Apache-2.0
"""Each gate runs as a program in a copy of this repository, and finds one fault.

The copy is green first. Then a test plants one fault, and the gate must be red for it.
`checks.py gates` reads the report of the tests. It is red for a gate with no test here.
"""

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET

import made_program
import pytest
from coverage import CoverageData
from coverage.parser import PythonParser
from test_genome_guard import TABLE
from test_land import GREEN, HEAD

import advisories
import checks

ROOT = Path(__file__).resolve().parents[1]
CODE = '"""Made up."""\n\n\ndef one() -> int:\n    """Return one."""\n    return 1\n'
# It answers like GitHub from a file.
FAKE_GH = """#!{python}
import json, sys
from pathlib import Path
path = sys.argv[2].partition("?")[0]
print(json.dumps(json.loads(Path("state.json").read_text())[path]))
"""


@dataclass(frozen=True)
class Gate:
    """How a test shows that one gate works.

    Attributes:
        command: The program and its words. `@` stands for the folder of the copy.
        plant: Puts one fault into the copy.
        says: What the gate says of this fault.
        prepare: Makes the copy ready. Most gates read the copy as it is.
    """

    command: list[str]
    plant: Callable[[Path], object]
    says: str
    prepare: Callable[[Path], object] = Path.exists


def _git(copy: Path, *words: str) -> None:
    subprocess.run(["git", *words], cwd=copy, check=True, capture_output=True)


def _file(name: str, text: str) -> Callable[[Path], object]:
    """Return a plant that writes one new file, which git does not hold yet."""
    return lambda copy: (copy / name).write_text(text, encoding="utf-8")


def _change(name: str, old: str, new: str) -> Callable[[Path], object]:
    """Return a plant that changes one place of a file."""

    def plant(copy: Path) -> None:
        text = (copy / name).read_text(encoding="utf-8")
        assert text.count(old) == 1
        (copy / name).write_text(text.replace(old, new), encoding="utf-8")

    return plant


def _staged(copy: Path) -> None:
    """Put a made-up genotype table into the next commit."""
    (copy / "table.txt").write_text(TABLE, encoding="utf-8")
    _git(copy, "add", "table.txt")


def _committed(copy: Path) -> None:
    _staged(copy)
    _git(copy, "commit", "-q", "-m", "plant")


def _removed(copy: Path) -> None:
    """Leave the table only in the history."""
    _committed(copy)
    _git(copy, "rm", "-q", "table.txt")
    _git(copy, "commit", "-q", "-m", "clean")


def _one_test(copy: Path) -> None:
    """Keep one test that passes, so that the run is short."""
    shutil.rmtree(copy / "tests")
    (copy / "tests").mkdir()
    _file("tests/test_one.py", "def test_one() -> None:\n    assert True\n")(copy)


def _all_reached(copy: Path) -> None:
    """Write the data of a test run that reached each line and each branch."""
    data = CoverageData(str(copy / ".coverage"))
    for name in checks.files(*checks.COVERED):
        path = copy / name
        parser = PythonParser(text=path.read_text(encoding="utf-8"))
        parser.parse_source()
        data.add_arcs({str(path): parser.arcs()})
    data.write()


def _small_program(copy: Path) -> None:
    """Leave only a very small program, and change one function of it."""
    for name in ("src", "tests"):
        shutil.rmtree(copy / name)
    made_program.write(copy)
    _git(copy, "add", "--all")
    _git(copy, "commit", "-q", "-m", "One")
    _git(copy, "update-ref", "refs/remotes/origin/main", "HEAD")
    _file(made_program.FILE, made_program.GOOD)(copy)
    _git(copy, "commit", "-q", "-a", "-m", "Two")


def _report(copy: Path) -> None:
    """Write the report of a test run in which each gate found its fault."""
    root = ET.Element("testsuite")
    for name in GATES:
        ET.SubElement(root, "testcase", name=f"test_gate_finds_its_fault[{name}]")
    (copy / "build").mkdir()
    ET.ElementTree(root).write(copy / checks.REPORT)


def _hooks(copy: Path) -> None:
    subprocess.run([str(copy / "tools/install_hooks.sh")], check=True)


def _with_text(copy: Path) -> None:
    """Turn on the hooks, and write a clean text for a commit."""
    _hooks(copy)
    _file("text.txt", MESSAGE)(copy)


def _with_target(copy: Path) -> None:
    """Turn on the hooks, and add a second repository that takes a push."""
    _git(copy, "init", "-q", "--bare", "target")
    _hooks(copy)


def _past_the_hook(copy: Path) -> None:
    """Commit the table as a clone with no hooks would."""
    _git(copy, "config", "core.hooksPath", "none")
    _removed(copy)
    _hooks(copy)


def _github(copy: Path) -> None:
    """Put a program `gh` in front of the real one."""
    base = "repos/Plantucha/VariDex"
    answers = {
        f"{base}/pulls/1": GREEN["pull"],
        f"{base}/pulls/1/files": GREEN["files"],
        f"{base}/git/ref/heads/work": {"object": {"sha": HEAD}},
        f"{base}/compare/main...{HEAD}": {"behind_by": 0},
        f"{base}/commits/{HEAD}": GREEN["commits"][HEAD],
        f"{base}/commits/{HEAD}/status": GREEN["status"],
        f"{base}/commits/{HEAD}/check-runs": {
            "total_count": len(GREEN["runs"]),
            "check_runs": GREEN["runs"],
        },
    }
    (copy / "state.json").write_text(json.dumps(answers), encoding="utf-8")
    gh = copy / "bin" / "gh"
    gh.parent.mkdir()
    gh.write_text(FAKE_GH.format(python=sys.executable), encoding="utf-8")
    gh.chmod(0o700)


def _pull_event(copy: Path) -> None:
    """Make a pull request with one good commit, as GitHub gives it to a run."""
    _github(copy)
    found = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=copy, capture_output=True, check=True
    )
    base = {
        "sha": found.stdout.decode().strip(),
        "repo": {"full_name": "Plantucha/VariDex"},
    }
    event = json.dumps({"pull_request": {"number": 1, "base": base}})
    _file("event.json", event)(copy)
    _git(copy, *COMMIT[1:], MESSAGE)


def _advisories(copy: Path) -> None:
    """Let the made-up GitHub know the faults of the controls only."""
    found = [
        {"ghsa_id": one.fault, "package": one.package} for one in advisories.CONTROLS
    ]
    _github(copy)
    _file("state.json", json.dumps({"/advisories": found}))(copy)
    _change("bin/gh", "print(json.dumps(", "found = ((")(copy)
    with (copy / "bin" / "gh").open("a", encoding="utf-8") as gh:
        gh.write("found = [one for one in found if one['package'] in sys.argv[2]]\n")
        gh.write("print(json.dumps(found))\n")


def _known_fault(copy: Path) -> None:
    """Add a fault to each answer that holds a package of ours."""
    fault = {
        "ghsa_id": "GHSA-made-up",
        "severity": "high",
        "summary": "made up",
        "withdrawn_at": None,
        "vulnerabilities": [{"package": {"name": "black"}}],
    }
    gh = copy / "bin" / "gh"
    text = gh.read_text(encoding="utf-8")
    old = "print(json.dumps(found))"
    new = f"found += [{fault}] if 'black@' in sys.argv[2] else []"
    gh.write_text(text.replace(old, f"{new}\n{old}"), encoding="utf-8")


def _check(name: str) -> list[str]:
    return [sys.executable, "tools/checks.py", name]


def _guard(*words: str) -> list[str]:
    return [sys.executable, "tools/genome_guard.py", *words]


MESSAGE = "One\n\nFleet-Session: Made-Up\n"
COMMIT = ["git", "commit", "-q", "--allow-empty", "-m"]
GATES = {
    "checks.py format": Gate(
        _check("format"),
        _file("tools/plant.py", CODE.replace("return 1", "return  1")),
        "-    return  1",
    ),
    "checks.py lint": Gate(
        _check("lint"),
        _file("tools/plant.py", CODE + "\n\nimport socket\n"),
        "tools/plant.py",
    ),
    "checks.py types": Gate(
        _check("types"),
        _file("tools/plant.py", CODE.replace("return 1", 'return "1"')),
        "Found 1 error in 1 file",
    ),
    "checks.py length": Gate(
        _check("length"),
        _file("tools/plant.py", "# line\n" * 501),
        "RED length: tools/plant.py: 501 lines, limit 500",
    ),
    "checks.py words": Gate(
        _check("words"),
        _file("plant.md", "word " * 40 + "end.\n"),
        "RED words: 1 findings\n  plant.md:1: ",
    ),
    "checks.py shell": Gate(
        _check("shell"),
        _file("tools/plant.sh", "#!/bin/sh\nrm $1\n"),
        "In tools/plant.sh line 2:",
    ),
    "checks.py page": Gate(
        _check("page"),
        _change("src/varidex/page/static/page.js", "asked += 1;", "asked == 1;"),
        "RED page: biome has ",
    ),
    "checks.py workflows": Gate(
        _check("workflows"),
        _change(
            ".github/workflows/checks.yml", "  contents: read\n", "  contents: write\n"
        ),
        "RED workflows: zizmor ended with",
    ),
    "checks.py spelling": Gate(
        _check("spelling"),
        _file("plant.md", "A spel" + "ing fault.\n"),
        "RED spelling: typos ended with",
    ),
    "checks.py unused": Gate(
        _check("unused"),
        _file("tools/plant.py", CODE.replace("one", "no_use_of_it")),
        "tools/plant.py: nothing uses no_use_of_it",
    ),
    "checks.py license": Gate(
        _check("license"),
        _file("tools/plant.sh", "#!/bin/sh\n"),
        "RED license: no license line in tools/plant.sh",
    ),
    "checks.py tests": Gate(
        _check("tests"),
        _change("tests/test_one.py", "True", "False"),
        "1 failed",
        _one_test,
    ),
    "checks.py gates": Gate(
        _check("gates"),
        _change(checks.REPORT, '"test_gate_finds_its_fault[land.py]"', '"test_x"'),
        "RED gates: no test plants a fault for land.py",
        _report,
    ),
    "checks.py coverage": Gate(
        _check("coverage"),
        _change("tools/measure.py", "WAIT = 0.2\n", "WAIT = 0.2\nPLANT = 1\n"),
        "RED coverage: no test reaches ",
        _all_reached,
    ),
    "checks.py repeat": Gate(
        _check("repeat"),
        _change(
            "tools/made_up_setup.py", "write(options.seed,", 'write(hash("a") % 999,'
        ),
        "RED repeat: two runs differ in ",
    ),
    "checks.py package": Gate(
        _check("package"),
        _change("tools/build_package.py", "umask=MASK,", "umask=-1,"),
        "RED package: two builds are not the same: varidex-0.0.1.dist-info/",
    ),
    "advisories.py locks": Gate(
        [sys.executable, "tools/advisories.py", "locks"],
        _known_fault,
        "RED GHSA-made-up (high) in black: made up",
        _advisories,
    ),
    "offline.py run": Gate(
        [sys.executable, "tools/offline.py", "run"],
        _change(
            "tools/made_up_setup.py",
            "    options = parser.parse_args(argv)\n",
            "    options = parser.parse_args(argv)\n"
            '    __import__("subprocess").run(["curl", "-s", "http://192.0.2.1"])\n',
        ),
        "RED tools/checks.py repeat: 2 tries to reach another computer",
    ),
    "mutation.py changed": Gate(
        [sys.executable, "tools/mutation.py", "changed"],
        _file(made_program.TEST, made_program.WEAK),
        "OPEN src/varidex/judge.py:6: no test finds this change",
        _small_program,
    ),
    "mutation.py all": Gate(
        [sys.executable, "tools/mutation.py", "all"],
        _file(made_program.TEST, made_program.WEAK),
        "OPEN src/varidex/judge.py:1: no test finds this change",
        _small_program,
    ),
    "genome_guard.py tree": Gate(_guard("tree", "HEAD"), _committed, "table.txt"),
    "genome_guard.py history": Gate(_guard("history", "HEAD"), _removed, "table.txt"),
    "message_check.py commits": Gate(
        [sys.executable, "tools/message_check.py", "commits"],
        lambda copy: _git(copy, *COMMIT[1:], "One"),
        "no line `Fleet-Session: NAME`",
        _pull_event,
    ),
    "message_check.py pull": Gate(
        [sys.executable, "tools/message_check.py", "pull"],
        _change("state.json", '"Rule 0: ', '"Rule: '),
        "the first line is no `Rule 0: ",
        _pull_event,
    ),
    "hook pre-commit": Gate([*COMMIT, MESSAGE], _staged, "table.txt", _hooks),
    "hook commit-msg": Gate(
        ["git", "commit", "-q", "--allow-empty", "-F", "text.txt"],
        _file("text.txt", TABLE),
        "REFUSED",
        _with_text,
    ),
    "hook pre-push": Gate(
        ["git", "push", "-q", "target", "main"],
        _past_the_hook,
        "table.txt",
        _with_target,
    ),
    "land.py": Gate(
        [sys.executable, "tools/land.py", "1", "--check-only"],
        _change(
            "state.json",
            f'"checks", "head_sha": "{HEAD}", "status": "completed"',
            f'"checks", "head_sha": "{HEAD}", "status": "queued"',
        ),
        "check checks: pending (queued)",
        _github,
    ),
}

HOOK_WORDS = Gate(
    ["git", "commit", "-q", "--allow-empty", "-F", "text.txt"],
    _file("text.txt", MESSAGE.replace("One", "The file was opened")),
    "passive",
    _with_text,
)


@pytest.fixture
def copied(tmp_path: Path, clean_git: None) -> Path:
    """Return a copy of each file of this repository, in one commit of its own."""
    copy = tmp_path / "copy"
    for name in checks.files():
        (copy / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, copy / name)
    _git(copy, "init", "-q", "-b", "main")
    _git(copy, "add", "--all")
    _git(copy, "commit", "-q", "-m", "copy")
    return copy


def _prove(gate: Gate, copied: Path, second: Callable[[Path], object]) -> None:
    """Show that a gate is green for the copy, and red after one planted fault."""
    env = {key: text for key, text in os.environ.items() if "COVERAGE" not in key}
    env["GITHUB_EVENT_PATH"] = str(copied / "event.json")
    env["PATH"] = os.pathsep.join((str(copied / "bin"), env["PATH"]))

    def run() -> tuple[int, str]:
        done = subprocess.run(
            gate.command,
            cwd=copied,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            check=False,
        )
        return done.returncode, done.stdout

    gate.prepare(copied)
    second(copied)
    code, text = run()
    assert code == 0, text
    assert gate.says not in text
    gate.plant(copied)
    code, text = run()
    assert code == 1, text
    assert gate.says in text


@pytest.mark.parametrize("name", list(GATES))
def test_gate_finds_its_fault(name: str, copied: Path) -> None:
    """The gate is green for the copy, and red after one planted fault."""
    _prove(GATES[name], copied, Path.exists)


def test_the_hook_reads_the_writing_rules(copied: Path) -> None:
    """The same hook has the guard first, and then the rules for a text."""
    _prove(HOOK_WORDS, copied, Path.exists)


# A second settings file that a tool looks for by itself. Each one turns the tool off.
SECOND = (
    ("lint", "ruff.toml", 'exclude = ["*"]\n'),
    ("lint", "tools/.ruff.toml", '[lint]\nignore = ["ALL"]\n'),
    ("types", "mypy.ini", "[mypy]\nignore_errors = True\n"),
    ("shell", ".shellcheckrc", "disable=all\n"),
    ("page", "biome.json", '{"linter": {"enabled": false}}\n'),
    (
        "workflows",
        "zizmor.yml",
        (
            "rules:\n  excessive-permissions:\n    disable: true\n"
            "  undocumented-permissions:\n    disable: true\n"
        ),
    ),
    ("spelling", "_typos.toml", '[files]\nextend-exclude = ["*"]\n'),
    ("spelling", ".ignore", "*\n"),
    ("tests", "pytest.ini", "[pytest]\npython_functions = other\n"),
    ("coverage", ".coveragerc", "[report]\nomit = tools/measure.py\n"),
)


@pytest.mark.parametrize(("name", "file", "text"), SECOND)
def test_a_second_settings_file(name: str, file: str, text: str, copied: Path) -> None:
    """A new file cannot take the place of the settings that a person reads."""
    _prove(GATES[f"checks.py {name}"], copied, _file(file, text))
