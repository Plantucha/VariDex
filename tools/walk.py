#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Merge the pull requests that a reader accepted. One pass, for a timer.

    walk.py --clone DIR --state DIR --config FILE --public DIR --tell COMMAND

The pass takes the oldest pull request with the target `main`, green checks and the
status `reader-accept` on its head commit. Only `land.py` merges. The pass gives the
next pull request of a stack the target `main`, and it brings a new `main` into a
branch. It starts `rig_check.py` when `land.py` asks for a result.

It never takes a draft, a branch of another repository, a pull request of a program or
one with the label `do-not-merge`. Exit 0: done, or nothing to do. Exit 2: the tool
could not look, or it could not tell a person.
"""

import argparse
import contextlib
import fcntl
import hashlib
import io
import os
import re
import shlex
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import land
import reader_accept
import walk_git

LABEL = "do-not-merge"
LEAST_MEMORY = 12 * 1024**3
NICE = "15"
MEMORY = Path("/proc/meminfo")
ROOT = Path(__file__).resolve().parents[1]
# The next pass can find another answer without an act of a person.
WAITING = re.compile(
    r"check .+: (absent on the head commit|pending \(.+\))"
    r"|GitHub still looks for one|old head: .+|a commit status is pending"
)
BEHIND = re.compile(rf"the branch is \d+ commits behind {land.BASE}")


class TellError(Exception):
    """The command that tells a person did not work."""


@dataclass(frozen=True)
class Pull:
    """One open pull request."""

    number: int
    head: str
    branch: str
    target: str


@dataclass(frozen=True)
class Walker:
    """The settings of one pass."""

    api: land.Api
    repository: str
    clone: walk_git.Clone
    state: Path
    tell_command: list[str]
    message: str
    rig_command: list[str]
    rig_results: Path
    free_memory: Callable[[], int]

    def tell(self, pull: Pull, reason: str) -> bool:
        """Tell a person one time about one reason on one commit.

        Returns:
            False when a person knows it already.
        """
        text = f"Pull request {pull.number}, commit {pull.head}:\n{reason}\n"
        known = self.state / hashlib.sha256(text.encode()).hexdigest()
        if known.exists():
            return False
        print(text, end="")
        try:
            done = subprocess.run(self.tell_command, input=text, text=True, check=False)
        except OSError as error:
            raise TellError("the command that tells a person does not start") from error
        if done.returncode != 0:
            raise TellError("the command that tells a person did not work")
        known.touch()
        return True

    def pulls(self) -> list[Pull]:
        """List the pull requests that this tool can take, the oldest first."""
        rows = land.all_pages(self.api, f"repos/{self.repository}/pulls", None)
        found = [
            Pull(
                row["number"],
                row["head"]["sha"],
                row["head"]["ref"],
                row["base"]["ref"],
            )
            for row in rows
            if self._is_ours(row)
        ]
        return sorted(found, key=lambda pull: pull.number)

    def _is_ours(self, row: dict[str, Any]) -> bool:
        return (
            (row["head"]["repo"] or {}).get("full_name") == self.repository
            and row["user"]["type"] == "User"
            and row["draft"] is False
            and all(label["name"] != LABEL for label in row["labels"])
        )

    def give_target(self, pull: Pull) -> Pull:
        """Give a pull request the target `main` after the merge of its parent."""
        if pull.target == land.BASE:
            return pull
        owner = self.repository.partition("/")[0]
        path = f"repos/{self.repository}/pulls?state=all&head={owner}:{pull.target}"
        parents = self.api(f"{path}&per_page={land.PAGE}")
        merged = [
            row
            for row in parents
            if row["merged_at"]
            and row["base"]["ref"] == land.BASE
            and self.clone.holds(pull.head, row["head"]["sha"])
        ]
        if not merged or any(row["state"] == "open" for row in parents):
            return pull
        change = ("-X", "PATCH", "-f", f"base={land.BASE}")
        self.api(f"repos/{self.repository}/pulls/{pull.number}", *change)
        print(f"{pull.number}: the target is {land.BASE} now")
        return replace(pull, target=land.BASE)

    def join(self, pull: Pull) -> bool:
        """Bring `main` into the branch, or tell a person why that failed."""
        try:
            new = self.clone.join(pull.head, pull.branch, self.message)
        except walk_git.GitError as error:
            self.tell(pull, f"{land.BASE} does not go into the branch: {error}")
            return False
        print(f"{pull.number}: joined {land.BASE}, the head is {new}")
        return True

    def accepted(self, pull: Pull) -> bool:
        """Say if a reader accepted this head, or the same change before a join."""
        commit = pull.head
        for _ in range(walk_git.MAX_JOINS):
            word = reader_accept.read(self.api, self.repository, commit)
            if word:
                # A person can change the target by hand. Then the head is the same,
                # but the pull request holds changes that the reader did not see.
                same = commit == pull.head and word.base == self.clone.base(commit)
                return word.good and (same or self._carry(pull, word))
            before = self.clone.before_join(commit)
            if before is None:
                return False
            commit = before
        return False

    def _carry(self, pull: Pull, old: reader_accept.Accept) -> bool:
        """Set the status again when the change still has the same bytes."""
        base = self.clone.base(pull.head)
        seen = self.clone.difference(old.base, old.head)
        if seen != self.clone.difference(base, pull.head):
            self.tell(
                pull,
                f"The ACCEPT of {old.head} does not count here. A join or another "
                "target came after it, and now the pull request changes other bytes. "
                "Read it again.",
            )
            return False
        new = reader_accept.Accept(base, pull.head)
        reader_accept.write(self.api, self.repository, new, joined=old.head)
        print(f"{pull.number}: the ACCEPT of {old.head} counts for {pull.head}")
        return True

    def reasons(self, pull: Pull) -> list[str]:
        """Ask `land.py` what stops the merge."""
        rig = str(self.rig_results)
        head, reasons = land.look(self.api, self.repository, pull.number, rig)
        if head != pull.head:
            reasons.append(f"old head: {head[:12]} is newer")
        return reasons

    def merge(self, pull: Pull) -> None:
        """Merge with `land.py`, and only the commit that the reader accepted."""
        words = [str(pull.number), "--head", pull.head]
        words += ["--repository", self.repository]
        words += ["--rig-results", str(self.rig_results)]
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = land.main(words, self.api)
        print(output.getvalue(), end="")
        if code != 0:
            self.tell(pull, f"land.py stopped with {code}.\n{output.getvalue()}")

    def run_rig(self, pull: Pull) -> None:
        """Run the full-size tests on the accepted commit."""
        silent = "rig_check.py gave no result for this commit. A person must start it."
        text = self.state / f"rig-{pull.head}"
        if text.exists():
            self.tell(pull, silent)
            return
        free = self.free_memory()
        if free < LEAST_MEMORY:
            print(f"{pull.number}: rig_check.py waits, {free / 1024**3:.1f} GB free")
            return
        text.touch()
        self.clone.raw("checkout", "--quiet", "--detach", pull.head)
        places = [str(self.clone.path / name) for name in ("src", "tools", "tests")]
        subprocess.run(
            ["nice", "-n", NICE, *self.rig_command],
            cwd=self.clone.path,
            env={**os.environ, "PYTHONPATH": os.pathsep.join(places)},
            check=False,
        )
        if not (self.rig_results / f"{pull.head}.json").exists():
            self.tell(pull, silent)

    def walk(self) -> None:
        """Do one pass. It merges one pull request at most."""
        self.clone.prepare()
        behind: list[Pull] = []
        rig: list[Pull] = []
        for known in self.pulls():
            pull = self.give_target(known)
            if pull.target != land.BASE:
                continue
            if self.clone.parent_merge(pull.head):
                self.join(pull)
                continue
            if not self.accepted(pull):
                continue
            reasons = self.reasons(pull)
            if not reasons:
                self.merge(pull)
                return
            if reasons == [land.RIG_ABSENT]:
                rig.append(pull)
                continue
            stops = [
                reason
                for reason in reasons
                if reason != land.RIG_ABSENT
                and not WAITING.fullmatch(reason)
                and not BEHIND.fullmatch(reason)
            ]
            if stops:
                self.tell(pull, "land.py refuses it:\n" + "\n".join(stops))
            elif any(BEHIND.fullmatch(reason) for reason in reasons):
                behind.append(pull)
        # One at a time: each merge puts the other branches behind again.
        if rig:
            self.run_rig(rig[0])
        else:
            any(self.join(pull) for pull in behind)


def free_memory(path: Path = MEMORY) -> int:
    """Return the bytes of memory that a new program can use."""
    found = re.search(
        r"^MemAvailable:\s+(\d+) kB$", path.read_text("utf-8"), re.MULTILINE
    )
    if found is None:
        raise OSError(f"{path} tells no free memory")
    return int(found[1]) * 1024


def main(
    argv: list[str] | None = None,
    api: land.Api = land.gh_api,
    memory: Callable[[], int] = free_memory,
) -> int:
    """Do one pass. A second walker at the same time does nothing."""
    parser = argparse.ArgumentParser(description="Merge what a reader accepted.")
    parser.add_argument("--clone", type=Path, required=True, help="only for this tool")
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--config", required=True, help="settings of rig_check.py")
    parser.add_argument("--public", required=True, help="public files of rig_check.py")
    parser.add_argument("--tell", required=True, help="gets each refusal on its input")
    parser.add_argument("--trailer", action="append", default=[], help="for a join")
    parser.add_argument("--repository", default=land.REPOSITORY)
    options = parser.parse_args(argv)
    clone = options.clone.resolve()
    if clone == ROOT:
        parser.error("the clone must not hold the program that runs")
    results = options.state.resolve() / "rig"
    results.mkdir(parents=True, exist_ok=True)
    rig = [sys.executable, "tools/rig_check.py", "--config", options.config]
    rig += ["--public", options.public, "--out", str(results)]
    title = f"Join the new {land.BASE} to this branch"
    walker = Walker(
        api=api,
        repository=options.repository,
        clone=walk_git.Clone(clone),
        state=options.state.resolve(),
        tell_command=shlex.split(options.tell),
        message="\n\n".join([title, *filter(None, ["\n".join(options.trailer)])]),
        rig_command=rig,
        rig_results=results,
        free_memory=memory,
    )
    with (walker.state / "lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("another pass runs")
            return 0
        try:
            walker.walk()
        except (
            land.CannotLookError,
            walk_git.GitError,
            TellError,
            OSError,
            KeyError,
        ) as error:
            print(f"COULD NOT LOOK: {error}", file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
