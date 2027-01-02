#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Merge a pull request, only when each check of its exact head commit is green.

    land.py PR [--check-only] [--head COMMIT] [--rig-results DIR]

GitHub asks for green checks too. This tool also looks at the texts, at the author
address and at the full-size tests, so it is the only way to merge. Exit 0: merged, or
ready with --check-only. Exit 1: refused. Exit 2: the tool could not look. Exit 3:
merged, but the guard refuses the text of the merge commit.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import guard_rules
import message_check

REQUIRED = (
    "checks",
    "texts",
    "dependency-review",
    "advisories",
    "offline",
    "mutation 1",
    "mutation 2",
    "mutation 3",
    "mutation 4",
    "mutation 5",
    "mutation 6",
    "mutation 7",
    "mutation 8",
    "python 3.13.0",
)
BASE = "main"
REPOSITORY = "Plantucha/VariDex"
ACTIONS_APP = "github-actions"
PAGE = 100
RIG_VARIABLE = "VARIDEX_RIG_RESULTS"
# A change below one of these starts needs the full-size tests on a large computer.
RIG_ABSENT = "this change needs rig_check.py: no result for the head commit"
RIG_PATHS = (
    "src/varidex/read",
    "src/varidex/annotat",
    "src/varidex/rules",
    "rules/",
    "tools/build_db",
)
# A change of one of these judges itself. A person must read it. A test looks for each
# tool that one of them imports.
JUDGE_PATHS = (
    ".github/",
    "biome.jsonc",
    "package",
    "pyproject.toml",
    "requirements",
    "tests/mutation-list.toml",
    "tools/advisories.py",
    "tools/build_package.py",
    "tools/checks.py",
    "tools/code_texts.py",
    "tools/csq_compare.py",
    "tools/effect_compare.py",
    "tools/genome_guard.py",
    "tools/get_biome.sh",
    "tools/guard_rules.py",
    "tools/hooks/",
    "tools/install_hooks.sh",
    "tools/known-names.toml",
    "tools/land.py",
    "tools/measure.py",
    "tools/message_check.py",
    "tools/mutants.py",
    "tools/mutation",
    "tools/reader_accept.py",
    "tools/reader_compare.py",
    "tools/repeat_run.py",
    "tools/offline.py",
    "tools/rig_check.py",
    "tools/run_tests.py",
    "tools/tool_compare.py",
    "tools/transcript_compare.py",
    "tools/walk.py",
    "tools/walk_git.py",
    "tools/words.py",
    "tools/workflow_steps.py",
    "typos.toml",
)

# Without `authorEmail` GitHub writes the first address of the account into the commit.
MERGE = """mutation($pull: ID!, $head: GitObjectID!, $author: String!) {
  mergePullRequest(input: {pullRequestId: $pull, expectedHeadOid: $head,
    authorEmail: $author, mergeMethod: SQUASH}) { pullRequest { merged } }
}"""
MERGED_BUT_REFUSED = 3

Api = Callable[..., Any]


class CannotLookError(Exception):
    """GitHub gave no complete answer."""


def gh_api(path: str, *args: str) -> Any:  # noqa: ANN401 - the answer is JSON
    """Ask GitHub through its command line tool."""
    command = ["gh", "api", path, *args]
    try:
        done = subprocess.run(command, capture_output=True, text=True, check=False)
    except OSError as error:
        raise CannotLookError("the program gh does not start") from error
    if done.returncode != 0:
        raise CannotLookError(f"GitHub refused {path}: {done.stderr.strip()}")
    try:
        return json.loads(done.stdout)
    except ValueError as error:
        raise CannotLookError(f"the answer to {path} is no JSON") from error


def pull_reasons(pull: dict[str, Any]) -> list[str]:
    """Return the reasons in the pull request itself that stop a merge."""
    reasons = []
    if pull["state"] != "open":
        reasons.append(f"the pull request is {pull['state']}")
    if pull["draft"]:
        reasons.append("the pull request is a draft")
    if pull["base"]["ref"] != BASE:
        reasons.append(f"the target is {pull['base']['ref']}, not {BASE}")
    if pull["mergeable"] is not True:
        known = pull["mergeable"] is False
        reasons.append("there is a conflict" if known else "GitHub still looks for one")
    return reasons


def check_reasons(runs: list[dict[str, Any]], head: str) -> list[str]:
    """Return the reasons in the check results that stop a merge.

    Args:
        runs: Each check result that GitHub holds for the head commit.
        head: The head commit.
    """
    mine = [run for run in runs if run["head_sha"] == head]
    ours = {run["name"] for run in mine if run["app"]["slug"] == ACTIONS_APP}
    reasons = [
        f"check {name}: absent on the head commit"
        for name in REQUIRED
        if name not in ours
    ]
    if len(mine) != len(runs):
        reasons.append("a check result belongs to another commit")
    for run in mine:
        if run["status"] != "completed":
            reasons.append(f"check {run['name']}: pending ({run['status']})")
        elif run["conclusion"] != "success":
            reasons.append(f"check {run['name']}: {run['conclusion']}")
    return reasons


def rig_reasons(paths: list[str], head: str, folder: str | None) -> list[str]:
    """Return the reasons in the full-size tests that stop a merge.

    Args:
        paths: Each path that the pull request changes, old names too.
        head: The head commit.
        folder: Folder with the result files of `rig_check.py`.
    """
    if not any(path.startswith(RIG_PATHS) for path in paths):
        return []
    if not folder:
        return [f"this change needs rig_check.py: set {RIG_VARIABLE}"]
    try:
        text = (Path(folder) / f"{head}.json").read_text(encoding="utf-8")
        result = json.loads(text)
    except (OSError, ValueError):
        return [RIG_ABSENT]
    if result.get("commit") != head or result.get("passed") is not True:
        return ["rig_check.py did not pass on the head commit"]
    return []


def all_pages(api: Api, path: str, key: str | None) -> list[dict[str, Any]]:
    """Read each page of a list."""
    found: list[dict[str, Any]] = []
    page = 1
    while True:
        answer = api(f"{path}?per_page={PAGE}&page={page}")
        rows = answer[key] if key else answer
        found.extend(rows)
        if len(rows) < PAGE:
            break
        page += 1
    if key and len(found) != answer["total_count"]:
        raise CannotLookError("the list of checks is not complete")
    return found


def look(
    api: Api, repository: str, number: int, rig: str | None
) -> tuple[str, list[str]]:
    """Collect each reason that stops the merge.

    Returns:
        The head commit and the reasons. No reason means ready.
    """
    base = f"repos/{repository}"
    pull = api(f"{base}/pulls/{number}")
    head = pull["head"]["sha"]
    reasons = pull_reasons(pull)
    # GitHub makes the title of the merge commit from it.
    reasons.extend(f"title: {rule}" for rule in text_reasons(pull["title"]))
    reasons.extend(f"text: {fault}" for fault in message_check.pull_findings(pull))
    # After a push the pull request can show the old head for some seconds.
    tip = api(f"{base}/git/ref/heads/{pull['head']['ref']}")["object"]["sha"]
    if tip != head:
        reasons.append(f"old head: the branch is at {tip[:12]} now")
    behind = api(f"{base}/compare/{BASE}...{head}")["behind_by"]
    if behind:
        reasons.append(f"the branch is {behind} commits behind {BASE}")
    runs = all_pages(api, f"{base}/commits/{head}/check-runs", "check_runs")
    reasons.extend(check_reasons(runs, head))
    commit = api(f"{base}/commits/{head}")
    reasons.extend(f"head commit: {rule}" for rule in guard_reasons(commit))
    status = api(f"{base}/commits/{head}/status")
    if status["total_count"] and status["state"] != "success":
        reasons.append(f"a commit status is {status['state']}")
    files = all_pages(api, f"{base}/pulls/{number}/files", None)
    if len(files) != pull["changed_files"]:
        raise CannotLookError("the list of changed files is not complete")
    paths = [file["filename"] for file in files]
    paths += [
        file["previous_filename"] for file in files if "previous_filename" in file
    ]
    for path in sorted(path for path in paths if path.startswith(JUDGE_PATHS)):
        print(f"NOTE: this change judges itself, a person must read {path}")
    return head, reasons + rig_reasons(paths, head, rig)


def text_reasons(text: str) -> list[str]:
    """Return what the guard refuses in a text, without the private terms."""
    return [finding.rule for finding in guard_rules.check_message("", text, ())]


def guard_reasons(commit: dict[str, Any]) -> list[str]:
    """Return what the guard refuses in author, committer and message of a commit."""
    facts = commit["commit"]
    people = [facts["author"], facts["committer"]]
    lines = [f"{one['name']} <{one['email']}>" for one in people]
    return text_reasons("\n".join([*lines, facts["message"]]))


def merge(api: Api, repository: str, number: int, head: str) -> str:
    """Merge by squash, with the author address of the head commit.

    GitHub refuses when the head is no longer this commit.

    Returns:
        The commit on the target branch.
    """
    path = f"repos/{repository}/pulls/{number}"
    author = api(f"repos/{repository}/commits/{head}")["commit"]["author"]["email"]
    values = {"pull": api(path)["node_id"], "head": head, "author": author}
    words = [word for pair in values.items() for word in ("-f", "=".join(pair))]
    api("graphql", "-f", f"query={MERGE}", *words)
    after = api(path)
    if not after["merged"]:
        raise CannotLookError("GitHub does not show the pull request as merged")
    return str(after["merge_commit_sha"])


def main(argv: list[str] | None = None, api: Api = gh_api) -> int:
    """Look at a pull request and merge it when nothing stops it."""
    parser = argparse.ArgumentParser(description="Merge a checked pull request.")
    parser.add_argument("number", type=int)
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--head", help="merge only while this is the head commit")
    parser.add_argument("--repository", default=REPOSITORY)
    parser.add_argument("--rig-results", default=os.environ.get(RIG_VARIABLE))
    options = parser.parse_args(argv)
    try:
        head, reasons = look(
            api, options.repository, options.number, options.rig_results
        )
        if options.head not in {None, head}:
            reasons.append(f"the head commit is not {options.head}")
        for reason in reasons:
            print(f"REFUSED {head[:12]}: {reason}")
        if reasons:
            return 1
        if options.check_only:
            print(f"READY {head}")
            return 0
        commit = merge(api, options.repository, options.number, head)
        print(f"MERGED {head} as {commit}")
        merged = api(f"repos/{options.repository}/commits/{commit}")
        faults = guard_reasons(merged)
    except (CannotLookError, KeyError) as error:
        print(f"COULD NOT LOOK: {error}", file=sys.stderr)
        return 2
    for fault in faults:
        print(f"{BASE} NEEDS A REPAIR, merge commit {commit[:12]}: {fault}")
    return MERGED_BUT_REFUSED if faults else 0


if __name__ == "__main__":
    sys.exit(main())
