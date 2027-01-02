#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a database of the program from a public file.

    build_db.py reference --input FASTA[.gz] --index FAI --version V --out DIR
    build_db.py regions --input TAR --version V --out DIR

The result is `DIR/<source>-<V>` with `SOURCE.json`. It is never replaced in place. This
tool reads whole public files only, and it opens no connection.
"""

from __future__ import annotations

import argparse
import gzip
import re
import shutil
import sys
import tarfile
import tempfile
from collections.abc import Callable
from pathlib import Path

import duckdb

from database_folder import BuildError, new_folder, write_source
from varidex.reference import OPEN_LETTERS
from varidex.run_folder import checksum

# GIAB stratifications: our word for the region, and the end of the file name.
REGION_FILES = {
    "low_mappability": "_lowmappabilityall.bed.gz",
    "segmental_duplication": "_segdups.bed.gz",
    "tandem_repeat": "_AllTandemRepeatsandHomopolymers_slop5.bed.gz",
    "extreme_gc": "_gclt25orgt65_slop50.bed.gz",
}
# A BED file counts from 0 and does not hold its end. The table counts from 1 and holds
# first and last. Regions of one kind that touch or overlap become one.
MERGE_SQL = """
CREATE TABLE merged AS
WITH rows AS (
    SELECT kind, chrom, start + 1 AS first, stop AS last FROM bed WHERE stop > start
), marked AS (
    SELECT *, max(last) OVER (
        PARTITION BY kind, chrom ORDER BY first, last
        ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
    ) AS before
    FROM rows
), numbered AS (
    SELECT *, count(*) FILTER (WHERE before IS NULL OR first > before + 1) OVER (
        PARTITION BY kind, chrom ORDER BY first, last
        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
    ) AS number
    FROM marked
)
SELECT kind, chrom, min(first) AS first, max(last) AS last
FROM numbered GROUP BY kind, chrom, number
"""


def _close_open_letters(target: Path, rows: list[list[str]], table: Path) -> None:
    """Write N for each letter that stands for two or three, and list these places.

    A genome file names such a place with N or with one of the letters. So the program
    must know the place, and the reference must have one form that it can compare.
    """
    search = re.compile(f"[{''.join(OPEN_LETTERS)}]".encode(), re.IGNORECASE)
    found = []
    with target.open("r+b") as file:
        for name, length, offset, bases, width in rows:
            line, step, start = int(bases), int(width), int(offset)
            file.seek(start)
            body = file.read(
                (int(length) - 1) // line * step + (int(length) - 1) % line + 1
            )
            for match in search.finditer(body):
                place = match.start() // step * line + match.start() % step + 1
                found.append(f"{name}\t{place}\t{match[0].decode().upper()}\n")
                file.seek(start + match.start())
                file.write(b"N")
    table.write_text("".join(found), "ascii")


def build_reference(source: Path, index: Path, folder: Path) -> int:
    """Unpack the reference and check its index. Return the number of contigs."""
    target = folder / "reference.fa"
    with source.open("rb") as raw:
        packed = raw.read(2) == b"\x1f\x8b"
    with (
        gzip.open(source, "rb") if packed else source.open("rb") as file,
        target.open("wb") as out,
    ):
        shutil.copyfileobj(file, out, 1 << 20)
    rows = [line.split("\t") for line in index.read_text("ascii").splitlines()]
    with target.open("rb") as file:
        for name, _length, offset, *_ in rows:
            # The line before the first letter of a contig must be its name.
            start = max(0, int(offset) - 1_000)
            file.seek(start)
            head = file.read(int(offset) - start).splitlines()[-1:]
            if not head or head[0].split()[:1] != [b">" + name.encode()]:
                raise BuildError(f"the index does not belong to the file: {name}")
    _close_open_letters(target, rows, folder / "open_letters.tsv")
    shutil.copyfile(index, folder / "reference.fa.fai")
    return len(rows)


def build_regions(source: Path, folder: Path) -> int:
    """Merge the hard regions into one table. Return the number of its rows."""
    with duckdb.connect() as connection, tempfile.TemporaryDirectory() as name:
        connection.execute(
            "CREATE TABLE bed (kind TEXT, chrom TEXT, start INT, stop INT)"
        )
        found = set()
        with tarfile.open(source) as packed:
            for member in packed:
                for kind, end in REGION_FILES.items():
                    file = packed.extractfile(member) if member.isfile() else None
                    if file is None or not member.name.endswith(end):
                        continue
                    bed = Path(name) / f"{kind}.bed"
                    with gzip.open(file, "rb") as text, bed.open("wb") as out:
                        shutil.copyfileobj(text, out, 1 << 20)
                    connection.execute(
                        "INSERT INTO bed SELECT $kind, * FROM read_csv($path,"
                        " delim = '\t', header = false, comment = '#',"
                        " auto_detect = false, columns ="
                        " {'chrom': 'TEXT', 'start': 'INT', 'stop': 'INT'})",
                        {"kind": kind, "path": str(bed)},
                    )
                    found.add(kind)
        if absent := sorted(set(REGION_FILES) - found):
            raise BuildError(f"the file has no {', '.join(absent)}")
        connection.execute(MERGE_SQL)
        rows = connection.sql("FROM merged ORDER BY kind, chrom, first")
        rows.write_parquet(str(folder / "regions.parquet"), compression="zstd")
        count = connection.execute("SELECT count(*) FROM merged").fetchone()
    return int(count[0]) if count else 0


def build(
    name: str, version: str, source: Path, out: Path, make: Callable[[Path], int]
) -> Path:
    """Build one database in a new folder and give it its name at the end.

    Args:
        name: Name of the source in `setup_check.DATABASES`.
        version: Version or date of the source.
        source: The public file.
        out: The folder of all databases.
        make: Writes the files into a folder and returns the number of rows.

    Returns:
        The finished folder.
    """
    target = out / f"{name}-{version}"
    with new_folder(target) as folder:
        rows = make(folder)
        write_source(
            folder,
            source.name,
            checksum(source),
            f"build_db.py, database {name}",
            f"duckdb {duckdb.__version__}",
            rows,
        )
    return target


def main(argv: list[str] | None = None) -> int:
    """Run the tool from the command line."""
    parser = argparse.ArgumentParser(description="Build a database from a public file.")
    parser.add_argument("database", choices=("reference", "regions"))
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--index", type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--out", type=Path, required=True)
    options = parser.parse_args(argv)
    source, index = options.input, options.index
    if options.database == "reference" and index is None:
        parser.error("reference needs --index")
    try:
        if options.database == "reference":
            name = "reference-grch38"
            place = build(
                name,
                options.version,
                source,
                options.out,
                lambda folder: build_reference(source, index, folder),
            )
        else:
            name = "giab-stratifications"
            place = build(
                name,
                options.version,
                source,
                options.out,
                lambda folder: build_regions(source, folder),
            )
    except (BuildError, OSError, duckdb.Error, tarfile.TarError) as error:
        print(f"{options.database}: {error}", file=sys.stderr)
        return 1
    print(f"built {place.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
