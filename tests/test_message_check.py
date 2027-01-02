# SPDX-License-Identifier: Apache-2.0
"""A new commit and a pull request name their session, and they keep the rules."""

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from conftest import Git

import message_check

GOOD = "Title\n\nThe tool reads a file.\n\nFleet-Session: Made-Up\n"
TEXT = "Rule 0: made-up words → `README.md`\n\nA text.\n\nFleet-Session: Made-Up\n"
ROBOT = "49699333+dependabot[bot]@" + "users.noreply.github.com"
# It answers like GitHub from a file, or it fails without one.
GH = """#!{python}
import pathlib, sys
assert sys.argv[1:] == ["api", "repos/made-up/reader/pulls/7"]
print(pathlib.Path("pull.json").read_text())
"""


def _pull(**changes: Any) -> dict[str, Any]:  # noqa: ANN401
    """Return a good pull request with some changes."""
    return {"title": "Title", "body": TEXT, "user": {"login": "made-up"}, **changes}


def test_a_good_commit() -> None:
    """The lines at the end are names and no prose."""
    end = "Co-Authored-By: a name that is given by a program <made@up>\n"
    assert message_check.commit_findings(GOOD + end) == []


@pytest.mark.parametrize(
    ("message", "fault"),
    [
        ("Title\n", "no line `Fleet-Session: NAME`"),
        ("Title\n\nFleet-Session:\n", "no line `Fleet-Session: NAME`"),
        ("Title\n\n Fleet-Session: Made-Up\n", "no line `Fleet-Session: NAME`"),
        (GOOD.replace("reads a", "is opened by a"), "line 3: passive"),
        (GOOD.replace("Title", "word " * 30), "line 1: long-sentence"),
    ],
)
def test_a_bad_commit(message: str, fault: str) -> None:
    """Each fault has its line."""
    found = message_check.commit_findings(message)
    assert len(found) == 1
    assert found[0].startswith(fault)


@pytest.mark.parametrize(
    ("changes", "fault"),
    [
        ({"body": None}, "the first line is no"),
        ({"body": "\n" + TEXT}, "the first line is no"),
        ({"body": TEXT.replace(" → `README.md`", "")}, "the first line is no"),
        ({"body": TEXT.replace("Fleet-", "")}, "no line `Fleet-Session"),
        ({"body": TEXT.replace("A text", "It is opened")}, "line 3: passive"),
        ({"title": "The file is opened"}, "title: passive"),
    ],
)
def test_a_bad_pull_request(changes: dict[str, Any], fault: str) -> None:
    """The first line, the session and the rules each have a finding."""
    found = message_check.pull_findings(_pull(**changes))
    assert found
    assert found[0].startswith(fault)


def test_a_good_pull_request() -> None:
    """GitHub can give the text with the line ends of Windows."""
    assert message_check.pull_findings(_pull()) == []
    assert message_check.pull_findings(_pull(body=TEXT.replace("\n", "\r\n"))) == []


def test_only_the_robot_needs_no_lines() -> None:
    """A person with almost the same login gets each finding."""
    bare: dict[str, Any] = {"body": "Raise a version."}
    robot = _pull(**bare, user={"login": "dependabot[bot]"})
    assert message_check.pull_findings(robot) == []
    assert message_check.pull_findings(_pull(**bare, user={"login": "dependabot"}))


def _event(repo: Path, monkeypatch: pytest.MonkeyPatch, base: str) -> None:
    """Write the facts of a pull request as GitHub does."""
    target = {"sha": base, "repo": {"full_name": "made-up/reader"}}
    file = repo / "event.json"
    event = {"pull_request": {"number": 7, "base": target}}
    file.write_text(json.dumps(event), encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(file))


def test_commits(
    repo: Path,
    git: Git,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Each new commit counts, and the old ones of the target do not."""
    _event(repo, monkeypatch, git("rev-parse", "HEAD").stdout.strip())
    assert message_check.main(["commits"]) == 2
    assert "no new commit" in capsys.readouterr().err
    git("commit", "--allow-empty", "-m", GOOD)
    assert message_check.main(["commits"]) == 0
    author = f"dependabot[bot] <{ROBOT}>"
    git("commit", "--allow-empty", "-m", "Raise", "--author", author)
    assert message_check.main(["commits"]) == 0
    git("commit", "--allow-empty", "-m", "Bare")
    git("commit", "--allow-empty", "-m", GOOD)
    assert message_check.main(["commits"]) == 1
    bare = git("rev-parse", "HEAD~1").stdout.strip()
    text = capsys.readouterr().out
    assert f"REFUSED {bare[:12]} no line" in text
    assert "4 read, 1 findings" in text
    monkeypatch.setattr(message_check, "BEFORE_THE_RULE", {bare})
    assert message_check.main(["commits"]) == 0


def test_an_author_like_the_robot(
    repo: Path, git: Git, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The name alone is not enough."""
    _event(repo, monkeypatch, git("rev-parse", "HEAD").stdout.strip())
    author = "dependabot[bot] <" + ROBOT.replace("dependabot[bot]@", "person@") + ">"
    git("commit", "--allow-empty", "-m", "Bare", "--author", author)
    assert message_check.main(["commits"]) == 1


def test_the_text_of_this_moment(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The tool asks GitHub again, so a repaired text is green."""
    _event(repo, monkeypatch, "HEAD")
    gh = repo / "gh"
    gh.write_text(GH.format(python=sys.executable), encoding="utf-8")
    gh.chmod(0o700)
    monkeypatch.setenv("PATH", str(repo), prepend=":")
    assert message_check.main(["pull"]) == 2
    assert "gh failed" in capsys.readouterr().err
    for body, code in (("Bare.", 1), (TEXT, 0)):
        text = json.dumps(_pull(body=body))
        (repo / "pull.json").write_text(text, encoding="utf-8")
        assert message_check.main(["pull"]) == code


def test_no_event(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A run without a pull request is no green run."""
    monkeypatch.delenv("GITHUB_EVENT_PATH", raising=False)
    for what in ("commits", "pull"):
        assert message_check.main([what]) == 2
        assert "no pull request started this run" in capsys.readouterr().err


def test_the_next_commit(tmp_path: Path) -> None:
    """The hook reads the file without the lines that Git leaves out."""
    file = tmp_path / "message"
    cut = "# ------------------------ >8 ------------------------\n"
    file.write_text(f"{GOOD}# It is opened.\n{cut}It is opened.\n", encoding="utf-8")
    assert message_check.main(["message", str(file)]) == 0
    file.write_text("Bare\n", encoding="utf-8")
    assert message_check.main(["message", str(file)]) == 1


@pytest.mark.parametrize("words", [["message"], ["pull", "file"], ["other"]])
def test_wrong_words(words: list[str]) -> None:
    """A wrong call is an error and no green result."""
    with pytest.raises(SystemExit):
        message_check.main(words)
