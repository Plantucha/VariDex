#!/usr/bin/env python3
"""Advisory mypy ratchet for VariDex — the count may fall, never rise.

    fewer errors than the baseline  -> PASS, and tells you to lower the baseline
    more errors than the baseline   -> FAIL
    neither summary line present    -> REFUSE (exit 2)

The third case is the whole point. `mypy` prints "Found N errors" on failure and
"Success: no issues found" on success -- but when it dies early (a syntax error in a scanned file,
an unreadable config, a crash) it prints NEITHER, and a checker that greps only for "Found N errors"
reads that silence as clean. VariDex was in exactly that state: mypy.ini pinned python_version to
3.9, which current mypy rejects outright, and a syntax error in a shipped module stopped checking
after one file. Nothing reported it for months.

So absence of a summary is a REFUSAL, distinct from both pass and fail.

Usage:
    python scripts/check_mypy_ratchet.py            # check against the baseline
    python scripts/check_mypy_ratchet.py --selftest
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASELINE = ROOT / "scripts" / "mypy-baseline.txt"

EXIT_OK, EXIT_FAIL, EXIT_REFUSE = 0, 1, 2

_ANSI = re.compile(r"\x1b\[[0-9;]*m|\(B")
_FOUND = re.compile(r"Found (\d+) errors? in \d+ files?")
_CLEAN = re.compile(r"Success: no issues found")

# The orphaned module below is genuinely broken Python (its body was commented out, leaving a
# def with no block) and nothing imports it. It is EXCLUDED so mypy can check the other 110
# files at all -- not to hide it. `check.sh`'s syntax gate reports it separately and blocks any
# NEW broken file, so excluding it here does not make it invisible.
EXCLUDES = ["phase1_enhancement\\.py", ".*Copy.*"]


def parse_count(output: str) -> int | None:
    """Error count, or None if mypy produced no summary at all (-> refuse)."""
    clean = _ANSI.sub("", output)
    m = _FOUND.search(clean)
    if m:
        return int(m.group(1))
    if _CLEAN.search(clean):
        return 0
    return None


def load_baseline() -> int | None:
    if not BASELINE.exists():
        return None
    for line in BASELINE.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            try:
                return int(line)
            except ValueError:
                continue
    return None


def run_mypy() -> str:
    cmd = [sys.executable, "-m", "mypy", "varidex/"]
    for e in EXCLUDES:
        cmd += ["--exclude", e]
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    return proc.stdout + proc.stderr


def selftest() -> int:
    fails: list[str] = []

    def ok(c: bool, m: str) -> None:
        if not c:
            fails.append(m)

    ok(parse_count("Found 41 errors in 16 files (checked 110 source files)") == 41, "parses a count")
    ok(parse_count("Success: no issues found in 110 source files") == 0, "parses a clean run")
    ok(parse_count("Found 1 error in 1 file (errors prevented further checking)") == 1, "singular 'error' parses")

    # THE REFUSALS -- each of these is what a dying mypy actually looks like.
    ok(parse_count("") is None, "empty output REFUSES, not clean")
    ok(
        parse_count("mypy.ini: [mypy]: python_version: Python 3.9 is not supported") is None,
        "a config rejection REFUSES",
    )
    ok(
        parse_count("varidex/x.py:85: error: Expected an indented block  [syntax]") is None,
        "errors with no summary line REFUSE -- this is the dead-as-clean case",
    )
    ok(parse_count("Traceback (most recent call last):") is None, "a crash REFUSES")

    print(f"SELFTEST FAIL ({len(fails)})\n  " + "\n  ".join(fails) if fails else "SELFTEST PASS (7/7)")
    return EXIT_FAIL if fails else EXIT_OK


def main() -> int:
    if "--selftest" in sys.argv:
        return selftest()

    baseline = load_baseline()
    if baseline is None:
        print(f"REFUSE: no baseline at {BASELINE}", file=sys.stderr)
        return EXIT_REFUSE

    output = run_mypy()
    count = parse_count(output)

    if count is None:
        print("=" * 72, file=sys.stderr)
        print("REFUSE: mypy produced no summary line.", file=sys.stderr)
        print("It printed neither 'Found N errors' nor 'Success'. That means it DIED --", file=sys.stderr)
        print("a syntax error, an unreadable config, or a crash. Nothing was checked.", file=sys.stderr)
        print("This is NOT clean. Read the output below.", file=sys.stderr)
        print("=" * 72, file=sys.stderr)
        print(output[-3000:], file=sys.stderr)
        return EXIT_REFUSE

    print(f"mypy: {count} error(s) - baseline {baseline}")

    if count > baseline:
        print(f"\nFAIL: type errors rose {baseline} -> {count}.", file=sys.stderr)
        print("Fix them, or the change does not land.", file=sys.stderr)
        print(_ANSI.sub("", output)[-3000:], file=sys.stderr)
        return EXIT_FAIL

    if count < baseline:
        print(f"\nIMPROVED: {baseline} -> {count}. Lower the number in {BASELINE.name} in this commit,")
        print("so the gain is locked in and cannot be given back silently.")

    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
