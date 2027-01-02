# SPDX-License-Identifier: Apache-2.0
"""The folder of one run: `<results>/<run-id>/<step>/<table>/chrom=<c>/part.parquet`.

A step writes into a temporary folder. When the step ends, `step.json` goes in and the
folder gets its real name. `step.json` lists each file of the step. So a step is done
when its `step.json` exists and the files are still the ones of the list.
"""

import json
import os
import re
import resource
import shutil
import stat
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import duckdb

from varidex import program, step_files
from varidex.places import git_tree_of

FOLDER_MODE = 0o700
FILE_MODE = 0o600
STEP_FILE = "step.json"
PART_FILE = "part.parquet"
SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
# A message names so many files at most.
NAMED = 3


class RunFolderError(Exception):
    """A folder is not safe, or a step is not correct."""


class StepError(Exception):
    """A step stops. The text can be shown, so it holds no count of the person.

    Attributes:
        numbers: The counts behind the text. They go into a private file of the run.
    """

    def __init__(self, text: str, numbers: Mapping[str, object] | None = None) -> None:
        """Keep the counts apart from the text."""
        super().__init__(text)
        self.numbers = numbers


def _write_private(path: Path, facts: Mapping[str, object]) -> None:
    """Write a file that only the owner can read."""
    path.touch(mode=FILE_MODE)
    path.chmod(FILE_MODE)
    path.write_text(json.dumps(facts, indent=2, sort_keys=True) + "\n", "utf-8")


@dataclass(frozen=True)
class Fingerprint:
    """What a step depends on. A change of one value makes the step run again.

    Attributes:
        inputs: SHA-256 of each input, by a name that names no person.
        tools: Version of each tool.
        databases: Version of each database.
        rules_version: Version of the rules file, or None for a step without rules.
        program: SHA-256 over the files of this program that can change a result.
    """

    inputs: Mapping[str, str]
    tools: Mapping[str, str]
    databases: Mapping[str, str] = field(default_factory=dict)
    rules_version: str | None = None
    program: str = field(default_factory=program.checksum)


def check_results_folder(folder: Path) -> Path:
    """Refuse a results folder that is not private.

    Args:
        folder: The key `results_folder` of the config.

    Returns:
        The folder with each link followed.

    Raises:
        RunFolderError: The folder is absent, has another owner, is open to other
            accounts, or is inside a git working tree.
    """
    place = folder.resolve()
    if not place.is_dir():
        raise RunFolderError("the results folder does not exist")
    if git_tree_of(place):
        raise RunFolderError("the results folder is inside a git working tree")
    facts = place.stat()
    if facts.st_uid != os.geteuid():
        raise RunFolderError("the results folder has another owner")
    if stat.S_IMODE(facts.st_mode) & ~FOLDER_MODE:
        raise RunFolderError("the results folder is open to others; it needs mode 700")
    return place


def _safe(name: str, what: str) -> str:
    if not SAFE_NAME.fullmatch(name):
        raise RunFolderError(f"the {what} has a character that is not allowed")
    return name


def _count_rows(folder: Path) -> dict[str, int]:
    """Count the rows of each part from the files, not from what a step says."""
    counts = {}
    with duckdb.connect() as connection:
        for part in sorted(folder.glob(f"*/chrom=*/{PART_FILE}")):
            rows = connection.execute(
                "SELECT count(*) FROM read_parquet(?)", [str(part)]
            ).fetchall()
            name = part.parent.name.removeprefix("chrom=")
            counts[f"{part.parent.parent.name}/{name}"] = int(rows[0][0])
    return counts


def _peak_memory_mb() -> dict[str, float]:
    """Return the highest memory of this program and of its largest ended child."""
    return {
        name: round(resource.getrusage(who).ru_maxrss / 1024, 1)
        for name, who in (
            ("this_program", resource.RUSAGE_SELF),
            ("largest_child", resource.RUSAGE_CHILDREN),
        )
    }


def _make_private(folder: Path) -> None:
    """Give each folder mode 700 and each file mode 600."""
    folder.chmod(FOLDER_MODE)
    for path in folder.rglob("*"):
        if path.is_symlink():
            raise RunFolderError("a step wrote a link")
        path.chmod(FOLDER_MODE if path.is_dir() else FILE_MODE)


def _settle(old: Path, target: Path) -> None:
    """Put an older result back when no new one took its place, else remove it."""
    if old.exists() and not target.exists():
        old.rename(target)
    shutil.rmtree(old, ignore_errors=True)


class StepWriter:
    """The open, temporary folder of one step."""

    def __init__(self, folder: Path) -> None:
        """Use an existing empty folder. `facts` and `jobs` go into `step.json`."""
        self.folder = folder
        self.facts: dict[str, Any] = {}
        self.jobs: dict[str, int | str] | None = None

    def part(self, chrom: str, table: str) -> Path:
        """Return the path for one chromosome of a table and make its folder."""
        place = self.folder / _safe(table, "table")
        for folder in (place, place / f"chrom={_safe(chrom, 'chromosome')}"):
            folder.mkdir(mode=FOLDER_MODE, exist_ok=True)
            place = folder
        return place / PART_FILE


class RunFolder:
    """The folder of one run inside a private results folder."""

    def __init__(self, results_folder: Path, run_id: str) -> None:
        """Check the results folder. Make the folder of the run.

        Args:
            results_folder: The key `results_folder` of the config.
            run_id: Name of the run: letters, digits, dot, dash and underscore.
        """
        results = check_results_folder(results_folder)
        self.folder = results / _safe(run_id, "run name")
        self.folder.mkdir(mode=FOLDER_MODE, exist_ok=True)
        check_results_folder(self.folder)

    def step_facts(self, step: str) -> dict[str, Any] | None:
        """Return `step.json` of a step, or None when there is none.

        It does not look at the files of the step. `finished` does that.
        """
        try:
            text = (self.folder / _safe(step, "step") / STEP_FILE).read_text("utf-8")
            facts = json.loads(text)
        except (FileNotFoundError, ValueError):
            return None
        return facts if isinstance(facts, dict) else None

    def is_done(self, step: str, now: Fingerprint) -> bool:
        """Tell if a step is done for the same facts and still has each of its files."""
        facts = self.step_facts(step)
        return (
            facts is not None
            and facts.get("depends_on") == asdict(now)
            and not self._changed(step, facts)
        )

    def _changed(self, step: str, facts: Mapping[str, Any]) -> list[str]:
        """Name each file of a step that is not as `step.json` lists it."""
        return step_files.differences(
            self.folder / step, STEP_FILE, facts.get("files", {})
        )

    def finished(self, step: str) -> dict[str, Any]:
        """Return `step.json` of a step whose result another step or a page can use.

        Raises:
            StepError: The step is not done, another program made it, or one of its
                files is absent, new or changed.
        """
        facts = self.step_facts(step)
        if facts is None:
            raise StepError(f"the step {step} is not done")
        if facts.get("depends_on", {}).get("program") != program.checksum():
            raise StepError(
                f"another version of this program did the step {step}. Do it again"
            )
        if changed := self._changed(step, facts):
            names = ", ".join(changed[:NAMED])
            more = ", and more" if len(changed) > NAMED else ""
            raise StepError(
                f"the step {step} has files that are absent, new or changed: {names}"
                f"{more}. Do the step again"
            )
        return facts

    def _clean_up(self, step: str, target: Path) -> None:
        """Remove what a dead run left behind for this step."""
        form = re.compile(rf"\.{re.escape(step)}\.(new|old)-(\d+)")
        for path in list(self.folder.iterdir()):
            hit = form.fullmatch(path.name)
            if hit and not Path(f"/proc/{hit.group(2)}").exists():
                if hit.group(1) == "old":
                    _settle(path, target)
                else:
                    shutil.rmtree(path)

    @contextmanager
    def write_step(self, step: str, now: Fingerprint) -> Iterator[StepWriter]:
        """Open a step for writing and finish it when the block ends without an error.

        After an error the temporary folder goes away and an older result stays.

        Args:
            step: Name of the step.
            now: What the step depends on.

        Yields:
            The writer that gives a path for each chromosome.

        Raises:
            RunFolderError: The step wrote no table.
        """
        target = self.folder / _safe(step, "step")
        work = self.folder / f".{step}.new-{os.getpid()}"
        old = self.folder / f".{step}.old-{os.getpid()}"
        self._clean_up(step, target)
        faults = self.folder / f"{step}.faults.json"
        faults.unlink(missing_ok=True)
        work.mkdir(mode=FOLDER_MODE)
        start = time.monotonic()
        try:
            writer = StepWriter(work)
            yield writer
            counts = _count_rows(work)
            if not counts:
                raise RunFolderError(f"the step {step} wrote no table")
            _make_private(work)
            facts = {
                "step": step,
                "depends_on": asdict(now),
                "facts": writer.facts,
                "files": step_files.make_list(work, STEP_FILE),
                "jobs": writer.jobs,
                "rows": counts,
                "rows_total": sum(counts.values()),
                "seconds": round(time.monotonic() - start, 3),
                "peak_memory_mb": _peak_memory_mb(),
            }
            text = json.dumps(facts, indent=2, sort_keys=True) + "\n"
            (work / STEP_FILE).write_text(text, "utf-8")
            (work / STEP_FILE).chmod(FILE_MODE)
            if target.exists():
                target.rename(old)
            work.rename(target)
        except StepError as error:
            if error.numbers:
                _write_private(faults, error.numbers)
            raise
        finally:
            shutil.rmtree(work, ignore_errors=True)
            _settle(old, target)
