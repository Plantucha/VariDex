# SPDX-License-Identifier: Apache-2.0
"""Look for known faults in each package that a lock file or a workflow names.

    advisories.py locks

The public list of GitHub answers. Each question also holds a package with a known
fault, the control. An answer without that fault is no answer, and then the exit code
is 2. Then the tool asks for our packages alone, and it reports that answer.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from land import CannotLookError, gh_api

ROOT = Path(__file__).resolve().parents[1]
PINNED = re.compile(r"(?m)^([\w.-]+)==([\w.!+-]+)")
ACTION = re.compile(r"(?m)^ *(?:- )?uses: ([\w./-]+)@[0-9a-f]{40} # v([\d.]+)$")
NPM = "node_modules/"
# GitHub gives at most this number in one answer. A full answer can hide a fault.
PAGE = 100
Ask = Callable[[str], Any]


@dataclass(frozen=True)
class Control:
    """A package with a known fault.

    Attributes:
        ecosystem: The collection of packages, with the name that GitHub uses.
        kind: `reviewed` for a fault and `malware` for a package made to do harm.
        package: The name with its version.
        fault: The name of the fault in the list of GitHub.
    """

    ecosystem: str
    kind: str
    package: str
    fault: str


CONTROLS = (
    Control("pip", "reviewed", "jinja2@3.1.0", "GHSA-h5c8-rqwp-cp95"),
    Control("pip", "malware", "pyg-utils@1.0.0", "GHSA-p8ph-q2m4-p5wv"),
    Control("npm", "reviewed", "lodash@4.17.15", "GHSA-p6mc-m468-83gw"),
    Control("npm", "malware", "jquerry@1.0.0", "GHSA-4hcg-qwff-c8g3"),
    Control(
        "actions",
        "reviewed",
        "tj-actions/changed-files@45.0.7",
        "GHSA-mrrh-fwg8-r2c3",
    ),
)


def read_packages(root: Path) -> dict[str, set[str]]:
    """Return each package with its version, by ecosystem."""
    locked = (root / "requirements.lock").read_text(encoding="utf-8")
    page = json.loads((root / "package-lock.json").read_text(encoding="utf-8"))
    flows = sorted((root / ".github" / "workflows").glob("*.y*ml"))
    return {
        "pip": {f"{name}@{version}" for name, version in PINNED.findall(locked)},
        "npm": {
            f"{place.rpartition(NPM)[2]}@{one['version']}"
            for place, one in page["packages"].items()
            if place
        },
        "actions": {
            f"{name}@{version}"
            for file in flows
            for name, version in ACTION.findall(file.read_text(encoding="utf-8"))
        },
    }


def _ask(control: Control, packages: list[str], ask: Ask) -> dict[str, Any]:
    """Return each known fault of the packages by its name."""
    found = ask(
        f"/advisories?ecosystem={control.ecosystem}&type={control.kind}"
        f"&affects={','.join(packages)}&per_page={PAGE}"
    )
    if len(found) >= PAGE:
        raise _not_complete(control)
    return {one["ghsa_id"]: one for one in found}


def _not_complete(control: Control) -> CannotLookError:
    return CannotLookError(
        f"{control.ecosystem}, {control.kind}: the answer is not complete"
    )


def find(control: Control, packages: set[str], ask: Ask) -> list[str]:
    """Ask for the known faults of some packages.

    Raises:
        CannotLookError: There is no package, or the answer is not complete.
    """
    if not packages:
        raise CannotLookError(f"{control.ecosystem}: no package to look at")
    name = control.package.rpartition("@")[0]
    if any(one.rpartition("@")[0].lower() == name for one in packages):
        raise CannotLookError(f"{name} is a package of ours, so it is no control")
    ours = sorted(packages)
    everything = _ask(control, [control.package, *ours], ask)
    alone = _ask(control, [control.package], ask)
    # One fault can belong to the control and to a package of ours. So the tool takes
    # nothing out of an answer. The third one must hold each fault beyond the control.
    found = _ask(control, ours, ask)
    if control.fault not in everything or not everything.keys() - alone <= found.keys():
        raise _not_complete(control)
    return [
        f"{name} ({one['severity']}) in {_package(one)}: {one['summary']}"
        for name, one in sorted(found.items())
        if not one["withdrawn_at"]
    ]


def _package(advisory: dict[str, Any]) -> str:
    names = {one["package"]["name"] for one in advisory["vulnerabilities"]}
    return ", ".join(sorted(names))


def main(argv: list[str] | None = None, ask: Ask = gh_api, root: Path = ROOT) -> int:
    """Return 0 without a known fault, 1 with one, and 2 without an answer."""
    parser = argparse.ArgumentParser(description="Look for known faults.")
    parser.add_argument("what", choices=["locks"])
    parser.parse_args(argv)
    packages = read_packages(root)
    red: list[str] = []
    try:
        for control in CONTROLS:
            red += find(control, packages[control.ecosystem], ask)
    except CannotLookError as error:
        print(f"advisories: COULD NOT LOOK: {error}")
        return 2
    for one in red:
        print(f"RED {one}")
    counts = ", ".join(f"{len(some)} of {name}" for name, some in packages.items())
    print(f"advisories: looked at {counts}; {len(red)} known faults")
    return 1 if red else 0


if __name__ == "__main__":
    sys.exit(main())
