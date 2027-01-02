#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the text of each commit and of a pull request: the named lines and the rules.

    message_check.py message FILE   the text of the next commit, for the hook
    message_check.py commits        each new commit of the pull request, for CI
    message_check.py pull           the title and the text of the pull request, for CI

A commit has a line `Fleet-Session: NAME`. The text of a pull request has it too. Its
first line is `Rule 0: QUESTION → FILES`, so a reader sees what the author searched.

CI gives the event in the file GITHUB_EVENT_PATH. The command `pull` asks GitHub for the
text of this moment. So after a repair of the text, the same run can start again.
Exit 0: clean. Exit 1: a finding. Exit 2: the tool could not look.
"""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import code_texts
import words

SESSION = re.compile(r"(?m:^Fleet-Session: \S.*$)")
SEARCH = re.compile(r"Rule 0: \S.* → \S.*")
# The lines at the end name people and programs. They are no prose.
END_LINES = re.compile(
    r"(?m:^(?:Fleet-Session|Co-[Aa]uthored-[Bb]y|Signed-off-by|Rule 0): .*$)"
)
# The commits before the rule, by their full name.
BEFORE_THE_RULE = frozenset(
    (
        "64ede39cb2286aa35418577e8c2f96d863bc36f2",
        "7810cabe0e710bd749133b9ea9655758875f3840",
        "2388cb7060a9ef481925cee54d6711cda3a26c7b",
    )
)
# The robot that raises a version. GitHub alone can give its login to a pull request.
ROBOT = "dependabot[bot]"
ROBOT_AUTHOR = re.compile(
    r"dependabot\[bot\] <\d+\+dependabot\[bot\][@]users\.noreply\.github\.com>"
)
# `git commit --verbose` puts the change below this line.
CUT = re.compile(r"(?ms:^# -+ >8 -+$.*)")
SECONDS = 60


class CannotLookError(Exception):
    """The tool cannot read what it has to check."""


def commit_findings(message: str) -> list[str]:
    """Return each fault in the text of one commit."""
    found = [] if SESSION.search(message) else ["no line `Fleet-Session: NAME`"]
    for text in code_texts.message_texts(END_LINES.sub("", message)):
        found += [
            f"line {text.line}: {one.rule} {one.detail}"
            for one in words.page_findings(words.plain(text.text))
        ]
    return found


def pull_findings(pull: dict[str, Any]) -> list[str]:
    """Return each fault in the title and the text of a pull request.

    Args:
        pull: The pull request, as GitHub gives it.
    """
    if pull["user"]["login"] == ROBOT:
        return []
    text = (pull["body"] or "").replace("\r\n", "\n")
    found = []
    if not SEARCH.fullmatch(text.split("\n")[0]):
        found.append("the first line is no `Rule 0: QUESTION → FILES`")
    if not SESSION.search(text):
        found.append("no line `Fleet-Session: NAME`")
    title = words.page_findings(words.plain(pull["title"]))
    lines = words.findings(END_LINES.sub("", text))
    return [
        *found,
        *(f"title: {one.rule} {one.detail}" for one in title),
        *(f"line {one.line}: {one.rule} {one.detail}" for one in lines),
    ]


def _ask(*command: str) -> str:
    done = subprocess.run(
        command, capture_output=True, text=True, check=False, timeout=SECONDS
    )
    if done.returncode != 0:
        raise CannotLookError(f"{command[0]} failed: {done.stderr.strip()}")
    return done.stdout


def _event() -> dict[str, Any]:
    """Read the facts of the pull request that started this run."""
    try:
        text = Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8")
        event: dict[str, Any] = json.loads(text)["pull_request"]
    except (KeyError, OSError, ValueError) as error:
        raise CannotLookError("no pull request started this run") from error
    return event


def check_commits() -> tuple[int, list[str]]:
    """Check each commit that the target of the pull request does not have."""
    names = _ask("git", "rev-list", f"{_event()['base']['sha']}..HEAD").split()
    if not names:
        raise CannotLookError("the pull request has no new commit")
    red = []
    for name in names:
        form = "--format=%an <%ae>%n%B"
        author, _, message = _ask("git", "show", "-s", form, name).partition("\n")
        if name in BEFORE_THE_RULE or ROBOT_AUTHOR.fullmatch(author):
            continue
        red += [f"{name[:12]} {one}" for one in commit_findings(message)]
    return len(names), red


def check_pull() -> tuple[int, list[str]]:
    """Check the title and the text that the pull request has at this moment."""
    event = _event()
    address = f"repos/{event['base']['repo']['full_name']}/pulls/{event['number']}"
    return 1, pull_findings(json.loads(_ask("gh", "api", address)))


def check_message(file: Path) -> tuple[int, list[str]]:
    """Check the text of the next commit, without the lines that Git leaves out."""
    lines = CUT.sub("", file.read_text(encoding="utf-8")).split("\n")
    kept = [line for line in lines if not line.startswith("#")]
    return 1, commit_findings("\n".join(kept))


def main(argv: list[str] | None = None) -> int:
    """Run one command. Return 1 for a finding, and 2 if the tool could not look."""
    parser = argparse.ArgumentParser(description="Check the text of commits.")
    parser.add_argument("what", choices=("message", "commits", "pull"))
    parser.add_argument("file", nargs="?", type=Path, help="text of the next commit")
    options = parser.parse_args(argv)
    if (options.what == "message") != (options.file is not None):
        parser.error("the word `message` needs a file, and no other word takes one")
    try:
        if options.what == "message":
            read, red = check_message(options.file)
        elif options.what == "commits":
            read, red = check_commits()
        else:
            read, red = check_pull()
    except CannotLookError as error:
        print(f"texts ({options.what}): cannot look: {error}", file=sys.stderr)
        return 2
    for line in red:
        print(f"REFUSED {line}")
    print(f"texts ({options.what}): {read} read, {len(red)} findings")
    return 1 if red else 0


if __name__ == "__main__":
    sys.exit(main())
