#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""A second reader says which exact commit of a pull request is good.

    reader_accept.py NUMBER COMMIT            accept this commit, all 40 characters
    reader_accept.py NUMBER COMMIT --refuse   take an earlier ACCEPT back

It writes the commit status `reader-accept`. A status stands on one commit, so a new
commit has none. The status names the base too, because the reader saw the difference
between the two. After a join with the target, `walk.py` compares that difference.

Each person with the right to write can set it. So it is a word between readers, and it
proves no name. Exit 0: written. Exit 1: refused. Exit 2: the tool could not look.
"""

import argparse
import re
import sys
from dataclasses import dataclass
from typing import Any

import land

CONTEXT = "reader-accept"
COMMIT = re.compile(r"[0-9a-f]{40}")
NOTE = re.compile(rf"base ({COMMIT.pattern})(?:; joined from {COMMIT.pattern})?")


@dataclass(frozen=True)
class Accept:
    """The word of a reader about the difference from `base` to `head`."""

    base: str
    head: str
    good: bool = True


def read(api: land.Api, repository: str, head: str) -> Accept | None:
    """Return the newest word of a reader on one commit, or None without one."""
    path = f"repos/{repository}/commits/{head}/statuses"
    for status in land.all_pages(api, path, None):
        if status["context"] == CONTEXT:
            note = NOTE.fullmatch(status["description"] or "")
            person = (status["creator"] or {}).get("type") == "User"
            good = status["state"] == "success" and person and note is not None
            return Accept(note[1] if note else "", head, good=good)
    return None


def write(
    api: land.Api, repository: str, accept: Accept, joined: str | None = None
) -> None:
    """Write the status on the head commit.

    Args:
        api: Asks GitHub.
        repository: Owner and name.
        accept: The difference that the reader saw.
        joined: The commit with the first ACCEPT, when only a join came after it.
    """
    note = f"base {accept.base}" + (f"; joined from {joined}" if joined else "")
    _send(api, repository, accept.head, "success", note)


def _send(api: land.Api, repository: str, head: str, state: str, note: str) -> None:
    values = {"state": state, "context": CONTEXT, "description": note}
    words = [word for pair in values.items() for word in ("-f", "=".join(pair))]
    api(f"repos/{repository}/statuses/{head}", *words)


def refusal(pull: dict[str, Any], repository: str, commit: str) -> str | None:
    """Return the reason to write nothing on this commit, or None."""
    if pull["state"] != "open":
        return f"the pull request is {pull['state']}"
    if (pull["head"]["repo"] or {}).get("full_name") != repository:
        return "the branch belongs to another repository"
    if pull["head"]["sha"] != commit:
        return f"the newest commit is {pull['head']['sha']}: read that one first"
    return None


def main(argv: list[str] | None = None, api: land.Api = land.gh_api) -> int:
    """Write the word of a reader on one commit."""
    parser = argparse.ArgumentParser(description="Accept one commit after a read.")
    parser.add_argument("number", type=int)
    parser.add_argument("commit", help="all 40 characters of the commit")
    parser.add_argument("--refuse", action="store_true", help="take an ACCEPT back")
    parser.add_argument("--repository", default=land.REPOSITORY)
    options = parser.parse_args(argv)
    repository, commit = options.repository, options.commit
    if not COMMIT.fullmatch(commit):
        parser.error("give all 40 characters of the commit that you read")
    try:
        pull = api(f"repos/{repository}/pulls/{options.number}")
        if reason := refusal(pull, repository, commit):
            print(f"REFUSED {commit[:12]}: {reason}")
            return 1
        if options.refuse:
            _send(api, repository, commit, "failure", "the reader refuses this commit")
            print(f"TAKEN BACK {commit}")
            return 0
        target = pull["base"]["ref"]
        both = api(f"repos/{repository}/compare/{target}...{commit}")
        write(api, repository, Accept(both["merge_base_commit"]["sha"], commit))
    except (land.CannotLookError, KeyError) as error:
        print(f"COULD NOT LOOK: {error}", file=sys.stderr)
        return 2
    print(f"ACCEPTED {commit}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
