# SPDX-License-Identifier: Apache-2.0
"""Each check of CI turns red on its planted fault and green without it."""

import subprocess
import sys
from pathlib import Path

import pytest
from conftest import Git

import checks
import repeat_run

GOOD = '"""Made up."""\n\n\ndef one() -> int:\n    """Return one."""\n    return 1\n'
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


def test_length_limits(root: Path) -> None:
    """Each kind of file has its limit, and the limit itself is allowed."""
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
    if word is None:
        assert checks.check_tests() == "1 tests"
    else:
        with pytest.raises(checks.CheckError, match=word):
            checks.check_tests()


def test_coverage_limit() -> None:
    """Below 90 % is red, for branches alone too. No branch at all is red."""

    def totals(percent: float, covered: int, number: int = 100) -> dict[str, float]:
        return {
            "percent_covered": percent,
            "covered_branches": covered,
            "num_branches": number,
        }

    assert checks.judge_coverage(totals(90.0, 90))
    for bad in (totals(89.9, 95), totals(95.0, 89), totals(100.0, 0, 0)):
        with pytest.raises(checks.CheckError):
            checks.judge_coverage(bad)


def test_coverage_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The check reads the numbers of a real coverage run."""
    monkeypatch.setattr(checks, "ROOT", tmp_path)
    monkeypatch.setenv("COVERAGE_FILE", str(tmp_path / ".coverage"))
    code = "import sys\nif len(sys.argv) > 1:\n    print(1)\nelse:\n    print(2)\n"
    (tmp_path / "a.py").write_text(code, encoding="utf-8")
    (tmp_path / ".coveragerc").write_text("[run]\nbranch = True\n", encoding="utf-8")
    command = [sys.executable, "-m", "coverage", "run", "--append", "a.py"]
    subprocess.run(command, cwd=tmp_path, check=True, capture_output=True)
    assert checks.main(["coverage"]) == 1
    subprocess.run([*command, "x"], cwd=tmp_path, check=True, capture_output=True)
    assert checks.main(["coverage"]) == 0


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
    assert checks.check_words() == "1 Markdown files, 4 texts of the page"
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


def test_unknown_check() -> None:
    """A wrong name is an error and not a green run of nothing."""
    with pytest.raises(SystemExit):
        checks.main(["formta"])
