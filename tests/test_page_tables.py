# SPDX-License-Identifier: Apache-2.0
"""The tables that only the page reads hold what the public files say."""

import datetime
from pathlib import Path
from typing import Any

import pytest
from made_databases import Builder, rows

DAY = "2027-01-01"


def test_orphanet(made: Path) -> None:
    """Each disease has its ages and its inheritance, and each gene its diseases."""
    folder = made / "db" / f"orphanet-{DAY}"
    assert rows(folder / "ages.parquet") == [
        ("900001", ["Childhood"], ["Autosomal dominant"]),
        ("900002", ["Infancy"], ["Autosomal recessive"]),
        ("900003", ["Adult"], ["X-linked recessive"]),
    ]
    assert rows(folder / "genes.parquet") == [
        ("HGNC:90000001", "900001"),
        ("HGNC:90000002", "900002"),
        ("HGNC:90000003", "900003"),
    ]


def test_numbers_of_a_disease(made: Path) -> None:
    """Only the rows that Orphanet sent give a number."""
    assert rows(made / "db" / f"gencc-orphanet-{DAY}" / "numbers.parquet") == [
        ("MONDO:90000001", "900001"),
        ("MONDO:90000002", "900002"),
        ("MONDO:90000003", "900003"),
    ]


def test_submissions(made: Path, truth: dict[str, Any]) -> None:
    """Each entry has its two laboratories, and a day that is not there stays away."""
    folder = made / "db" / f"clinvar-submissions-{DAY}"
    table = folder / "submissions.parquet"
    found = rows(table, "variation_id, says, review, submitter, evaluated")
    entries = [change["clinvar"] for change in truth["changes"] if change["clinvar"]]
    assert len(found) == 2 * len(entries)
    assert found == sorted(found, key=lambda row: (row[0], row[3]))
    first = [row for row in found if row[3] == "Made-up Laboratory 1"]
    assert {row[4] for row in first} == {datetime.date(2025, 3, 4)}
    assert {row[4] for row in found if row not in first} == {None}
    assert {row[2] for row in found} == {"criteria provided, single submitter"}
    split = {row[0] for row in found if row[1] == "Uncertain significance"}
    assert len(split) == sum(x["says"].startswith("Conflicting") for x in entries)
    papers = rows(folder / "papers.parquet")
    number = found[0][0]
    # Two laboratories name one paper, and it stands there once.
    assert papers[:2] == [
        (number, "NCBIBookShelf", f"NBK{number}"),
        (number, "PubMed", str(number)),
    ]
    assert len(papers) == 2 * len(entries)


def test_one_entry_with_two_classes(builder: Builder) -> None:
    """One laboratory can send two classes under one number, and both stay."""

    def add(text: str) -> str:
        line = text.splitlines()[-1].split("\t")
        return text + "\t".join([line[0], "not provided", *line[2:]]) + "\n"

    builder.change("submission_summary.txt.gz", add)
    table = builder.build("clinvar-submissions") / "submissions.parquet"
    assert len(set(rows(table, "submission"))) == len(rows(table)) - 1


@pytest.mark.parametrize(
    ("name", "file", "old", "new", "says"),
    [
        ("orphanet", "en_product9_ages.xml", DAY, "2026-01-01", "is of 2026-01-01"),
        ("orphanet", "en_product9_ages.xml", "date=", "day=", "is of no day"),
        ("orphanet", "en_product9_ages.xml", "AverageAge", "Age", "has an age"),
        ("orphanet", "en_product9_ages.xml", ">900002<", ">900001<", "there twice"),
        ("orphanet", "en_product6.xml", "HGNC", "OMIM", "no gene has a disease"),
        ("gencc-orphanet", "gencc-submissions.tsv", "Orphanet:", "X:", "complete key"),
        (
            "clinvar-submissions",
            "submission_summary.txt.gz",
            "Mar 04, 2025",
            "2025-03-04",
            "parse",
        ),
        (
            "clinvar-submissions",
            "submission_summary.txt.gz",
            "\tSubmitter\t",
            "\tSender\t",
            "not one column Submitter",
        ),
        (
            "clinvar-submissions",
            "submission_summary.txt.gz",
            "Laboratory 1\tSCV",
            "Laboratory 1\t-\tSCV",
            "complete key",
        ),
        (
            "clinvar-submissions",
            "var_citations.txt",
            "citation_id",
            "paper",
            "not one column citation_id",
        ),
    ],
)
def test_a_wrong_file_gives_no_database(
    builder: Builder, name: str, file: str, old: str, new: str, says: str
) -> None:
    """Another day, a new form, a lost column or a hole stops the build."""
    builder.change(file, lambda text: text.replace(old, new))
    builder.refuses(name, says)


def test_no_paper(builder: Builder) -> None:
    """A file of papers with no line stops the build."""
    builder.change("var_citations.txt", lambda text: text.splitlines()[0] + "\n")
    builder.refuses("clinvar-submissions", "no entry has a paper")


def test_a_link_that_is_no_cause(builder: Builder) -> None:
    """A gene that only raises a small risk gives no age to a disease."""

    def first_only(text: str) -> str:
        return text.replace("Disease-causing germline mutation(s) in", "Modifier in", 4)

    builder.change("en_product6.xml", first_only)
    found = rows(builder.build("orphanet") / "genes.parquet", "code")
    assert found == [("900003",)]
