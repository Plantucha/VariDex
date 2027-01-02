# SPDX-License-Identifier: Apache-2.0
"""The git work of `walk.py`, in a clone that belongs to the walker alone."""

import subprocess
from dataclasses import dataclass
from pathlib import Path

MAIN = "origin/main"
CHANGELOG = "CHANGELOG.md"
HOOKS = "tools/hooks"
# The changed files, and the changed lines of the changelog.
Difference = tuple[bytes, tuple[bytes, ...]]
# A longer chain of joins needs a new read.
MAX_JOINS = 50


class GitError(Exception):
    """Git refused a command."""


@dataclass(frozen=True)
class Clone:
    """One clone of the repository."""

    path: Path

    def _call(self, *words: str) -> subprocess.CompletedProcess[bytes]:
        command = ["git", "-C", str(self.path), *words]
        return subprocess.run(command, capture_output=True, check=False)

    def raw(self, *words: str) -> bytes:
        """Run git and return its exact output."""
        done = self._call(*words)
        if done.returncode != 0:
            reason = done.stderr.decode(errors="replace").strip()
            raise GitError(f"git {words[0]}: {reason}")
        return done.stdout

    def text(self, *words: str) -> str:
        """Run git and return its output as text."""
        return self.raw(*words).decode().strip()

    def prepare(self) -> None:
        """Bring the newest state. Refuse a clone without the hooks of the guard."""
        if self._call("config", "core.hooksPath").stdout.decode().strip() != HOOKS:
            raise GitError("the hooks are off in the clone: run tools/install_hooks.sh")
        if self.text("status", "--porcelain"):
            raise GitError("the clone has changes: no person can work in it")
        self.raw("fetch", "--quiet", "--prune", "origin")

    def holds(self, commit: str, old: str) -> bool:
        """Say if the history of a commit holds an older one."""
        done = self._call("merge-base", "--is-ancestor", old, commit)
        if done.returncode not in {0, 1}:
            raise GitError(f"git merge-base: no answer for {old} and {commit}")
        return done.returncode == 0

    def base(self, head: str) -> str:
        """Return the newest commit that a head shares with the target."""
        return self.text("merge-base", MAIN, head)

    def before_join(self, commit: str) -> str | None:
        """Return the commit before a join with the target. None: this is no join."""
        parents = self.text("show", "--no-patch", "--format=%P", commit).split()
        if len(parents) != len(("branch", "target")):
            return None
        return parents[0] if self.holds(MAIN, parents[1]) else None

    def difference(self, base: str, head: str) -> Difference:
        """Return each changed file with its exact content, by hash.

        The changelog stands apart: two branches add lines at the same place. Only its
        own new and old lines count, and not the lines around them.
        """
        tree = ("diff-tree", "-r", "--raw", "--no-abbrev", "--no-renames", base, head)
        files = self.raw(*tree, "--", ".", f":(exclude){CHANGELOG}")
        plain = ("--no-ext-diff", "--no-textconv", "--no-color", "--unified=0")
        text = self.raw("diff", *plain, base, head, "--", CHANGELOG)
        start = text.find(b"\n@@")
        lines = text[start:].splitlines() if start >= 0 else []
        own = tuple(line for line in lines if line.startswith((b"+", b"-")))
        return files, own

    def parent_merge(self, head: str) -> str | None:
        """Find the newest merge commit on the target for an older part of a branch.

        A pull request of a stack holds the commits of its parent. The target holds
        one new commit with the same files. Git sees no link between them.
        """
        mine = self.text("log", "--format=%T", f"{MAIN}..{head}").split()
        theirs = self.text("log", "--first-parent", "--format=%H %T", f"{head}..{MAIN}")
        for line in theirs.splitlines():
            commit, tree = line.split()
            if tree in mine:
                return commit
        return None

    def join(self, head: str, branch: str, message: str) -> str:
        """Bring the target into a branch and push it. Never force a push.

        Returns:
            The new head commit.
        """
        self.raw("checkout", "--quiet", "--detach", head)
        if same := self.parent_merge(head):
            # The files of this commit are in the branch already.
            self.raw("merge", "--quiet", "--strategy=ours", "-m", message, same)
        done = self._call("merge", "--quiet", "--no-ff", "-m", message, MAIN)
        if done.returncode != 0:
            conflict = self.text("diff", "--name-only", "--diff-filter=U")
            self.raw("reset", "--quiet", "--merge")
            if conflict:
                names = ", ".join(conflict.splitlines())
                raise GitError(f"a conflict in {names}")
            raise GitError(f"git merge: {done.stderr.decode(errors='replace').strip()}")
        self.raw("push", "--quiet", "origin", f"HEAD:refs/heads/{branch}")
        return self.text("rev-parse", "HEAD")
