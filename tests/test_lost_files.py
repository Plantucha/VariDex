# SPDX-License-Identifier: Apache-2.0
"""A step whose files changed, or that another program did, never counts as done."""

import ast
import json
import shutil
from collections.abc import Callable
from dataclasses import asdict, replace
from pathlib import Path

import duckdb
import pytest

from varidex import annotate, explain, judge, program, reader, run_folder, step_files
from varidex.config import Config
from varidex.page import texts
from varidex.page.book import STEPS, open_run
from varidex.run_folder import (
    STEP_FILE,
    Fingerprint,
    RunFolder,
    RunFolderError,
    StepError,
)

NOW = Fingerprint({"genome": "a1"}, {})
PART = "changes/chrom=chr21/part.parquet"
LOST = "the step {} has files that are absent, new or changed: {}. Do the step again"


@pytest.fixture
def run(tmp_path: Path) -> RunFolder:
    """Return a run with one finished step of three small files."""
    (tmp_path / "results").mkdir(mode=0o700)
    made = RunFolder(tmp_path / "results", "run-1")
    with made.write_step("read", NOW) as step, duckdb.connect() as connection:
        for chrom in ("chr21", "chr22", "chrX"):
            numbers = connection.table_function("range", [9])
            numbers.write_parquet(str(step.part(chrom, "changes")))
    return made


def _cut(path: Path) -> None:
    path.write_bytes(path.read_bytes()[:-1])


def _flip(path: Path) -> None:
    """Change one byte. The size stays."""
    content = bytearray(path.read_bytes())
    content[10] ^= 1
    path.write_bytes(content)


def _link(path: Path) -> None:
    """Put a link to an equal file in the place of the file."""
    other = path.parents[3] / "other"
    path.rename(other)
    path.symlink_to(other)


def _more(path: Path) -> None:
    shutil.copy(path, path.with_name("more"))


@pytest.mark.parametrize(
    ("fault", "named"),
    [
        (_cut, PART),
        (_flip, PART),
        (_link, PART),
        (Path.unlink, PART),
        (lambda path: shutil.rmtree(path.parent), PART),
        (_more, "changes/chrom=chr21/more"),
    ],
)
def test_each_change_has_a_name(
    run: RunFolder, fault: Callable[[Path], None], named: str
) -> None:
    """A file that is cut, changed, lost, new or a link ends the step."""
    assert run.is_done("read", NOW)
    assert run.finished("read") == run.step_facts("read")
    fault(run.folder / "read" / PART)
    assert not run.is_done("read", NOW)
    with pytest.raises(StepError) as error:
        run.finished("read")
    assert str(error.value) == LOST.format("read", named)


def test_the_list(run: RunFolder) -> None:
    """It holds the size and the checksum of each file, and not its own file."""
    facts = run.step_facts("read")
    assert facts is not None
    assert facts["files"] == {
        str(path.relative_to(run.folder / "read")): {
            "bytes": path.stat().st_size,
            "sha256": step_files.checksum(path),
        }
        for path in (run.folder / "read").rglob("*.parquet")
    }
    assert len(facts["files"]) == 3


def test_the_step_file(run: RunFolder, monkeypatch: pytest.MonkeyPatch) -> None:
    """A person can read it. It names the step and rounds the time."""
    moments = iter((1.0, 3.1234567))
    monkeypatch.setattr(run_folder.time, "monotonic", lambda: next(moments))
    with run.write_step("read", NOW) as step, duckdb.connect() as connection:
        numbers = connection.table_function("range", [9])
        numbers.write_parquet(str(step.part("chr21", "changes")))
    text = (run.folder / "read" / STEP_FILE).read_text("utf-8")
    facts = json.loads(text)
    assert text == json.dumps(facts, indent=2, sort_keys=True) + "\n"
    assert facts["step"] == "read"
    assert facts["seconds"] == 2.123


def test_a_step_with_a_bad_name(run: RunFolder) -> None:
    """The text says what is wrong, and it does not repeat the name."""
    said = "^the step has a character that is not allowed$"
    with pytest.raises(RunFolderError, match=said):
        run.step_facts("../read")
    with pytest.raises(RunFolderError, match=said), run.write_step("../read", NOW):
        pass


def test_many_changes(run: RunFolder) -> None:
    """The text names three files and says that there are more."""
    for path in (run.folder / "read").rglob("*.parquet"):
        path.unlink()
    with pytest.raises(StepError, match=r"chr21.*chr22.*chrX/part\.parquet\. Do"):
        run.finished("read")
    (run.folder / "read" / "a").touch()
    with pytest.raises(StepError, match=r": a, .*chr21.*chr22/part.parquet, and more"):
        run.finished("read")


def test_a_second_step_file_counts(run: RunFolder) -> None:
    """Only the list itself is not in the list, and not each file with its name."""
    (run.folder / "read" / "changes" / STEP_FILE).touch()
    assert not run.is_done("read", NOW)


def test_another_program(run: RunFolder) -> None:
    """A step of another program, and one of a program without a list, run again."""
    place = run.folder / "read" / STEP_FILE
    facts = json.loads(place.read_text("utf-8"))
    assert facts["depends_on"]["program"] == program.checksum()
    other = replace(NOW, program="0" * 64)
    assert not run.is_done("read", other)
    place.write_text(json.dumps(facts | {"depends_on": asdict(other)}), "utf-8")
    assert run.is_done("read", other)
    said = "another version of this program did the step read. Do it again"
    with pytest.raises(StepError, match=said):
        run.finished("read")
    place.write_text("{}", "utf-8")
    assert not run.is_done("read", NOW)
    with pytest.raises(StepError, match=said):
        run.finished("read")
    del facts["files"]
    place.write_text(json.dumps(facts), "utf-8")
    assert not run.is_done("read", NOW)


def test_program_files(tmp_path: Path) -> None:
    """Each file that can change a result counts, by its name and its content."""
    copy = tmp_path / "varidex"
    shutil.copytree(program.PACKAGE, copy)
    before = program.checksum(copy)
    assert before == program.checksum()
    for quiet in ("page/texts.toml", "page/new.py", "cli.py", "explain.py", "a.pyc"):
        with (copy / quiet).open("a", encoding="utf-8") as file:
            file.write("# made up\n")
        assert program.checksum(copy) == before, quiet
    seen = {before}
    for loud in ("judge.py", "rules/quality.toml", "rules/criteria.py", "new.py"):
        with (copy / loud).open("a", encoding="utf-8") as file:
            file.write("# made up\n")
        seen.add(program.checksum(copy))
    (copy / "new.py").rename(copy / "newer.py")
    seen.add(program.checksum(copy))
    assert len(seen) == 6


def test_no_result_comes_from_a_file_that_does_not_count() -> None:
    """No file that counts imports one that only shows a result."""
    shows = {Path(name).stem for name in program.SHOWS}
    assert all((program.PACKAGE / name).exists() for name in program.SHOWS)
    counted = [path for path in program.files() if path.suffix == ".py"]
    assert len(counted) > 30
    for path in counted:
        words = set()
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            if isinstance(node, ast.ImportFrom):
                words |= {*(node.module or "").split(".")}
                words |= {alias.name for alias in node.names}
            elif isinstance(node, ast.Import):
                words |= {part for name in node.names for part in name.name.split(".")}
        assert not words & shows, path.name


@pytest.fixture
def whole(whole_rig: Config) -> RunFolder:
    """Return a finished run of the made-up person, for one test alone."""
    made = RunFolder(whole_rig.results_folder, "lost-files")
    for step in STEPS:
        shutil.rmtree(made.folder / step, ignore_errors=True)
    reader.read_genome(whole_rig, made)
    annotate.annotate_genome(whole_rig, made)
    judge.judge_genome(whole_rig, made)
    return made


def test_a_lost_chromosome_is_never_silent(whole_rig: Config, whole: RunFolder) -> None:
    """The page and `explain` refuse the run, and the step runs again."""
    words = texts.load()
    results = whole_rig.results_folder
    assert open_run(results, whole.folder.name, words).name == whole.folder.name
    lost = whole.folder / "rules" / "verdicts" / "chrom=chr21"
    shutil.rmtree(lost)
    for look in (
        lambda: open_run(results, whole.folder.name, words),
        lambda: explain.explain(whole, "chr22-1-A-G"),
    ):
        with pytest.raises(StepError, match=r"step rules .*: verdicts/chrom=chr21/"):
            look()
    assert judge.judge_genome(whole_rig, whole)
    assert (lost / "part.parquet").is_file()
    assert not judge.judge_genome(whole_rig, whole)


@pytest.mark.parametrize(
    ("step", "table"), [("read", "coverage"), ("annotate", "evidence")]
)
def test_rules_need_each_file_of_the_steps_before(
    whole_rig: Config, whole: RunFolder, step: str, table: str
) -> None:
    """A lost chromosome of an earlier step stops `rules`, and it has its name."""
    shutil.rmtree(whole.folder / step / table / "chrom=chr21")
    with pytest.raises(StepError, match=f"step {step} .*: {table}/chrom=chr21/"):
        judge.judge_genome(whole_rig, whole)
