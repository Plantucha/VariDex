# SPDX-License-Identifier: Apache-2.0
"""Tables with one row for each place or change: numbers, ClinVar, scores, repeats.

Each function gets local copies of the public files, writes its Parquet files into the
new folder, and returns the number of rows. Names and positions are those of the
reference: `chr1` to `chrM`, and a first position of 1.
"""

from __future__ import annotations

import shutil
import zipfile
from collections.abc import Collection
from pathlib import Path

import duckdb

from database_folder import BuildError
from public_table import check_sites, count, head, open_table, write_table
from varidex.contigs import CHROMOSOMES, MITOCHONDRION, par_sql

WITH_MITOCHONDRION = (*CHROMOSOMES, MITOCHONDRION)
# ClinVar says how good the review of a report was. Its own page gives the stars.
STARS = {
    "practice_guideline": 4,
    "reviewed_by_expert_panel": 3,
    "criteria_provided,_multiple_submitters,_no_conflicts": 2,
    "criteria_provided,_conflicting_classifications": 1,
    "criteria_provided,_single_submitter": 1,
    "no_assertion_criteria_provided": 0,
    "no_classification_provided": 0,
    "no_classification_for_the_single_variant": 0,
    "no_classifications_from_unflagged_records": 0,
}
CLINVAR_KEYS = {
    "ALLELEID": "allele_id",
    "CLNSIG": "significance",
    "CLNREVSTAT": "review",
    "CLNSIGCONF": "conflicting",
    "CLNSIGINCL": "significance_included",
    "CLNDN": "conditions",
    "CLNDISDB": "condition_ids",
    "CLNHGVS": "hgvs",
    "CLNVC": "kind",
    "GENEINFO": "genes",
    "MC": "effects",
    "ORIGIN": "origin",
    "RS": "rs",
}
REVEL_MEMBER = "revel_with_transcript_ids"


def named(column: str) -> str:
    """Return the SQL that gives a contig the name that the reference uses."""
    return (
        f"CASE WHEN {column} IN ('MT', 'M') THEN 'chrM'"
        f" WHEN regexp_full_match({column}, '[0-9]+|X|Y') THEN 'chr' || {column}"
        f" ELSE {column} END"
    )


def allele_numbers(
    connection: duckdb.DuckDBPyConnection,
    files: list[Path],
    folder: Path,
    _version: str,
    chromosomes: Collection[str] = WITH_MITOCHONDRION,
) -> int:
    """Write how many alleles gnomAD read at each position, and the highest numbers.

    `highest.parquet` has one row for each chromosome. The pseudoautosomal regions have
    their own row, because outside them men have one copy and the highest is lower.
    """
    lines = open_table(connection, files[0], "locus\t", ("locus", "AN"))
    table = write_table(
        connection,
        lines.select(
            "split_part(locus, ':', 1) AS chrom,"
            " split_part(locus, ':', 2)::INT AS pos, AN::INT AS an"
        ),
        folder / "numbers.parquet",
    )
    check_sites(table, "pos", chromosomes)
    if absent := count(table.filter("an IS NULL OR an < 0")):
        raise BuildError(f"{absent} positions have no allele number")
    highest = table.aggregate(f"chrom, {par_sql()} AS par, max(an) AS highest")
    write_table(connection, highest.order("chrom, par"), folder / "highest.parquet")
    return count(table)


def clinvar(
    connection: duckdb.DuckDBPyConnection,
    files: list[Path],
    folder: Path,
    version: str,
    chromosomes: Collection[str] = WITH_MITOCHONDRION,
) -> int:
    """Write each report of ClinVar with its stars, conflicts and conditions.

    A few reports have no `alt`, because ClinVar does not know it. They stay in the
    table, and a join by the exact change never finds them.

    Raises:
        BuildError: The file has another date, or a review state that we do not know.
    """
    start = "#CHROM\tPOS"
    if f"##fileDate={version}" not in head(files[0], start):
        raise BuildError(f"the ClinVar file does not have the date {version}")
    names = ("CHROM", "POS", "ID", "REF", "ALT", "INFO")
    lines = open_table(connection, files[0], start, names, absent=".")
    facts = ", ".join(
        f"nullif(regexp_extract(INFO, '(?:^|;){key}=([^;]*)', 1), '') AS {name}"
        for key, name in CLINVAR_KEYS.items()
    )
    stars = " ".join(f"WHEN '{text}' THEN {n}" for text, n in STARS.items())
    reports = lines.select(
        f"{named('CHROM')} AS chrom, POS::INT AS pos, REF AS ref, ALT AS alt,"
        f" ID::INT AS variation_id, {facts}"
    ).select(f"*, CASE review {stars} END AS stars, DATE '{version}' AS file_date")
    table = write_table(connection, reports, folder / "clinvar.parquet")
    check_sites(table, "pos, ref, alt, variation_id", chromosomes, "alt IS NULL")
    unknown = table.filter(
        "(review IS NOT NULL AND stars IS NULL)"
        " OR (review IS NULL) <> (significance IS NULL)"
    )
    if count(unknown):
        states = [str(row[0]) for row in unknown.aggregate("review").fetchall()]
        raise BuildError(f"ClinVar has a new review state: {', '.join(states)}")
    return count(table)


def revel(
    connection: duckdb.DuckDBPyConnection,
    files: list[Path],
    folder: Path,
    _version: str,
    chromosomes: Collection[str] = CHROMOSOMES,
) -> int:
    """Write the REVEL scores. One change can have several, each for its transcripts.

    Rows with no position on GRCh38 stay out.
    """
    text = files[0].with_suffix(".csv")
    with (
        zipfile.ZipFile(files[0]) as packed,
        packed.open(REVEL_MEMBER) as file,
        text.open("wb") as out,
    ):
        shutil.copyfileobj(file, out, 1 << 22)
    names = "chr grch38_pos ref alt aaref aaalt REVEL Ensembl_transcriptid".split()
    lines = open_table(connection, text, "chr,", names, sep=",", absent=".")
    table = write_table(
        connection,
        lines.filter("grch38_pos IS NOT NULL").select(
            f"{named('chr')} AS chrom, grch38_pos::INT AS pos, ref, alt,"
            " aaref AS aa_ref, aaalt AS aa_alt, REVEL::DOUBLE AS score,"
            " string_split(Ensembl_transcriptid, ';') AS transcripts"
        ),
        folder / "revel.parquet",
    )
    text.unlink()
    check_sites(table, "pos, ref, alt, aa_ref, aa_alt, transcripts", chromosomes)
    _check_scores(table)
    return count(table)


def alphamissense(
    connection: duckdb.DuckDBPyConnection,
    files: list[Path],
    folder: Path,
    _version: str,
    chromosomes: Collection[str] = CHROMOSOMES,
) -> int:
    """Write the AlphaMissense scores, for show only."""
    names = "CHROM POS REF ALT uniprot_id transcript_id protein_variant".split()
    names += ["am_pathogenicity", "am_class"]
    lines = open_table(connection, files[0], "#CHROM\tPOS", names)
    table = write_table(
        connection,
        lines.select(
            "CHROM AS chrom, POS::INT AS pos, REF AS ref, ALT AS alt,"
            " uniprot_id, transcript_id, protein_variant,"
            " am_pathogenicity::DOUBLE AS score, am_class AS class"
        ),
        folder / "alphamissense.parquet",
    )
    check_sites(table, "pos, ref, alt, uniprot_id, transcript_id", chromosomes)
    _check_scores(table)
    return count(table)


def _check_scores(table: duckdb.DuckDBPyRelation) -> None:
    if wrong := count(table.filter("(score BETWEEN 0 AND 1) IS NOT TRUE")):
        raise BuildError(f"{wrong} rows have no score between 0 and 1")


def repeats(
    connection: duckdb.DuckDBPyConnection,
    files: list[Path],
    folder: Path,
    _version: str,
    chromosomes: Collection[str] = CHROMOSOMES,
) -> int:
    """Write the repeats of the chromosomes. The file of UCSC has no line with names."""
    names = "bin score div del ins chrom first last left strand name class family"
    lines = connection.read_csv(
        str(files[0]),
        header=False,
        sep="\t",
        quotechar="",
        escapechar="",
        compression="gzip",
        columns=dict.fromkeys(
            [*names.split(), "rep_start", "rep_end", "rep_left", "id"], "TEXT"
        ),
        auto_detect=False,
    )
    kept = ", ".join(f"'{name}'" for name in WITH_MITOCHONDRION)
    table = write_table(
        connection,
        lines.filter(f"chrom IN ({kept})").select(
            "chrom, first::INT + 1 AS first, last::INT AS last, strand, name,"
            " class, family"
        ),
        folder / "repeats.parquet",
    )
    check_sites(table, "first, last, strand, name, class, family", chromosomes)
    if wrong := count(table.filter("first > last")):
        raise BuildError(f"{wrong} repeats end before they start")
    return count(table)
