# SPDX-License-Identifier: Apache-2.0
"""A step of CI that stops nothing, or that no list names, makes the check red."""

import pytest

import checks
import workflow_steps

NAME = ".github/workflows/checks.yml"
FOLDER = checks.ROOT / ".github" / "workflows"
NIGHTLY = ("checks.yml", "security.yml", "nightly.yml")
REAL = (checks.ROOT / NAME).read_text(encoding="utf-8")
RUFF = "        run: python tools/checks.py lint\n"
WAITS = "        if: ${{ !cancelled() }}\n"
FORMAT = "        run: python tools/checks.py format\n"
IF = "        if: ${{ !cancelled() && steps.install.outcome == 'success' }}\n"
CHROME = (
    '          echo "VARIDEX_CHROME=$(command -v google-chrome)" >> "$GITHUB_ENV"\n'
)
PLANTS = {
    "the command is only a comment": (
        RUFF,
        "        run: echo ok # python tools/checks.py lint\n",
        "is no gate: echo ok",
    ),
    "a comment after the command": (RUFF, RUFF[:-1] + " # x\n", "is no gate: python"),
    "a red result counts as green": (RUFF, RUFF[:-1] + " || true\n", "is no gate: "),
    "the step never runs": (IF + RUFF, "        if: false\n" + RUFF, "if: false"),
    "a condition with more words": (
        IF + RUFF,
        IF[:-1] + " && false\n" + RUFF,
        "&& false",
    ),
    "the job never runs": (
        "    timeout-minutes: 10\n",
        "    timeout-minutes: 10\n    if: false\n",
        "if: false",
    ),
    "a red step stops nothing": (
        RUFF,
        "        continue-on-error: true\n" + RUFF,
        "continue-on-error: true",
    ),
    "a red job stops nothing": (
        "    timeout-minutes: 10\n",
        "    continue-on-error: true\n",
        "continue-on-error: true",
    ),
    "a new step": (
        RUFF,
        RUFF + "\n      - run: bash tools/new.sh\n",
        "is no gate: bash tools/new.sh",
    ),
    "a new command in the set-up": (
        CHROME,
        CHROME + "          bash tools/new.sh\n",
        "is no gate: bash tools/new.sh",
    ),
    "a set-up command that goes away": (CHROME, "", "no workflow uses the set-up"),
    "a second line of the command": (RUFF, RUFF + "          || true\n", "|| true"),
    "a shell that runs nothing": (RUFF, "        shell: echo {0}\n" + RUFF, "shell: "),
    "a key in quotes": (RUFF, '        "if": false\n' + RUFF, '"if": false'),
    "a step in one line": (RUFF, RUFF + "      - {run: make}\n", "{run: make}"),
    "a line out of place": (RUFF, RUFF.replace("run", " run"), "run: python"),
    "a key with no parent": ("jobs:\n", "jobs:\n      steps:\n", "steps:"),
    "an action with no hash": (
        "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1",
        "actions/checkout@v7",
        "uses: actions/checkout@v7",
    ),
    "no step has the name that the others wait for": (
        "        id: install\n",
        "",
        "no step before 'Black' installs the tools",
    ),
    "the install step has another name": (
        "        id: install\n",
        "        id: setup\n",
        "no step before 'Black' installs the tools",
    ),
    "the install step waits for itself": (
        "        id: install\n        if: ${{ !cancelled() }}\n",
        "        id: install\n" + IF,
        "no step before 'Install the pinned tools' installs the tools",
    ),
    "the install step has no condition": (
        "        id: install\n        if: ${{ !cancelled() }}\n",
        "        id: install\n",
        "no step before 'Black' installs the tools",
    ),
    "the checks stand in another job": (
        "      - name: Black\n",
        "  second:\n    steps:\n      - name: Black\n",
        "no step before 'Black' installs the tools",
    ),
    "another commit": (
        "${{ github.event.pull_request.head.sha || github.sha }}",
        "main",
        "ref: main",
    ),
    "only some paths": ("  push:\n", "  push:\n    paths: [src]\n", "paths: [src]"),
    "no run for a pull request": ("  pull_request:\n", "", "run for a pull request"),
}


def test_review_of_new_packages() -> None:
    """The review looks at each kind of package, and a change of this is red."""
    name = ".github/workflows/security.yml"
    text = (checks.ROOT / name).read_text(encoding="utf-8")
    both = {NAME: REAL, name: text}
    assert {"advisories.py locks", "offline.py run"} < workflow_steps.read_gates(both)
    for old, new in (
        (", development, unknown", ""),
        ("severity: low", "severity: high"),
    ):
        assert text.count(old) == 1
        both[name] = text.replace(old, new)
        with pytest.raises(workflow_steps.WorkflowError, match="fail-on-"):
            workflow_steps.read_gates(both)


def test_key_of_a_step() -> None:
    """A step gets the key that GitHub makes for one run, and no other secret."""
    name = ".github/workflows/texts.yml"
    text = (checks.ROOT / name).read_text(encoding="utf-8")
    both = {NAME: REAL, name: text}
    assert "message_check.py pull" in workflow_steps.read_gates(both)
    assert text.count(workflow_steps.RUN_KEY) == 1
    both[name] = text.replace(workflow_steps.RUN_KEY, "${{ secrets.OTHER }}")
    with pytest.raises(workflow_steps.WorkflowError, match="GH_TOKEN: "):
        workflow_steps.read_gates(both)


@pytest.mark.parametrize(
    ("old", "new", "says"),
    [
        ("[1, 2, 3, 4, 5, 6, 7, 8]", "[1]", r"part: \[1\]"),
        ("}}/8", "}}/9", "MUTATION_PART: "),
        ("fail-fast: false", "fail-fast: true", "fail-fast: "),
        ("  schedule:\n    - cron", "  workflow_run:\n    - cron", "workflow_run:"),
        ('  schedule:\n    - cron: "17 3 * * 6"\n', "", "for a pull request"),
        ("mutation.py all", "mutation.py changed", "no pull request runs this gate"),
    ],
)
def test_run_by_time(old: str, new: str, says: str) -> None:
    """One long gate runs each week. Each other one runs for a pull request."""
    name = ".github/workflows/weekly.yml"
    text = (checks.ROOT / name).read_text(encoding="utf-8")
    assert "mutation.py all" in workflow_steps.read_gates({NAME: REAL, name: text})
    assert text.count(old) == 1
    with pytest.raises(workflow_steps.WorkflowError, match=says):
        workflow_steps.read_gates({NAME: REAL, name: text.replace(old, new)})


def test_nightly_run() -> None:
    """The nightly run repeats gates. It cannot be the only run of one."""
    texts = {name: (FOLDER / name).read_text(encoding="utf-8") for name in NIGHTLY}
    found = workflow_steps.read_gates(texts)
    assert {"checks.py tests", "checks.py package", "advisories.py locks"} < found
    night = texts["nightly.yml"]
    for old, new in (
        ("advisories.py locks", "advisories.py late"),
        ("check-latest: true", "check-latest: false"),
    ):
        with pytest.raises(workflow_steps.WorkflowError, match=new):
            workflow_steps.read_gates({**texts, "nightly.yml": night.replace(old, new)})


def test_real_workflow() -> None:
    """The real file holds each check and the two runs of the guard."""
    found = workflow_steps.read_gates({NAME: REAL})
    checks_there = {f"checks.py {name}" for name in checks.CHECKS}
    assert found == checks_there | {"genome_guard.py tree", "genome_guard.py history"}


@pytest.mark.parametrize("name", list(PLANTS))
def test_fault_in_the_workflow(name: str) -> None:
    """One fault makes the check red, and the message names the file or the line."""
    old, new, says = PLANTS[name]
    assert REAL.count(old) == 1
    with pytest.raises(workflow_steps.WorkflowError) as error:
        workflow_steps.read_gates({NAME: REAL.replace(old, new)})
    assert says in str(error.value)


@pytest.mark.parametrize("at", [WAITS + "        with:\n", IF + FORMAT])
def test_name_on_a_step_that_installs_nothing(at: str) -> None:
    """The step that the others wait for has to install something, and comes first."""
    line = "        id: install\n"
    text = REAL.replace(line, "")
    assert text.count(at) == 1
    with pytest.raises(
        workflow_steps.WorkflowError, match="'Black' installs the tools"
    ):
        workflow_steps.read_gates({NAME: text.replace(at, line + at)})
