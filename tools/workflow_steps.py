# SPDX-License-Identifier: Apache-2.0
"""Read the commands of the workflows, so that no gate of CI is there in name only.

This is no reader of YAML. It knows the few shapes that our workflows use, and it
refuses each other line. So a new key, such as one that hides a red step, has to
come into the list here first, and a person reads that change.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping

# A whole command of this form is a gate: the program, its first word and the commit.
GATE = re.compile(r"python3? tools/(\w+\.py \w+)(?: HEAD)?")
# These commands make the machine ready. They judge nothing, so they need no test.
SETUP = (
    (
        "python -m pip install --quiet --require-hashes --only-binary :all:"
        " -r requirements.lock"
    ),
    "python -m pip install --quiet --no-deps --no-build-isolation .",
    (
        "dpkg --status zlib1g-dev > /dev/null 2>&1"
        " || sudo apt-get install --quiet --yes zlib1g-dev"
    ),
    (
        'echo "VARIDEX_BCFTOOLS=$(tools/get_bcftools.sh "$RUNNER_TEMP/bcftools")"'
        ' >> "$GITHUB_ENV"'
    ),
    (
        'echo "VARIDEX_FASTVEP=$(tools/get_fastvep.sh "$RUNNER_TEMP/fastvep")"'
        ' >> "$GITHUB_ENV"'
    ),
    (
        'echo "VARIDEX_BIOME=$(tools/get_biome.sh "$RUNNER_TEMP/biome")"'
        ' >> "$GITHUB_ENV"'
    ),
    'echo "VARIDEX_CHROME=$(command -v google-chrome)" >> "$GITHUB_ENV"',
)
# A step runs after a red one. It is left out only when the tools are not there, and
# then the step that installs them is red.
CONDITIONS = (
    "${{ !cancelled() }}",
    "${{ !cancelled() && steps.install.outcome == 'success' }}",
)
STEP = r"jobs/[\w-]+/steps/-"
# CI reads the commit of the pull request, and no other one.
HEAD = "${{ github.event.pull_request.head.sha || github.sha }}"
# Each line that is not a command: its place in the file and its possible values.
SHAPES = re.compile(
    "|".join(
        (
            r"(name|concurrency/(group|cancel-in-progress)) = .+",
            r"(on|on/push|on/pull_request|permissions|concurrency|jobs) = ",
            r"permissions/contents = read",
            r"jobs/[\w-]+(/steps)? = ",
            r"jobs/[\w-]+/(name|runs-on|timeout-minutes) = .+",
            rf"{STEP}/(name|id|run|with/python-version) = .+",
            rf"{STEP}/with/ref = {re.escape(HEAD)}",
            rf"{STEP}/with/(fetch-depth = 0|persist-credentials = false)",
            rf"{STEP}/with = ",
            rf"{STEP}/uses = actions/[\w-]+@[0-9a-f]{{40}} \# v[\d.]+",
            rf"{STEP}/if = ({'|'.join(map(re.escape, CONDITIONS))})",
        )
    )
)
LINE = re.compile(r"(?P<space> *)(?P<dash>- )?(?P<key>[\w-]+):(?: (?P<value>\S.*))?")
BLOCK = " " * 10


class WorkflowError(Exception):
    """A workflow has a line that we do not know."""


def _place(line: str, before: list[str]) -> tuple[list[str], str]:
    """Return the keys that lead to this line, and its value."""
    found = LINE.fullmatch(line)
    if not found:
        return [], ""
    depth, odd = divmod(len(found["space"]), 2)
    lead = [*before[:depth], "-"] if found["dash"] else before[:depth]
    if odd or len(lead) != depth + bool(found["dash"]):
        return [], ""
    return [*lead, found["key"]], found["value"] or ""


def commands(text: str) -> Iterator[tuple[int, str]]:
    """Give each command of a workflow with the number of its line.

    Raises:
        WorkflowError: A line has a shape that is not in the list.
    """
    place: list[str] = []
    places = set()
    in_block = False
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        if in_block and line.startswith(BLOCK):
            yield number, line.removeprefix(BLOCK)
            continue
        in_block = False
        if line.lstrip().startswith("#"):
            continue
        place, value = _place(line, place)
        where = "/".join(place)
        if not SHAPES.fullmatch(f"{where} = {value}"):
            raise WorkflowError(f"line {number} is not in our list: {line.strip()}")
        places.add(where)
        if place[-1] == "run":
            in_block = value == "|"
            if not in_block:
                yield number, value
    if "on/pull_request" not in places:
        raise WorkflowError("it does not run for a pull request")


def _sort(text: str) -> tuple[set[str], set[str]]:
    """Return the gates and the set-up commands of one workflow."""
    gates, used = set(), set()
    for number, command in commands(text):
        if gate := GATE.fullmatch(command):
            gates.add(gate[1])
        elif command in SETUP:
            used.add(command)
        else:
            raise WorkflowError(f"line {number} is no gate: {command}")
    return gates, used


def read_gates(workflows: Mapping[str, str]) -> set[str]:
    """Name each gate that the workflows start.

    Args:
        workflows: The text of each workflow by the name of its file.

    Raises:
        WorkflowError: A command is no gate and no set-up command, or a set-up
            command of our list is in no workflow.
    """
    gates, used = set(), set()
    for name, text in workflows.items():
        try:
            in_file = _sort(text)
        except WorkflowError as error:
            raise WorkflowError(f"{name}: {error}") from error
        gates |= in_file[0]
        used |= in_file[1]
    if left := [command for command in SETUP if command not in used]:
        raise WorkflowError(f"no workflow uses the set-up command: {left[0]}")
    return gates
