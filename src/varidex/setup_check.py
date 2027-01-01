# SPDX-License-Identifier: Apache-2.0
"""Look at each tool and each database before a run.

Each one is `ready`, `absent` or `wrong version`. A database folder is
`<source>-<version>` and holds `SOURCE.json`, which says how it was built.
"""

import json
import platform
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Any

from varidex.config import Config

READY = "ready"
ABSENT = "absent"
WRONG_VERSION = "wrong version"
SECONDS = 60

PYTHON_VERSION = "3.13"
DUCKDB_VERSION = "2.0.1"
HTSLIB_VERSION = "1.25"
FASTVEP_VERSION = "0.6.2"
PHARMCAT_VERSION = "3.5.1"
JAVA_OLDEST = 17

# The version is None for a source that has a date and no version number. Then one
# folder with any version is right, and two folders are an open choice.
DATABASES: dict[str, str | None] = {
    "reference-grch38": None,
    "genes-ensembl": "116",
    "genes-mane": "1.5",
    "gnomad-exomes": "4.1",
    "gnomad-exomes-an": "4.1",
    "gnomad-constraint": "4.1.1",
    "clinvar": None,
    "clinvar-protein": None,
    "revel": "1.3",
    "alphamissense": None,
    "clingen-validity": None,
    "gencc": None,
    "repeatmasker": None,
    "giab-stratifications": "3.6",
    "orphanet": None,
    "gencc-orphanet": None,
    "clinvar-submissions": None,
}
SOURCE_KEYS = ("input_file", "checksum", "command", "tool_version", "rows")


@dataclass(frozen=True)
class State:
    """What was found for one tool or database."""

    kind: str
    name: str
    word: str
    detail: str

    @property
    def ready(self) -> bool:
        """Tell if a run can use it."""
        return self.word == READY


def _compare(kind: str, name: str, found: str, wanted: str) -> State:
    """Judge a version: the wanted number, or the same number with more parts."""
    if found == wanted or found.startswith(f"{wanted}."):
        return State(kind, name, READY, found)
    return State(kind, name, WRONG_VERSION, f"found {found}, needs {wanted}")


def _first_line(command: list[str]) -> str | None:
    """Run a tool for its version and return its first line of text, or None."""
    try:
        done = subprocess.run(
            command, capture_output=True, text=True, timeout=SECONDS, check=False
        )
    except (OSError, subprocess.TimeoutExpired, UnicodeDecodeError):
        return None
    lines = (done.stdout + done.stderr).strip().splitlines()
    return lines[0] if done.returncode == 0 and lines else None


def _tool(
    name: str, path: Path, command: list[str], judge: Callable[[str], State]
) -> State:
    if not path.is_file():
        return State("tool", name, ABSENT, "no file at the path in the config")
    line = _first_line(command)
    if line is None:
        return State("tool", name, ABSENT, "the file is there but it does not run")
    return judge(line)


def _numbered(name: str, wanted: str) -> Callable[[str], State]:
    """Return a judge that takes the first version number of a line."""

    def judge(line: str) -> State:
        hit = re.search(r"\d+(?:\.\d+)+", line)
        if hit is None:
            return State("tool", name, WRONG_VERSION, "it names no version")
        return _compare("tool", name, hit.group(), wanted)

    return judge


def _java(line: str) -> State:
    hit = re.search(r'version "(\d+)', line)
    if hit is None:
        return State("tool", "java", WRONG_VERSION, "it names no version")
    if int(hit.group(1)) < JAVA_OLDEST:
        detail = f"found {hit.group(1)}, needs {JAVA_OLDEST} or newer"
        return State("tool", "java", WRONG_VERSION, detail)
    return State("tool", "java", READY, hit.group(1))


def _duckdb() -> State:
    try:
        found = metadata.version("duckdb")
    except metadata.PackageNotFoundError:
        return State("tool", "duckdb", ABSENT, "the Python package is not installed")
    return _compare("tool", "duckdb", found, DUCKDB_VERSION)


def check_tools(config: Config) -> list[State]:
    """Look at each tool."""
    tools = config.tools
    states = [
        _compare("tool", "python", platform.python_version(), PYTHON_VERSION),
        _duckdb(),
    ]
    for name, path, wanted in (
        ("bcftools", tools.bcftools, HTSLIB_VERSION),
        ("bgzip", tools.bgzip, HTSLIB_VERSION),
        ("tabix", tools.tabix, HTSLIB_VERSION),
        ("fastvep", tools.fastvep, FASTVEP_VERSION),
    ):
        judge = _numbered(name, wanted)
        states.append(_tool(name, path, [str(path), "--version"], judge))
    java = str(tools.java)
    states.append(_tool("java", tools.java, [java, "-version"], _java))
    command = [java, "-jar", str(tools.pharmcat), "--version"]
    judge = _numbered("pharmcat", PHARMCAT_VERSION)
    states.append(_tool("pharmcat", tools.pharmcat, command, judge))
    return states


def _read_source(folder: Path) -> tuple[dict[str, Any] | None, str]:
    """Read `SOURCE.json`. Return None and the reason when it is no proof."""
    try:
        found = json.loads((folder / "SOURCE.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, "no SOURCE.json"
    except (OSError, ValueError):
        return None, "SOURCE.json is not readable"
    if not isinstance(found, dict):
        return None, "SOURCE.json is not readable"
    absent = [key for key in SOURCE_KEYS if found.get(key) in (None, "")]
    if absent:
        return None, f"SOURCE.json has no {', '.join(absent)}"
    rows = found["rows"]
    if isinstance(rows, bool) or not isinstance(rows, int) or rows < 1:
        return None, "the database has no rows"
    return found, ""


def versions(folder: Path, source: str) -> list[str]:
    """Return the versions of one source. `gnomad-exomes-an-4.1` is another source."""
    if not folder.is_dir():
        return []
    longer = [name for name in DATABASES if name.startswith(f"{source}-")]
    names = sorted(entry.name for entry in folder.iterdir() if entry.is_dir())
    return [
        name.removeprefix(f"{source}-")
        for name in names
        if name.startswith(f"{source}-")
        and not any(name.startswith(f"{other}-") for other in longer)
    ]


def check_database(folder: Path, source: str, wanted: str | None) -> State:
    """Look at one database.

    Args:
        folder: The key `database_folder` of the config.
        source: Name of the source.
        wanted: The version that the program needs, or None for a dated source.

    Returns:
        The state, with the version or the reason.
    """
    found = versions(folder, source)
    if not found:
        return State("database", source, ABSENT, "no folder")
    if wanted is None and len(found) > 1:
        detail = f"found {', '.join(found)}, needs exactly one"
        return State("database", source, WRONG_VERSION, detail)
    version = wanted or found[0]
    if version not in found:
        detail = f"found {', '.join(found)}, needs {wanted}"
        return State("database", source, WRONG_VERSION, detail)
    proof, reason = _read_source(folder / f"{source}-{version}")
    if proof is None:
        return State("database", source, ABSENT, f"{version}: {reason}")
    return State("database", source, READY, f"{version}, {proof['rows']} rows")


def check(config: Config) -> list[State]:
    """Look at each tool and each database."""
    return check_tools(config) + [
        check_database(config.database_folder, source, wanted)
        for source, wanted in DATABASES.items()
    ]


def report(states: list[State]) -> str:
    """Return one line for each state and a last line with the counts."""
    lines = [f"{s.kind:<9} {s.name:<21} {s.word:<14} {s.detail}" for s in states]
    ready = sum(state.ready for state in states)
    lines.append(f"{ready} of {len(states)} ready")
    return "\n".join(lines)
