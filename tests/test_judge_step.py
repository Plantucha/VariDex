# SPDX-License-Identifier: Apache-2.0
"""The step `rules` keeps its work private, and it writes down what it depends on."""

import json
import shutil
from collections.abc import Callable
from concurrent.futures import Future
from multiprocessing.context import BaseContext
from pathlib import Path
from typing import ClassVar, Self

import duckdb
import pytest

from run_list import write_list
from varidex import (
    __version__,
    annotate,
    databases,
    judge,
    judge_sql,
    reader,
    setup_check,
)
from varidex.config import Config
from varidex.rules import gene_overrides, rulebook
from varidex.run_folder import RunFolder

Work = Callable[[judge.Job], dict[str, object]]
SEEN: dict[str, object] = {"classes": {"benign": 1}}


class Pool:
    """Stands in the place of the processes and keeps what each one gets."""

    made: ClassVar[list["Pool"]] = []
    stops = False
    cancelled = False

    def __init__(self, workers: int, mp_context: BaseContext) -> None:
        """Keep the plan."""
        self.workers, self.start = workers, mp_context.get_start_method()
        self.jobs: list[judge.Job] = []
        self.rights: list[int] = []
        Pool.made.append(self)

    def __enter__(self) -> Self:
        """Return the pool."""
        return self

    def __exit__(self, *_: object) -> None:
        """Do nothing: no process is open."""

    def submit(self, work: Work, job: judge.Job) -> "Future[dict[str, object]]":
        """Keep the job. Write two small tables in its place."""
        assert work is judge.make_chromosome
        self.jobs.append(job)
        self.rights.append(job.work.parent.stat().st_mode & 0o077)
        for part in job.parts.values():
            duckdb.values([1]).write_parquet(str(part))
        answer: Future[dict[str, object]] = Future()
        if self.stops:
            answer.set_exception(judge.JudgeError("made up"))
        else:
            answer.set_result(SEEN)
        return answer

    def shutdown(self, *, cancel_futures: bool) -> None:
        """Keep what happens with the jobs that wait."""
        self.cancelled = cancel_futures


@pytest.fixture
def pool(monkeypatch: pytest.MonkeyPatch) -> list[Pool]:
    """Start no process in this test."""
    monkeypatch.setattr(Pool, "made", [])
    monkeypatch.setattr(judge, "ProcessPoolExecutor", Pool)
    return Pool.made


@pytest.fixture
def again(whole_rig: Config, done: RunFolder, tmp_path: Path) -> RunFolder:
    """Return a run of its own with the first two steps."""
    run = RunFolder(whole_rig.results_folder, f"step-{tmp_path.name}")
    for step in ("read", "annotate"):
        shutil.copytree(done.folder / step, run.folder / step)
    return run


def test_step(whole_rig: Config, again: RunFolder, pool: list[Pool]) -> None:
    """The work folder stays in the private run, and `step.json` names each input."""
    assert judge.judge_genome(whole_rig, again)
    (one,) = pool
    assert one.start == "spawn"
    for job, others in zip(one.jobs, one.rights, strict=True):
        assert job.work.is_relative_to(again.folder)
        assert job.work.name.startswith(".work-")
        assert others == 0
    assert not list(again.folder.rglob(".work-*"))
    facts = again.step_facts(judge.STEP)
    assert facts
    assert facts["jobs"]["number"] == one.workers
    assert facts["jobs"]["reason"]
    assert facts["facts"]["counts"]["by_chromosome"] == {
        job.chrom: SEEN for job in one.jobs
    }
    needs = facts["depends_on"]
    assert needs["tools"] == {
        "varidex": __version__,
        "duckdb": setup_check.DUCKDB_VERSION,
    }
    assert needs["databases"] == databases.find(whole_rig, judge.SOURCES).versions
    given = {f"{name}/{job.chrom}" for job in one.jobs for name in judge.GIVEN}
    files = {path.name for path in gene_overrides.files()}
    assert set(needs["inputs"]) == given | files
    assert needs["rules_version"].endswith(rulebook.load().checksum)
    assert not judge.judge_genome(whole_rig, again)


def test_a_fault_stops_the_rest(
    whole_rig: Config,
    again: RunFolder,
    pool: list[Pool],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """After one fault no job that waits starts, and the step is not done."""
    monkeypatch.setattr(Pool, "stops", True)
    with pytest.raises(judge.JudgeError, match=r"^made up$"):
        judge.judge_genome(whole_rig, again)
    assert pool[0].cancelled is True
    assert again.step_facts(judge.STEP) is None


@pytest.mark.parametrize("fault", range(len(judge_sql.CHECKED) + 1))
def test_counts(
    fault: int,
    whole_rig: Config,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two counts that are not equal stop the step, and only the file tells them."""
    found = databases.find(whole_rig, judge.SOURCES)
    job = judge.Job("chr21", {}, found, {}, tmp_path, blind=False)
    wanted = [11, 22, 33, 44]
    counted = [n + (place >= fault) for place, n in enumerate(wanted)]
    numbers = [n for pair in zip(wanted, counted, strict=True) for n in pair]

    def ask(
        connection: duckdb.DuckDBPyConnection, _question: str, _values: object
    ) -> None:
        connection.execute("SELECT " + ", ".join("?" * len(numbers)), numbers)

    monkeypatch.setattr(annotate, "ask", ask)
    with duckdb.connect() as connection:
        connection.execute(
            "CREATE TABLE verdicts AS SELECT unnest(['benign', 'benign', NULL])"
            " AS class, unnest([true, false, NULL]) AS far_from_fastvep"
        )
        if fault == len(wanted):
            assert judge._check(connection, job, {}) == {
                "changes": 11,
                "cases": 22,
                "classes": {"benign": 2, None: 1},
                "far_from_fastvep": 1,
            }
            return
        names = judge_sql.CHECKED[fault:]
        with pytest.raises(judge.JudgeError) as error:
            judge._check(connection, job, {})
    assert str(error.value) == f"chr21: not equal: {'; '.join(names)}"
    pairs = list(zip(wanted, counted, strict=True))[fault:]
    assert error.value.numbers == {"chr21": dict(zip(names, pairs, strict=True))}


def test_lost_tables_have_a_comma(whole_rig: Config, again: RunFolder) -> None:
    """Each table that a step lost has its name in the text."""
    for name in ("effects", "clinvar"):
        (again.folder / annotate.STEP / name / "chrom=chr21" / "part.parquet").unlink()
    write_list(again.folder / annotate.STEP)
    with pytest.raises(judge.JudgeError, match=r"its table effects, reports$"):
        judge.judge_genome(whole_rig, again)


def test_memory_and_work(
    whole_rig: Config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DuckDB keeps its limit, and its files stay in the work folder."""
    asked = "SELECT current_setting('temp_directory'), current_setting('threads')"
    limit = "SELECT current_setting('memory_limit')"

    def look(connection: duckdb.DuckDBPyConnection, _: judge.Job) -> dict[str, object]:
        ((place, threads),) = connection.execute(asked).fetchall()
        ((memory,),) = connection.execute(limit).fetchall()
        return {"place": place, "threads": threads, "memory": memory}

    monkeypatch.setattr(judge, "make_tables", look)
    found = databases.find(whole_rig, judge.SOURCES)
    seen = judge.make_chromosome(
        judge.Job("chr21", {}, found, {}, tmp_path, blind=False)
    )
    with duckdb.connect(config=reader.settings(judge.TABLE_MB, 1, tmp_path)) as same:
        ((memory,),) = same.execute(limit).fetchall()
    wanted = {"place": str(tmp_path), "threads": judge.THREADS, "memory": memory}
    assert seen == wanted


def test_two_other_databases(
    whole_rig: Config, again: RunFolder, pool: list[Pool]
) -> None:
    """Each database that changed has its name in the text."""
    path = again.folder / annotate.STEP / "step.json"
    facts = json.loads(path.read_text("utf-8"))
    for name in ("clinvar", "revel"):
        facts["depends_on"]["databases"][name] = "made up"
    path.write_text(json.dumps(facts), "utf-8")
    with pytest.raises(
        judge.JudgeError, match=r"used another (clinvar, revel|revel, clinvar)$"
    ):
        judge.judge_genome(whole_rig, again)
    assert not pool
