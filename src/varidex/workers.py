# SPDX-License-Identifier: Apache-2.0
"""Decide how many jobs run at the same time. One job is one chromosome."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

RESERVED_GB = 6.0
KIB_IN_GB = 1024 * 1024


@dataclass(frozen=True)
class Machine:
    """What the computer has free now."""

    cores: int
    load: float
    free_gb: float


@dataclass(frozen=True)
class Plan:
    """The number of jobs at the same time, and why."""

    workers: int
    reason: str

    def facts(self) -> dict[str, int | str]:
        """Return what `step.json` keeps of the plan."""
        return {"number": self.workers, "reason": self.reason}


def read_machine(meminfo: Path = Path("/proc/meminfo")) -> Machine:
    """Read cores, load and free memory.

    Args:
        meminfo: File of the Linux kernel with the memory counts.

    Returns:
        The state of the computer.

    Raises:
        OSError: The memory count is absent. No default stands in for it.
    """
    for line in meminfo.read_text(encoding="ascii").splitlines():
        name, _, value = line.partition(":")
        if name == "MemAvailable":
            free_gb = int(value.split()[0]) / KIB_IN_GB
            return Machine(os.process_cpu_count() or 1, os.getloadavg()[0], free_gb)
    raise OSError("the count of free memory is absent")


def plan(
    job_gb: float,
    threads: int,
    config_workers: int,
    memory_limit_gb: float,
    machine: Machine | None = None,
) -> Plan:
    """Plan the number of jobs and print the reason.

    The number is the smallest of the jobs that fit on the free cores, the jobs that
    fit into the free memory minus 6 GB, and the limits of the config. It is at least 1.

    Args:
        job_gb: Memory that one job needs.
        threads: Cores that one job uses at the same time.
        config_workers: The key `workers` of the config.
        memory_limit_gb: The key `memory_limit_gb`, for all jobs together.
        machine: State of the computer. None reads it now.

    Returns:
        The plan.

    Raises:
        ValueError: A need of one job is not above 0.
    """
    if not job_gb > 0:
        raise ValueError("job_gb must be above 0")
    if threads < 1:
        raise ValueError("threads must be 1 or more")
    now = machine or read_machine()
    limits = {
        "free cores": int((now.cores - now.load) // threads),
        "free memory": int((now.free_gb - RESERVED_GB) // job_gb),
        "workers in the config": config_workers,
        "memory limit in the config": int(memory_limit_gb // job_gb),
    }
    name = min(limits, key=lambda key: limits[key])
    workers = max(1, limits[name])
    counts = ", ".join(f"{key} {value}" for key, value in limits.items())
    floor = "; 1 is the lowest number" if limits[name] < 1 else ""
    jobs = f"{workers} jobs at a time, {threads} threads each"
    reason = f"{jobs}, set by {name} ({counts}){floor}"
    print(reason)  # noqa: T201 - the person sees how many jobs start
    return Plan(workers, reason)


def largest_first(sizes: Mapping[str, int]) -> list[str]:
    """Return the chromosomes, largest first. Equal sizes keep the name order."""
    return sorted(sizes, key=lambda name: (-sizes[name], name))
