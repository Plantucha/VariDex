# SPDX-License-Identifier: Apache-2.0
"""Do a complete run in a place with no network, and count each try to leave it.

    offline.py run

The place has its own network with nothing in it but the computer itself. The system
counts each name that a program looks up, and each address with no way to it. So a try
shows also when the program hides its error. First the tool makes two tries of its own.
If the count does not see them, the exit code is 2.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NET = Path("/proc/net")
# Nobody can own these two: RFC 5737 and RFC 2606 keep them for texts.
NO_ADDRESS = "http://192.0.2.1"
NO_NAME = "http://made-up.invalid"
ADDRESSES = ("Ip.OutNoRoutes", "Ip6OutNoRoutes")
NAMES = ("Udp.OutDatagrams", "Udp6OutDatagrams")
# The run of the program, and then each view of its page server.
RUNS = (
    ("tools/checks.py", "repeat"),
    (
        *("-m", "pytest", "-q", "--no-cov"),
        *("tests/test_page_server.py", "tests/test_page.py"),
    ),
)
# `unshare` needs the rights of the system. The run itself gets the rights of the user.
START_LOCAL = 'ip link set lo up && exec "$@"'


class CannotLookError(Exception):
    """The run has a network, or the count does not work."""


def launcher() -> list[str]:
    """Return the command that starts a program in a place with no network."""
    if shutil.which("bwrap"):
        return ["bwrap", "--unshare-net", "--dev-bind", "/", "/", "--"]
    return [
        *("sudo", "--non-interactive", "--preserve-env"),
        *("unshare", "--net", "--", "sh", "-c", START_LOCAL, "sh"),
        *("setpriv", f"--reuid={os.getuid()}", f"--regid={os.getgid()}"),
        *("--init-groups", "--"),
        *("env", f"PATH={os.environ['PATH']}"),
    ]


def read_counts(net: Path) -> dict[str, int]:
    """Read the counts of the network of this process."""
    counts = {}
    rows = [
        line.split() for line in (net / "snmp").read_text(encoding="utf-8").splitlines()
    ]
    for heads, values in zip(rows[::2], rows[1::2], strict=True):
        for head, value in zip(heads[1:], values[1:], strict=True):
            counts[f"{heads[0].removesuffix(':')}.{head}"] = int(value)
    for line in (net / "snmp6").read_text(encoding="utf-8").splitlines():
        name, value = line.split()
        counts[name] = int(value)
    return counts


def read_links(net: Path) -> set[str]:
    """Return the name of each network link of this process."""
    lines = (net / "dev").read_text(encoding="utf-8").splitlines()[2:]
    return {line.partition(":")[0].strip() for line in lines}


def tries(net: Path, names: tuple[str, ...]) -> int:
    """Return the sum of some counts."""
    counts = read_counts(net)
    return sum(counts[name] for name in names)


def _probe(net: Path, address: str, names: tuple[str, ...]) -> None:
    """Make one try. Check that the count sees it."""
    before = tries(net, names)
    subprocess.run(["curl", "--silent", "--max-time", "5", address], check=False)
    if tries(net, names) <= before:
        raise CannotLookError(f"the count does not see a try to reach {address}")


def run_inside(net: Path = NET, runs: tuple[tuple[str, ...], ...] = RUNS) -> list[str]:
    """Do each run. Return what is wrong.

    Raises:
        CannotLookError: There is a network, or the count does not work.
    """
    if (links := read_links(net)) != {"lo"}:
        raise CannotLookError(
            f"{len(links)} network links are there, and not `lo` only"
        )
    _probe(net, NO_ADDRESS, ADDRESSES)
    _probe(net, NO_NAME, NAMES)
    red = []
    for words in runs:
        before = tries(net, ADDRESSES), tries(net, NAMES)
        done = subprocess.run([sys.executable, *words], cwd=ROOT, check=False)
        what = " ".join(words)
        if done.returncode != 0:
            red.append(f"{what}: exit code {done.returncode}")
        if count := tries(net, ADDRESSES) - before[0]:
            red.append(f"{what}: {count} tries to reach another computer")
        if count := tries(net, NAMES) - before[1]:
            red.append(f"{what}: {count} tries to look up a name")
    return red


def main(argv: list[str] | None = None) -> int:
    """Return 0 after a run that stayed local, 1 after another, and 2 without a look."""
    parser = argparse.ArgumentParser(description="Do a complete run with no network.")
    parser.add_argument("what", choices=["run", "inside"])
    options = parser.parse_args(argv)
    if options.what == "run":
        command = [*launcher(), sys.executable, str(Path(__file__).resolve()), "inside"]
        return subprocess.run(command, check=False).returncode
    try:
        red = run_inside()
    except CannotLookError as error:
        print(f"offline: COULD NOT LOOK: {error}")
        return 2
    for one in red:
        print(f"RED {one}")
    print(f"offline: {len(RUNS)} runs with no network; {len(red)} faults")
    return 1 if red else 0


if __name__ == "__main__":
    sys.exit(main())
