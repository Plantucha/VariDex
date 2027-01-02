# SPDX-License-Identifier: Apache-2.0
"""A status `reader-accept` stands on one exact commit that a reader saw."""

from typing import Any

import pytest

import land
import reader_accept

HEAD, BASE, OLD = "a" * 40, "b" * 40, "c" * 40
REPOSITORY = "made-up/reader"


class FakeGitHub:
    """Holds one pull request and the statuses that the tool writes."""

    def __init__(self) -> None:
        """Start with an open pull request and no status."""
        repo = {"full_name": REPOSITORY}
        self.pull: dict[str, Any] = {
            "state": "open",
            "head": {"sha": HEAD, "repo": repo},
            "base": {"ref": "main"},
        }
        self.statuses: list[dict[str, Any]] = []

    def __call__(self, path: str, *args: str) -> Any:  # noqa: ANN401
        """Answer one question."""
        if path == f"repos/{REPOSITORY}/statuses/{HEAD}":
            row: dict[str, Any] = dict(word.split("=", 1) for word in args[1::2])
            self.statuses.insert(0, {**row, "creator": {"type": "User"}})
            return {}
        if path.startswith(f"repos/{REPOSITORY}/commits/{HEAD}/statuses?"):
            return self.statuses
        if path == f"repos/{REPOSITORY}/compare/main...{HEAD}":
            return {"merge_base_commit": {"sha": BASE}}
        assert path == f"repos/{REPOSITORY}/pulls/5"
        return self.pull


def call(github: FakeGitHub, commit: str = HEAD, *more: str) -> int:
    """Start the tool as a reader does."""
    words = ["5", commit, "--repository", REPOSITORY, *more]
    return reader_accept.main(words, github)


def test_an_accept_names_the_base() -> None:
    """The status holds the base, so a later tool can compare the change."""
    github = FakeGitHub()
    assert reader_accept.read(github, REPOSITORY, HEAD) is None
    assert call(github) == 0
    assert github.statuses[0]["context"] == "reader-accept"
    assert github.statuses[0]["description"] == f"base {BASE}"
    word = reader_accept.read(github, REPOSITORY, HEAD)
    assert word == reader_accept.Accept(BASE, HEAD)


def test_the_newest_word_counts() -> None:
    """A reader can take an ACCEPT back, and give it again."""
    github = FakeGitHub()
    for more, good in (((), True), (("--refuse",), False), ((), True)):
        assert call(github, HEAD, *more) == 0
        word = reader_accept.read(github, REPOSITORY, HEAD)
        assert word is not None
        assert word.good is good


def test_a_joined_accept_names_both_commits() -> None:
    """The status after a join tells where the first ACCEPT stands."""
    github = FakeGitHub()
    accept = reader_accept.Accept(BASE, HEAD)
    reader_accept.write(github, REPOSITORY, accept, joined=OLD)
    assert github.statuses[0]["description"] == f"base {BASE}; joined from {OLD}"
    assert reader_accept.read(github, REPOSITORY, HEAD) == accept


@pytest.mark.parametrize(
    "change",
    [
        {"state": "failure"},
        {"state": "pending"},
        {"creator": {"type": "Bot"}},
        {"creator": None},
        {"description": None},
        {"description": f"base {BASE[:12]}"},
        {"description": f"base {BASE} and more"},
    ],
)
def test_another_status_is_no_accept(change: dict[str, Any]) -> None:
    """Only a good word of a person with the full base counts."""
    github = FakeGitHub()
    assert call(github) == 0
    github.statuses[0].update(change)
    word = reader_accept.read(github, REPOSITORY, HEAD)
    assert word is not None
    assert not word.good


def test_a_status_of_another_check_is_no_word() -> None:
    """A status with another name says nothing about a read."""
    github = FakeGitHub()
    assert call(github) == 0
    github.statuses[0]["context"] = "other"
    assert reader_accept.read(github, REPOSITORY, HEAD) is None


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"state": "closed"}, "is closed"),
        ({"head": {"sha": OLD, "repo": {"full_name": REPOSITORY}}}, f"is {OLD}"),
        ({"head": {"sha": HEAD, "repo": {"full_name": "x/y"}}}, "another repository"),
        ({"head": {"sha": HEAD, "repo": None}}, "another repository"),
    ],
)
def test_refusals(
    change: dict[str, Any], reason: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """The tool writes nothing on a commit that cannot merge."""
    github = FakeGitHub()
    github.pull.update(change)
    assert call(github) == 1
    assert reason in capsys.readouterr().out
    assert github.statuses == []


def test_a_short_commit_is_an_error() -> None:
    """A short hash can name another commit later."""
    with pytest.raises(SystemExit):
        call(FakeGitHub(), HEAD[:12])


def test_no_answer(capsys: pytest.CaptureFixture[str]) -> None:
    """Without an answer of GitHub, the tool says so."""

    def silent(path: str, *_args: str) -> Any:  # noqa: ANN401
        raise land.CannotLookError(path)

    assert reader_accept.main(["5", HEAD], silent) == 2
    assert "COULD NOT LOOK" in capsys.readouterr().err
