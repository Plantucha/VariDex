# SPDX-License-Identifier: Apache-2.0
"""A change that no test finds is red. A run that proved nothing is red too."""

import contextlib
import os
import re
import signal
import subprocess
import sys
import time
from argparse import Namespace
from pathlib import Path

import made_program
import pytest
from made_program import BEFORE, FILE, GOOD, STRONG, TEST, WEAK

import mutation
import mutation_tree
from mutants import mutants, read_units
from mutation import KnownTest
from mutation_tree import LATE_CODE, CannotLookError, Tree

ENTRY = (
    "[[change]]\nfile = 'src/varidex/judge.py'\nunit = 'is_good'\n"
    "old = 'return a < LIMIT'\nnew = 'return a <= LIMIT'\nreason = 'a good reason'\n"
)
OPTIONS = ["--processes", "1", "--minutes", "5"]


def _git(root: Path, *words: str) -> None:
    user = (
        "-c",
        "user.name=Made Up",
        "-c",
        "user.email=1+made-up@users.noreply.github.com",
    )
    subprocess.run(["git", *user, *words], cwd=root, check=True, capture_output=True)


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clean_git: None) -> Path:
    """Return a small repository with one function and one test file."""
    # A job of CI sets its own part.
    monkeypatch.delenv("MUTATION_PART", raising=False)
    made_program.write(tmp_path)
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "add", "--all")
    _git(tmp_path, "commit", "-q", "-m", "One")
    _git(tmp_path, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(tmp_path, "switch", "-q", "-c", "new")
    (tmp_path / FILE).write_text(GOOD, encoding="utf-8")
    _git(tmp_path, "commit", "-q", "-a", "-m", "Two")
    monkeypatch.setattr(mutation, "ROOT", tmp_path)
    monkeypatch.setattr(mutation_tree, "ROOT", tmp_path)
    return tmp_path


def _write(root: Path, name: str, text: str) -> None:
    (root / name).write_text(text, encoding="utf-8")


def test_good_run(
    project: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The tests find each change of the changed function."""
    monkeypatch.setattr(mutation, "STEP", 2)
    assert mutation.main(["changed", *OPTIONS]) == 0
    said = capsys.readouterr().out
    assert said.startswith("2 of 2 changes\n")
    assert "2 changes of 1 units: 2 found, 0 out of time, 0 listed, 0 open" in said
    assert (project / FILE).read_text(encoding="utf-8") == GOOD


def test_change_that_no_test_finds(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """It is red, and the tool prints the entry that only misses its reason."""
    _write(project, TEST, WEAK)
    assert mutation.main(["changed", *OPTIONS]) == 1
    said = capsys.readouterr().out
    assert "OPEN src/varidex/judge.py:6: no test finds this change" in said
    assert ENTRY.replace("a good reason", "") in said
    assert "1 found, 0 out of time, 0 listed, 1 open" in said
    _write(project, mutation.LIST, ENTRY)
    assert mutation.main(["changed", *OPTIONS]) == 0
    assert "1 found, 0 out of time, 1 listed, 0 open" in capsys.readouterr().out


def test_all(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The long run takes each unit, and tests the entries of the list again."""
    _write(project, TEST, WEAK)
    _write(project, mutation.LIST, ENTRY)
    assert mutation.main(["all", *OPTIONS]) == 1
    said = capsys.readouterr().out
    assert "6 changes of 4 units: 4 found, 0 out of time, 1 listed, 1 open" in said
    _write(project, TEST, STRONG)
    assert mutation.main(["all", *OPTIONS]) == 1
    said = capsys.readouterr().out
    assert "STALE a test finds this now: src/varidex/judge.py | is_good | " in said
    assert "6 found, 0 out of time, 0 listed, 0 open" in said


def test_part(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Two parts share the changes."""
    for part in ("1/2", "2/2"):
        assert mutation.main(["changed", *OPTIONS, "--part", part]) == 0
        assert "1 changes of 1 units: 1 found" in capsys.readouterr().out
    assert mutation.main(["changed", *OPTIONS, "--part", "3/3"]) == 0
    assert "0 changes of 1 units" in capsys.readouterr().out
    assert mutation.main(["changed", *OPTIONS, "--part", "3/2"]) == 2
    assert "3/2 is no part" in capsys.readouterr().out


def test_end_of_the_time(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A change without an answer is red."""
    assert mutation.main(["changed", "--minutes", "0", "--processes", "1"]) == 1
    assert "0 open, 2 not tested" in capsys.readouterr().out


def test_entry_that_names_nothing(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An entry for a change that is gone is red in each run."""
    gone = ENTRY.replace("judge.py", "gone.py")
    _write(project, mutation.LIST, ENTRY + gone)
    _git(project, "update-ref", "refs/remotes/origin/main", "HEAD^")
    assert mutation.main(["changed", *OPTIONS]) == 1
    said = capsys.readouterr().out
    assert said.count("STALE ") == 1
    assert "names a change that is not there: src/varidex/gone.py | is_good" in said


def test_nothing_changed(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Without a changed function the tool still tests itself."""
    _write(project, FILE, BEFORE)
    assert mutation.main(["changed", *OPTIONS]) == 0
    assert "0 changes of 0 units" in capsys.readouterr().out
    _write(project, mutation.CONTROL[1], "def test_a() -> None:\n    pass\n")
    assert mutation.main(["changed", *OPTIONS]) == 2
    assert "gives open and not found" in capsys.readouterr().out
    _write(
        project, mutation.CONTROL[1], "def test_a() -> None:\n    raise ValueError\n"
    )
    assert mutation.main(["changed", *OPTIONS]) == 2
    assert "a comment in src/varidex/quality.py gives found" in capsys.readouterr().out


def test_main_looks_at_its_last_merge(project: Path) -> None:
    """On `main` itself the tool takes what the last merge changed."""
    _git(project, "update-ref", "refs/remotes/origin/main", "HEAD")
    assert mutation.changed_places() == {FILE: [(6, 6)]}


def test_tests_that_fail_with_no_change(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Such a test would find each change, so there is no answer."""
    _write(project, "tests/test_other.py", "def test_b() -> None:\n    assert 0\n")
    _git(project, "add", "--all")
    assert mutation.main(["changed", *OPTIONS]) == 2
    assert "tests/test_other.py fails with no change" in capsys.readouterr().out


def test_program_with_no_judge(
    project: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A long run that finds no file is no run."""
    monkeypatch.setattr(mutation, "ALL", re.compile("gone"))
    assert mutation.main(["all", *OPTIONS]) == 2
    assert "no unit of the judge or the reader" in capsys.readouterr().out


def test_git_that_refuses(project: Path) -> None:
    """An error of git is no empty answer."""
    with pytest.raises(CannotLookError, match="git merge-base: "):
        mutation_tree.ask_git("merge-base", "gone", "HEAD")


def test_places_of_a_diff() -> None:
    """Git names the changed lines, and the line before lines that went away."""
    text = (
        "+++ b/a.py\n@@ -1 +2 @@ def f\n@@ -5,2 +7,3 @@\n"
        "+++ b/b.py\n@@ -4,2 +3,0 @@\n"
    )
    places = mutation.read_changes(text)
    assert places == {"a.py": [(2, 2), (7, 9)], "b.py": [(4, 3)]}


@pytest.mark.parametrize(
    ("place", "changed"),
    [
        ((1, 2), False),
        ((1, 3), True),
        ((5, 9), True),
        ((6, 9), False),
        ((4, 3), True),
        # Lines that went away before the first line and after the last one. For the
        # last one see the next test.
        ((3, 2), False),
        ((6, 5), False),
    ],
)
def test_changed_unit(place: tuple[int, int], changed: bool) -> None:
    """A change of a line from 3 to 5 changes the unit. Another one does not."""
    unit = read_units("\n\ndef f():\n    a\n    b\n")[0]
    assert mutation.is_changed(unit, [place]) is changed


@pytest.mark.parametrize(
    ("place", "names"),
    [
        # Lines went away at the top, and after a comment that stands alone.
        ((1, 0), []),
        ((3, 2), ["f"]),
        ((5, 4), ["f"]),
        ((8, 7), ["g"]),
        ((10, 9), ["g"]),
        # A changed line after a function changes only what it holds.
        ((4, 4), []),
    ],
)
def test_last_lines_that_went_away(place: tuple[int, int], names: list[str]) -> None:
    """Git does not tell if such a line was in the function, so its tests run."""
    text = "def f():\n    a\n\n# b\n\ndef g():\n    a\n\n# c\n"
    chosen = mutation.choose({FILE: text}, {FILE: [place]}).get(FILE, [])
    assert [unit.name for unit in chosen] == names


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        (ENTRY + ENTRY, "a second time"),
        (ENTRY.replace("a good reason", "no test"), "no reason"),
        (ENTRY.replace("unit", "units"), "has not the five keys"),
    ],
)
def test_bad_list(text: str, reason: str) -> None:
    """Each entry has five keys and a reason of three words, one time."""
    with pytest.raises(CannotLookError, match=reason):
        mutation.read_list(text)


def test_order_of_the_tests() -> None:
    """The best file comes first, and a file that runs nothing of the unit is out."""
    file, other = "src/varidex/judge.py", "src/varidex/reader.py"
    text = "LIMIT = A = 1\n\n\ndef f():\n    b = 2\n    return LIMIT\n"
    sources = {file: text, other: "def g():\n    return f()\n"}

    def known(name: str, seconds: float, lines: dict[str, set[int]]) -> KnownTest:
        frozen = {key: frozenset(value) for key, value in lines.items()}
        return KnownTest(name, seconds, frozen)

    tests = [
        known("tests/test_slow.py", 9, {file: {1, 4, 5, 6}}),
        known("tests/test_quick.py", 1, {file: {1, 4, 5, 6}}),
        known("tests/test_judge.py", 5, {file: {1, 4, 5, 6}}),
        known("tests/test_half.py", 1, {file: {1, 4, 5}}),
        known("tests/test_import.py", 1, {file: {1, 4}, other: {2}}),
    ]
    chooser = mutation.Chooser(sources, tests)
    limit, function = read_units(text)
    line = mutants(file, text, [function])[-1]
    assert line.line == 6

    def order() -> list[str]:
        return [one.name[11:-3] for one in chooser.choose(line, function)]

    assert order() == ["judge", "quick", "slow", "half"]
    chooser.last[file, "f"] = "tests/test_half.py"
    assert order() == ["half", "judge", "quick", "slow"]
    number = mutants(file, text, [limit])[0]
    found = {one.name[11:-3] for one in chooser.choose(number, limit)}
    assert found == {"judge", "quick", "slow", "half"}
    # A test can ask for the constant itself, and run no function of it.
    direct = KnownTest("tests/test_direct.py", 20, {}, frozenset({"LIMIT"}))
    assert mutation.asks_program(direct, sources)
    both = mutation.Chooser(sources, [*tests, direct])
    names = [one.name[11:-3] for one in both.choose(number, limit)]
    assert (names[0], set(names) - found) == ("direct", {"direct"})
    # Nobody uses this name, so each file can find the change.
    alone = read_units("B = 1\n")[0]
    assert len(chooser.choose(number, alone)) == len(tests)
    assert [mutation.asks_program(one, sources) for one in tests] == [True] * 5
    only_import = known("tests/test_import.py", 1, {file: {1, 4}})
    assert not mutation.asks_program(only_import, sources)


def test_constant_that_only_a_test_names(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The functions of the constant have weak tests. Another file asks for it."""
    more = "WORD = 'yes'\n\n\ndef say() -> str:\n    return WORD\n"
    _write(project, FILE, f"{GOOD}\n\n{more}")
    _write(project, "tests/test_say.py", WEAK + "    assert judge.say()\n")
    _git(project, "add", "--all")
    assert mutation.main(["changed", *OPTIONS]) == 1
    assert "'XXyes'" in capsys.readouterr().out
    text = "from varidex import judge\n\n\ndef test_word() -> None:\n"
    text += "    assert judge.WORD == 'yes'\n"
    _write(project, "tests/test_word.py", text)
    _git(project, "add", "--all")
    code = mutation.main(["changed", *OPTIONS])
    assert code == 0, capsys.readouterr().out


class Answers(Tree):
    """A copy whose test runs end with fixed codes."""

    def __init__(self, *codes: tuple[int, str]) -> None:
        """Keep the answers."""
        super().__init__(Path())
        self.codes = list(codes)
        self.limits: list[float] = []

    def run(
        self, tests: list[str], seconds: float, *more: str, data: Path | None = None
    ) -> tuple[int, str]:
        """Give the next answer."""
        self.limits.append(seconds)
        return self.codes.pop(0)


@pytest.mark.parametrize(
    ("codes", "answer"),
    [
        ([(0, ""), (0, "")], ("open", "")),
        ([(0, ""), (1, "x\nFAILED tests/test_b.py::c")], ("found", "tests/test_b.py")),
        ([(1, "")], ("found", "")),
        ([(2, "1 error during collection")], ("found", "")),
        ([(4, "ImportError while loading conftest")], ("found", "")),
        ([(LATE_CODE, "")], ("out of time", "")),
    ],
)
def test_answer_of_the_tests(
    codes: list[tuple[int, str]], answer: tuple[str, str]
) -> None:
    """A failed test found the change. So did a program that does not start."""
    tests = [KnownTest("a", 1, {}), KnownTest("b", 4, {}), KnownTest("c", 5, {})]
    tree = Answers(*codes)
    assert mutation.ask_tests(tree, tests) == answer
    assert tree.codes == []
    assert tree.limits == [60, 90][: len(codes)]


@pytest.mark.parametrize("code", [(2, "stopped"), (3, ""), (5, ""), (-9, "")])
def test_run_that_says_nothing(code: tuple[int, str]) -> None:
    """A test run that broke did not find a change."""
    with pytest.raises(CannotLookError, match=rf"stopped with {code[0]}"):
        mutation.ask_tests(Answers(code), [KnownTest("a", 1, {})])


def test_late_change(capsys: pytest.CaptureFixture[str]) -> None:
    """A loop with no end is no open change, and a person can read it."""
    mutant = mutants(FILE, GOOD, read_units(GOOD))[0]
    mutation.tell(mutant, mutation.LATE)
    said = "OUT OF TIME src/varidex/judge.py:1: the tests did not end\n"
    assert capsys.readouterr().out.startswith(said)
    assert not mutation.Report({mutant: mutation.LATE}).red()


def test_program_that_does_not_end(tmp_path: Path) -> None:
    """The copy stops a late run and each program that it started."""
    tests = tmp_path / "files" / "tests"
    tests.mkdir(parents=True)
    (tests / "test_a.py").write_text(
        "import subprocess, time\n\n\ndef test_a() -> None:\n"
        "    child = subprocess.Popen(['sleep', '60'])\n"
        "    open('pid', 'w').write(str(child.pid))\n    time.sleep(60)\n",
        encoding="utf-8",
    )
    start = time.monotonic()
    assert Tree(tmp_path).run(["tests/test_a.py"], 3)[0] == LATE_CODE
    assert time.monotonic() - start < 30
    child = (tmp_path / "files" / "pid").read_text(encoding="utf-8")
    # A program that ended has no state, or the letter Z until its parent asks.
    with contextlib.suppress(FileNotFoundError, ProcessLookupError):
        state = Path("/proc", child, "stat").read_text(encoding="utf-8")
        assert state.split()[2] in "XZ"


def test_tool_that_is_gone(tmp_path: Path) -> None:
    """Nobody stops the run, as after a kill of the tool. It ends by itself."""
    tests = tmp_path / "files" / "tests"
    tests.mkdir(parents=True)
    pid = tmp_path / "pid"
    (tests / "test_a.py").write_text(
        "import subprocess\n\n\ndef test_a() -> None:\n"
        "    child = subprocess.Popen(['sh', '-c', 'while :; do :; done'])\n"
        f"    open({str(pid)!r}, 'w').write(str(child.pid))\n    child.wait()\n",
        encoding="utf-8",
    )
    code = (
        "import sys\nfrom pathlib import Path\nimport mutation_tree\n"
        "mutation_tree.Tree(Path(sys.argv[1])).run(['tests/test_a.py'], 3)\n"
    )
    tool = subprocess.Popen([sys.executable, "-c", code, tmp_path])
    end = time.monotonic() + 30
    while not (pid.exists() and pid.read_text("utf-8")):
        assert time.monotonic() < end, "the made-up test did not start"
        time.sleep(0.05)
    tool.kill()
    tool.wait()
    child = Path("/proc", pid.read_text("utf-8"), "stat")
    assert _runs(child)
    try:
        while _runs(child):
            assert time.monotonic() < end, "the child still runs"
            time.sleep(0.1)
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.kill(int(child.parent.name), signal.SIGKILL)


def _runs(stat: Path) -> bool:
    """Tell if a program runs. One that ended has no file, or the letter Z."""
    try:
        return stat.read_text("utf-8").split()[2] not in "XZ"
    except (FileNotFoundError, ProcessLookupError):
        return False


def test_old_bytecode(tmp_path: Path) -> None:
    """Python keeps old bytecode for a file with the same size and second."""
    tree = Tree(tmp_path)
    (tmp_path / "files").mkdir()
    old = tmp_path / "bytecode" / "made" / "one.cpython-313.pyc"
    other = old.with_name("two.cpython-313.pyc")
    old.parent.mkdir(parents=True)
    for file in (old, other):
        file.touch()
    tree.write("one.py", "a")
    assert not old.exists()
    assert other.exists()


def test_text_with_both_quotes() -> None:
    """The printed entry is good TOML for each text."""
    for text in ("a", "it's", 'a "b" \\d', "'a\"\\"):
        entry = ENTRY.replace("'return a < LIMIT'", mutation.quote(text))
        assert next(iter(mutation.read_list(entry)))[2] == text


def test_examine_with_no_list(project: Path, tmp_path: Path) -> None:
    """The list has to be there."""
    (project / mutation.LIST).unlink()
    options = Namespace(what="all", part="1/1", minutes=1, processes=1)
    with pytest.raises(FileNotFoundError):
        mutation.examine(options, tmp_path / "work")


def test_copy_has_one_commit(project: Path, tmp_path: Path) -> None:
    """Two copies have the same commit, so a test can ask for the time of it."""
    asked = ["git", "log", "--format=%H %cI"]
    said = {
        subprocess.run(
            asked,
            cwd=mutation_tree.copy_files(tmp_path / name).folder / "files",
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        for name in ("one", "two")
    }
    assert [line.split()[1][:10] for line in said] == ["2027-01-01"]
    assert (project / FILE).is_file()


def test_limits_of_a_copy(tmp_path: Path) -> None:
    """The tests of a copy have a small stack and a limit for the memory."""
    tests = tmp_path / "files" / "tests"
    tests.mkdir(parents=True)
    (tests / "test_a.py").write_text(
        "import resource as r\n\n\ndef test_a() -> None:\n"
        f"    assert r.getrlimit(r.RLIMIT_STACK)[0] == {2 * 1024**2}\n"
        f"    assert r.getrlimit(r.RLIMIT_DATA)[0] == {6_000_000 * 1024}\n",
        encoding="utf-8",
    )
    assert Tree(tmp_path).run(["tests/test_a.py"], 60)[0] == 0
