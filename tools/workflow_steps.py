# SPDX-License-Identifier: Apache-2.0
"""Read the commands of the workflows, so that no gate of CI is there in name only.

This is no reader of YAML. It knows the few shapes that our workflows use, and it
refuses each other line. So a new key, such as one that hides a red step, has to come
into the list here first. A person reads that change.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field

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
ALWAYS = "${{ !cancelled() }}"
AFTER_INSTALL = "${{ !cancelled() && steps.install.outcome == 'success' }}"
STEP = r"jobs/[\w-]+/steps/-"
# CI reads the commit of the pull request, and no other one.
HEAD = "${{ github.event.pull_request.head.sha || github.sha }}"
# The key that GitHub makes for one run. `permissions` holds its rights.
RUN_KEY = "${{ github.token }}"
# The review of new packages looks at each kind. By itself it reads `runtime` only.
SCOPES = "runtime, development, unknown"
# The parts of the mutation run. Each number here is one check that a merge needs.
PARTS = (1, 2, 3, 4, 5, 6, 7, 8)
PART = "${{ matrix.part }}"
# These gates take hours, so they run by time and not for each pull request.
TIMED = {"mutation.py all"}
# Each line that is not a command: its place in the file and its possible values.
SHAPES = re.compile(
    "|".join(
        (
            r"(name|concurrency/(group|cancel-in-progress)) = .+",
            r"(on|on/push|on/pull_request|permissions|concurrency|jobs) = ",
            r"(on/schedule|on/workflow_dispatch) = ",
            r'on/schedule/-/cron = "[\d* ]+"',
            r"permissions/contents = read",
            r"permissions/pull-requests = read \# .+",
            r"jobs/[\w-]+(/steps)? = ",
            r"jobs/[\w-]+/(name|runs-on|timeout-minutes) = .+",
            r"jobs/[\w-]+/strategy(/matrix)? = ",
            r"jobs/[\w-]+/strategy/fail-fast = false",
            rf"jobs/[\w-]+/strategy/matrix/part = {re.escape(str([*PARTS]))}",
            rf"{STEP}/env/MUTATION_PART = {re.escape(PART)}/{len(PARTS)}",
            rf"{STEP}/(name|id|run|with/python-version) = .+",
            rf"{STEP}/with/ref = {re.escape(HEAD)}",
            rf"{STEP}/with/(fetch-depth = 0|persist-credentials = false)",
            rf"{STEP}/with/check-latest = true",
            rf"{STEP}/with/(fail-on-severity = low|fail-on-scopes = {SCOPES})",
            rf"{STEP}/(with|env) = ",
            rf"{STEP}/env/GH_TOKEN = {re.escape(RUN_KEY)}",
            rf"{STEP}/uses = actions/[\w-]+@[0-9a-f]{{40}} \# v[\d.]+",
            rf"{STEP}/if = ({'|'.join(map(re.escape, (ALWAYS, AFTER_INSTALL)))})",
        )
    )
)
PULL_REQUEST = "\n  pull_request:\n"
LINE = re.compile(r"(?P<space> *)(?P<dash>- )?(?P<key>[\w-]+):(?: (?P<value>\S.*))?")
BLOCK = " " * 10
NEW_STEP = " " * 6 + "- "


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


@dataclass
class Step:
    """One step of a job.

    Attributes:
        job: The name of its job.
        keys: Each key of the step with its value, such as `id` and `if`.
        commands: Each command with the number of its line.
    """

    job: str
    keys: dict[str, str] = field(default_factory=dict)
    commands: list[tuple[int, str]] = field(default_factory=list)


def read_steps(text: str) -> list[Step]:
    """Read the steps of a workflow.

    Raises:
        WorkflowError: A line has a shape that is not in the list.
    """
    place: list[str] = []
    places = set()
    steps: list[Step] = []
    in_block = False
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        if in_block and line.startswith(BLOCK):
            steps[-1].commands.append((number, line.removeprefix(BLOCK)))
            continue
        in_block = False
        if line.lstrip().startswith("#"):
            continue
        place, value = _place(line, place)
        where = "/".join(place)
        if not SHAPES.fullmatch(f"{where} = {value}"):
            raise WorkflowError(f"line {number} is not in our list: {line.strip()}")
        places.add(where)
        if line.startswith(NEW_STEP):
            steps.append(Step(place[1]))
        if "-" in place and steps:
            steps[-1].keys["/".join(place[4:])] = value
        if place[-1] == "run":
            in_block = value == "|"
            if not in_block:
                steps[-1].commands.append((number, value))
    if not places & {"on/pull_request", "on/schedule"}:
        raise WorkflowError("it does not run for a pull request")
    return steps


def _sort(text: str) -> tuple[set[str], set[str]]:
    """Return the gates and the set-up commands of one workflow."""
    gates, used = set(), set()
    ready = set()
    for step in read_steps(text):
        # GitHub leaves out a step when its condition names a step that is not there,
        # and the job is green then.
        if step.keys.get("if") == AFTER_INSTALL and step.job not in ready:
            name = step.keys.get("name", "")
            raise WorkflowError(f"no step before {name!r} installs the tools")
        setup = {command for _, command in step.commands if command in SETUP}
        for number, command in step.commands:
            if gate := GATE.fullmatch(command):
                gates.add(gate[1])
            elif command not in SETUP:
                raise WorkflowError(f"line {number} is no gate: {command}")
        used |= setup
        if setup and step.keys.get("id") == "install" and step.keys.get("if") == ALWAYS:
            ready.add(step.job)
    return gates, used


def read_gates(workflows: Mapping[str, str]) -> set[str]:
    """Name each gate that the workflows start.

    Args:
        workflows: The text of each workflow by the name of its file.

    Raises:
        WorkflowError: A command is no gate and no set-up command, or a step waits for
        tools that no step installs. Or no workflow uses a command of our list, or a
        gate runs by time only.
    """
    gates, used, timed = set(), set(), set()
    for name, text in workflows.items():
        try:
            in_file = _sort(text)
        except WorkflowError as error:
            raise WorkflowError(f"{name}: {error}") from error
        if PULL_REQUEST in text:
            gates |= in_file[0]
        else:
            timed |= in_file[0]
        used |= in_file[1]
    if left := [command for command in SETUP if command not in used]:
        raise WorkflowError(f"no workflow uses the set-up command: {left[0]}")
    if late := sorted(timed - gates - TIMED):
        raise WorkflowError(f"no pull request runs this gate: {late[0]}")
    return gates | timed
