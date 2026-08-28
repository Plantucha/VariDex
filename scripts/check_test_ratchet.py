#!/usr/bin/env python3
"""Two-direction test ratchet for VariDex.

Runs the suite, compares the failing set against the committed baseline in
``tests/known-failures.txt``, and enforces that the baseline can only SHRINK.

    a failure NOT in the baseline         -> FAIL (exit 1).  New breakage cannot enter.
    a baseline entry that now PASSES      -> FAIL (exit 1).  Delist it; the baseline must not rot.
    the suite did not actually run        -> REFUSE (exit 2). NOT the same as "clean".

The third case is the one that makes this trustworthy. VariDex's CI failed for six months in a way
that looked like nothing: the install step died, every pytest step after it was skipped, and no
check ever said so. A gate that cannot tell "examined and clean" from "never examined" would have
reported that state as success. So an unparseable run, a collection error, or a zero-test run is a
REFUSAL with a distinct exit code -- never a pass, and never a plain failure either.

Usage:
    python scripts/check_test_ratchet.py            # run the suite and check
    python scripts/check_test_ratchet.py --selftest # verify the checker itself
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASELINE = ROOT / "tests" / "known-failures.txt"

EXIT_OK, EXIT_FAIL, EXIT_REFUSE = 0, 1, 2

_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_SUMMARY = re.compile(r"^=+ .*?(\d+) failed.*?(\d+) passed", re.M)
_COLLECTED = re.compile(r"^collected (\d+) items", re.M)


def load_baseline(path: Path = BASELINE) -> set[str]:
    if not path.exists():
        return set()
    out = set()
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.add(line)
    return out


def parse_failures(output: str) -> set[str]:
    """Failing node IDs from pytest short-summary output."""
    clean = _ANSI.sub("", output)
    return {
        m.group(1)
        for m in re.finditer(r"^FAILED (\S+?)(?:\s|$)", clean, re.M)
    }


def parse_passed_count(output: str) -> int | None:
    clean = _ANSI.sub("", output)
    m = re.search(r"(\d+) passed", clean)
    return int(m.group(1)) if m else None


def ran_at_all(output: str) -> tuple[bool, str]:
    """Did the suite actually execute? Returns (ran, reason-if-not).

    Deliberately strict: absence of evidence that tests ran is treated as 'did not run', because
    the failure mode this guards against produces empty-looking output that a lenient parser
    reads as clean.
    """
    clean = _ANSI.sub("", output)
    if "error: no such file" in clean.lower() or "ERROR: Could not find" in clean:
        return False, "dependency install appears to have failed"
    if "Interrupted" in clean and "errors during collection" in clean:
        return False, "collection errors interrupted the run -- no tests executed"
    m = _COLLECTED.search(clean)
    if m and int(m.group(1)) == 0:
        return False, "zero tests collected"
    if parse_passed_count(clean) is None and not parse_failures(clean):
        return False, "no pass/fail counts in output -- the suite did not report results"
    return True, ""


def compare(current: set[str], baseline: set[str]) -> tuple[set[str], set[str]]:
    """Returns (new_failures, fixed_but_still_listed)."""
    return current - baseline, baseline - current


def run_suite() -> str:
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/", "--tb=no", "-q", "-p", "no:cacheprovider"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    return proc.stdout + proc.stderr


def selftest() -> int:
    fails: list[str] = []

    def ok(cond: bool, msg: str) -> None:
        if not cond:
            fails.append(msg)

    good = "collected 10 items\nFAILED tests/a.py::test_x - boom\n== 1 failed, 9 passed in 1s =="
    ok(parse_failures(good) == {"tests/a.py::test_x"}, "parses a failing node id")
    ok(ran_at_all(good)[0], "a normal run counts as having run")

    # NEW failure -> caught
    new, fixed = compare({"tests/a.py::test_x", "tests/b.py::test_y"}, {"tests/a.py::test_x"})
    ok(new == {"tests/b.py::test_y"}, "a new failure is detected")
    ok(not fixed, "no spurious 'fixed' when nothing was fixed")

    # listed test now PASSING -> caught (the anti-rot direction)
    new, fixed = compare(set(), {"tests/a.py::test_x"})
    ok(fixed == {"tests/a.py::test_x"}, "a baseline entry that now passes is detected")
    ok(not new, "no spurious 'new' when nothing is new")

    # REFUSALS -- each must be distinguishable from clean
    ok(not ran_at_all("collected 0 items\n")[0], "zero collected is a refusal")
    ok(not ran_at_all("")[0], "empty output is a refusal, NOT a pass")
    ok(
        not ran_at_all("Interrupted: 5 errors during collection")[0],
        "collection errors are a refusal",
    )
    ok(
        not ran_at_all("ERROR: Could not find a version that satisfies the requirement")[0],
        "an install failure is a refusal, not a test result",
    )

    # A clean run with zero failures and a real pass count must NOT refuse.
    ok(ran_at_all("collected 5 items\n== 5 passed in 1s ==")[0], "an all-green run is not a refusal")

    print(
        f"SELFTEST FAIL ({len(fails)})\n  " + "\n  ".join(fails)
        if fails
        else "SELFTEST PASS (11/11)"
    )
    return EXIT_FAIL if fails else EXIT_OK


def main() -> int:
    if "--selftest" in sys.argv:
        return selftest()

    baseline = load_baseline()
    if not baseline:
        print(f"REFUSE: no baseline at {BASELINE}. Record one before gating.", file=sys.stderr)
        return EXIT_REFUSE

    output = run_suite()
    ran, why = ran_at_all(output)
    if not ran:
        print("=" * 72, file=sys.stderr)
        print(f"REFUSE: the test suite did not run -- {why}", file=sys.stderr)
        print("This is NOT a pass and NOT a test failure. Nothing was examined.", file=sys.stderr)
        print("=" * 72, file=sys.stderr)
        print(output[-3000:], file=sys.stderr)
        return EXIT_REFUSE

    current = parse_failures(output)
    new, fixed = compare(current, baseline)

    print(f"baseline {len(baseline)} known failures - current run {len(current)} failing")

    if not new and not fixed:
        print("RATCHET OK: the failing set matches the baseline exactly.")
        return EXIT_OK

    if new:
        print(f"\nNEW FAILURES ({len(new)}) -- not in the baseline:", file=sys.stderr)
        for t in sorted(new):
            print(f"  + {t}", file=sys.stderr)
        print("\nFix them, or the change that caused them does not land.", file=sys.stderr)

    if fixed:
        print(f"\nFIXED BUT STILL LISTED ({len(fixed)}):", file=sys.stderr)
        for t in sorted(fixed):
            print(f"  - {t}", file=sys.stderr)
        print(
            "\nThese now PASS. Delete them from tests/known-failures.txt in this commit --\n"
            "the baseline must shrink when a test is fixed, or it rots into an excuse list.",
            file=sys.stderr,
        )

    return EXIT_FAIL


if __name__ == "__main__":
    sys.exit(main())
