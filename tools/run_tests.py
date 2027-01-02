# SPDX-License-Identifier: Apache-2.0
"""Run all tests in two processes side by side, and join their reports."""

from __future__ import annotations

import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.etree import ElementTree as ET

# These files need half of the time. The other process takes each file that is not
# here, so a new file cannot get lost.
FIRST = (
    "tests/test_checks.py",
    "tests/test_gates.py",
    "tests/test_hostile_reader.py",
    "tests/test_mutation.py",
)
COUNTS = ("tests", "failures", "errors", "skipped")


class TestRunError(Exception):
    """A test failed, or no test ran."""


def split(root: Path) -> list[list[str]]:
    """Return the words that choose the tests of each process."""
    first = [name for name in FIRST if (root / name).is_file()]
    rest = [f"--ignore={name}" for name in first]
    return [first, rest] if first else [rest]


def run(root: Path, settings: str, report: Path) -> dict[str, int]:
    """Run the tests, print what they say, and count them.

    Args:
        root: The folder of the repository.
        settings: The name of the settings file.
        report: The file that gets the joined JUnit report.

    Raises:
        TestRunError: A process did not end well.
    """
    report.unlink(missing_ok=True)
    report.parent.mkdir(parents=True, exist_ok=True)
    # Both processes use one seed, so one number gives the whole run again.
    known = {"VARIDEX_TEST_ORDER": secrets.token_hex(4)} | os.environ
    data = root / os.environ.get("COVERAGE_FILE", ".coverage")
    # After a red run no check may read the numbers of an older one.
    data.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory() as name:
        place = Path(name)
        started = []
        for number, chosen in enumerate(split(root)):
            # The report and the data of the coverage get a name for each process.
            part = f"{data}.part{number}"
            command = [
                *(sys.executable, "-m", "pytest", "-c", settings, "-q", "--cov"),
                *(f"--cov-config={settings}", "--cov-report="),
                *(f"--junitxml={place / str(number)}.xml", *chosen),
            ]
            with (place / f"{number}.log").open("wb") as log:
                process = subprocess.Popen(
                    command,
                    cwd=root,
                    env=known | {"COVERAGE_FILE": part},
                    stdout=log,
                    stderr=subprocess.STDOUT,
                )
            started.append((process, part))
        codes = [process.wait() for process, _ in started]
        for number in range(len(started)):
            text = (place / f"{number}.log").read_bytes().decode(errors="replace")
            print(text, end="", flush=True)
        if bad := [str(code) for code in codes if code]:
            raise TestRunError(f"pytest ended with exit code {', '.join(bad)}")
        if not all((place / f"{number}.xml").is_file() for number in range(len(codes))):
            raise TestRunError("a process stopped before it wrote its report")
        joined = ET.Element("testsuites")
        for number in range(len(started)):
            # Pytest wrote this file in this run.
            one = ET.parse(place / f"{number}.xml")  # noqa: S314
            joined.extend(one.getroot().iter("testsuite"))
        ET.ElementTree(joined).write(report, encoding="utf-8", xml_declaration=True)
    _join(root, settings, [part for _, part in started])
    return {key: sum(int(one.get(key, "0")) for one in joined) for key in COUNTS}


def _join(root: Path, settings: str, parts: list[str]) -> None:
    """Join the data of the coverage, as if one process had run each test."""
    command = [sys.executable, "-m", "coverage", "combine", "--quiet"]
    done = subprocess.run(
        [*command, f"--rcfile={settings}", *parts], cwd=root, check=False
    )
    if done.returncode != 0:
        raise TestRunError(f"coverage ended with exit code {done.returncode}")
