# SPDX-License-Identifier: Apache-2.0
"""Run a program and measure its time and the largest memory of all its processes."""

from __future__ import annotations

import subprocess
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

PROC = Path("/proc")
WAIT = 0.2


@dataclass(frozen=True)
class Measure:
    """What one run needed.

    Attributes:
        code: The exit code.
        seconds: Time from the start to the end.
        peak_gb: Largest sum of the private memory of the program and each program below
            it, in 10^9 bytes. A shorter peak than the wait of two looks is not seen.
        output: Standard output and standard error.
    """

    code: int
    seconds: float
    peak_gb: float
    output: str


def family(pid: int) -> list[int]:
    """Return a process and each process below it."""
    children: dict[int, list[int]] = {}
    for entry in PROC.iterdir():
        if entry.name.isdigit():
            try:
                text = (entry / "stat").read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            # The name of the program stands in brackets and can hold spaces.
            parent = int(text.rpartition(")")[2].split()[1])
            children.setdefault(parent, []).append(int(entry.name))
    found = [pid]
    for one in found:
        found += children.get(one, [])
    return found


def private_bytes(pid: int) -> int:
    """Return the memory of one process that is no copy of a file."""
    try:
        lines = (PROC / str(pid) / "smaps_rollup").read_text("ascii").splitlines()
    except OSError:
        return 0
    rows = [line.split() for line in lines if line.startswith("Pss_Anon:")]
    return int(rows[0][1]) * 1024 if rows else 0


def run(command: Sequence[str | Path], log: Path) -> Measure:
    """Run a program to its end and look at its memory again and again.

    Args:
        command: The program and its words.
        log: New file for its output.
    """
    start, peak = time.monotonic(), 0
    with log.open("wb") as file:
        program = subprocess.Popen(
            list(map(str, command)), stdout=file, stderr=subprocess.STDOUT
        )
        while program.poll() is None:
            peak = max(peak, sum(map(private_bytes, family(program.pid))))
            time.sleep(WAIT)
    return Measure(
        program.returncode,
        time.monotonic() - start,
        peak / 1e9,
        log.read_text(encoding="utf-8", errors="replace"),
    )
