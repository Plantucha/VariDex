# SPDX-License-Identifier: Apache-2.0
"""Each check of CI turns red on its planted fault and green without it."""

import subprocess
import sys
from pathlib import Path

import pytest
from conftest import Git

import build_package
import checks
import repeat_run
import workflow_steps

REAL_ROOT = checks.ROOT
LICENSE = "# SPDX-License-Identifier: Apache-2.0\n"
GOOD = (
    f'{LICENSE}"""Made up."""\n\n\n'
    'def one() -> int:\n    """Return one."""\n    return 1\n'
)
PLANTS = {
    "format": GOOD.replace("return 1", "return  1"),
    "lint": GOOD.replace('"""Made up."""\n', '"""Made up."""\n\nimport socket\n'),
    "types": GOOD.replace("return 1", 'return "1"'),
    "length": GOOD + "# line\n" * 500,
}


@pytest.fixture
def root(repo: Path, git: Git, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Return a small repository with the real settings of the tools."""
    settings = (checks.ROOT / "pyproject.toml").read_text(encoding="utf-8")
    (repo / "pyproject.toml").write_text(settings, encoding="utf-8")
    (repo / "good.py").write_text(GOOD, encoding="utf-8")
    monkeypatch.setattr(checks, "ROOT", repo)
    git("add", "pyproject.toml", "good.py")
    return repo


@pytest.mark.parametrize("name", list(PLANTS))
def test_static_check(
    root: Path, name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Green on good code. Red on a fault in a file that git does not hold yet."""
    assert checks.main([name]) == 0
    assert capsys.readouterr().out.splitlines()[-1].startswith(f"GREEN {name}: ")
    (root / "plant.py").write_text(PLANTS[name], encoding="utf-8")
    assert checks.main([name]) == 1
    assert capsys.readouterr().out.splitlines()[-1].startswith(f"RED {name}: ")


@pytest.mark.parametrize(
    ("rule", "text"),
    [
        ("CPY001", GOOD.replace(LICENSE, "")),
        ("CPY001", GOOD.replace("Apache-2.0", "MIT")),
        ("ERA001", GOOD.replace("    return 1", "    # return 2\n    return 1")),
        ("T201", GOOD.replace("    return 1", '    print("one")\n    return 1')),
        ("ARG001", GOOD.replace("one()", "one(two: int)")),
        ("FBT001", GOOD.replace("one() -> int", "one(two: bool) -> bool")),
        ("C901", GOOD.replace("    return 1", "    if one():\n        one()\n" * 14)),
    ],
)
def test_rules_of_ruff(
    root: Path, rule: str, text: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """Rules of the groups that came later are on, with the real settings."""
    (root / "plant.py").write_text(text, encoding="utf-8")
    assert checks.main(["lint"]) == 1
    assert f"{rule} " in capfd.readouterr().out


def test_length_limits(root: Path) -> None:
    """Each kind of file has its limit, and a file can have exactly that size."""
    (root / "ok.md").write_text("x\n" * 200, encoding="utf-8")
    (root / "ok.sh").write_text("x\n" * 500, encoding="utf-8")
    (root / "free.txt").write_text("x\n" * 900, encoding="utf-8")
    (root / "tests").mkdir()
    (root / "tests/ok.py").write_text("x\n" * 1000, encoding="utf-8")
    assert checks.check_length() == "6 code and Markdown files"
    for name, lines in (("ok.md", 201), ("ok.sh", 501), ("tests/ok.py", 1001)):
        before = (root / name).read_text(encoding="utf-8")
        (root / name).write_text("x\n" * lines, encoding="utf-8")
        with pytest.raises(checks.CheckError, match=f"^{name}: {lines} lines, limit"):
            checks.check_length()
        (root / name).write_text(before, encoding="utf-8")


def test_each_source_file_names_the_licence() -> None:
    """The line stands at the top, so a copy of one file keeps its licence."""
    names = checks.files("*.py", "*.sh", "tools/hooks/*")
    wanted = "# SPDX-License-Identifier: Apache-2.0"
    tops = {
        name: (checks.ROOT / name).read_text(encoding="utf-8").splitlines()[:2]
        for name in names
    }
    assert len(names) > 100
    assert [name for name, top in tops.items() if wanted not in top] == []


@pytest.mark.parametrize(
    "name", ["format", "lint", "types", "length", "words", "shell"]
)
def test_check_that_reads_nothing(
    repo: Path, git: Git, name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A check without files is red."""
    monkeypatch.setattr(checks, "ROOT", repo)
    git("rm", "-q", "README.md")
    assert checks.main([name]) == 1


@pytest.mark.parametrize(
    ("body", "word"),
    [
        ("    assert True\n", None),
        ("    assert False\n", "exit code 1"),
        ("    pytest.skip('x')\n", "left out"),
        (None, "exit code 5"),
    ],
)
def test_tests_check(
    tmp_path: Path, body: str | None, word: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed test, a test that was left out and no test at all are red."""
    monkeypatch.setattr(checks, "ROOT", tmp_path)
    test = f"import pytest\n\n\ndef test_a():\n{body}" if body else "import pytest\n"
    (tmp_path / "test_a.py").write_text(test, encoding="utf-8")
    (tmp_path / checks.SETTINGS).write_text("", encoding="utf-8")

    def run(name: str, *args: str) -> None:
        words = [word for word in args if not word.startswith("--cov")]
        done = subprocess.run(
            [sys.executable, "-m", name, *words, "-p", "no:cacheprovider", "test_a.py"],
            cwd=tmp_path,
            capture_output=True,
            check=False,
        )
        if done.returncode:
            raise checks.CheckError(f"exit code {done.returncode}")

    monkeypatch.setattr(checks, "_module", run)
    monkeypatch.setattr(checks, "ROOT", tmp_path)
    if word is None:
        assert checks.check_tests() == "1 tests"
    else:
        with pytest.raises(checks.CheckError, match=word):
            checks.check_tests()


def _proofs(root: Path, *cases: str) -> None:
    """Write the report of a test run. Each case stands for one gate."""
    (root / "build").mkdir(exist_ok=True)
    text = f"<testsuites><testsuite>{''.join(cases)}</testsuite></testsuites>"
    (root / checks.REPORT).write_text(text, encoding="utf-8")


def _proof(name: str, inside: str = "") -> str:
    test = f"test_gate_finds_its_fault[{name}]"
    return f'<testcase name="{test}">{inside}</testcase>'


def test_gates(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A gate with no proof is red: a check, a step of CI, a hook, or the merge."""
    monkeypatch.setattr(checks, "CHECKS", {"format": checks.check_format})
    monkeypatch.setattr(workflow_steps, "SETUP", ())
    start = "on:\n  pull_request:\njobs:\n  one:\n    steps:\n      - run: "
    for name, text in (
        (".github/workflows/a.yml", f"{start}python tools/checks.py format\n"),
        (".github/workflows/b.yaml", f"{start}python3 tools/new.py look\n"),
        ("tools/hooks/pre-commit", "exit 0\n"),
    ):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    with pytest.raises(checks.CheckError, match="run the tests first"):
        checks.check_gates()
    names = ["checks.py format", "hook pre-commit", "land.py", "new.py look"]
    good = [_proof(name) for name in names]
    _proofs(root, *good, '<testcase name="test_other" />')
    assert checks.check_gates() == "4 gates, and each one found its planted fault"
    for at, name in enumerate(names):
        for bad in ("", _proof(name, "<failure />"), _proof(name, "<skipped />")):
            _proofs(root, *good[:at], bad, *good[at + 1 :])
            with pytest.raises(checks.CheckError, match=f"a fault for {name}$"):
                checks.check_gates()
    _proofs(root, *good, _proof("gone.py"))
    with pytest.raises(checks.CheckError, match=r"not there: gone\.py$"):
        checks.check_gates()


def test_each_check_runs_in_ci(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A check that no workflow starts is red, and so is a command with no list."""
    with pytest.raises(checks.CheckError, match="no workflow uses the set-up"):
        checks.gates()
    monkeypatch.setattr(workflow_steps, "SETUP", ())
    with pytest.raises(checks.CheckError, match=r"CI does not run checks\.py coverage"):
        checks.gates()


GREEN_TOTALS = {
    "num_statements": 9,
    "num_branches": 4,
    "missing_lines": 0,
    "missing_branches": 0,
    "excluded_lines": 0,
}


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ({"missing_lines": 1}, "1 lines and 0 branches"),
        ({"missing_branches": 1}, "0 lines and 1 branches"),
        ({"excluded_lines": 1}, "1 lines are left out, and not 0"),
        ({"num_statements": 0}, "lines"),
        ({"num_branches": 0}, "branches"),
    ],
)
def test_coverage_limit(change: dict[str, int], says: str) -> None:
    """One open line, one open branch, one mark too many or an empty report is red."""
    files: dict[str, object] = {"a.py": {}, "b.py": {}}
    good = {"totals": GREEN_TOTALS, "files": files}
    assert checks.judge_coverage(good, ["a.py"]).startswith("each of 9 lines")
    bad = {"totals": GREEN_TOTALS | change, "files": files}
    with pytest.raises(checks.CheckError, match=says):
        checks.judge_coverage(bad, ["a.py"])
    with pytest.raises(checks.CheckError, match=r"not measured: c\.py"):
        checks.judge_coverage(good, ["a.py", "c.py"])


def test_lines_left_out_are_exact(monkeypatch: pytest.MonkeyPatch) -> None:
    """A mark that went away is red too, so the number goes down with it."""
    monkeypatch.setattr(checks, "LEFT_OUT_LINES", 1)
    with pytest.raises(checks.CheckError, match="0 lines are left out, and not 1"):
        checks.judge_coverage({"totals": GREEN_TOTALS, "files": {}}, [])


@pytest.mark.parametrize(
    ("mark", "words", "left_out", "code"),
    [
        ("", [], 0, 1),
        ("  # pragma: no cover", [], 2, 1),
        ("  # no cover: later", [], 2, 1),
        ("  # no cover: made up for this test", [], 2, 0),
        # With a word each line runs, and only the other way of the branch is open.
        ("", ["x"], 0, 1),
        ("  # pragma: no branch", ["x"], 0, 1),
    ],
)
def test_coverage_check(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    mark: str,
    words: list[str],
    left_out: int,
    code: int,
) -> None:
    """With the real settings each branch counts. Only a mark with a reason works."""
    monkeypatch.setenv("COVERAGE_FILE", str(root / ".coverage"))
    monkeypatch.setattr(checks, "COVERED", ("tools/*.py",))
    monkeypatch.setattr(checks, "LEFT_OUT_LINES", left_out)
    tool = root / "tools" / "a.py"
    tool.parent.mkdir()
    (root / "src" / "varidex").mkdir(parents=True)
    text = f"import sys\nif len(sys.argv) > 1:{mark}\n    print(1)\nprint(2)\n"
    # A branch that the mark does not touch: without one the check is red anyway.
    text += "for name in ('a', 'b'):\n    print(name)\n"
    tool.write_text(text, encoding="utf-8")

    def run(*words: str) -> int:
        tool_run = [sys.executable, "-m", "coverage"]
        for command in (["run", str(tool), *words], ["combine", "--append"]):
            subprocess.run(
                [*tool_run, *command], cwd=root, check=True, capture_output=True
            )
        return checks.main(["coverage"])

    assert run(*words) == code
    if not mark:
        # The second run goes the other way, so nothing is open.
        assert run(*([] if words else ["x"])) == 0


def test_repeat(monkeypatch: pytest.MonkeyPatch) -> None:
    """The run is equal twice. Made-up data that follow the program start are red."""
    assert checks.check_repeat().startswith("117 files")
    real = repeat_run._start

    def plant(command: list[str], seed: str) -> subprocess.CompletedProcess[str]:
        words = [seed if word == str(repeat_run.SEED) else word for word in command]
        return real(words, seed)

    monkeypatch.setattr(repeat_run, "_start", plant)
    assert checks.main(["repeat"]) == 1


@pytest.mark.parametrize(
    ("part", "code", "error"),
    [
        ("made_up_setup", 1, "fault"),
        ("read", 1, "fault"),
        ("run", 0, "not built yet"),
        ("run", 2, "x"),
    ],
)
def test_repeat_when_a_run_does_not_work(
    part: str, code: int, error: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A maker that fails is red, and so is a `run` that is built but not compared."""
    real = repeat_run._start

    def plant(command: list[str], seed: str) -> subprocess.CompletedProcess[str]:
        if part in (Path(command[0]).stem, command[-1]):
            return subprocess.CompletedProcess(command, code, "", error)
        return real(command, seed)

    monkeypatch.setattr(repeat_run, "_start", plant)
    with pytest.raises(repeat_run.DifferentError):
        repeat_run.run_twice()


def test_package(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Two builds with the same bytes are green. A build with an error is red."""
    assert checks.main(["package"]) == 0
    assert "GREEN package: SHA-256 " in capsys.readouterr().out
    monkeypatch.setattr(build_package, "BUILD", "raise SystemExit('no build')")
    assert checks.main(["package"]) == 1
    assert "RED package: " in capsys.readouterr().out


def test_each_run_gets_its_own_hash_seed() -> None:
    """Without two seeds the two runs could hide an order that changes."""
    code = "import os; print(os.environ['PYTHONHASHSEED'], hash('made up'))"
    outputs = [repeat_run._start(["-c", code], seed).stdout for seed in ("1", "2")]
    assert [output.split()[0] for output in outputs] == ["1", "2"]
    assert outputs[0].split()[1] != outputs[1].split()[1]


def test_run_twice_uses_two_seeds(monkeypatch: pytest.MonkeyPatch) -> None:
    """The two runs do not share one hash seed."""
    seeds = []

    def one_run(_folder: Path, seed: str) -> dict[str, bytes]:
        seeds.append(seed)
        return {"a": b"1"}

    monkeypatch.setattr(repeat_run, "one_run", one_run)
    repeat_run.run_twice()
    assert len(set(seeds)) == 2


def test_compare() -> None:
    """A changed, an absent and no file are all red."""
    assert repeat_run.compare({"a": b"1"}, {"a": b"1"}) == 1
    for first, second in (
        ({"a": b"1"}, {"a": b"2"}),
        ({"a": b"1"}, {}),
        ({"a": b"1"}, {"a": b"1", "b": b"1"}),
        ({}, {}),
    ):
        with pytest.raises(repeat_run.DifferentError):
            repeat_run.compare(first, second)


PAGE = "src/varidex/page"
PAGE_RESULT = "1 Markdown files, 4 texts of the page, 16 in code"
PASSIVE = "The file is opened by the tool.\n"


def test_words_of_markdown(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A planted passive sentence is red, with its file and its line."""
    assert checks.main(["words"]) == 0
    assert "1 Markdown files, no texts of the page" in capsys.readouterr().out
    (root / "plant.md").write_text(f"# Plant\n\n{PASSIVE}", encoding="utf-8")
    assert checks.main(["words"]) == 1
    assert 'plant.md:3: passive "is opened"' in capsys.readouterr().out


def test_words_of_the_page(root: Path) -> None:
    """Each text of the page counts, and a page without its text file is red."""
    page = root / PAGE
    page.mkdir(parents=True)
    (page / "start.js").write_text("// made up\n", encoding="utf-8")
    with pytest.raises(checks.CheckError, match=r"/texts\.toml is absent"):
        checks.check_words()
    texts = page / "texts.toml"
    texts.write_text('[start]\ntitle = "Start"\n', encoding="utf-8")
    with pytest.raises(checks.CheckError, match=r"/change-texts\.toml is absent"):
        checks.check_words()
    more = page / "change-texts.toml"
    more.write_text('[one]\ntitle = "Good."\n', encoding="utf-8")
    with pytest.raises(checks.CheckError, match=r"/doctor-texts\.toml is absent"):
        checks.check_words()
    sheet = page / "doctor-texts.toml"
    sheet.write_text('[doctor]\ntitle = "Sheet"\n', encoding="utf-8")
    with pytest.raises(checks.CheckError, match=r"/gap-texts\.toml is absent"):
        checks.check_words()
    gaps = page / "gap-texts.toml"
    gaps.write_text('[unread]\ntitle = "Gaps"\n', encoding="utf-8")
    more.write_text("", encoding="utf-8")
    with pytest.raises(checks.CheckError, match=r"read no texts in .*/change-texts"):
        checks.check_words()
    more.write_text('[one]\ntitle = "It is opened."\n', encoding="utf-8")
    with pytest.raises(checks.CheckError, match=r"change-texts\.toml: one\.title: pas"):
        checks.check_words()
    more.write_text('[one]\ntitle = "Good."\n', encoding="utf-8")
    assert checks.check_words() == PAGE_RESULT
    texts.write_text('[start]\nnote = ["Good.", "It is opened."]\n', encoding="utf-8")
    with pytest.raises(checks.CheckError, match=r"start\.note\.2: passive"):
        checks.check_words()
    shapes = (
        "It is\\nopened.",
        "# It is opened",
        "> It is opened.",
        "It is opened, https://a.b/c",
    )
    for text in shapes:
        texts.write_text(f'title = "{text}"\n', encoding="utf-8")
        with pytest.raises(checks.CheckError, match="title: passive"):
            checks.check_words()


def test_code_with_no_text(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A reader that finds no text in the code is red, and not clean."""
    assert checks.check_words()
    monkeypatch.setattr("code_texts.file_texts", lambda _name, _text: [])
    with pytest.raises(checks.CheckError, match="texts in the files of code"):
        checks.check_words()


def test_words_that_wait(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A file waits with its exact number of findings, and the result names it."""
    monkeypatch.setattr(checks, "WAITING", {"old.md": 1})
    old = root / "old.md"
    old.write_text(PASSIVE, encoding="utf-8")
    assert checks.check_words().endswith("; old.md waits with 1 findings")
    for text, count in ((PASSIVE * 2, 2), ("Good.\n", 0)):
        old.write_text(text, encoding="utf-8")
        with pytest.raises(checks.CheckError, match=f"{count} findings, 1 can wait"):
            checks.check_words()


@pytest.mark.parametrize("name", ["plant.sh", "tools/hooks/plant"])
def test_shell(root: Path, name: str, capfd: pytest.CaptureFixture[str]) -> None:
    """A fault in a shell file or in a hook is red."""
    (root / "good.sh").write_text('#!/bin/sh\necho "$1"\n', encoding="utf-8")
    assert checks.check_shell() == "1 shell files"
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text("#!/bin/sh\necho $1\n", encoding="utf-8")
    assert checks.main(["shell"]) == 1
    assert "SC2086" in capfd.readouterr().out


def test_shell_without_the_program(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An absent program is red, not green."""
    (root / "good.sh").write_text('#!/bin/sh\necho "$1"\n', encoding="utf-8")
    monkeypatch.setattr("checks.shutil.which", lambda _name: None)
    with pytest.raises(checks.CheckError, match="shellcheck is absent"):
        checks.check_shell()


PAGE_FILES = {
    "good.js": "globalThis.one = 1;\n",
    "good.css": "p { margin: 0; }\n",
    "good.html": '<!doctype html>\n<html lang="en"><title>One</title></html>\n',
}


@pytest.fixture
def page(root: Path) -> Path:
    """Return a small repository with three good files and the real settings."""
    for name, text in PAGE_FILES.items():
        (root / name).write_text(text, encoding="utf-8")
    settings = (REAL_ROOT / "biome.jsonc").read_text(encoding="utf-8")
    (root / "biome.jsonc").write_text(settings, encoding="utf-8")
    return root


@pytest.mark.parametrize(
    ("name", "text", "rule"),
    [
        ("bad.js", "const one = 1;\n", "correctness/noUnusedVariables"),
        ("bad.js", "globalThis.one = (two) => !!two;\n", "noImplicitCoercions"),
        ("bad.js", "globalThis.one = (\n", "parse: "),
        ("bad.css", "p { colr: red; }\n", "correctness/noUnknownProperty"),
        ("bad.html", '<img src="one.png">\n', "a11y/useAltText"),
    ],
)
def test_page(
    page: Path, name: str, text: str, rule: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """A fault in a file of the page is red, also one that Biome only mentions."""
    assert checks.check_page() == "3 files of the page"
    (page / name).write_text(text, encoding="utf-8")
    assert checks.main(["page"]) == 1
    shown = capsys.readouterr().out
    assert f"{name}:" in shown
    assert rule in shown


def test_page_file_that_biome_does_not_read(page: Path) -> None:
    """A file that the settings leave out is red."""
    settings = page / "biome.jsonc"
    text = settings.read_text(encoding="utf-8")
    settings.write_text(text.replace('"**/*.css", ', ""), encoding="utf-8")
    with pytest.raises(checks.CheckError, match="biome read 2 of 3 files"):
        checks.check_page()


def test_page_without_the_program(page: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An absent program is red, and so is one that gives no report."""
    monkeypatch.setenv("VARIDEX_BIOME", str(page / "biome"))
    with pytest.raises(checks.CheckError, match="set VARIDEX_BIOME"):
        checks.check_page()
    monkeypatch.setenv("VARIDEX_BIOME", "/bin/true")
    with pytest.raises(checks.CheckError, match="biome gave no report"):
        checks.check_page()


@pytest.mark.parametrize(
    ("old", "new", "rule"),
    [
        ("@3d3c42e5aac5ba805825da76410c181273ba90b1", "@v7", "unpinned-uses"),
        ("persist-credentials: false", "fetch-depth: 1", "artipacked"),
        ("contents: read", "contents: write", "excessive-permissions"),
        ("  pull_request:", "  pull_request_target:", "dangerous-triggers"),
        ("lint\n", "${{ github.head_ref }}\n", "template-injection"),
    ],
)
def test_workflows(
    root: Path, old: str, new: str, rule: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """A fault in the real workflow file is red, and Zizmor names its rule."""
    name = ".github/workflows/checks.yml"
    text = (REAL_ROOT / name).read_text(encoding="utf-8")
    (root / name).parent.mkdir(parents=True)
    (root / name).write_text(text, encoding="utf-8")
    assert checks.check_workflows() == "1 files for GitHub"
    assert old in text
    (root / name).write_text(text.replace(old, new), encoding="utf-8")
    assert checks.main(["workflows"]) == 1
    assert rule in capfd.readouterr().out


def test_spelling(root: Path, capfd: pytest.CaptureFixture[str]) -> None:
    """A misspelled word is red in a text of any kind, and our short forms are right."""
    settings = (REAL_ROOT / "typos.toml").read_text(encoding="utf-8")
    (root / "typos.toml").write_text(settings, encoding="utf-8")
    (root / "one.md").write_text("The rule BA1 and CHEK2.\n", encoding="utf-8")
    assert checks.check_spelling() == "5 files"
    for name in ("one.md", "one.txt", "one.sql"):
        (root / name).write_text("A spel" + "ing fault.\n", encoding="utf-8")
        assert checks.main(["spelling"]) == 1
        assert name in capfd.readouterr().out
        (root / name).unlink()


def _known(root: Path, *names: str) -> None:
    """Write the list of names with a reason. Use `one` in the good file."""
    shown = ", ".join(f'"{name}"' for name in names)
    text = f'[[group]]\nreason = "x"\nfile = "good.py"\nnames = [{shown}]\n'
    (root / "tools").mkdir(exist_ok=True)
    (root / checks.KNOWN_NAMES).write_text(text, encoding="utf-8")


def test_unused(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A name that nothing uses is red, and so is an entry that is not needed."""
    _known(root, "one")
    assert checks.check_unused() == "1 Python files, 1 names with a reason"
    _known(root)
    assert checks.main(["unused"]) == 1
    assert "good.py: nothing uses one" in capsys.readouterr().out
    _known(root, "one", "two")
    assert checks.main(["unused"]) == 1
    assert "the entry two of good.py is not needed" in capsys.readouterr().out
    (root / "good.py").write_text(f"{GOOD}\n\none()\n", encoding="utf-8")
    _known(root)
    assert checks.check_unused() == "1 Python files, 0 names with a reason"


def test_unused_with_a_file_that_nobody_can_read(root: Path) -> None:
    """A fault of the program is red, and no clean result."""
    _known(root, "one")
    (root / "bad.py").write_text("def one(\n", encoding="utf-8")
    with pytest.raises(checks.CheckError, match="vulture did not read each file"):
        checks.check_unused()


@pytest.mark.parametrize(
    "name",
    [
        "one.sh",
        "one.jsonc",
        "requirements.in",
        "tools/hooks/x",
        "src/varidex/rules/x.py",
    ],
)
def test_license_line(root: Path, name: str) -> None:
    """A file with no license line at its top is red."""
    line = "# SPDX-License-Identifier: Apache-2.0\n"
    settings = root / "pyproject.toml"
    assert checks.check_license() == "2 files of code and settings"
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    other = line.replace("\n", " OR MIT\n")
    for text in ("", f"#!/bin/sh\n\n{line}", other, f"one = 1  {line}"):
        path.write_text(text, encoding="utf-8")
        with pytest.raises(checks.CheckError, match=f"no license line in {name}$"):
            checks.check_license()
    path.write_text(f"#!/bin/sh\n{line}", encoding="utf-8")
    assert checks.check_license() == "3 files of code and settings"
    settings.write_text("", encoding="utf-8")
    with pytest.raises(checks.CheckError, match=r"in pyproject\.toml$"):
        checks.check_license()


def test_rules_files_need_no_license_line(root: Path) -> None:
    """A new line in a rules file would change the checksum in each result."""
    rules = root / "src/varidex/rules"
    rules.mkdir(parents=True)
    (rules / "one.toml").write_text("one = 1\n", encoding="utf-8")
    assert checks.check_license() == "2 files of code and settings"


def test_unknown_check() -> None:
    """A wrong name is an error and not a green run of nothing."""
    with pytest.raises(SystemExit):
        checks.main(["formta"])


def test_program_that_is_absent(monkeypatch: pytest.MonkeyPatch) -> None:
    """A check whose program is not installed is red. It does not look green."""
    monkeypatch.setattr(sys, "executable", "/nowhere/python")
    with pytest.raises(checks.CheckError, match="ruff is absent"):
        checks._program("ruff", "--version")


@pytest.mark.parametrize("name", ["VARIDEX_BCFTOOLS", "VARIDEX_FASTVEP"])
def test_repeat_without_a_program(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """The check of the two runs is red when a program has no place."""
    monkeypatch.delenv(name)
    with pytest.raises(checks.CheckError, match=f"set {name} to"):
        checks.check_repeat()
