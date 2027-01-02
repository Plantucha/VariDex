# SPDX-License-Identifier: Apache-2.0
"""The number of jobs: each limit counts, and the program prints the reason."""

from pathlib import Path
from types import ModuleType

import pytest

from varidex import annotate, judge, reader, workers


@pytest.mark.parametrize(
    ("cores", "load", "free", "job", "config", "limit", "right", "word"),
    [
        (16, 0.0, 100.0, 1.0, 4, 64.0, 4, "workers in the config"),
        (8, 5.5, 100.0, 1.0, 9, 64.0, 2, "free cores"),
        (16, 0.0, 12.0, 2.0, 9, 64.0, 3, "free memory"),
        (16, 0.0, 100.0, 2.0, 9, 8.0, 4, "memory limit in the config"),
        (8, 20.0, 100.0, 1.0, 9, 64.0, 1, "free cores"),
        (8, 0.0, 3.0, 1.0, 9, 64.0, 1, "free memory"),
    ],
)
def test_plan(
    capsys: pytest.CaptureFixture[str],
    cores: int,
    load: float,
    free: float,
    job: float,
    config: int,
    limit: float,
    right: int,
    word: str,
) -> None:
    """The smallest limit wins, and the lowest number is 1."""
    machine = workers.Machine(cores, load, free)
    found = workers.plan(job, 1, config, limit, machine)
    assert found.workers == right
    assert f"set by {word} (" in found.reason
    assert capsys.readouterr().out == found.reason + "\n"


CORES = (4, 8, 24, 64)


@pytest.mark.parametrize(
    ("step", "limit", "free", "right"),
    [
        # 3.5 GB and 4 threads for one job.
        (annotate, 8.0, 8, (1, 1, 1, 1)),
        (annotate, 8.0, 16, (1, 2, 2, 2)),
        (annotate, 8.0, 59, (1, 2, 2, 2)),
        (annotate, 8.0, 256, (1, 2, 2, 2)),
        (annotate, 256.0, 59, (1, 2, 6, 15)),
        (annotate, 256.0, 256, (1, 2, 6, 16)),
        # 0.9 GB and 2 threads.
        (reader, 8.0, 8, (2, 2, 2, 2)),
        (reader, 8.0, 16, (2, 4, 8, 8)),
        (reader, 8.0, 59, (2, 4, 8, 8)),
        (reader, 8.0, 256, (2, 4, 8, 8)),
        (reader, 256.0, 16, (2, 4, 11, 11)),
        (reader, 256.0, 256, (2, 4, 12, 32)),
        # 2 GB and 2 threads.
        (judge, 8.0, 8, (1, 1, 1, 1)),
        (judge, 8.0, 16, (2, 4, 4, 4)),
        (judge, 8.0, 59, (2, 4, 4, 4)),
        (judge, 8.0, 256, (2, 4, 4, 4)),
        (judge, 256.0, 59, (2, 4, 12, 26)),
        (judge, 256.0, 256, (2, 4, 12, 32)),
    ],
)
def test_computers(
    step: ModuleType, limit: float, free: int, right: tuple[int, ...]
) -> None:
    """A larger computer runs more jobs, and the config limits each step."""
    found = tuple(
        workers.plan(
            step.JOB_GB,
            step.THREADS,
            99,
            limit,
            workers.Machine(cores, 0.0, float(free)),
        ).workers
        for cores in CORES
    )
    assert found == right


def test_job_without_a_core() -> None:
    """A job uses one core or more."""
    with pytest.raises(ValueError, match="1 or more"):
        workers.plan(1.0, 0, 1, 8.0)


@pytest.mark.parametrize("job", [0.0, -1.0, float("nan")])
def test_job_without_a_need(job: float) -> None:
    """A need that is not above 0 is an error and not a default."""
    with pytest.raises(ValueError, match="above 0"):
        workers.plan(job, 1, 1, 8.0)


def test_this_machine(tmp_path: Path) -> None:
    """The state is read, and an absent memory count is an error."""
    assert workers.plan(0.001, 1, 1, 8.0).workers == 1
    path = tmp_path / "meminfo"
    path.write_text("MemTotal: 9 kB\nMemAvailable: 3145728 kB\n", encoding="ascii")
    assert workers.read_machine(path).free_gb == 3.0
    path.write_text("MemTotal: 9 kB\n", encoding="ascii")
    with pytest.raises(OSError, match="absent"):
        workers.read_machine(path)


def test_largest_first() -> None:
    """The largest chromosome comes first, and the order is always the same."""
    sizes = {"chr2": 5, "chrX": 9, "chr1": 5}
    assert workers.largest_first(sizes) == ["chrX", "chr1", "chr2"]
