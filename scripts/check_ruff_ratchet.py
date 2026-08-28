#!/usr/bin/env python3
"""Ruff lint ratchet — the count may fall, never rise. Same shape as the mypy ratchet.

Ruff replaces black + isort + flake8 here. The existing 1318 findings are NOT auto-fixed in the
commit that introduces this gate: doing so would bury a CI change under a whole-repo reformat and
make the diff unreviewable. They are recorded instead, and the count can only go down.

    fewer than baseline -> PASS (lower the baseline in the same commit)
    more than baseline  -> FAIL
    no count line       -> REFUSE (exit 2) -- ruff died; that is not "clean"

Usage:
    python scripts/check_ruff_ratchet.py [--selftest]
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASELINE = ROOT / "scripts" / "ruff-baseline.txt"
# Exclusions are declared once, in pyproject.toml [tool.ruff], so this tool and the config
# cannot drift apart. See there for why the one unparseable file is skipped.
TARGETS = ["varidex/", "src/", "tests/"]
EXIT_OK, EXIT_FAIL, EXIT_REFUSE = 0, 1, 2

_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_FOUND = re.compile(r"Found (\d+) errors?")
_CLEAN = re.compile(r"All checks passed")


def parse_count(output: str) -> int | None:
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
        s = line.strip()
        if s and not s.startswith("#"):
            try:
                return int(s)
            except ValueError:
                continue
    return None


def selftest() -> int:
    fails: list[str] = []

    def ok(c: bool, m: str) -> None:
        if not c:
            fails.append(m)

    ok(parse_count("Found 1318 errors.") == 1318, "parses a count")
    ok(parse_count("All checks passed!") == 0, "parses a clean run")
    ok(parse_count("Found 1 error.") == 1, "singular parses")
    ok(parse_count("") is None, "empty output REFUSES, not clean")
    ok(parse_count("error: Failed to parse pyproject.toml") is None, "a ruff crash REFUSES")
    print(f"SELFTEST FAIL ({len(fails)})\n  " + "\n  ".join(fails) if fails else "SELFTEST PASS (5/5)")
    return EXIT_FAIL if fails else EXIT_OK


def main() -> int:
    if "--selftest" in sys.argv:
        return selftest()
    baseline = load_baseline()
    if baseline is None:
        print(f"REFUSE: no baseline at {BASELINE}", file=sys.stderr)
        return EXIT_REFUSE
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", *TARGETS], cwd=ROOT, capture_output=True, text=True
    )
    out = proc.stdout + proc.stderr
    count = parse_count(out)
    if count is None:
        print("REFUSE: ruff produced no count line -- it died. Not clean.", file=sys.stderr)
        print(out[-2000:], file=sys.stderr)
        return EXIT_REFUSE
    print(f"ruff: {count} finding(s) - baseline {baseline}")
    if count > baseline:
        print(f"\nFAIL: lint findings rose {baseline} -> {count}.", file=sys.stderr)
        print(_ANSI.sub("", out)[-2500:], file=sys.stderr)
        return EXIT_FAIL
    if count < baseline:
        print(f"IMPROVED: {baseline} -> {count}. Lower {BASELINE.name} in this commit.")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
