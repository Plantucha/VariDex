#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Refuse a commit that holds genome data or personal data.

    genome_guard.py index             each file of the next commit (pre-commit hook)
    genome_guard.py message FILE      the text of the next commit (commit-msg hook)
    genome_guard.py tree [REV]        each file of one commit
    genome_guard.py history [REV...]  each file and each text of all commits up to REV

Exit 0: clean. Exit 1: refused. Exit 2: the guard could not look.
The guard needs Python and git only, so that the hook runs on each computer.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from guard_rules import MAX_BYTES, Finding, check_file, check_message, read_terms

TERMS_VARIABLE = "VARIDEX_PRIVATE_TERMS"
TERMS_SETTING = "varidex.privateTerms"
SUBMODULE = "160000"


class CannotLookError(Exception):
    """The guard did not examine what it had to examine."""


@dataclass(frozen=True)
class Entry:
    """One file of a commit."""

    path: str
    blob: str
    mode: str


def git(*args: str, data: bytes | None = None) -> bytes:
    """Run git and return its output."""
    done = subprocess.run(["git", *args], input=data, capture_output=True, check=False)
    if done.returncode != 0:
        reason = done.stderr.decode("utf-8", "replace").strip()
        raise CannotLookError(f"git {args[0]} failed: {reason}")
    return done.stdout


def _path(raw: bytes) -> str:
    return raw.decode("utf-8", "surrogateescape")


def index_entries() -> Iterator[Entry]:
    """Yield each file of the index, which is the next commit."""
    for row in git("ls-files", "--stage", "-z", ":/").split(b"\0"):
        if row:
            head, path = row.split(b"\t", 1)
            mode, blob, _stage = head.decode().split(" ")
            yield Entry(_path(path), blob, mode)


def tree_entries(rev: str) -> Iterator[Entry]:
    """Yield each file of one commit."""
    for row in git("ls-tree", "-r", "-z", "--full-tree", rev).split(b"\0"):
        if row:
            head, path = row.split(b"\t", 1)
            mode, _kind, blob = head.decode().split(" ")
            yield Entry(_path(path), blob, mode)


def history_entries(revs: list[str]) -> Iterator[Entry]:
    """Yield each file version that a commit up to one of the revisions brought in."""
    raw = git(
        *("log", "--format=", "--raw", "--no-abbrev", "--no-renames"),
        *("-m", "--root", "-z", *revs, "--"),
    )
    fields = raw.split(b"\0")
    for index, field in enumerate(fields):
        if field.lstrip(b"\n").startswith(b":"):
            head = field.decode().lstrip("\n:").split(" ")
            mode, blob, status = head[1], head[3], head[4]
            if status != "D":
                yield Entry(_path(fields[index + 1]), blob, mode)


def read_blobs(blobs: Iterable[str]) -> dict[str, bytes]:
    """Read file versions. A version above the size limit is cut just above it."""
    names = sorted(set(blobs))
    if not names:
        return {}
    request = "\n".join(names).encode() + b"\n"
    sizes = {}
    for line in git("cat-file", "--batch-check", data=request).decode().splitlines():
        name, kind, *rest = line.split(" ")
        if kind != "blob":
            raise CannotLookError(f"git object {name} is absent")
        sizes[name] = int(rest[0])
    content = {
        name: b"\n" * (MAX_BYTES + 1)
        for name, size in sizes.items()
        if size > MAX_BYTES
    }
    small = [name for name in names if name not in content]
    if not small:
        return content
    output = git("cat-file", "--batch", data="\n".join(small).encode() + b"\n")
    start = 0
    for name in small:
        start = output.index(b"\n", start) + 1
        content[name] = output[start : start + sizes[name]]
        start += sizes[name] + 1
    return content


def check_entries(
    entries: Iterable[Entry], terms: list[str]
) -> tuple[int, list[Finding]]:
    """Check files and return the number of files read and the findings."""
    files = sorted(set(entries), key=lambda entry: (entry.path, entry.blob))
    if not files:
        raise CannotLookError("no file to read")
    content = read_blobs(file.blob for file in files if file.mode != SUBMODULE)
    findings: list[Finding] = []
    for file in files:
        if file.mode == SUBMODULE:
            findings.append(Finding(ascii(file.path), "a submodule is not allowed"))
        else:
            findings.extend(check_file(file.path, content[file.blob], terms))
    return len(files), findings


def check_commit_texts(revs: list[str], terms: list[str]) -> tuple[int, list[Finding]]:
    """Check message, author and committer of each commit up to the revisions."""
    form = "--format=%H%n%an <%ae>%n%cn <%ce>%n%B"
    raw = git("log", "-z", form, *revs, "--").decode("utf-8", "replace")
    texts = [text for text in raw.split("\0") if text.strip()]
    findings = []
    for text in texts:
        commit, _, rest = text.partition("\n")
        findings.extend(check_message(f"commit {commit[:12]}", rest, terms))
    return len(texts), findings


def check_tag_texts(revs: list[str], terms: list[str]) -> tuple[int, list[Finding]]:
    """Check name, message and tagger of each revision that is an annotated tag."""
    count = 0
    findings: list[Finding] = []
    for rev in revs:
        if git("cat-file", "-t", rev).strip() == b"tag":
            count += 1
            text = git("cat-file", "tag", rev).decode("utf-8", "replace")
            findings.extend(check_message(f"annotated tag {count}", text, terms))
    return count, findings


def terms_place() -> tuple[str, str] | None:
    """Return where the path of the private list is set, and the path.

    The variable wins. Without it the git setting of the clone counts, so that the
    hooks find the list in each shell. None means that neither is set.
    """
    name = os.environ.get(TERMS_VARIABLE)
    if name:
        return TERMS_VARIABLE, name
    command = ["git", "config", "--type=path", "--get", TERMS_SETTING]
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    if done.returncode == 1:
        return None
    if done.returncode != 0:
        raise CannotLookError(f"the git setting {TERMS_SETTING} is not readable")
    return f"the git setting {TERMS_SETTING}", done.stdout.removesuffix("\n")


def load_terms() -> tuple[list[str], str]:
    """Load the local private list.

    Returns:
        The terms, and a sentence that says if the guard used the list.
    """
    place = terms_place()
    if place is None:
        return [], f"private list: NOT CHECKED, {TERMS_VARIABLE} is not set"
    source, name = place
    try:
        terms = read_terms(Path(name).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as error:
        raise CannotLookError(f"{source} names no readable file") from error
    if not terms:
        raise CannotLookError(f"{source} names a list with no term")
    return terms, f"private list: {len(terms)} terms checked"


def run(mode: str, targets: list[str]) -> int:
    """Run one mode, print the result and return the exit code."""
    terms, terms_note = load_terms()
    texts = 0
    if mode == "index":
        files, findings = check_entries(index_entries(), terms)
    elif mode == "tree":
        files, findings = check_entries(tree_entries((targets or ["HEAD"])[0]), terms)
    elif mode == "history":
        revs = targets or ["HEAD"]
        if git("rev-parse", "--is-shallow-repository").strip() == b"true":
            raise CannotLookError("the clone is shallow, the history is not complete")
        files, findings = check_entries(history_entries(revs), terms)
        texts, in_texts = check_commit_texts(revs, terms)
        findings.extend(in_texts)
        tags, in_tags = check_tag_texts(revs, terms)
        texts += tags
        findings.extend(in_tags)
    else:
        message = Path(targets[0]).read_text(encoding="utf-8", errors="replace")
        files, texts = 0, 1
        findings = check_message("commit message", message, terms)
    for finding in findings:
        print(f"REFUSED {finding.where}: {finding.rule}")
    verdict = "REFUSED" if findings else "clean"
    print(
        f"genome guard ({mode}): {verdict}, {files} files and {texts} commit texts"
        f" read, {len(findings)} findings; {terms_note}"
    )
    return 1 if findings else 0


def main(argv: list[str] | None = None) -> int:
    """Run the guard from the command line."""
    parser = argparse.ArgumentParser(description="Refuse genome and personal data.")
    parser.add_argument("mode", choices=("index", "message", "tree", "history"))
    parser.add_argument("target", nargs="*")
    options = parser.parse_args(argv)
    if options.mode == "message" and len(options.target) != 1:
        parser.error("message needs one file")
    try:
        return run(options.mode, options.target)
    except (CannotLookError, OSError) as error:
        print(f"genome guard ({options.mode}): COULD NOT LOOK, {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
