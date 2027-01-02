# SPDX-License-Identifier: Apache-2.0
"""Tables that only the page reads: ages of Orphanet, and the entries of ClinVar.

No rule of the judge reads one of them. Each function has the form of `gene_tables`.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from xml.etree import ElementTree as ET

import duckdb

from database_folder import BuildError
from public_table import check_key, count, open_table, write_table

HEAD = 2_000  # bytes at the start of an Orphanet file
NO_AGE = frozenset({"No data available", "Not yet documented"})
GERMLINE = "Disease-causing germline mutation(s)"
CAUSES = frozenset(
    {
        f"{GERMLINE} in",
        f"{GERMLINE} (loss of function) in",
        f"{GERMLINE} (gain of function) in",
        "Major susceptibility factor in",
    }
)
SUBMISSIONS = {
    "VariationID": "variation_id",
    "SCV": "submission",
    "ClinicalSignificance": "says",
    "DateLastEvaluated": "evaluated",
    "ReviewStatus": "review",
    "Submitter": "submitter",
}
PAPERS = ("VariationID", "citation_source", "citation_id")


def _disorders(path: Path) -> Iterator[ET.Element]:
    """Give each disease of an Orphanet file."""
    root = ET.parse(path).getroot()  # noqa: S314 - a whole public file
    yield from root.iterfind("DisorderList/Disorder")


def ages(path: Path) -> Iterator[tuple[str, list[str], list[str]]]:
    """Give the number of each disease, its ages and its kinds of inheritance."""
    for row in _disorders(path):
        names = {name.text or "" for name in row.iterfind(".//AverageAgeOfOnset/Name")}
        ways = {name.text or "" for name in row.iterfind(".//TypeOfInheritance/Name")}
        yield row.findtext("OrphaCode", ""), sorted(names - NO_AGE), sorted(ways)


def linked(path: Path) -> Iterator[tuple[str, str]]:
    """Give each gene with a disease that it causes: number at HGNC, and at Orphanet."""
    for row in _disorders(path):
        for link in row.iterfind(".//DisorderGeneAssociation"):
            if link.findtext("Type/Name") not in CAUSES:
                continue
            for other in link.iterfind(".//GeneExternalReferenceSourceAssociation"):
                if other.findtext("ExternalReferenceSource/Source") == "HGNC":
                    number = other.findtext("Reference", "")
                    yield f"HGNC:{number}", row.findtext("OrphaCode", "")


def _day(path: Path) -> str:
    """Give the day that stands in the first element of an Orphanet file."""
    with path.open("rb") as file:
        found = re.search(rb'<NJDBOR [^>]*?date="([\d-]+)', file.read(HEAD))
    return found[1].decode() if found else "no day"


def orphanet(
    connection: duckdb.DuckDBPyConnection, files: list[Path], folder: Path, version: str
) -> int:
    """Write the ages of each disease, and the diseases of each gene.

    Raises:
        BuildError: The file of the ages has another day, or no disease has an age.
    """
    if (day := _day(files[0])) != version:
        raise BuildError(f"{files[0].name} is of {day}, not of {version}")
    links = list(linked(files[1]))
    if not links:
        raise BuildError("no gene has a disease")
    connection.execute("CREATE TABLE ages (code TEXT, ages TEXT[], ways TEXT[])")
    connection.executemany("INSERT INTO ages VALUES (?, ?, ?)", list(ages(files[0])))
    connection.execute("CREATE TABLE links (hgnc_id TEXT, code TEXT)")
    connection.executemany("INSERT INTO links VALUES (?, ?)", links)
    table = write_table(
        connection, connection.table("ages").order("code"), folder / "ages.parquet"
    )
    check_key(table, "code")
    if not count(table.filter("len(ages) > 0")):
        raise BuildError("no disease has an age")
    genes = write_table(
        connection,
        connection.table("links").distinct().order("hgnc_id, code"),
        folder / "genes.parquet",
    )
    check_key(genes, "hgnc_id, code")
    return count(table)


def gencc_orphanet(
    connection: duckdb.DuckDBPyConnection,
    files: list[Path],
    folder: Path,
    _version: str,
) -> int:
    """Write the number at Orphanet of a disease of GenCC, where Orphanet sent it."""
    wanted = ("disease_curie", "submitted_as_disease_id", "submitter_title")
    lines = open_table(connection, files[0], "uuid\t", wanted, quote='"')
    number = (
        "regexp_extract(submitted_as_disease_id, '^(?i:orphanet|orpha):(\\d+)$', 1)"
    )
    table = write_table(
        connection,
        lines.filter("submitter_title = 'Orphanet'")
        .select(f"disease_curie AS disease_id, nullif({number}, '') AS code")
        .distinct()
        .order("disease_id, code"),
        folder / "numbers.parquet",
    )
    check_key(table, "disease_id, code")
    return count(table)


def submissions(
    connection: duckdb.DuckDBPyConnection,
    files: list[Path],
    folder: Path,
    _version: str,
) -> int:
    """Write who sent each entry of ClinVar, and the papers of each entry.

    The lines stand in the order of the entry, so a search for one reads a small part.
    """
    lines = open_table(connection, files[0], "#VariationID\t", SUBMISSIONS, absent="-")
    names = ", ".join(
        f"{old} AS {new}"
        for old, new in SUBMISSIONS.items()
        if new not in ("variation_id", "evaluated")
    )
    table = write_table(
        connection,
        lines.select(
            f"VariationID::INT AS variation_id, {names},"
            " strptime(DateLastEvaluated, '%b %d, %Y')::DATE AS evaluated"
        ).order("variation_id, submission"),
        folder / "submissions.parquet",
    )
    # One entry can hold two classes, so the class and the day belong to the key.
    complete = "variation_id IS NOT NULL AND submission IS NOT NULL"
    check_key(table, "variation_id, submission, says, evaluated", complete)
    papers = open_table(connection, files[1], "#AlleleID\t", PAPERS)
    written = write_table(
        connection,
        papers.select(
            "VariationID::INT AS variation_id, citation_source AS source,"
            " citation_id AS number"
        )
        .distinct()
        .order("variation_id, source, number"),
        folder / "papers.parquet",
    )
    check_key(written, "variation_id, source, number")
    if not count(written):
        raise BuildError("no entry has a paper")
    return count(table)
