# SPDX-License-Identifier: Apache-2.0
"""The two questions about what the genes of a chromosome share."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import duckdb
import pytest

from varidex import annotate, judge_sql

Row = tuple[Any, ...]
Ask = Callable[..., list[Row]]
BAD, GOOD = "Pathogenic", "Benign"


@pytest.fixture
def ask(tmp_path: Path) -> Ask:
    """Return a function that writes small tables and asks one question of them."""

    def answer(question: str, tables: dict[str, str], **values: object) -> list[Row]:
        with duckdb.connect() as connection:
            for name, rows in tables.items():
                path = str(tmp_path / f"{name}.parquet")
                connection.sql(rows).write_parquet(path)
                values[name] = path
            annotate.ask(connection, question, {"chrom": "chr21", **values})
            return connection.fetchall()

    return answer


def _row(**values: object) -> str:
    """Give one row as SQL."""
    return "SELECT " + ", ".join(
        f"{value!r} AS {name}" for name, value in values.items()
    )


def _report(number: int, **more: object) -> str:
    """Give one record of ClinVar as SQL."""
    row: dict[str, object] = {
        "chrom": "chr21",
        "pos": 100,
        "ref": "A",
        "alt": "C",
        "variation_id": number,
        "significance": "Likely_pathogenic",
        "stars": 2,
        "genes": "ONE:1|TWO:2",
        **more,
    }
    return _row(**row)


def _score(pos: int, score: float, chrom: str = "chr21", alt: str = "C") -> str:
    names = [f"T{1 - score:.1f}"]
    return _row(chrom=chrom, pos=pos, ref="A", alt=alt, score=score, transcripts=names)


SITES = (
    "CREATE TEMP TABLE sites AS SELECT 100 AS pos, 'A' AS ref, 'C' AS alt,"
    " 0.5 AS spliceai_ds_max;"
)


def test_reports(ask: Ask) -> None:
    """Only a good enough harmful record counts, with the scores of its own change."""
    rows = [
        _report(9),
        _report(3, stars=1, significance=BAD),
        _report(5, pos=90, significance=BAD),
        _report(6, pos=200, alt="CC"),
        # None of these counts.
        _report(20, chrom="chr22"),
        _report(21, stars=0),
        _report(22, significance=GOOD),
        _report(23, alt="<DEL>"),
        _report(24, ref="N"),
    ]
    scores = [
        _score(100, 0.7),
        _score(100, 0.2),
        _score(100, 0.3, alt="G"),
        _score(100, 0.4, chrom="chr22"),
        _score(101, 0.6),
    ]
    found = ask(
        SITES + judge_sql.REPORTS_SQL,
        {"clinvar": " UNION ALL ".join(rows), "revel": " UNION ALL ".join(scores)},
        stars=1,
    )
    revel = [
        {"score": 0.2, "transcripts": ["T0.8"]},
        {"score": 0.7, "transcripts": ["T0.3"]},
    ]
    names, likely = ["ONE", "TWO"], "Likely_pathogenic"
    assert [(*row[:-2], float(row[-2] or 0), _numbers(row[-1])) for row in found] == [
        (90, "A", "C", 5, BAD, 2, names, 0, []),
        (100, "A", "C", 3, BAD, 1, names, 0.5, revel),
        (100, "A", "C", 9, likely, 2, names, 0.5, revel),
        (200, "A", "CC", 6, likely, 2, names, 0, []),
    ]
    assert [row[-2] is None for row in found] == [True, False, False, True]


def _numbers(scores: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**one, "score": float(one["score"])} for one in scores]


# Gene, transcript, MANE Plus Clinical, strand, first and last coding place, chromosome.
STARTS = [
    ("G1", "A", False, "+", 10, 90, "chr21"),
    ("G1", "B", True, "+", 20, 90, "chr21"),
    ("G1", "C", False, "+", 10, 80, "chr21"),
    ("G2", "D", False, "-", 10, 90, "chr21"),
    ("G2", "E", False, "-", 10, 80, "chr21"),
    ("G2", "F", True, "-", 20, 90, "chr21"),
    ("G3", "H", False, "+", 10, 90, "chr21"),
    ("G4", "I", False, "+", 10, 90, "chr21"),
    ("G4", "J", False, "+", 30, 90, "chr21"),
    ("G1", "K", False, "+", 40, 90, "chr22"),
]


def test_starts(ask: Ask) -> None:
    """The start stands at the last place on the minus strand."""
    genes = [
        _row(gene_id=gene, transcript=name, mane_plus_clinical=clinical, chrom=chrom)
        for gene, name, clinical, _, _, _, chrom in STARTS
    ]
    exons = [
        _row(
            transcript=name,
            strand=strand,
            coding_first=first,
            coding_last=last,
            chrom=chrom,
        )
        for _, name, _, strand, first, last, chrom in STARTS
    ]
    tables = {
        "transcripts": " UNION ALL ".join(genes),
        "exons": " UNION ALL ".join(exons),
    }
    found = ask(
        judge_sql.STARTS_SQL,
        tables,
        linked=["G1", "G2", "G3"],
    )
    assert sorted(found) == [
        ("A", True, 1),
        ("B", False, 2),
        ("C", True, 1),
        ("D", False, 1),
        ("E", True, 2),
        ("F", False, 1),
        ("H", False, 0),
    ]
