# SPDX-License-Identifier: Apache-2.0
"""Call the optional tool Stemplat, which writes a time stamp for a run.

The call never lets Stemplat use the network, and a fault of a stamp never stops a run.
"""

import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

PREFIX = "record: "
# Stemplat reads each file of a step once. This limit only ends a call that hangs.
LIMIT_S = 3600.0


@dataclass(frozen=True)
class Stemplat:
    """The program and its store. The user makes the store with `stemplat.py init`."""

    program: Path
    store: Path


class StampError(Exception):
    """Stemplat wrote no record. The text gives the reason and no path."""


def _call(tool: Stemplat, verb: str, *words: str) -> str:
    """Write one record, and return its number."""
    command = [str(tool.program), verb, "--store", str(tool.store), *words]
    try:
        done = subprocess.run(
            command,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=LIMIT_S,
            check=False,
        )
    except FileNotFoundError as error:
        raise StampError("Stemplat is not on this computer") from error
    except OSError as error:
        raise StampError(f"Stemplat did not start ({error.strerror})") from error
    except subprocess.TimeoutExpired as error:
        raise StampError("Stemplat did not end in time") from error
    lines = done.stdout.splitlines()
    number = lines[-1].removeprefix(PREFIX) if lines else ""
    if done.returncode or not number.isdecimal():
        reason = (done.stderr.splitlines() or ["no reason"])[-1]
        raise StampError(f"Stemplat ended with {done.returncode}: {reason}")
    return number


def _files(root: Path, files: Sequence[Path], without: str) -> list[str]:
    """Name the files below the root, or say why there is none."""
    place = root.resolve()
    names = sorted(str(file.relative_to(root)) for file in files)
    if not names:
        return ["--no-files", without]
    return ["--root", str(place), "--", *names]


class Stamp:
    """The two records of one run: before its start and after its end."""

    def __init__(
        self, tool: Stemplat | None, label: str, root: Path, files: Sequence[Path]
    ) -> None:
        """Write the first record. With no tool, each call does nothing.

        Args:
            tool: The program and the store, or None when stamps are off.
            label: A word for the run that names no person.
            root: The folder that holds the files.
            files: What the run reads, as far as a stamp can name it.
        """
        self._tool, self._start = tool, ""
        self.text = "no time stamp: Stemplat is off"
        if tool:
            words = _files(root, files, "the run has no named input")
            try:
                self._start = _call(tool, "start", "--label", label, *words)
            except StampError as error:
                self.text = f"no time stamp: {error}"

    def end(self, root: Path, files: Sequence[Path], without: str) -> str:
        """Write the last record, and return one line for the screen.

        Args:
            root: The folder that holds the files.
            files: What the run wrote. It can be empty.
            without: Why there is no file, for an empty list.
        """
        if self._tool and self._start:
            words = _files(root, files, without)
            try:
                last = _call(self._tool, "end", "--start", self._start, *words)
                self.text = f"time stamp: records {self._start} and {last}"
            except StampError as error:
                self.text = f"time stamp: record {self._start} has no end: {error}"
        return self.text
