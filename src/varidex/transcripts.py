# SPDX-License-Identifier: Apache-2.0
"""Read the coding transcripts of Ensembl and the letters of the reference."""

import os
from pathlib import Path
from types import TracebackType
from typing import Self

import duckdb

from varidex.rules.transcript import Letters, Transcript

COLUMNS = "transcript, strand, firsts, lasts, coding_first, coding_last"


class Reference:
    """The reference file with its index. It gives the letters of one place."""

    def __init__(self, path: Path) -> None:
        """Open the file and read the index beside it."""
        self._index: dict[str, tuple[int, int, int, int]] = {}
        for line in Path(f"{path}.fai").read_text("ascii").splitlines():
            name, *numbers = line.split("\t")
            size, start, letters, width = (int(number) for number in numbers[:4])
            self._index[name] = (size, start, letters, width)
        self._file = os.open(path, os.O_RDONLY)

    def __enter__(self) -> Self:
        """Give the open file."""
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        """Close the file."""
        os.close(self._file)

    def letters(self, chrom: str, first: int, last: int) -> str:
        """Give the letters from one place to another, both included, in capitals.

        Raises:
            ValueError: A place does not stand on the chromosome.
        """
        size, start, letters, width = self._index[chrom]
        if not 1 <= first <= last <= size:
            raise ValueError(f"{chrom} has no places {first} to {last}")

        def offset(place: int) -> int:
            return start + place // letters * width + place % letters

        begin = offset(first - 1)
        data = os.pread(self._file, offset(last - 1) + 1 - begin, begin)
        return data.replace(b"\n", b"").decode("ascii").upper()

    def near(self, chrom: str, first: int, last: int) -> Letters:
        """Keep the letters of one gene in memory. A place outside comes from the file.

        Returns:
            A function that gives the letters from one place to another.
        """
        text = self.letters(chrom, first, last)

        def letters(begin: int, end: int) -> str:
            if first <= begin and end <= last:
                return text[begin - first : end - first + 1]
            return self.letters(chrom, begin, end)

        return letters


def of_chromosome(
    connection: duckdb.DuckDBPyConnection, exons: Path, chrom: str
) -> dict[str, Transcript]:
    """Read the coding transcripts of one chromosome, by name."""
    rows = connection.read_parquet(str(exons)).filter(
        duckdb.ColumnExpression("chrom") == duckdb.ConstantExpression(chrom)
    )
    return {
        name: Transcript(
            name, strand == "+", tuple(zip(firsts, lasts, strict=True)), first, last
        )
        for name, strand, firsts, lasts, first, last in rows.select(COLUMNS).fetchall()
    }
