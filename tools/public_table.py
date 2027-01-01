# SPDX-License-Identifier: Apache-2.0
"""Read a public file as a table, and write a table that was checked.

Columns are found by their name and never by their place. So a new release that moves or
drops a column stops the build, and does not put another value into a rule.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
from collections.abc import Collection
from pathlib import Path

import duckdb

from database_folder import BuildError, known_checksum

BLOCK = 1 << 22
HEAD_LINES = 10_000


def fetch(source: Path, sums: Path, work: Path) -> tuple[Path, str]:
    """Copy a public file into the work folder and return the copy and its checksum.

    The file is read once. So the checksum belongs to the bytes that are used.

    Raises:
        BuildError: The list does not name the file, or it gives another checksum.
    """
    wanted = known_checksum(sums, source)
    digest, copy = hashlib.sha256(), work / source.name
    with source.open("rb") as file, copy.open("wb") as out:
        while block := file.read(BLOCK):
            digest.update(block)
            out.write(block)
    if digest.hexdigest() != wanted:
        raise BuildError(f"{source.name} is not the public file: another checksum")
    return copy, wanted


def is_packed(path: Path) -> bool:
    """Say if the file is packed with gzip. Its name does not always tell."""
    with path.open("rb") as file:
        return file.read(2) == b"\x1f\x8b"


def head(path: Path, start: str) -> list[str]:
    """Return the lines of the file up to the first one that begins with `start`.

    Raises:
        BuildError: No such line is near the start of the file.
    """
    lines: list[str] = []
    opened = (
        gzip.open(path, "rt", encoding="utf-8")
        if is_packed(path)
        else path.open(encoding="utf-8")
    )
    with opened as file:
        for line in file:
            lines.append(line.rstrip("\r\n"))
            if line.startswith(start):
                return lines
            if len(lines) == HEAD_LINES:
                break
    raise BuildError(f"{path.name} has no line that starts with {start!r}")


def open_table(
    connection: duckdb.DuckDBPyConnection,
    path: Path,
    start: str,
    wanted: Collection[str],
    sep: str = "\t",
    quote: str = "",
    absent: str = "",
) -> duckdb.DuckDBPyRelation:
    """Return the rows of a public file, each value as text.

    Args:
        connection: The connection that reads the file.
        path: The file, packed or not.
        start: How the line with the names of the columns begins.
        wanted: Columns that must be there.
        sep: The letter between two values.
        quote: The letter around a value that holds `sep`, if the file uses one.
        absent: The text that stands for "no value".

    Returns:
        All columns of the file, with the names that the file gives them.

    Raises:
        BuildError: A wanted column is absent, or a name is there twice.
    """
    lines = head(path, start)
    names = next(csv.reader([lines[-1].removeprefix("#")], delimiter=sep))
    if lost := [name for name in wanted if names.count(name) != 1]:
        raise BuildError(f"{path.name} has not one column {', '.join(lost)}")
    return connection.read_csv(
        str(path),
        header=False,
        skiprows=len(lines),
        sep=sep,
        quotechar=quote,
        escapechar=quote,
        na_values=absent,
        compression="gzip" if is_packed(path) else "none",
        columns=dict.fromkeys(names, "TEXT"),
        auto_detect=False,
    )


def write_table(
    connection: duckdb.DuckDBPyConnection, rows: duckdb.DuckDBPyRelation, target: Path
) -> duckdb.DuckDBPyRelation:
    """Write the rows as Parquet and return the table in the file."""
    rows.create_view("written", replace=True)
    connection.execute(
        "COPY written TO $path (FORMAT parquet, COMPRESSION zstd, PARQUET_VERSION v2)",
        {"path": str(target)},
    )
    return connection.read_parquet(str(target))


def count(rows: duckdb.DuckDBPyRelation) -> int:
    """Return the number of rows."""
    return int(rows.aggregate("count(*)").fetchall()[0][0])


def check_key(
    table: duckdb.DuckDBPyRelation, key: str, maybe_null: str = "NULL"
) -> None:
    """Check that each row has its own complete key.

    Args:
        table: The table.
        key: The columns of the key, with a comma between them.
        maybe_null: SQL condition for rows that may have a key with a hole.

    Raises:
        BuildError: A part of a key is absent, or two rows have one key.
    """
    holes = " OR ".join(f"{name} IS NULL" for name in key.split(", "))
    if wrong := count(table.filter(f"({holes}) AND ({maybe_null}) IS NOT TRUE")):
        raise BuildError(f"{wrong} rows have no complete key: {key}")
    if twice := count(table.aggregate(f"{key}, count(*) AS n", key).filter("n > 1")):
        raise BuildError(f"{twice} keys are there twice: {key}")


def check_sites(
    table: duckdb.DuckDBPyRelation,
    key: str,
    chromosomes: Collection[str],
    maybe_null: str = "NULL",
) -> None:
    """Check a table with places: each chromosome is there, and each key is single.

    One chromosome at a time, because the largest table does not fit in memory.

    Raises:
        BuildError: A chromosome has no row, or a key is wrong.
    """
    found = {name for (name,) in table.aggregate("chrom", "chrom").fetchall()}
    if lost := [name for name in chromosomes if name not in found]:
        raise BuildError(f"no row for {', '.join(lost)}")
    if found & {None, ""}:
        raise BuildError("a row has no chromosome")
    for name in sorted(found):
        check_key(table.filter(f"chrom = '{name}'"), key, maybe_null)
