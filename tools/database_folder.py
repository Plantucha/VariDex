# SPDX-License-Identifier: Apache-2.0
"""A database folder is complete, or it is not there.

Each database is a new folder that gets its name at the end. `SOURCE.json` in it says
which public file it comes from and how it was built. `FILES.json` lists each file with
its size and its SHA-256.

A database of an older program has no list. This writes it one time:

    python tools/database_folder.py DIR/clinvar-2027-01-01

It does not replace a list. A list that is made again can hide a changed file.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from varidex import setup_check, step_files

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
        write_list(folder)
        folder.rename(target)


def write_list(folder: Path) -> None:
    """Write `FILES.json`: the size and the SHA-256 of each file of a database.

    Raises:
        BuildError: A file of the database is a link. Its content can change elsewhere.
    """
    listed = step_files.make_list(folder, setup_check.FILES)
    if links := [name for name, facts in listed.items() if facts["bytes"] is None]:
        raise BuildError(f"a link is no file of a database: {', '.join(links)}")
    text = json.dumps(listed, indent=2, sort_keys=True) + "\n"
    (folder / setup_check.FILES).write_text(text, "utf-8")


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


def write_first_list(folder: Path) -> None:
    """Write the list of a database that has none.

    Raises:
        BuildError: The folder is no complete database, or it has a list.
    """
    if not (folder / "SOURCE.json").is_file():
        raise BuildError("no SOURCE.json")
    if (folder / setup_check.FILES).exists():
        raise BuildError(f"{setup_check.FILES} is there already")
    write_list(folder)


def main(argv: list[str] | None = None) -> int:
    """Write the list of each database that has none."""
    parser = argparse.ArgumentParser(description="List the files of a database.")
    parser.add_argument("folders", nargs="+", type=Path, metavar="DIR")
    code = 0
    for folder in parser.parse_args(argv).folders:
        try:
            write_first_list(folder)
        except (BuildError, OSError) as error:
            print(f"{folder.name}: {error}", file=sys.stderr)
            code = 1
        else:
            print(f"{folder.name}: the list is written")
    return code


if __name__ == "__main__":
    sys.exit(main())
