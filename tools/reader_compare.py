# SPDX-License-Identifier: Apache-2.0
"""Compare the tables of the reader with the right answers, and with plain bcftools."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

import duckdb

from varidex.read_source import stream

Rows = list[dict[str, Any]]
# The reader gives a reason for an open zygosity. The right answers have no such column.
NOT_IN_TRUTH = "zygosity_reason"

HAND_COLUMNS = {
    "chrom": "TEXT",
    "pos": "BIGINT",
    "ref": "TEXT",
    "alt": "TEXT",
    "gt": "TEXT",
}
# bcftools writes each form of a row as a row of its own, and its genotype then has the
# number 1 for this form. So the number of ones is the number of copies.
DIFFERENT_SQL = """
SELECT count(*), coalesce(sum(abs(n)), 0) FROM (
    SELECT chrom, pos, ref, alt, copies, sum(n) AS n FROM (
        SELECT chrom, pos, ref, alt, 1 AS n,
            len([x FOR x IN string_split(replace(gt, '|', '/'), '/') IF x = '1'])
                AS copies
        FROM hand WHERE regexp_full_match(alt, '[ACGTN]+')
        UNION ALL
        SELECT chrom, pos, ref, alt, -1,
            len([x FOR x IN string_split(replace(gt_text, '|', '/'), '/')
                IF x = allele_no::TEXT])
        FROM read_parquet($changes)
    ) GROUP BY ALL
) WHERE n <> 0
"""


def read_table(step: Path, name: str) -> Rows:
    """Return the rows of one table of the step `read`, in the order of its files."""
    found: Rows = []
    with duckdb.connect() as connection:
        for part in sorted((step / name).glob("chrom=*/part.parquet")):
            answer = connection.execute("FROM read_parquet(?)", [str(part)])
            names = [column[0] for column in answer.description or ()]
            found += [dict(zip(names, row, strict=True)) for row in answer.fetchall()]
    return found


def right_changes(truth: dict[str, Any], columns: set[str]) -> Rows:
    """Return the named forms of the made-up person with the columns of the reader."""
    return [{name: row[name] for name in columns} for row in truth["changes"]]


def right_coverage(truth: dict[str, Any]) -> Rows:
    """Return each block, each single position and each gap of the made-up person."""
    right = [dict(block) for block in truth["blocks"]]
    for row in truth["reference_positions"]:
        place = {"start": row["pos"], "end": row["pos"], "min_depth": row["depth"]}
        kind = {"chrom": row["chrom"], "state": row["state"], "min_gq": None}
        right.append({**kind, **place})
    right += [{**gap, "min_depth": None, "min_gq": None} for gap in truth["gaps"]]
    return sorted(right, key=lambda row: (row["chrom"], row["start"]))


def count_different(first: Rows, second: Rows) -> int:
    """Return the number of rows that only one of the two sides has."""
    one, other = (
        Counter(repr(sorted(row.items())) for row in rows) for rows in (first, second)
    )
    return ((one - other) + (other - one)).total()


def truth_faults(step: Path, truth: dict[str, Any]) -> tuple[int, int]:
    """Compare the tables with the right answers.

    Returns:
        The number of rows that were compared, and the number that differs.
    """
    changes = read_table(step, "changes")
    for row in changes:
        row.pop(NOT_IN_TRUTH)
    right = right_changes(truth, set(changes[0]) if changes else set())
    coverage = right_coverage(truth)
    faults = count_different(changes, right)
    faults += count_different(read_table(step, "coverage"), coverage)
    return len(right) + len(coverage), faults


def hand_faults(
    bcftools: Path, genome: Path, reference: Path, step: Path, work: Path
) -> tuple[int, int]:
    """Compare the table `changes` with `bcftools norm` and `bcftools query`.

    bcftools gets the file as it is and splits the rows itself. `--check-ref s` makes it
    close the letter N of a REF with the reference.

    Returns:
        The number of forms that bcftools wrote, and the number that differs.
    """
    norm: list[str | Path] = [bcftools, "norm", "--multiallelics", "-any"]
    norm += ["--check-ref", "s", "--fasta-ref", reference, "--output-type", "u", genome]
    form = r"%CHROM\t%POS\t%REF\t%ALT[\t%GT]\n"
    settings: dict[str, str | bool | int | float | list[str]] = {
        "memory_limit": "2GB",
        "threads": 2,
        "temp_directory": str(work),
    }
    with duckdb.connect(str(work / "hand.db"), config=settings) as connection:
        connection.execute("SET enable_progress_bar = false")
        with stream(norm, [bcftools, "query", "--format", form]) as path:
            connection.read_csv(
                path,
                columns=HAND_COLUMNS,
                sep="\t",
                header=False,
                quotechar="",
                escapechar="",
                auto_detect=False,
                parallel=False,
            ).create("hand")
        count = connection.execute(
            "SELECT count(*) FROM hand WHERE regexp_full_match(alt, '[ACGTN]+')"
        ).fetchall()[0][0]
        changes = str(step / "changes" / "*" / "part.parquet")
        faults = connection.execute(DIFFERENT_SQL, {"changes": changes}).fetchall()
    return int(count), int(faults[0][1])
