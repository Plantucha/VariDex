# SPDX-License-Identifier: Apache-2.0
"""Do the complete run on the made-up person twice and compare each byte.

Each run is a program of its own with another hash seed, so that an order that depends
on the program start shows up.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEED = 20270101
NOT_BUILT = 2
# The steps that are built. `varidex run` takes their place when all of them are.
STEPS = ("read", "annotate", "rules")
NOT_COMPARED = ("seconds", "peak_memory_mb", "jobs")


class DifferentError(Exception):
    """The two runs differ, or one of them did not work."""


def _start(command: list[str], hash_seed: str) -> subprocess.CompletedProcess[str]:
    places = os.pathsep.join((str(ROOT / "src"), str(ROOT / "tools")))
    return subprocess.run(
        [sys.executable, *command],
        env={**os.environ, "PYTHONHASHSEED": hash_seed, "PYTHONPATH": places},
        capture_output=True,
        text=True,
        check=False,
    )


def read_folder(folder: Path) -> dict[str, bytes]:
    """Return the content of each file below a folder."""
    return {
        str(path.relative_to(folder)): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def compare(first: dict[str, bytes], second: dict[str, bytes]) -> int:
    """Return the number of equal files. Raise an error when one file differs."""
    if not first:
        raise DifferentError("the run wrote no file")
    names = sorted(
        name
        for name in first.keys() | second.keys()
        if first.get(name) != second.get(name)
    )
    if names:
        raise DifferentError(f"two runs differ in {', '.join(names)}")
    return len(first)


def _without_times(name: str, data: bytes) -> bytes:
    """Take the time and the memory of the run out of the file of a step."""
    if Path(name).name != "step.json":
        return data
    facts = json.loads(data)
    for key in NOT_COMPARED:
        del facts[key]
    return json.dumps(facts).encode()


def one_run(folder: Path, hash_seed: str) -> dict[str, bytes]:
    """Make the made-up person. Run the program once."""
    out = folder / hash_seed
    tool = str(ROOT / "tools" / "made_up_setup.py")
    words = ["--seed", str(SEED), "--out", str(out)]
    for name in ("bcftools", "fastvep"):
        setting = f"VARIDEX_{name.upper()}"
        program = os.environ.get(setting, "")
        if not Path(program).is_file():
            raise DifferentError(f"set {setting} to the {name} program")
        words += [f"--{name}", program]
    done = _start([tool, *words], hash_seed)
    if done.returncode != 0:
        raise DifferentError(f"made_up_setup.py did not work: {done.stderr.strip()}")
    start = ["-m", "varidex", "--config", str(out / "config.toml")]
    for step in STEPS:
        done = _start([*start, step], hash_seed)
        if done.returncode != 0:
            raise DifferentError(f"varidex {step} did not work: {done.stderr.strip()}")
    done = _start([*start, "run"], hash_seed)
    if done.returncode != NOT_BUILT or "not built yet" not in done.stderr:
        raise DifferentError("`varidex run` is built now: use it in this check")
    # The config holds the path of its own folder.
    (out / "config.toml").unlink()
    files = read_folder(out)
    return {name: _without_times(name, data) for name, data in files.items()}


def run_twice() -> str:
    """Compare two complete runs. Return the number of things in the test."""
    with tempfile.TemporaryDirectory() as name:
        first, second = (one_run(Path(name), hash_seed) for hash_seed in ("1", "2"))
    count = compare(first, second)
    return f"{count} files of the made-up person equal; steps: {', '.join(STEPS)}"
