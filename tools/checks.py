#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The checks of CI. Run one by name, or all of them in the order of CI.

    checks.py [format] [lint] [types] [length] [words] [shell] [page]
              [workflows] [spelling] [unused] [license]
              [tests] [gates] [coverage] [repeat] [package]

Each check prints how many files or tests it read. A check that read nothing fails.
The genome guard is a tool of its own and comes first in CI.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import build_package
import code_texts
import repeat_run
import words
import workflow_steps

ROOT = Path(__file__).resolve().parents[1]
CODE_LINES = 500
TEST_LINES = 1000
TEXT_LINES = 200
CODE_ENDINGS = (".py", ".sh", ".js", ".css", ".html", ".toml", ".yml", ".yaml", ".sql")
NO_ENDING_CODE = "tools/hooks/"
# Each tool gets its settings by name. So a second settings file changes nothing.
SETTINGS = "pyproject.toml"
COVERED = ("src/varidex/*.py", "tools/*.py")
# The number of lines that no test can reach. Each one has the mark `# no cover:` with
# its reason in the code. One line more or less than this number is red.
LEFT_OUT_LINES = 0
# The last test run writes its report here. The check of the gates reads it.
REPORT = "build/tests.xml"
WORKFLOWS = (".github/workflows/*.yml", ".github/workflows/*.yaml")
# The test that plants a fault for each gate. The name of the gate is its parameter.
PROOF = re.compile(r"test_gate_finds_its_fault\[(.+)\]")
# Vulture writes one line for each name that nothing uses.
UNUSED = re.compile(r"(.+):\d+: unused [\w ]+ '(.+)' \(\d+% confidence\)")
KNOWN_NAMES = "tools/known-names.toml"
# The whole line: a second license after the first one would change the meaning.
LICENSE = re.compile(
    r"(?:#|//|/\*|<!--) SPDX-License-Identifier: Apache-2\.0(?: \*/| -->)?"
)
# The license line stands at the top, below the first line of a program or of HTML.
LICENSE_LINES = 2
LICENSED = (*(f"*{ending}" for ending in CODE_ENDINGS), "*.jsonc", "requirements.*")
# Each result holds the checksum of the rules files, so a new line would change it.
NO_LICENSE_LINE = re.compile(r"src/varidex/rules/[\w.-]+\.toml")
PAGE = "src/varidex/page"
PAGE_TEXTS = tuple(
    f"{PAGE}/{name}.toml"
    for name in ("texts", "change-texts", "doctor-texts", "gap-texts")
)
# These findings wait for a decision. The number is exact: one more finding
# is red, and so is a repair that leaves the entry here.
# A change of these two files would change the checksum in each result. Their comments
# get the repair together with the next version of the rules.
WAITING = {
    "src/varidex/rules/acgs-2024-v1.2.toml": 1,
    "src/varidex/rules/quality.toml": 1,
}


class CheckError(Exception):
    """A check is red."""


def files(*patterns: str) -> list[str]:
    """Return the files that git knows or would add, by pattern."""
    command = ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"]
    done = subprocess.run(
        [*command, "--", *patterns],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    names = sorted(set(done.stdout.split("\0")) - {""})
    return [name for name in names if (ROOT / name).is_file()]


def _some(count: int, what: str) -> str:
    if count < 1:
        raise CheckError(f"it read no {what}")
    return f"{count} {what}"


def _module(name: str, *args: str) -> None:
    """Run a Python tool and let it print."""
    done = subprocess.run([sys.executable, "-m", name, *args], cwd=ROOT, check=False)
    if done.returncode != 0:
        raise CheckError(f"{name} ended with exit code {done.returncode}")


def _program(name: str, *args: str) -> None:
    """Run a program that stands beside this Python, and let it print."""
    path = Path(sys.executable).with_name(name)
    if not path.is_file():
        raise CheckError(f"{name} is absent beside {sys.executable}")
    done = subprocess.run([str(path), *args], cwd=ROOT, check=False)
    if done.returncode != 0:
        raise CheckError(f"{name} ended with exit code {done.returncode}")


def check_format() -> str:
    """Black changes nothing."""
    names = files("*.py")
    read = _some(len(names), "Python files")
    _program("black", "--config", SETTINGS, "--check", "--quiet", "--diff", *names)
    return read


def check_lint() -> str:
    """Ruff finds nothing."""
    names = files("*.py")
    read = _some(len(names), "Python files")
    _program("ruff", "check", "--config", SETTINGS, "--no-cache", *names)
    return read


def check_types() -> str:
    """Mypy in strict mode finds nothing."""
    names = files("*.py")
    read = _some(len(names), "Python files")
    _module("mypy", "--config-file", SETTINGS, *names)
    return read


def check_length() -> str:
    """No file is longer than its limit."""
    read, long = 0, []
    for name in files():
        if name.endswith(".md"):
            limit = TEXT_LINES
        elif name.endswith(CODE_ENDINGS) or name.startswith(NO_ENDING_CODE):
            limit = TEST_LINES if name.startswith("tests/") else CODE_LINES
        else:
            continue
        read += 1
        lines = len((ROOT / name).read_text(encoding="utf-8").splitlines())
        if lines > limit:
            long.append(f"{name}: {lines} lines, limit {limit}")
    if long:
        raise CheckError("; ".join(long))
    return _some(read, "code and Markdown files")


def _page_findings() -> tuple[int, list[str]]:
    """Read the texts of the page. Before stage 4 there is no page."""
    if not files(f"{PAGE}/*"):
        return 0, []
    texts: dict[str, str] = {}
    for name in PAGE_TEXTS:
        path = ROOT / name
        if not path.is_file():
            raise CheckError(f"{name} is absent, so nobody read the page")
        found = words.page_texts(path.read_text(encoding="utf-8"))
        _some(len(found), f"texts in {name}")
        texts |= {f"{name}: {key}": text for key, text in found.items()}
    red = [
        f"{name}: {found.rule} {found.detail}"
        for name, text in texts.items()
        for found in words.page_findings(text)
    ]
    return len(texts), red


def _code_findings() -> tuple[int, dict[str, list[str]]]:
    """Read the comments and the texts in each file of code."""
    read = 0
    red = {}
    for name in files(*LICENSED, f"{NO_ENDING_CODE}*"):
        texts = code_texts.file_texts(name, (ROOT / name).read_text(encoding="utf-8"))
        read += len(texts)
        red[name] = [
            f"{name}:{text.line}: {found.rule} {found.detail}"
            for text in texts
            for found in words.page_findings(words.plain(text.text))
        ]
    _some(read, "texts in the files of code")
    return read, red


def check_words() -> str:
    """Each text for a person keeps the writing rules: Markdown, page and code."""
    names = files("*.md")
    read = _some(len(names), "Markdown files")
    waiting = ""
    shown, red = _page_findings()
    in_code, by_file = _code_findings()
    for name in names:
        by_file[name] = [
            f"{name}:{one.line}: {one.rule} {one.detail}"
            for one in words.findings((ROOT / name).read_text(encoding="utf-8"))
        ]
    for name, found in by_file.items():
        if len(found) == WAITING.get(name, 0):
            waiting += f"; {name} waits with {len(found)} findings" if found else ""
            continue
        red += found
        if name in WAITING:
            red.append(f"{name}: {len(found)} findings, {WAITING[name]} can wait")
    if red:
        raise CheckError("\n  ".join([f"{len(red)} findings", *red]))
    return f"{read}, {shown or 'no'} texts of the page, {in_code} in code{waiting}"


def check_shell() -> str:
    """Shellcheck finds nothing in a shell file or a hook."""
    names = files("*.sh", f"{NO_ENDING_CODE}*")
    read = _some(len(names), "shell files")
    path = shutil.which("shellcheck")
    if path is None:
        raise CheckError("shellcheck is absent, so nobody read the shell files")
    done = subprocess.run([path, "--norc", "--", *names], cwd=ROOT, check=False)
    if done.returncode != 0:
        raise CheckError(f"shellcheck ended with exit code {done.returncode}")
    return read


def check_page() -> str:
    """Biome finds nothing in the JavaScript, the CSS and the HTML of the page."""
    names = files("*.js", "*.css", "*.html")
    read = _some(len(names), "files of the page")
    program = os.environ.get("VARIDEX_BIOME", "")
    if not Path(program).is_file():
        raise CheckError("set VARIDEX_BIOME to the program of tools/get_biome.sh")
    done = subprocess.run(
        [
            program,
            "lint",
            "--config-path=biome.jsonc",
            "--reporter=json",
            "--max-diagnostics=none",
            *names,
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        report = json.loads(done.stdout)
        counts, found = report["summary"], report["diagnostics"]
    except (ValueError, KeyError) as error:
        print(done.stderr)
        raise CheckError("biome gave no report") from error
    for one in found:
        place = one["location"]
        line = (place.get("start") or {}).get("line", 0)
        print(f"{place['path']}:{line}: {one['category']}: {one['message']}")
    # Biome ends with code 0 for a finding that it calls a piece of information.
    if found or done.returncode:
        raise CheckError(f"biome has {len(found)} findings")
    if (there := counts["unchanged"]) != len(names):
        raise CheckError(f"biome read {there} of {len(names)} files")
    return read


def check_workflows() -> str:
    """Zizmor in its strictest mode finds nothing in the files for GitHub."""
    names = files(".github/*.yml", ".github/*.yaml")
    read = _some(len(names), "files for GitHub")
    _program(
        "zizmor", "--no-config", "--offline", "--quiet", "--persona=auditor", *names
    )
    return read


def check_spelling() -> str:
    """Typos knows each word of the code and the texts."""
    names = files("*")
    read = _some(len(names), "files")
    _program("typos", "--isolated", "--config=typos.toml", "--format=brief", *names)
    return read


def check_unused() -> str:
    """Vulture finds a use of each name, or the list gives a reason."""
    names = files("*.py")
    read = _some(len(names), "Python files")
    program = Path(sys.executable).with_name("vulture")
    done = subprocess.run(
        [str(program), *names], cwd=ROOT, capture_output=True, text=True, check=False
    )
    lines = done.stdout.splitlines()
    matches = [UNUSED.fullmatch(line) for line in lines]
    # Vulture ends with 3 when it found a name, and with 0 when it found none. It names
    # a file that it cannot read, and goes on with the next one.
    good = done.returncode == (3 if lines else 0) and all(matches)
    if done.stderr or not good:
        print(done.stdout + done.stderr)
        raise CheckError("vulture did not read each file")
    found = {(one[1], one[2]) for one in matches if one}
    groups = tomllib.loads((ROOT / KNOWN_NAMES).read_text(encoding="utf-8"))["group"]
    known = {(one["file"], name) for one in groups for name in one["names"]}
    for name, word in sorted(found - known):
        print(f"{name}: nothing uses {word}")
    for name, word in sorted(known - found):
        print(f"{KNOWN_NAMES}: the entry {word} of {name} is not needed")
    if wrong := len(found ^ known):
        raise CheckError(f"{wrong} names")
    return f"{read}, {len(known)} names with a reason"


def check_license() -> str:
    """Each file of code and settings has the license line at its top."""
    names = [
        name
        for name in files(*LICENSED, f"{NO_ENDING_CODE}*")
        if not NO_LICENSE_LINE.fullmatch(name)
    ]
    read = _some(len(names), "files of code and settings")
    left = []
    for name in names:
        lines = (ROOT / name).read_text(encoding="utf-8").splitlines()
        if not any(LICENSE.fullmatch(line) for line in lines[:LICENSE_LINES]):
            left.append(name)
    if left:
        raise CheckError(f"no license line in {', '.join(left)}")
    return read


def read_test_counts(report: Path) -> dict[str, int]:
    """Read the counts of a JUnit report that pytest wrote in this run."""
    root = ET.parse(report).getroot()  # noqa: S314 - our own file
    suites = list(root.iter("testsuite"))
    keys = ("tests", "failures", "errors", "skipped")
    return {key: sum(int(suite.get(key, "0")) for suite in suites) for key in keys}


def check_tests() -> str:
    """Each test passes. A test that was left out counts as red."""
    report = ROOT / REPORT
    report.unlink(missing_ok=True)
    _module(
        "pytest",
        "-c",
        SETTINGS,
        "-q",
        "--cov",
        f"--cov-config={SETTINGS}",
        "--cov-report=",
        f"--junitxml={report}",
    )
    counts = read_test_counts(report)
    if counts["skipped"]:
        raise CheckError(f"{counts['skipped']} tests were left out")
    return _some(counts["tests"], "tests")


def gates() -> set[str]:
    """Name each gate: what CI starts, each check here, each hook and the merge."""
    names = files(*WORKFLOWS)
    texts = {name: (ROOT / name).read_text(encoding="utf-8") for name in names}
    try:
        in_ci = workflow_steps.read_gates(texts)
    except workflow_steps.WorkflowError as error:
        raise CheckError(str(error)) from error
    checks = {f"checks.py {name}" for name in CHECKS}
    if left := sorted(checks - in_ci):
        raise CheckError(f"CI does not run {', '.join(left)}")
    hooks = {f"hook {Path(name).name}" for name in files(f"{NO_ENDING_CODE}*")}
    return in_ci | hooks | {"land.py"}


def read_proofs(report: Path) -> set[str]:
    """Name each gate whose planted fault was red in the last test run."""
    found = set()
    for case in ET.parse(report).getroot().iter("testcase"):  # noqa: S314
        name = PROOF.fullmatch(case.get("name", ""))
        # A test that failed or that was left out has an element of its own.
        if name and not len(case):
            found.add(name[1])
    return found


def check_gates() -> str:
    """For each gate a test planted a fault, and the gate was red."""
    report = ROOT / REPORT
    if not report.is_file():
        raise CheckError("there is no report of a test run: run the tests first")
    wanted, proved = gates(), read_proofs(report)
    if left := sorted(wanted - proved):
        raise CheckError(f"no test plants a fault for {', '.join(left)}")
    if old := sorted(proved - wanted):
        raise CheckError(f"a test names a gate that is not there: {', '.join(old)}")
    return _some(len(wanted), "gates, and each one found its planted fault")


def judge_coverage(report: dict[str, Any], wanted: list[str]) -> str:
    """Judge a coverage report: each file, each line and each branch.

    Args:
        report: The report of the tool `coverage` as JSON.
        wanted: The files that the report must hold.
    """
    totals = report["totals"]
    _some(totals["num_statements"], "lines")
    _some(totals["num_branches"], "branches")
    if absent := sorted(set(wanted) - set(report["files"])):
        raise CheckError(f"not measured: {', '.join(absent)}")
    lines, branches = totals["missing_lines"], totals["missing_branches"]
    if lines or branches:
        raise CheckError(f"no test reaches {lines} lines and {branches} branches")
    if (left_out := totals["excluded_lines"]) != LEFT_OUT_LINES:
        raise CheckError(f"{left_out} lines are left out, and not {LEFT_OUT_LINES}")
    return (
        f"each of {totals['num_statements']} lines and {totals['num_branches']}"
        f" branches in {len(wanted)} files; {left_out} lines left out"
    )


def check_coverage() -> str:
    """The last test run reached each line and each branch."""
    _module("coverage", "report", f"--rcfile={SETTINGS}")
    with tempfile.TemporaryDirectory() as folder:
        place = Path(folder) / "coverage.json"
        _module("coverage", "json", f"--rcfile={SETTINGS}", "--quiet", "-o", str(place))
        report = json.loads(place.read_text(encoding="utf-8"))
    return judge_coverage(report, files(*COVERED))


def check_repeat() -> str:
    """The complete run on the made-up person gives the same bytes twice."""
    try:
        return repeat_run.run_twice()
    except repeat_run.DifferentError as error:
        raise CheckError(str(error)) from error


def check_package() -> str:
    """Two builds of the package give the same bytes."""
    try:
        return f"SHA-256 {build_package.compare(ROOT)}"
    except build_package.PackageError as error:
        raise CheckError(str(error)) from error


CHECKS: dict[str, Callable[[], str]] = {
    "format": check_format,
    "lint": check_lint,
    "types": check_types,
    "length": check_length,
    "words": check_words,
    "shell": check_shell,
    "page": check_page,
    "workflows": check_workflows,
    "spelling": check_spelling,
    "unused": check_unused,
    "license": check_license,
    "tests": check_tests,
    "gates": check_gates,
    "coverage": check_coverage,
    "repeat": check_repeat,
    "package": check_package,
}


def main(argv: list[str] | None = None) -> int:
    """Run the named checks, or all. Return 1 when one is red."""
    parser = argparse.ArgumentParser(description="Run the checks of CI.")
    parser.add_argument("names", nargs="*", metavar="check", help=", ".join(CHECKS))
    options = parser.parse_args(argv)
    unknown = sorted(set(options.names) - set(CHECKS))
    if unknown:
        parser.error(f"unknown check: {', '.join(unknown)}")
    red = 0
    for name in options.names or CHECKS:
        try:
            print(f"GREEN {name}: {CHECKS[name]()}", flush=True)
        except CheckError as error:
            print(f"RED {name}: {error}", flush=True)
            red += 1
    return 1 if red else 0


if __name__ == "__main__":
    sys.exit(main())
