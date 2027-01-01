# SPDX-License-Identifier: Apache-2.0
"""Helpers for the tests that read or change the tables of a run."""

from pathlib import Path
from typing import Any

import duckdb

from varidex.run_folder import RunFolder

PART = Path("chrom=chr21") / "part.parquet"


def table(run: RunFolder, name: str) -> list[dict[str, Any]]:
    """Return the rows of a table of the step."""
    with duckdb.connect() as connection:
        found = connection.read_parquet(f"{run.folder}/rules/{name}/*/*.parquet")
        return [dict(zip(found.columns, row, strict=True)) for row in found.fetchall()]


def rewrite(path: Path, question: str) -> None:
    """Write a table again. The question reads it as `old`."""
    with duckdb.connect() as connection:
        connection.read_parquet(str(path)).to_table("old")
        connection.sql(question).write_parquet(str(path))
