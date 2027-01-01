# SPDX-License-Identifier: Apache-2.0
"""A database folder is complete, or it is not there.

Each database is a new folder that gets its name at the end. `SOURCE.json` in it says
which public file it comes from and how it was built.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

# The guard refuses a file with the head of a VCF in one piece.
VCF_START = "##file" + "format=VCFv4.2\n"
VCF_COLUMNS = "#" + "\t".join("CHROM POS ID REF ALT QUAL FILTER INFO".split()) + "\n"


class BuildError(Exception):
    """The public file does not hold what the database needs."""


@contextmanager
def new_folder(target: Path) -> Iterator[Path]:
    """Give a folder to fill. It gets its name only when the block ends well.

    Raises:
        FileExistsError: The database is there already. It is never replaced in place.
    """
    if target.exists():
        raise FileExistsError(f"{target.name} is there already")
    with tempfile.TemporaryDirectory(prefix=".new-", dir=target.parent) as work:
        folder = Path(work) / target.name
        folder.mkdir()
        yield folder
        folder.rename(target)


def write_source(
    folder: Path,
    input_file: str | list[str],
    checksum: str | dict[str, str],
    command: str,
    tool_version: str,
    rows: int,
) -> None:
    """Write `SOURCE.json`. A database with no rows is an error.

    Raises:
        BuildError: The database has no rows.
    """
    if rows < 1:
        raise BuildError("the database has no rows")
    facts = {
        "input_file": input_file,
        "checksum": checksum,
        "command": command,
        "tool_version": tool_version,
        "rows": rows,
    }
    text = json.dumps(facts, indent=2, sort_keys=True) + "\n"
    (folder / "SOURCE.json").write_text(text, "utf-8")


def known_checksum(sums: Path, source: Path) -> str:
    """Return the checksum that the list of the public files gives for a file.

    The list names each file below its own folder, with `./` before the name.

    Raises:
        BuildError: The list does not name the file.
    """
    name = source.resolve().relative_to(sums.resolve().parent).as_posix()
    for line in sums.read_text("utf-8").splitlines():
        value, _, file = line.partition(" ")
        if file.strip().removeprefix("*").removeprefix("./") == name:
            return value
    raise BuildError(f"the list of checksums does not name {name}")


def run_tool(command: list[str | Path]) -> str:
    """Run a tool and return its text.

    Raises:
        BuildError: The tool failed. The last line of its text is in the message.
    """
    done = subprocess.run(
        [str(word) for word in command], capture_output=True, text=True, check=False
    )
    text = (done.stdout + done.stderr).strip()
    if done.returncode:
        last = text.splitlines()[-1:] or ["no text"]
        raise BuildError(f"{Path(command[0]).name} failed: {last[0]}")
    return text
