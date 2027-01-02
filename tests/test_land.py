# SPDX-License-Identifier: Apache-2.0
"""`land.py` merges only a green, current head. Each fault alone stops it."""

import ast
import copy
import json
import re
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import land

HEAD = "a" * 40
OLD = "b" * 40
MERGED = "c" * 40
NOREPLY = "1+made-up@" + "users.noreply.github.com"
REAL = "someone@" + "example.org"
# Made-up rows with a genotype. The rule for rows refuses them, and no other rule.
ROWS = "".join(f"rs{900_000_000 + n}\t21\t{5_000 + n}\tAG\n" for n in range(30))
State = dict[str, Any]


def run(name: str = "checks", **changes: Any) -> State:  # noqa: ANN401
    """Return one check result."""
    found = {
        "name": name,
        "head_sha": HEAD,
        "status": "completed",
        "conclusion": "success",
        "app": {"slug": "github-actions"},
    }
    return {**found, **changes}


def commit(
    author: str = NOREPLY,
    message: str = "Title",
    committer: str = "noreply@" + "github.com",
) -> State:
    """Return one commit with its author and committer."""
    return {
        "commit": {
            "author": {"name": "Made Up", "email": author},
            "committer": {"name": "GitHub", "email": committer},
            "message": message,
        }
    }


GREEN: State = {
    "pull": {
        "state": "open",
        "title": "Title",
        "body": "Rule 0: made-up words → `README.md`\n\nFleet-Session: Made-Up\n",
        "user": {"login": "made-up"},
        "draft": False,
        "mergeable": True,
        "base": {"ref": "main"},
        "head": {"sha": HEAD, "ref": "work"},
        "changed_files": 1,
        "merged": False,
        "merge_commit_sha": MERGED,
        "node_id": "PR_1",
    },
    "commits": {HEAD: commit(), MERGED: commit()},
    "tip": HEAD,
    "behind": 0,
    "runs": [run(name) for name in land.REQUIRED],
    "status": {"total_count": 0, "state": "pending"},
    "files": [{"filename": "README.md"}],
}


class FakeGitHub:
    """Answers like GitHub and remembers each merge."""

    def __init__(self, state: State) -> None:
        """Use one state."""
        self.state = state
        self.merges: list[tuple[str, ...]] = []

    def __call__(self, path: str, *args: str) -> Any:  # noqa: ANN401
        """Answer one question."""
        if path == "graphql":
            self.merges.append(args)
            self.state["pull"]["merged"] = self.state.get("merge_works", True)
            return {}
        if path.endswith("/git/ref/heads/work"):
            return {"object": {"sha": self.state["tip"]}}
        if "/compare/" in path:
            return {"behind_by": self.state["behind"]}
        if "/check-runs" in path:
            rows = self.page(self.state["runs"], path)
            total = self.state.get("total", len(self.state["runs"]))
            return {"check_runs": rows, "total_count": total}
        if path.endswith("/status"):
            return self.state["status"]
        if "/commits/" in path:
            return self.state["commits"][path.rpartition("/")[2]]
        if "/files" in path:
            return self.page(self.state["files"], path)
        return copy.deepcopy(self.state["pull"])

    @staticmethod
    def page(rows: list[State], path: str) -> list[State]:
        """Return one page of a list."""
        start = (int(path.rpartition("=")[2]) - 1) * land.PAGE
        return rows[start : start + land.PAGE]


@pytest.fixture
def state(monkeypatch: pytest.MonkeyPatch) -> State:
    """Return a state that can merge."""
    monkeypatch.delenv(land.RIG_VARIABLE, raising=False)
    return copy.deepcopy(GREEN)


def test_green_head_merges(state: State, capsys: pytest.CaptureFixture[str]) -> None:
    """A green head merges, bound to its commit. --check-only merges nothing."""
    github = FakeGitHub(state)
    assert land.main(["5", "--check-only"], github) == 0
    assert github.merges == []
    assert land.main(["5"], github) == 0
    assert len(github.merges) == 1
    assert f"head={HEAD}" in github.merges[0]
    assert "pull=PR_1" in github.merges[0]
    assert f"author={NOREPLY}" in github.merges[0]
    assert "authorEmail: $author" in land.MERGE
    assert "expectedHeadOid: $head" in land.MERGE
    assert "mergeMethod: SQUASH" in land.MERGE
    assert f"MERGED {HEAD}" in capsys.readouterr().out


def test_another_head_does_not_merge(
    state: State, capsys: pytest.CaptureFixture[str]
) -> None:
    """With --head, only the commit that a reader saw can merge."""
    github = FakeGitHub(state)
    assert land.main(["5", "--head", OLD], github) == 1
    assert f"the head commit is not {OLD}" in capsys.readouterr().out
    assert github.merges == []
    assert land.main(["5", "--head", HEAD], github) == 0


def _pull(**changes: Any) -> Callable[[State], None]:  # noqa: ANN401
    return lambda state: state["pull"].update(changes)


def _runs(*runs: State) -> Callable[[State], None]:
    return lambda state: state.update(runs=list(runs))


@pytest.mark.parametrize(
    ("fault", "word"),
    [
        (_runs(run(conclusion="failure")), "checks: failure"),
        (_runs(run(conclusion="skipped")), "checks: skipped"),
        (_runs(run(conclusion="cancelled")), "checks: cancelled"),
        (_runs(run(conclusion="neutral")), "checks: neutral"),
        (_runs(run(status="in_progress", conclusion=None)), "pending (in_progress)"),
        (_runs(run(status="queued", conclusion=None)), "pending (queued)"),
        (_runs(), "checks: absent"),
        (_runs(run(head_sha=OLD)), "absent on the head commit"),
        (_runs(run(), run(head_sha=OLD)), "another commit"),
        (_runs(run(app={"slug": "other"})), "checks: absent"),
        (_runs(run(), run("more", conclusion="failure")), "more: failure"),
        (_runs(run(), run(conclusion="failure")), "checks: failure"),
        (
            _runs(*[run(f"n{n}") for n in range(100)], run(conclusion="failure")),
            "checks: failure",
        ),
        (_runs(run()), "check texts: absent on the head commit"),
        (_runs(run("texts")), "check checks: absent on the head commit"),
        (_runs(run()), "check dependency-review: absent on the head commit"),
        (_runs(run()), "check advisories: absent on the head commit"),
        (_runs(run()), "check offline: absent on the head commit"),
        (_pull(body="Fleet-Session: Made-Up\n"), "text: "),
        (_pull(body="Rule 0: words → `README.md`\n"), "text: "),
        (_pull(state="closed"), "is closed"),
        (_pull(draft=True), "draft"),
        (_pull(title=f"Ask {REAL}"), "title: personal: an e-mail address"),
        (_pull(title=ROWS), "title: content"),
        (_pull(base={"ref": "other"}), "target is other"),
        (_pull(mergeable=False), "conflict"),
        (_pull(mergeable=None), "still looks"),
        (lambda state: state.update(tip=OLD), "old head: the branch is at bbbb"),
        (lambda state: state.update(behind=2), "2 commits behind"),
        (
            lambda state: state["commits"].update({HEAD: commit(REAL)}),
            "head commit: personal: an e-mail address",
        ),
        (
            lambda state: state.update(status={"total_count": 1, "state": "failure"}),
            "commit status is failure",
        ),
        (
            lambda state: state.update(files=[{"filename": "src/varidex/rules.py"}]),
            "needs rig_check.py",
        ),
        (
            lambda state: state.update(
                files=[{"filename": "x", "previous_filename": "rules/a.toml"}]
            ),
            "needs rig_check.py",
        ),
    ],
)
def test_fault_stops_the_merge(
    state: State,
    fault: Callable[[State], None],
    word: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The tool refuses each fault alone with its reason."""
    fault(state)
    github = FakeGitHub(state)
    assert land.main(["5"], github) == 1
    assert github.merges == []
    assert word in capsys.readouterr().out


@pytest.mark.parametrize(
    "fault",
    [
        lambda state: state.update(total=3),
        lambda state: state["pull"].update(changed_files=2),
        lambda state: state.pop("status"),
    ],
)
def test_answer_that_is_not_complete(
    state: State, fault: Callable[[State], None]
) -> None:
    """Without a complete answer there is no merge."""
    fault(state)
    github = FakeGitHub(state)
    assert land.main(["5"], github) == 2
    assert github.merges == []


def test_merge_that_did_not_happen(state: State) -> None:
    """The tool reads the pull request again and does not trust the merge call."""
    state["merge_works"] = False
    assert land.main(["5"], FakeGitHub(state)) == 2


@pytest.mark.parametrize(
    "bad",
    [
        commit(REAL),
        commit(committer=REAL),
        commit(message=f"Title\n\nCo-authored-by: A <{REAL}>"),
    ],
)
def test_address_in_the_merge_commit(
    state: State, bad: State, capsys: pytest.CaptureFixture[str]
) -> None:
    """GitHub writes the merge commit, so the tool reads it and ends red.

    The first merge put the real address of the account into `main`.
    """
    state["commits"][MERGED] = bad
    assert land.main(["5"], FakeGitHub(state)) == land.MERGED_BUT_REFUSED
    told = capsys.readouterr().out
    assert f"MERGED {HEAD} as {MERGED}" in told
    assert "main NEEDS A REPAIR" in told
    assert REAL not in told


@pytest.mark.parametrize(
    ("text", "code"),
    [
        (json.dumps({"commit": HEAD, "passed": True}), 0),
        (json.dumps({"commit": HEAD, "passed": False}), 1),
        (json.dumps({"commit": OLD, "passed": True}), 1),
        ("{", 1),
        (None, 1),
    ],
)
def test_rig_result(state: State, tmp_path: Path, text: str | None, code: int) -> None:
    """A change of the reader needs the result file of the exact head."""
    state["files"] = [{"filename": "src/varidex/reader.py"}]
    if text is not None:
        (tmp_path / f"{HEAD}.json").write_text(text, encoding="utf-8")
    words = ["5", "--check-only", "--rig-results", str(tmp_path)]
    assert land.main(words, FakeGitHub(state)) == code


def test_gh(monkeypatch: pytest.MonkeyPatch) -> None:
    """The answer of `gh` is read, and a refusal of GitHub stops."""
    done = subprocess.CompletedProcess([], 0, '{"a": 1}', "")
    monkeypatch.setattr(subprocess, "run", lambda *_args, **_more: done)
    assert land.gh_api("x") == {"a": 1}
    done.returncode = 1
    with pytest.raises(land.CannotLookError, match="refused"):
        land.gh_api("x")


def test_gh_that_does_not_answer(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without `gh`, or with an answer that is no JSON, the exit code is 2."""
    done = subprocess.CompletedProcess([], 0, "<html>", "")
    with monkeypatch.context() as patch:
        patch.setattr(subprocess, "run", lambda *_args, **_more: done)
        assert land.main(["5"]) == 2
    assert "no JSON" in capsys.readouterr().err
    monkeypatch.setenv("PATH", "")
    assert land.main(["5"]) == 2
    assert "does not start" in capsys.readouterr().err


def test_change_of_a_judge_is_named(
    state: State, capsys: pytest.CaptureFixture[str]
) -> None:
    """The tool names a change of the guard or of CI, and no usual change."""
    github = FakeGitHub(state)
    assert land.main(["5", "--check-only"], github) == 0
    assert "NOTE" not in capsys.readouterr().out
    state["files"] = [{"filename": "tools/genome_guard.py"}]
    assert land.main(["5", "--check-only"], github) == 0
    assert "a person must read tools/genome_guard.py" in capsys.readouterr().out


def test_each_part_of_a_judge_is_on_the_list() -> None:
    """A judge of the list imports only tools that the list names too.

    The two makers of the made-up person give the data and judge nothing.
    """
    tools = Path(land.__file__).parent
    listed = [f"tools/{path.name}" for path in tools.glob("*.py")]
    judges = [name for name in listed if name.startswith(land.JUDGE_PATHS)]
    parts = set()
    for name in judges:
        for one in ast.walk(ast.parse((tools.parent / name).read_text("utf-8"))):
            if isinstance(one, ast.Import):
                parts |= {alias.name for alias in one.names}
            elif isinstance(one, ast.ImportFrom) and one.module:
                parts.add(one.module)
    files = {f"tools/{part.replace('.', '/')}.py" for part in parts}
    makers = {"tools/made_up_setup.py", "tools/make_person.py"}
    left = [
        name
        for name in sorted(files - makers)
        if (tools.parent / name).is_file() and not name.startswith(land.JUDGE_PATHS)
    ]
    assert len(judges) > 5
    assert left == []


def test_required_jobs() -> None:
    """A merge waits for each job that runs for a pull request, and for no other one."""
    names = set()
    for file in (Path(land.__file__).parents[1] / ".github/workflows").glob("*.yml"):
        text = file.read_text(encoding="utf-8")
        if not re.search(r"^  pull_request:", text, re.MULTILINE):
            continue
        parts = re.search(r"^        part: \[(.+)\]$", text, re.MULTILINE)
        for name in re.findall(r"^    name: (.+)$", text, re.MULTILINE):
            one, matrix, _ = name.partition("${{ matrix.part }}")
            each = parts[1].split(", ") if matrix and parts else [""]
            names |= {one + part for part in each}
    assert names == set(land.REQUIRED)
