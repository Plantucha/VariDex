# SPDX-License-Identifier: Apache-2.0
"""Each tool as a program: a fault gives its exit code to the shell or to CI."""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
# The words of a call that fails, the exit code, and a pattern of the text. The word
# "gone" stands for a path that is not there, and "empty" for a file with no text.
BUILD = ["--input", "gone", "--version", "1", "--out", "gone"]
CALLS: dict[str, tuple[list[str], int, str]] = {
    "advisories": (["locks"], 2, "COULD NOT LOOK: GitHub refused "),
    "offline": (["inside"], 2, "COULD NOT LOOK: "),
    "age_check": (["gone", "gone"], 2, "CANNOT TELL: "),
    "annotation_db": (
        ["revel", *BUILD, "--sums", "gone", "--work", "gone", "--fastvep", "gone"],
        1,
        "revel: ",
    ),
    "build_db": (["regions", *BUILD], 1, "regions: "),
    "checks": (["coverage"], 1, "RED coverage: "),
    "build_package": (["gone"], 2, "error: the folder "),
    "clinvar_protein": (
        [
            word
            for name in ("clinvar", "genes", "reference", "fastvep", "work", "out")
            for word in (f"--{name}", "gone")
        ],
        1,
        "clinvar-protein: ",
    ),
    "database_folder": (["gone"], 1, "gone: no SOURCE.json"),
    "genome_guard": (["message", "gone"], 2, "COULD NOT LOOK"),
    "get_db": (["--out", "gone", "clinvar"], 2, "clinvar: STOPPED: "),
    "gnomad_db": (["finish", "--out", "gone"], 1, "gnomad: "),
    "guideline_check": (["empty"], 1, " quotes, "),
    "land": (["1"], 2, "COULD NOT LOOK: GitHub refused "),
    "made_up_setup": (
        ["--seed", "1", "--out", "empty/new", "--bcftools", "gone"],
        1,
        "NotADirectoryError",
    ),
    "make_person": (["--seed", "1", "--out", "empty"], 1, "File exists: 'empty'"),
    "message_check": (["commits"], 2, "no pull request started this run"),
    "mutation": (["all", "--part", "2/1"], 2, "2/1 is no part: "),
    "panel_check": (["--config", "gone", "--out", "new"], 2, "could not look: "),
    "private_compare": (
        ["counts", "--run", "gone", "--expected", "gone"],
        2,
        "not compared: the folder of the run does not exist",
    ),
    "reader_accept": (["1", "a" * 40], 2, "COULD NOT LOOK: GitHub refused "),
    "rig_check": (
        ["--config", "gone", "--public", "gone", "--out", "gone"],
        2,
        "a test could not look: |the working tree has changes: ",
    ),
    "walk": (
        [
            *("--clone", "gone", "--state", "empty/new", "--config", "gone"),
            *("--public", "gone", "--tell", "gone"),
        ],
        1,
        "NotADirectoryError",
    ),
}


def _start(words: list[str], folder: Path) -> tuple[int, str]:
    """Run Python in a folder with one empty file. No tool sees GitHub."""
    (folder / "empty").touch()
    gh = folder / "bin" / "gh"
    gh.parent.mkdir()
    gh.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    gh.chmod(0o755)
    done = subprocess.run(
        [sys.executable, *words],
        cwd=folder,
        env={
            **os.environ,
            "COVERAGE_FILE": "gone",
            "GITHUB_EVENT_PATH": "gone",
            "PATH": f"{gh.parent}{os.pathsep}{os.environ['PATH']}",
            "PYTHONPATH": str(ROOT / "src"),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    return done.returncode, done.stdout + done.stderr


def test_list() -> None:
    """Each tool that is a program has a call here."""
    programs = {
        path.stem
        for path in (ROOT / "tools").glob("*.py")
        if '\nif __name__ == "__main__":\n' in path.read_text(encoding="utf-8")
    }
    assert programs == set(CALLS)


@pytest.mark.parametrize("name", list(CALLS))
def test_fault(name: str, tmp_path: Path) -> None:
    """A tool that cannot do its work says so, and its exit code is not zero."""
    words, code, text = CALLS[name]
    got = _start([str(ROOT / "tools" / f"{name}.py"), *words], tmp_path)
    assert got[0] == code, got[1]
    assert re.search(text, got[1])
    assert "usage: " not in got[1]
