# SPDX-License-Identifier: Apache-2.0
"""Copies of the files in which the mutation check changes the program."""

from __future__ import annotations

import contextlib
import os
import shutil
import signal
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# A change can make a loop that fills the memory.
MEMORY_KB = 6_000_000
# DuckDB starts five threads for each core, and each thread reserves a stack. With
# 8 MB for each one, a computer with 24 cores came near the limit without a change.
STACK_KB = 2_048
# A clock beside the tests stops their whole group, also when this tool is gone. The
# first word is its limit in seconds. `kill 0` means the group of the clock itself.
START = (
    '(sleep "$1"; kill -KILL 0) & shift; '
    f'ulimit -s {STACK_KB} && ulimit -d {MEMORY_KB} && exec "$@"'
)
LATE_CODE = -1
# This tool stops a late run first, so that it can say so.
GRACE = 5
# Each copy has one commit, and its time is always the same. Git asks for a name.
FIRST_DAY = "2027-01-01T00:00:00Z"
MADE_UP = ("user.name=made-up", "user.email=none", "commit.gpgsign=false")


class CannotLookError(Exception):
    """The tool cannot test the program, so it has no answer."""


@dataclass
class Tree:
    """One copy of the files. One process at a time changes it."""

    folder: Path

    def run(
        self, tests: list[str], seconds: float, *more: str, data: Path | None = None
    ) -> tuple[int, str]:
        """Start the named test files here. LATE_CODE stands for a late end."""
        files = self.folder / "files"
        place = self.folder / "tmp"
        shutil.rmtree(place, ignore_errors=True)
        place.mkdir()
        paths = [str(files / name) for name in ("src", "tools", "tests")]
        known = os.environ | {
            "PYTHONPATH": os.pathsep.join(paths),
            "PYTHONPYCACHEPREFIX": str(self.folder / "bytecode"),
            "TMPDIR": str(place),
            # The same made-up input each time, so each change gets the same test.
            # This word also leaves out the search for the shortest input that fails.
            "VARIDEX_TEST_ORDER": "fixed",
        }
        if data is not None:
            known["COVERAGE_FILE"] = str(data)
        command = [
            *("sh", "-c", START, "sh", str(seconds + GRACE)),
            *(sys.executable, "-m", "pytest", "-q", "-x"),
            *("-p", "no:cacheprovider", f"--basetemp={place / 'base'}", *more, *tests),
        ]
        with (self.folder / "log").open("w+", encoding="utf-8") as log:
            process = subprocess.Popen(
                command,
                cwd=files,
                env=known,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            try:
                code = process.wait(timeout=seconds)
            except subprocess.TimeoutExpired:
                code = LATE_CODE
            finally:
                _stop(process)
            log.seek(0)
            return code, log.read()

    def write(self, file: str, text: str) -> None:
        """Write one file of the program, and forget its old bytecode."""
        (self.folder / "files" / file).write_text(text, encoding="utf-8")
        for old in (self.folder / "bytecode").rglob(f"{Path(file).stem}.*.pyc"):
            old.unlink()


def _stop(process: subprocess.Popen[bytes]) -> None:
    """Stop a program and each one that it started."""
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    process.wait()


def ask_git(*words: str) -> str:
    """Ask git."""
    done = subprocess.run(
        ["git", *words], cwd=ROOT, capture_output=True, text=True, check=False
    )
    if done.returncode != 0:
        raise CannotLookError(f"git {words[0]}: {done.stderr.strip()}")
    return done.stdout


def copy_files(folder: Path) -> Tree:
    """Copy each file that git knows, as it stands now, into a new repository."""
    for name in ask_git("ls-files", "-z").split("\0"):
        if name and (ROOT / name).is_file():
            target = folder / "files" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, target)
    # Some tests ask git for the names of the files, or for the time of the commit.
    options = [word for one in MADE_UP for word in ("-c", one)]
    days = {"GIT_AUTHOR_DATE": FIRST_DAY, "GIT_COMMITTER_DATE": FIRST_DAY}
    for words in (
        ("init", "--quiet"),
        ("add", "--all"),
        (*options, "commit", "--quiet", "--message=Copy the files"),
    ):
        subprocess.run(
            ["git", *words], cwd=folder / "files", env=os.environ | days, check=True
        )
    return Tree(folder)
