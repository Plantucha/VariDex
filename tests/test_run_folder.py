# SPDX-License-Identifier: Apache-2.0
"""The run folder: its privacy, its reuse, and its state after an error."""

import dataclasses
import json
import os
import subprocess
from pathlib import Path

import duckdb
import pytest

from varidex import run_folder, step_files
from varidex.run_folder import Fingerprint, RunFolder, RunFolderError

NOW = Fingerprint({"genome": "a1"}, {"bcftools": "1.25"}, {"clinvar": "1"}, "3")


def write_table(path: Path, rows: int) -> None:
    """Write a small table."""
    with duckdb.connect() as connection:
        connection.table_function("range", [rows]).write_parquet(str(path))


@pytest.fixture
def results(tmp_path: Path) -> Path:
    """Return a private results folder."""
    folder = tmp_path / "results"
    folder.mkdir(mode=0o700)
    return folder


def write(run: RunFolder, rows: int = 3, now: Fingerprint = NOW) -> None:
    """Do one complete step."""
    with run.write_step("read", now) as step:
        write_table(step.part("chr21", "changes"), rows)
        write_table(step.part("chrX", "changes"), 1)


def test_step(results: Path) -> None:
    """The layout, the facts and the modes are as planned."""
    old = os.umask(0)
    try:
        run = RunFolder(results, "run-1")
        write(run)
    finally:
        os.umask(old)
    part = results / "run-1" / "read" / "changes" / "chrom=chr21" / "part.parquet"
    assert part.is_file()
    facts = run.step_facts("read")
    assert facts is not None
    assert facts["rows"] == {"changes/chr21": 3, "changes/chrX": 1}
    assert facts["rows_total"] == 4
    assert facts["depends_on"] == dataclasses.asdict(NOW)
    assert facts["seconds"] >= 0
    assert facts["peak_memory_mb"]["this_program"] > 1
    for path in (results / "run-1").rglob("*"):
        assert path.stat().st_mode & 0o777 == (0o700 if path.is_dir() else 0o600)
    assert (results / "run-1").stat().st_mode & 0o777 == 0o700
    assert sorted(path.name for path in (results / "run-1").iterdir()) == ["read"]


@pytest.mark.parametrize(
    "other",
    [
        dataclasses.replace(NOW, inputs={"genome": "a2"}),
        dataclasses.replace(NOW, tools={"bcftools": "1.26"}),
        dataclasses.replace(NOW, databases={"clinvar": "2"}),
        dataclasses.replace(NOW, rules_version=None),
    ],
)
def test_reuse(results: Path, other: Fingerprint) -> None:
    """A step is done for the same facts only. A change of each one starts it again."""
    run = RunFolder(results, "run-1")
    assert not run.is_done("read", NOW)
    write(run)
    assert RunFolder(results, "run-1").is_done("read", NOW)
    assert not run.is_done("read", other)


def test_error_keeps_the_old_result(results: Path) -> None:
    """A step that stops leaves no new result and does not harm the old one."""
    run = RunFolder(results, "run-1")
    with (  # noqa: PT012
        pytest.raises(ValueError, match="stop"),
        run.write_step("read", NOW) as step,
    ):
        write_table(step.part("chr21", "changes"), 9)
        raise ValueError("stop")
    assert run.step_facts("read") is None
    assert list(run.folder.iterdir()) == []
    write(run)
    with (  # noqa: PT012
        pytest.raises(ValueError, match="stop"),
        run.write_step("read", NOW) as step,
    ):
        write_table(step.part("chr21", "changes"), 9)
        raise ValueError("stop")
    facts = run.step_facts("read")
    assert facts is not None
    assert facts["rows"]["changes/chr21"] == 3
    write(run, rows=5)
    facts = run.step_facts("read")
    assert facts is not None
    assert facts["rows"]["changes/chr21"] == 5


def test_failed_swap_keeps_the_old_result(
    results: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the new folder does not get its name, the old one comes back."""
    run = RunFolder(results, "run-1")
    write(run)
    rename = Path.rename

    def fail(self: Path, target: Path) -> Path:
        if ".new-" in self.name:
            raise OSError("no rename")
        return rename(self, target)

    monkeypatch.setattr(Path, "rename", fail)
    with pytest.raises(OSError, match="no rename"):
        write(run, rows=5)
    facts = run.step_facts("read")
    assert facts is not None
    assert facts["rows"]["changes/chr21"] == 3
    assert [path.name for path in run.folder.iterdir()] == ["read"]


def test_killed_run(results: Path) -> None:
    """The next run removes the leftovers of a dead one, and of no living one."""
    run = RunFolder(results, "run-1")
    write(run)
    child = subprocess.Popen(["true"])
    child.wait()
    (run.folder / "read").rename(run.folder / f".read.old-{child.pid}")
    (run.folder / f".read.new-{child.pid}").mkdir()
    other = run.folder / f".read.x.old-{child.pid}"
    other.mkdir()
    living = run.folder / f".read.new-{os.getppid()}"
    living.mkdir()
    with pytest.raises(ValueError, match="stop"), run.write_step("read", NOW):
        raise ValueError("stop")
    assert run.is_done("read", NOW)
    assert {path.name for path in run.folder.iterdir()} == {
        "read",
        living.name,
        other.name,
    }


def test_wrong_step(results: Path) -> None:
    """No table, a link, an unsafe name and a broken step.json are no result."""
    run = RunFolder(results, "run-1")
    with (
        pytest.raises(RunFolderError, match="no table"),
        run.write_step("read", NOW) as step,
    ):
        step.part("chr21", "changes")
    with (  # noqa: PT012
        pytest.raises(RunFolderError, match="link"),
        run.write_step("read", NOW) as step,
    ):
        write_table(step.part("chr21", "changes"), 1)
        (step.folder / "link").symlink_to(results)
    with pytest.raises(RunFolderError, match="chromosome"):
        run_folder.StepWriter(results).part("../x", "changes")
    for name in ("../x", "", ".hidden", "a/b"):
        with pytest.raises(RunFolderError, match="not allowed"):
            RunFolder(results, name)
    write(run)
    facts = run.folder / "read" / "step.json"
    for text in ("{", "[1]"):
        facts.write_text(text, encoding="utf-8")
        assert not run.is_done("read", NOW)


def test_results_folder(
    results: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No run uses a folder that others can read, in git, absent or of another owner."""
    assert run_folder.check_results_folder(results) == results.resolve()
    with pytest.raises(RunFolderError, match="does not exist"):
        RunFolder(tmp_path / "none", "run-1")
    for mode in (0o750, 0o701, 0o755):
        results.chmod(mode)
        with pytest.raises(RunFolderError, match="mode 700"):
            RunFolder(results, "run-1")
    results.chmod(0o700)
    with monkeypatch.context() as patch:
        patch.setattr(os, "geteuid", lambda: -1)
        with pytest.raises(RunFolderError, match="another owner"):
            RunFolder(results, "run-1")
    (tmp_path / ".git").mkdir()
    with pytest.raises(RunFolderError, match="git"):
        RunFolder(results, "run-1")


def test_checksum(tmp_path: Path) -> None:
    """The checksum is the one of sha256sum."""
    path = tmp_path / "file"
    path.write_bytes(b"made up" * 400_000)
    done = subprocess.run(
        ["sha256sum", str(path)], capture_output=True, text=True, check=True
    )
    assert step_files.checksum(path) == done.stdout.split()[0]
    assert json.dumps(dataclasses.asdict(NOW))
