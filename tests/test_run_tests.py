# SPDX-License-Identifier: Apache-2.0
"""The test run in two processes: no test gets lost, and no red one either."""

import re
from pathlib import Path

import pytest
from coverage import CoverageData

import run_tests

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = "pyproject.toml"
GOOD = "import one\n\n\ndef test_{0}() -> None:\n    assert one.{0}() == 1\n"


@pytest.fixture
def made(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Return a very small program with one test for each process."""
    monkeypatch.delenv("VARIDEX_TEST_ORDER", raising=False)
    (tmp_path / "tests").mkdir()
    (tmp_path / SETTINGS).write_text(
        '[tool.coverage.run]\nsource = ["."]\n'
        '[tool.pytest.ini_options]\npythonpath = ["."]\ntestpaths = ["tests"]\n',
        encoding="utf-8",
    )
    (tmp_path / "one.py").write_text(
        "def a() -> int:\n    return 1\n\n\ndef b() -> int:\n    return 1\n",
        encoding="utf-8",
    )
    (tmp_path / "tests" / "conftest.py").write_text(
        "import os\n\n\ndef pytest_terminal_summary(terminalreporter) -> None:\n"
        "    terminalreporter.write_line('seed ' + os.environ['VARIDEX_TEST_ORDER'])\n",
        encoding="utf-8",
    )
    for name, text in (("gates", GOOD.format("a")), ("other", GOOD.format("b"))):
        (tmp_path / "tests" / f"test_{name}.py").write_text(text, encoding="utf-8")
    return tmp_path


def _run(root: Path) -> dict[str, int]:
    return run_tests.run(root, SETTINGS, root / "build" / "tests.xml")


def test_each_file_has_one_process() -> None:
    """The first process takes the slow files, and the other one each other file."""
    first, rest = run_tests.split(ROOT)
    assert first == list(run_tests.FIRST)
    assert rest == [f"--ignore={name}" for name in run_tests.FIRST]


def test_both_reports_count(made: Path, capfd: pytest.CaptureFixture[str]) -> None:
    """The report, the coverage and the seed stand for both processes."""
    assert _run(made) == {"tests": 2, "failures": 0, "errors": 0, "skipped": 0}
    report = (made / "build" / "tests.xml").read_text(encoding="utf-8")
    assert sorted(re.findall(r'<testcase [^>]*name="(\w+)"', report)) == [
        "test_a",
        "test_b",
    ]
    data = CoverageData(str(made / ".coverage"))
    data.read()
    assert data.lines(str(made / "one.py")) == [1, 2, 5, 6]
    assert sorted(path.name for path in made.glob(".coverage*")) == [".coverage"]
    seeds = re.findall(r"seed (\w+)", capfd.readouterr().out)
    assert len(seeds) == 2
    assert len(set(seeds)) == 1


@pytest.mark.parametrize("name", ["gates", "other"])
def test_one_red_process(
    made: Path, name: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """A red test in one process makes the run red, and no old numbers stay."""
    _run(made)
    with (made / "tests" / f"test_{name}.py").open("a", encoding="utf-8") as file:
        file.write("    assert one is None\n")
    with pytest.raises(run_tests.TestRunError, match=r"pytest ended with exit code 1$"):
        _run(made)
    assert "1 failed" in capfd.readouterr().out
    assert not (made / ".coverage").exists()
    assert not (made / "build" / "tests.xml").exists()


@pytest.mark.parametrize("name", ["gates", "other"])
@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("", r"exit code 5$"),
        ("import os\n\nos.kill(os.getpid(), 9)\n", r"exit code -9$"),
        ("import os\n\nos._exit(0)\n", r"a process stopped before it wrote"),
    ],
)
def test_process_with_no_answer(made: Path, name: str, text: str, said: str) -> None:
    """A process that runs no test, or that stops, makes the run red."""
    (made / "tests" / f"test_{name}.py").write_text(text, encoding="utf-8")
    with pytest.raises(run_tests.TestRunError, match=said):
        _run(made)
    assert not (made / "build" / "tests.xml").exists()


def test_same_seed_again(
    made: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Both processes take a seed that a person gives."""
    monkeypatch.setenv("VARIDEX_TEST_ORDER", "again")
    _run(made)
    assert capfd.readouterr().out.count("seed again\n") == 2


def test_left_out(made: Path) -> None:
    """A test that one process leaves out counts."""
    text = "import pytest\n\n\ndef test_x() -> None:\n    pytest.skip('x')\n"
    (made / "tests" / "test_gates.py").write_text(text, encoding="utf-8")
    assert _run(made)["skipped"] == 1


def test_no_data_to_join(made: Path) -> None:
    """Without the data of a process, the numbers of the coverage are not whole."""
    (made / SETTINGS).write_text(
        '[tool.pytest.ini_options]\npythonpath = ["."]\naddopts = "--no-cov"\n',
        encoding="utf-8",
    )
    with pytest.raises(run_tests.TestRunError, match="coverage ended with exit code 1"):
        _run(made)
