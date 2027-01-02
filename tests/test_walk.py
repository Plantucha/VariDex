# SPDX-License-Identifier: Apache-2.0
"""The walker merges only an accepted, green and current head of this repository.

Each test uses real git repositories and a made-up GitHub that reads them.
"""

import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import land
import reader_accept
import walk
import walk_git

REPOSITORY = "made-up/reader"
ENOUGH = walk.LEAST_MEMORY
Row = dict[str, Any]


def git(folder: Path, *words: str) -> str:
    """Run git in a folder."""
    done = subprocess.run(
        ["git", "-C", str(folder), *words], capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


class World:
    """A made-up GitHub: a bare repository, pull requests, checks and statuses."""

    def __init__(self, folder: Path) -> None:
        """Make the server, the folder of a coder and the clone of the walker."""
        self.folder = folder
        self.hub = folder / "hub.git"
        self.desk = folder / "desk"
        self.clone = folder / "clone"
        self.pulls: list[Row] = []
        self.runs: dict[str, list[Row]] = {}
        self.statuses: dict[str, list[Row]] = {}
        self.merged: list[int] = []
        self.memory = ENOUGH
        self.merge_works = True
        git(folder, "init", "-q", "--bare", "-b", "main", str(self.hub))
        git(folder, "init", "-q", "-b", "main", str(self.desk))
        git(self.desk, "remote", "add", "origin", str(self.hub))
        self.commit("main", {"README.md": "one\n", "CHANGELOG.md": "# Log\n\n- a\n"})
        git(folder, "clone", "-q", str(self.hub), str(self.clone))
        git(self.clone, "config", "core.hooksPath", walk_git.HOOKS)

    def commit(self, branch: str, files: dict[str, str]) -> str:
        """Write files on a branch of the coder, commit and push them."""
        for name, text in files.items():
            (self.desk / name).parent.mkdir(parents=True, exist_ok=True)
            (self.desk / name).write_text(text, encoding="utf-8")
            git(self.desk, "add", name)
        git(self.desk, "commit", "-q", "-m", f"work on {branch}")
        git(self.desk, "push", "-q", "origin", f"HEAD:refs/heads/{branch}")
        return git(self.desk, "rev-parse", "HEAD")

    def open(self, number: int, files: dict[str, str], start: str = "main") -> str:
        """Open a pull request with one commit on top of a branch."""
        git(self.desk, "fetch", "-q", "origin")
        git(self.desk, "checkout", "-q", "-b", f"work-{number}", f"origin/{start}")
        head = self.commit(f"work-{number}", files)
        row = {
            "number": number,
            "state": "open",
            "title": f"Change {number}",
            "draft": False,
            "labels": [],
            "user": {"type": "User", "login": "made-up"},
            "body": "Rule 0: made-up words → `a.txt`\n\nFleet-Session: Made-Up\n",
            "merged": False,
            "merged_at": None,
            "target": start,
            "branch": f"work-{number}",
            "owner": REPOSITORY,
        }
        self.pulls.append(row)
        return head

    def tip(self, branch: str) -> str:
        """Return the newest commit of a branch on the server."""
        return git(self.hub, "rev-parse", f"refs/heads/{branch}")

    def accept(self, number: int) -> None:
        """Accept the newest commit with the real tool."""
        words = [str(number), self.tip(f"work-{number}"), "--repository", REPOSITORY]
        assert reader_accept.main(words, self) == 0

    def green(self, number: int, conclusion: str | None = "success") -> None:
        """Give the newest commit a check result. None: the check still runs."""
        head = self.tip(f"work-{number}")
        run = {
            "name": "checks",
            "head_sha": head,
            "status": "completed" if conclusion else "in_progress",
            "conclusion": conclusion,
            "app": {"slug": "github-actions"},
        }
        self.runs[head] = [run]

    def ready(self, number: int) -> None:
        """Accept the newest commit and make its check green."""
        self.accept(number)
        self.green(number)

    def walk(
        self,
        *more: str,
        api: land.Api | None = None,
        memory: Callable[[], int] | None = None,
    ) -> int:
        """Do one pass."""
        script = "import sys; open(sys.argv[1], 'a').write(sys.stdin.read() + '--\\n')"
        (self.folder / "tell.py").write_text(script, encoding="utf-8")
        tell = f"{sys.executable} {self.folder / 'tell.py'} {self.folder / 'told'}"
        words = ["--clone", str(self.clone), "--state", str(self.folder / "state")]
        words += ["--config", "none", "--public", "none", "--tell", tell]
        words += ["--repository", REPOSITORY, "--trailer", "Session: Made-Up", *more]
        return walk.main(words, api or self, memory or (lambda: self.memory))

    @property
    def told(self) -> list[str]:
        """Return each text that a person got."""
        path = self.folder / "told"
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        return text.split("--\n")[:-1]

    def _pull(self, row: Row) -> Row:
        head = self.tip(row["branch"])
        changed = git(self.hub, "diff", "--name-only", f"{row['target']}...{head}")
        return {
            **row,
            "mergeable": row.get("mergeable", True),
            "node_id": str(row["number"]),
            "merge_commit_sha": self.tip("main"),
            "changed_files": len(changed.splitlines()),
            "base": {"ref": row["target"]},
            "head": {
                "sha": row.get("old_head", head),
                "ref": row["branch"],
                "repo": {"full_name": row["owner"]},
            },
        }

    def _find(self, number: int) -> Row:
        return next(row for row in self.pulls if row["number"] == number)

    def _merge(self, number: int) -> None:
        row = self._find(number)
        tree = git(self.hub, "rev-parse", f"{self.tip(row['branch'])}^{{tree}}")
        words = ("commit-tree", tree, "-p", "main", "-m", row["title"])
        git(self.hub, "update-ref", "refs/heads/main", git(self.hub, *words))
        row.update(state="closed", merged=True, merged_at="today")
        self.merged.append(number)

    def __call__(self, path: str, *args: str) -> Any:  # noqa: ANN401
        """Answer one question as GitHub does."""
        if path == "graphql":
            number = next(word[5:] for word in args if word.startswith("pull="))
            return self._merge(int(number)) if self.merge_works else {}
        rest = path.removeprefix(f"repos/{REPOSITORY}/")
        place, _, question = rest.partition("?")
        if place == "pulls" and "state=all" in question:
            branch = re.search(r"head=made-up:([\w-]+)&", question)
            assert branch
            return [self._pull(r) for r in self.pulls if r["branch"] == branch[1]]
        if place == "pulls":
            found = [self._pull(r) for r in self.pulls if r["state"] == "open"]
            return found[::-1]
        if place.endswith("/files"):
            pull = self._pull(self._find(int(place.split("/")[1])))
            words = ("diff", "--name-only", f"main...{pull['head']['sha']}")
            return [{"filename": name} for name in git(self.hub, *words).splitlines()]
        if place.startswith("pulls/"):
            row = self._find(int(place.split("/")[1]))
            if args:
                assert args == ("-X", "PATCH", "-f", "base=main")
                row["target"] = "main"
            return self._pull(row)
        if place.startswith("git/ref/heads/"):
            return {"object": {"sha": self.tip(place.rpartition("/")[2])}}
        if place.startswith("compare/"):
            target, _, head = place.removeprefix("compare/").partition("...")
            count = git(self.hub, "rev-list", "--count", f"{head}..{target}")
            shared = git(self.hub, "merge-base", target, head)
            return {"behind_by": int(count), "merge_base_commit": {"sha": shared}}
        return self._commit(place, args)

    def _commit(self, place: str, args: tuple[str, ...]) -> Any:  # noqa: ANN401
        kind, commit, *more = place.split("/")
        rows = self.statuses.setdefault(commit, [])
        if kind == "statuses":
            row: Row = dict(word.split("=", 1) for word in args[1::2])
            rows.insert(0, {**row, "creator": {"type": "User"}})
            return {}
        if more == ["statuses"]:
            return rows
        if more == ["status"]:
            state = rows[0]["state"] if rows else "pending"
            return {"total_count": len(rows), "state": state}
        if more == ["check-runs"]:
            runs = self.runs.get(commit, [])
            return {"check_runs": runs, "total_count": len(runs)}
        person = {"name": "Made Up", "email": "1+made-up@users.noreply.github.com"}
        return {"commit": {"author": person, "committer": person, "message": "Title"}}


@pytest.fixture
def world(tmp_path: Path, clean_git: None, monkeypatch: pytest.MonkeyPatch) -> World:
    """Return a new made-up GitHub."""
    monkeypatch.setattr(land, "REQUIRED", ("checks",))
    return World(tmp_path)


def test_the_oldest_ready_one_merges(world: World) -> None:
    """One pass merges one pull request, the oldest first."""
    world.open(1, {"a.txt": "a\n"})
    world.open(2, {"b.txt": "b\n"})
    for number in (2, 1):
        world.ready(number)
    assert world.walk() == 0
    assert world.merged == [1]
    assert world.told == []


def test_a_waiting_one_does_not_stop_a_younger_one(world: World) -> None:
    """A pull request without an end of its check waits, and no person hears it."""
    world.open(1, {"a.txt": "a\n"})
    world.open(2, {"b.txt": "b\n"})
    world.accept(1)
    world.green(1, conclusion=None)
    world.ready(2)
    assert world.walk() == 0
    assert world.merged == [2]
    assert world.told == []


def test_no_accept_no_merge(world: World) -> None:
    """Green checks alone merge nothing."""
    world.open(1, {"a.txt": "a\n"})
    world.green(1)
    assert world.walk() == 0
    assert world.merged == []


def test_an_old_accept_does_not_count_for_a_new_commit(world: World) -> None:
    """A new commit of a person needs a new read."""
    world.open(1, {"a.txt": "a\n"})
    world.accept(1)
    world.commit("work-1", {"a.txt": "changed\n"})
    world.green(1)
    assert world.walk() == 0
    assert world.merged == []


def test_a_taken_back_accept_does_not_count(world: World) -> None:
    """The newest word of the reader is a refusal."""
    head = world.open(1, {"a.txt": "a\n"})
    world.ready(1)
    words = ["1", head, "--refuse", "--repository", REPOSITORY]
    assert reader_accept.main(words, world) == 0
    assert world.walk() == 0
    assert world.merged == []
    assert world.told == []


def test_a_refusal_goes_through_a_join_too(world: World) -> None:
    """A join does not bring an older ACCEPT back after a refusal."""
    head = world.open(1, {"a.txt": "a\n"})
    world.ready(1)
    words = ["1", head, "--refuse", "--repository", REPOSITORY]
    assert reader_accept.main(words, world) == 0
    git(world.desk, "checkout", "-q", "main")
    world.commit("main", {"b.txt": "b\n"})
    git(world.desk, "checkout", "-q", "work-1")
    git(world.desk, "merge", "-q", "--no-commit", "--no-ff", "main")
    world.commit("work-1", {})
    world.green(1)
    assert world.walk() == 0
    assert world.merged == []


def test_a_push_during_the_merge_stops_it(world: World) -> None:
    """Only the accepted commit merges, also when a new one is green."""
    looks: list[str] = []

    def api(path: str, *args: str) -> Any:  # noqa: ANN401
        if path == f"repos/{REPOSITORY}/pulls/1":
            looks.append(path)
            if len(looks) == len(("look", "land")):
                world.commit("work-1", {"a.txt": "late\n"})
                world.green(1)
        return world(path, *args)

    world.open(1, {"a.txt": "a\n"})
    world.ready(1)
    assert world.walk(api=api) == 0
    assert world.merged == []
    assert "the head commit is not" in world.told[0]


def test_a_red_check_stops_and_tells_one_time(world: World) -> None:
    """A person gets the reason one time for each commit."""
    world.open(1, {"a.txt": "a\n"})
    world.accept(1)
    world.green(1, conclusion="failure")
    for _ in range(2):
        assert world.walk() == 0
    assert world.merged == []
    assert len(world.told) == 1
    assert "check checks: failure" in world.told[0]


@pytest.mark.parametrize(
    "change",
    [
        {"owner": "other/reader"},
        {"user": {"type": "Bot", "login": "made-up"}},
        {"draft": True},
        {"labels": [{"name": "do-not-merge"}]},
    ],
)
def test_the_walker_leaves_it_alone(world: World, change: Row) -> None:
    """An outside branch, a program, a draft and the label never merge."""
    world.open(1, {"a.txt": "a\n"})
    world.ready(1)
    world.pulls[0].update(change)
    assert world.walk() == 0
    assert world.merged == []
    assert world.told == []


def test_a_deleted_outside_repository_is_no_branch_of_ours(world: World) -> None:
    """GitHub names no repository after an outside person deletes it."""

    def api(path: str, *args: str) -> Any:  # noqa: ANN401
        answer = world(path, *args)
        if path.startswith(f"repos/{REPOSITORY}/pulls?"):
            answer[0]["head"]["repo"] = None
        return answer

    world.open(1, {"a.txt": "a\n"})
    world.ready(1)
    assert world.walk(api=api) == 0
    assert world.merged == []


def test_a_branch_behind_gets_main_and_keeps_its_accept(world: World) -> None:
    """After a join, the status goes to the new head. Then it can merge."""
    world.open(1, {"a.txt": "a\n", "CHANGELOG.md": "# Log\n\n- a\n- new\n"})
    first = world.tip("work-1")
    world.ready(1)
    git(world.desk, "checkout", "-q", "main")
    world.commit("main", {"b.txt": "b\n", "CHANGELOG.md": "# Log 2\n\n- a\n"})
    assert world.walk() == 0
    head = world.tip("work-1")
    assert head != first
    assert "Session: Made-Up" in git(world.hub, "log", "-1", "--format=%B", head)
    world.green(1)
    assert world.walk() == 0
    assert world.merged == [1]
    assert f"joined from {first}" in world.statuses[head][0]["description"]


def test_a_join_that_changes_more_needs_a_new_read(world: World) -> None:
    """A person can hide a change in a join. The comparison finds it."""
    world.open(1, {"a.txt": "a\n"})
    world.accept(1)
    git(world.desk, "checkout", "-q", "main")
    world.commit("main", {"b.txt": "b\n"})
    git(world.desk, "checkout", "-q", "work-1")
    git(world.desk, "merge", "-q", "--no-commit", "--no-ff", "main")
    world.commit("work-1", {"a.txt": "a\nhidden\n"})
    world.green(1)
    assert world.walk() == 0
    assert world.merged == []
    assert "Read it again" in world.told[0]


def test_a_changelog_line_in_a_join_needs_a_new_read(world: World) -> None:
    """The changelog can move in a join, but its own lines must stay."""
    world.open(1, {"a.txt": "a\n", "CHANGELOG.md": "# Log\n\n- a\n- new\n"})
    world.accept(1)
    git(world.desk, "checkout", "-q", "main")
    world.commit("main", {"b.txt": "b\n"})
    git(world.desk, "checkout", "-q", "work-1")
    git(world.desk, "merge", "-q", "--no-commit", "--no-ff", "main")
    world.commit("work-1", {"CHANGELOG.md": "# Log\n\n- a\n- other\n"})
    assert world.walk() == 0
    assert "Read it again" in world.told[0]


def test_a_join_with_another_branch_carries_nothing(world: World) -> None:
    """Only a join with the target keeps an ACCEPT."""
    world.open(1, {"a.txt": "a\n"})
    world.accept(1)
    world.open(2, {"b.txt": "b\n"})
    git(world.desk, "checkout", "-q", "work-1")
    git(world.desk, "merge", "-q", "--no-commit", "--no-ff", "work-2")
    world.commit("work-1", {})
    world.green(1)
    assert world.walk() == 0
    assert world.merged == []
    assert world.told == []


def test_a_long_chain_of_joins_ends(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The tool stops to look back after a fixed count."""
    monkeypatch.setattr(walk_git, "MAX_JOINS", 1)
    test_a_join_with_another_branch_carries_nothing(world)
    git(world.desk, "checkout", "-q", "main")
    world.commit("main", {"c.txt": "c\n"})
    git(world.desk, "checkout", "-q", "work-1")
    git(world.desk, "merge", "-q", "--no-commit", "--no-ff", "main")
    world.commit("work-1", {})
    assert world.walk() == 0
    assert world.merged == []


def test_a_conflict_tells_and_the_next_one_moves(world: World) -> None:
    """A conflict needs a person. It does not hold the younger pull request."""
    world.open(1, {"README.md": "mine\n"})
    world.open(2, {"b.txt": "b\n"})
    old = world.tip("work-2")
    world.ready(1)
    world.ready(2)
    git(world.desk, "checkout", "-q", "main")
    world.commit("main", {"README.md": "theirs\n"})
    assert world.walk() == 0
    assert "a conflict in README.md" in world.told[0]
    assert world.tip("work-2") != old
    assert git(world.clone, "status", "--porcelain") == ""


def test_a_hook_that_refuses_a_join_tells(world: World) -> None:
    """The guard reads the join too, and its refusal pushes nothing."""
    world.open(1, {"a.txt": "a\n"})
    world.ready(1)
    git(world.desk, "checkout", "-q", "main")
    hook = world.desk / walk_git.HOOKS / "commit-msg"
    hook.parent.mkdir(parents=True)
    hook.write_text("#!/bin/sh\necho no >&2\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    world.commit("main", {f"{walk_git.HOOKS}/commit-msg": hook.read_text("utf-8")})
    old = world.tip("work-1")
    assert world.walk() == 0
    assert world.tip("work-1") == old
    assert "git merge: no" in world.told[0]


def test_a_stack_gets_the_target_main(world: World) -> None:
    """After the merge of the parent, the child loses the changes of the parent."""
    world.open(1, {"a.txt": "a\n"})
    both = {"a.txt": "a\nmore\n", "b.txt": "b\n"}
    first = world.open(2, both, start="work-1")
    world.ready(1)
    world.ready(2)
    assert world.walk() == 0
    assert world.pulls[1]["target"] == "work-1"
    assert world.walk() == 0
    assert world.pulls[1]["target"] == "main"
    head = world.tip("work-2")
    assert head != first
    assert git(world.hub, "diff", "--name-only", "main", head) == "a.txt\nb.txt"
    world.green(2)
    assert world.walk() == 0
    assert world.merged == [1, 2]
    assert world.told == []


def test_a_stack_waits_for_an_open_parent(world: World) -> None:
    """A child of an open parent keeps its target, also when the name is not new."""
    world.open(1, {"a.txt": "a\n"})
    world.ready(1)
    world.walk()
    world.open(2, {"b.txt": "b\n"}, start="work-1")
    world.pulls.append({**world.pulls[0], "number": 3, "state": "open"})
    world.ready(2)
    assert world.walk() == 0
    assert world.pulls[1]["target"] == "work-1"


def test_a_target_changed_by_hand_needs_a_new_read(world: World) -> None:
    """The child would bring the changes of its parent, which nobody accepted."""
    world.open(1, {"a.txt": "a\n"})
    world.open(2, {"b.txt": "b\n"}, start="work-1")
    world.ready(2)
    world.pulls[1]["target"] = "main"
    for _ in range(2):
        assert world.walk() == 0
    assert world.merged == []
    assert len(world.told) == 1
    assert "Read it again" in world.told[0]


def test_an_old_name_of_a_branch_is_no_parent(world: World) -> None:
    """A merged pull request with the same branch name does not free a child."""
    world.open(1, {"a.txt": "a\n"})
    world.ready(1)
    assert world.walk() == 0
    git(world.desk, "checkout", "-q", "-b", "other", "main")
    world.commit("other", {"c.txt": "c\n"})
    world.open(2, {"b.txt": "b\n"}, start="other")
    world.pulls[1]["target"] = "work-1"
    assert world.walk() == 0
    assert world.pulls[1]["target"] == "work-1"


def test_a_head_that_moves_waits(world: World) -> None:
    """A push between two questions stops the merge of this pass."""

    def api(path: str, *args: str) -> Any:  # noqa: ANN401
        if path == f"repos/{REPOSITORY}/pulls/1":
            world.pulls[0].pop("old_head", None)
        return world(path, *args)

    old = world.open(1, {"a.txt": "a\n"})
    world.ready(1)
    world.commit("work-1", {"a.txt": "new\n"})
    world.green(1)
    world.pulls[0]["old_head"] = old
    assert world.walk(api=api) == 0
    assert world.merged == []


def test_a_refusal_at_the_merge_tells(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The last word belongs to `land.py`."""
    world.open(1, {"a.txt": "a\n"})
    world.ready(1)
    monkeypatch.setattr(world, "merge_works", False)
    assert world.walk() == 0
    assert "land.py stopped with 2.\nCOULD NOT LOOK" in world.told[0]


RIG = """import json, os, pathlib, sys
out = pathlib.Path(sys.argv[sys.argv.index("--out") + 1])
head = pathlib.Path(".git/HEAD").read_text().strip()
assert os.nice(0) >= 15 and os.environ["PYTHONPATH"].startswith(os.getcwd())
{act}
"""
WRITE = '(out / f"{head}.json").write_text(json.dumps({"commit": head, "passed": %s}))'


def _rig(world: World, act: str) -> str:
    script = RIG.replace("{act}", act)
    files = {"rules/a.toml": "a\n", "tools/rig_check.py": script}
    head = world.open(1, files)
    world.ready(1)
    return head


def test_the_full_size_tests_start_and_then_it_merges(world: World) -> None:
    """A change of the rules gets its result first."""
    _rig(world, WRITE % "True")
    assert world.walk() == 0
    assert world.merged == []
    assert world.walk() == 0
    assert world.merged == [1]


def test_red_full_size_tests_stop(world: World) -> None:
    """A red result stops the pull request."""
    _rig(world, WRITE % "False")
    for _ in range(2):
        assert world.walk() == 0
    assert world.merged == []
    assert "rig_check.py did not pass" in world.told[0]


def test_full_size_tests_without_a_result_start_one_time(world: World) -> None:
    """A test that breaks does not start again each five minutes."""
    _rig(world, "(out / 'starts').open('a').write('x')")
    for _ in range(3):
        assert world.walk() == 0
    assert (world.folder / "state/rig/starts").read_text("utf-8") == "x"
    assert len(world.told) == 1
    assert world.merged == []


def test_full_size_tests_wait_for_memory(world: World) -> None:
    """Below the limit, the tests start in a later pass."""
    head = _rig(world, WRITE % "True")
    world.memory = ENOUGH - 1
    assert world.walk() == 0
    assert not (world.folder / f"state/rig/{head}.json").exists()
    world.memory = ENOUGH
    assert world.walk() == 0
    assert (world.folder / f"state/rig/{head}.json").exists()


def _hooks_off(world: World) -> None:
    git(world.clone, "config", "--unset", "core.hooksPath")


def _dirty(world: World) -> None:
    (world.clone / "new.txt").write_text("x", encoding="utf-8")


def _no_server(world: World) -> None:
    git(world.clone, "remote", "set-url", "origin", str(world.folder / "none"))


@pytest.mark.parametrize(
    ("fault", "text"),
    [(_hooks_off, "hooks are off"), (_dirty, "has changes"), (_no_server, "git fetch")],
)
def test_a_bad_clone_stops_the_pass(
    world: World,
    fault: Callable[[World], None],
    text: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Without the guard or the newest state, nothing merges."""
    world.open(1, {"a.txt": "a\n"})
    world.ready(1)
    fault(world)
    assert world.walk() == 2
    assert world.merged == []
    assert text in capsys.readouterr().err


@pytest.mark.parametrize("command", ["false", "/no/such/program"])
def test_a_person_must_hear_it(world: World, command: str) -> None:
    """When the text reaches no person, the pass is red and tries again."""
    world.open(1, {"a.txt": "a\n"})
    world.accept(1)
    world.green(1, conclusion="failure")
    assert world.walk("--tell", command) == 2
    assert world.walk() == 0
    assert len(world.told) == 1


def test_an_unknown_commit_gives_no_answer(world: World) -> None:
    """Git tells no history for a commit that is not there."""
    clone = walk_git.Clone(world.clone)
    with pytest.raises(walk_git.GitError, match="no answer"):
        clone.holds("HEAD", "f" * 40)


def test_one_pass_at_a_time(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    """A second pass does nothing while the first one runs."""
    seen: list[int] = []

    def memory() -> int:
        seen.append(world.walk())
        return 0

    _rig(world, WRITE % "True")
    assert world.walk(memory=memory) == 0
    assert seen == [0]
    assert "another pass runs" in capsys.readouterr().out


def test_the_walker_does_not_work_in_its_own_folder(world: World) -> None:
    """A checkout would change the program while it runs."""
    with pytest.raises(SystemExit):
        world.walk("--clone", str(walk.ROOT))


def test_free_memory(tmp_path: Path) -> None:
    """The count comes from the system. A file without it is an error."""
    assert walk.free_memory() > 0
    path = tmp_path / "meminfo"
    path.write_text("MemTotal: 5 kB\nMemAvailable:    7 kB\n", encoding="utf-8")
    assert walk.free_memory(path) == 7 * 1024
    path.write_text("MemTotal: 5 kB\n", encoding="utf-8")
    with pytest.raises(OSError, match="no free memory"):
        walk.free_memory(path)
