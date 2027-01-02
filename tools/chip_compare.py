# SPDX-License-Identifier: Apache-2.0
"""Compare the single-letter changes of a genome with a chip file of the same person.

The chip file has its positions on GRCh37. A public chain file gives each block of it
that lies on GRCh38. So nobody looks up a row, and no name of a row takes part.
"""

from __future__ import annotations

import gzip
import hashlib
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import duckdb

from varidex.read_source import MAIN_CONTIGS

# GRCh37_to_GRCh38.chain.gz of Ensembl, folder pub/assembly_mapping/homo_sapiens.
CHAIN_SHA256 = "351de3cd4a01d9fcffd38881981767b697090d2eba876740891b96d5c546b100"
LIMIT_PERCENT = 99
# Below these, the percentage says too little. Then there is none.
MIN_COMPARED = 1_000
MIN_PLACED_PERCENT = 90

NAMES = {name.removeprefix("chr"): name for name in MAIN_CONTIGS if name != "chrM"}
NAMES |= {"MT": "chrM"}

BLOCKS_SQL = """
CREATE TABLE blocks AS
SELECT unnest($chrom) AS chrom, unnest($first) AS first, unnest($last) AS last,
    unnest($new_chrom) AS new_chrom, unnest($new_first) AS new_first,
    unnest($forward) AS forward
"""
CHIP_SQL = """
CREATE TABLE chip AS
SELECT chrom, pos, upper(genotype) AS genotype
FROM read_csv($path, sep = '\t', header = false, comment = '#', quote = '', escape = '',
    auto_detect = false, parallel = false, columns = {
        'rsid': 'VARCHAR', 'chrom': 'VARCHAR', 'pos': 'BIGINT', 'genotype': 'VARCHAR'})
"""
COUNT_SQL = """
SELECT count(*), count(*) FILTER (WHERE regexp_full_match(genotype, '[ACGT]{1,2}')),
    (SELECT count(*) FROM placed),
    (SELECT count(*) FROM placed WHERE len(letters) = 2)
FROM chip
"""

# Each letter is on the forward strand of its own build. A block on the other strand of
# GRCh38 turns the letter too.
PLACED_SQL = """
CREATE TABLE placed AS
SELECT b.new_chrom AS chrom,
    CASE WHEN b.forward THEN b.new_first + c.pos - b.first
        ELSE b.new_first - c.pos + b.first END AS pos,
    list_sort(list_distinct(string_split(
        CASE WHEN b.forward THEN c.genotype
            ELSE translate(c.genotype, 'ACGT', 'TGCA') END, ''))) AS letters
FROM (FROM chip WHERE regexp_full_match(genotype, '[ACGT]{1,2}')) c
ASOF JOIN blocks b ON c.chrom = b.chrom AND c.pos >= b.first
WHERE c.pos <= b.last
"""

# One input row with its carried forms: the table `quality` has no other ones. It takes
# part when each form of its genotype is a single letter and each word is `clear`.
AGREEMENT_SQL = """
WITH calls AS (
    SELECT c.chrom, any_value(c.pos) AS pos,
        list_distinct(string_split(replace(any_value(c.gt_text), '|', '/'), '/'))
            AS copies,
        list_distinct(list(c.alt) || CASE WHEN contains(any_value(c.gt_text), '0')
            THEN [any_value(c.ref)] ELSE [] END) AS letters
    FROM read_parquet($changes) c
    JOIN read_parquet($quality) q USING (src_row, allele_no)
    GROUP BY c.chrom, c.src_row
    HAVING bool_and(c.kind = 'snv' AND q.word = 'clear')
        AND len(letters) = len(copies)
)
SELECT count(*), count(*) FILTER (WHERE p.letters = list_sort(c.letters))
FROM placed p JOIN calls c USING (chrom, pos)
"""
# A row with two letters needs a change in at least one copy, whatever the reference is.
# This says what the tables hold at each such place without a change row. In the tables
# of the reader, only a row with a changed form leaves its bases without a block. So
# `in_no_block` is a change that is absent from the table. The bases of a row can have
# no change row of their own: in a deletion, or when the reader moves the change left.
NO_CHANGE = ("read_pass", "read_fail", "not_read", "in_another_change", "in_no_block")
NO_CHANGE_SQL = """
WITH bare AS (
    SELECT chrom, pos FROM placed
    ANTI JOIN read_parquet($changes) c USING (chrom, pos)
    WHERE len(letters) = 2
), sources AS (
    SELECT chrom, src_pos AS first,
        max(src_pos + length(src_ref) - 1) OVER (PARTITION BY chrom ORDER BY src_pos)
            AS last
    FROM read_parquet($changes)
), found AS (
    SELECT CASE WHEN bare.pos <= b."end" THEN b.state
        WHEN bare.pos <= sources.last THEN 'in_another_change'
        ELSE 'in_no_block' END AS kind
    FROM bare
    ASOF LEFT JOIN read_parquet($coverage) b
        ON bare.chrom = b.chrom AND bare.pos >= b.start
    ASOF LEFT JOIN sources ON bare.chrom = sources.chrom AND bare.pos >= sources.first
)
SELECT kind, count(*) FROM found GROUP BY kind
"""


class CompareError(Exception):
    """A comparison is not possible. The text names no content of a file."""


@dataclass(frozen=True)
class Block:
    """A part of GRCh37 that lies in one piece on GRCh38.

    Attributes:
        chrom: Name of the chromosome in the chip file.
        first: First position on GRCh37.
        last: Last position on GRCh37.
        new_chrom: Name of the chromosome in the tables of the program.
        new_first: The position on GRCh38 that belongs to `first`.
        forward: False when the block lies on the other strand of GRCh38.
    """

    chrom: str
    first: int
    last: int
    new_chrom: str
    new_first: int
    forward: bool


@dataclass(frozen=True)
class Agreement:
    """What the comparison counted. The counts belong into a private file only."""

    rows: int
    rows_with_letters: int
    rows_placed: int
    compared: int
    equal: int
    rows_with_two_letters: int
    two_letters_but_no_change: dict[str, int]

    @property
    def percent(self) -> str:
        """Return the share of equal genotypes. It is cut and never rounded up."""
        share = self.equal * 10_000 // self.compared
        return f"{share // 100}.{share % 100:02}"

    @property
    def passed(self) -> bool:
        """Tell if the share reaches the limit."""
        return self.equal * 100 >= LIMIT_PERCENT * self.compared


def read_chain(text: str) -> list[Block]:
    """Return the blocks between main chromosomes from the text of a chain file.

    A chain starts with a line of its two contigs. Each next line has the size of a
    block and the two distances to the next block.
    """
    blocks = []
    chrom = new_chrom = ""
    old = new = size = 0
    forward = True
    for line in text.splitlines():
        words = line.split()
        if words[:1] == ["chain"]:
            chrom, new_chrom = words[2], NAMES.get(words[7], "")
            old, new, size = int(words[5]), int(words[10]), int(words[8])
            forward = words[9] == "+"
        elif words:
            length = int(words[0])
            if chrom in NAMES and new_chrom:
                place = new + 1 if forward else size - new
                last = old + length
                blocks.append(Block(chrom, old + 1, last, new_chrom, place, forward))
            if len(words) > 1:
                old += length + int(words[1])
                new += length + int(words[2])
    return blocks


def load_chain(path: Path) -> list[Block]:
    """Read the pinned chain file.

    Raises:
        CompareError: The file is another one.
    """
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != CHAIN_SHA256:
        raise CompareError("the chain file is not the pinned one")
    return read_chain(gzip.decompress(data).decode("ascii"))


def place(
    connection: duckdb.DuckDBPyConnection, chip: Path, blocks: list[Block]
) -> None:
    """Write the tables `chip` and `placed`: the rows of the file, and on GRCh38."""
    fields = ("chrom", "first", "last", "new_chrom", "new_first", "forward")
    connection.execute(
        BLOCKS_SQL,
        {name: [getattr(block, name) for block in blocks] for name in fields},
    )
    connection.execute(CHIP_SQL, {"path": str(chip)})
    connection.execute(PLACED_SQL)


@contextmanager
def open_database(run: Path) -> Iterator[duckdb.DuckDBPyConnection]:
    """Open a database in memory that writes what does not fit into the run folder.

    Without a folder of its own, DuckDB takes `.tmp` where the command starts. That can
    be the repository, and the rows are private.
    """
    with tempfile.TemporaryDirectory(prefix=".compare-", dir=run) as own:
        settings: dict[str, str | bool | int | float | list[str]] = {
            "memory_limit": "2GB",
            "threads": 2,
            "temp_directory": own,
            "autoinstall_known_extensions": False,
            "autoload_known_extensions": False,
        }
        with duckdb.connect(":memory:", config=settings) as connection:
            connection.execute("SET enable_progress_bar = false")
            yield connection


def compare(step: Path, chip: Path, blocks: list[Block]) -> Agreement:
    """Compare the clear single-letter changes of a run with a chip file.

    Args:
        step: Folder of the step `read`.
        chip: The chip file, with its positions on GRCh37.
        blocks: The blocks of the chain file.

    Raises:
        CompareError: Too few rows have a place, or too few fit for the test.
    """
    with open_database(step.parent) as connection:
        place(connection, chip, blocks)
        changes, quality, coverage = (
            str(step / table / "*" / "part.parquet")
            for table in ("changes", "quality", "coverage")
        )
        ((compared, equal),) = connection.execute(
            AGREEMENT_SQL, {"changes": changes, "quality": quality}
        ).fetchall()
        kinds = connection.execute(
            NO_CHANGE_SQL, {"changes": changes, "coverage": coverage}
        ).fetchall()
        ((rows, letters, placed, two),) = connection.execute(COUNT_SQL).fetchall()
    no_change = dict.fromkeys(NO_CHANGE, 0) | dict(kinds)
    found = Agreement(rows, letters, placed, compared, equal, two, no_change)
    if found.rows_placed * 100 < MIN_PLACED_PERCENT * letters:
        raise CompareError("too few rows of the chip file have a place on GRCh38")
    if found.compared < MIN_COMPARED:
        raise CompareError("too few rows of the chip file fit for the test")
    return found
