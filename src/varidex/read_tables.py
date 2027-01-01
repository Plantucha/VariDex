# SPDX-License-Identifier: Apache-2.0
"""Turn the rows of one chromosome into the tables of the reader, with DuckDB."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import duckdb

from varidex.read_source import ReadError, stream
from varidex.read_sql import (
    BASES_SQL,
    CHANGES_SQL,
    COVERAGE_SQL,
    FORMS_SQL,
    OPEN_FORMS_SQL,
    QUALITY_SQL,
    ROW_KIND_SQL,
    SOURCE_SQL,
)
from varidex.reference import Contig, fit_forms

# A missing field is a dot in the output of bcftools, and null here.
FIELDS = {
    "chrom": ("%CHROM", "VARCHAR"),
    "pos": ("%POS", "BIGINT"),
    "ref": ("%REF", "VARCHAR"),
    "alt": ("%ALT", "VARCHAR"),
    "filter": ("%FILTER", "VARCHAR"),
    "block_end": ("%INFO/END", "BIGINT"),
    "min_dp": ("%INFO/MIN_DP", "INTEGER"),
    "mq": ("%INFO/MQ", "DOUBLE"),
    "gt": ("[%GT]", "VARCHAR"),
    "dp": ("[%DP]", "INTEGER"),
    "gq": ("[%GQ]", "INTEGER"),
    "ad": ("[%AD]", "VARCHAR"),
}
PLACED = {
    "id": ("%ID", "VARCHAR"),
    "pos": ("%POS", "BIGINT"),
    "ref": ("%REF", "VARCHAR"),
    "alt": ("%ALT", "VARCHAR"),
}
# Both sexes have two copies of these parts of X and Y. Source: PAR#1 and PAR#2 of
# GRCh38 on the page "Human Genome Overview" of the Genome Reference Consortium,
# https://www.ncbi.nlm.nih.gov/grc/human
SHARED_REGIONS = {
    "chrX": ((10_001, 2_781_479), (155_701_383, 156_030_895)),
    "chrY": ((10_001, 2_781_479), (56_887_903, 57_217_415)),
}


@dataclass(frozen=True)
class Job:
    """One chromosome of one genome file, and what its tables depend on.

    Attributes:
        chrom: Name of the chromosome in the tables and in the databases.
        name_in_file: Its name in the genome file.
        contig: Its place, its length and its open letters in the reference.
        rows: Number of its rows in the index of the file.
        offset: Number of rows of the file before it.
        genome: The genome file, with its index.
        reference: The reference sequence.
        regions: Table of the hard regions.
        limits: The table `limits` of `quality.toml`, one value for each name.
        sex: `XX`, `XY` or None for a person whose config does not say it.
    """

    chrom: str
    name_in_file: str
    contig: Contig
    rows: int
    offset: int
    genome: str
    reference: Path
    regions: Path
    limits: Mapping[str, float]
    sex: str | None


def _load(
    connection: duckdb.DuckDBPyConnection,
    table: str,
    fields: Mapping[str, tuple[str, str]],
    path: str,
) -> None:
    """Read the output of `bcftools query` into a new table."""
    columns = {name: kind for name, (_, kind) in fields.items()}
    connection.read_csv(
        path,
        columns=columns,
        sep="\t",
        header=False,
        quotechar="",
        escapechar="",
        na_values=".",
        auto_detect=False,
        parallel=False,
    ).create(table)


def _form(fields: Mapping[str, tuple[str, str]]) -> str:
    return "\\t".join(words for words, _ in fields.values()) + "\\n"


def _read_rows(connection: duckdb.DuckDBPyConnection, bcftools: Path, job: Job) -> None:
    command: list[str | Path] = [
        bcftools,
        "query",
        "--allow-undef-tags",
        "--regions",
        job.name_in_file,
    ]
    if job.rows:
        with stream([*command, "--format", _form(FIELDS), job.genome]) as path:
            _load(connection, "raw", FIELDS, path)
    else:
        columns = ", ".join(f"{name} {kind}" for name, (_, kind) in FIELDS.items())
        connection.execute(f"CREATE TABLE raw ({columns})")
    connection.execute(SOURCE_SQL, {"offset": job.offset, "chrom": job.chrom})
    connection.execute("DROP TABLE raw")
    connection.execute(ROW_KIND_SQL)
    connection.execute(FORMS_SQL)


def _fit_forms(connection: duckdb.DuckDBPyConnection, job: Job) -> None:
    """Close the letters that the file or the public reference leaves open."""
    asked = connection.execute(
        OPEN_FORMS_SQL, {"places": list(job.contig.open_letters)}
    )
    rows = asked.fetchall()
    connection.execute(
        "CREATE TABLE fitted (src_row BIGINT, allele_no BIGINT, ref TEXT, alt TEXT)"
    )
    found = list(fit_forms(job.reference, job.contig, rows))
    if found:
        connection.executemany("INSERT INTO fitted VALUES (?, ?, ?, ?)", found)
    connection.execute(
        "UPDATE forms SET ref = f.ref, alt = f.alt FROM fitted f"
        " WHERE forms.src_row = f.src_row AND forms.allele_no = f.allele_no"
    )


def _place_forms(
    connection: duckdb.DuckDBPyConnection, bcftools: Path, job: Job, work: Path
) -> None:
    """Left-align each form alone and check REF against the reference.

    Each form goes to `bcftools norm` as a row of its own with its source in the ID. So
    no split rewrites a genotype, because no genotype takes part.
    """
    body, asked = work / f"{job.chrom}.body", work / f"{job.chrom}.vcf"
    connection.sql(
        "SELECT $chrom, pos, src_row || '_' || allele_no, ref, alt, '.', '.', '.'"
        " FROM forms WHERE alt_kind = 'letters' ORDER BY pos, src_row, allele_no",
        params={"chrom": job.chrom},
    ).write_csv(str(body), sep="\t", header=False, quotechar="")
    first = "##file" + "format=VCFv4.2\n"
    contig = f"##contig=<ID={job.chrom},length={job.contig.length}>\n"
    names = "#" + "\t".join("CHROM POS ID REF ALT QUAL FILTER INFO".split()) + "\n"
    with asked.open("wb") as file, body.open("rb") as rows:
        file.write((first + contig + names).encode())
        while chunk := rows.read(1 << 20):
            file.write(chunk)
    body.unlink()
    align: list[str | Path] = [
        bcftools,
        "norm",
        "--check-ref",
        "e",
        "--fasta-ref",
        job.reference,
    ]
    with stream(
        [*align, "--output-type", "u", asked],
        [bcftools, "query", "--format", _form(PLACED)],
    ) as path:
        _load(connection, "answer", PLACED, path)
    asked.unlink()
    # bcftools copies the letters of the reference, and these can be small.
    connection.execute(
        "CREATE TABLE placed AS SELECT split_part(id, '_', 1)::BIGINT AS src_row,"
        " split_part(id, '_', 2)::BIGINT AS allele_no, pos, upper(ref) AS ref,"
        " upper(alt) AS alt FROM answer"
    )


def _one(connection: duckdb.DuckDBPyConnection, question: str) -> int:
    value = connection.execute(question).fetchall()[0][0]
    return 0 if value is None else int(value)


def _groups(connection: duckdb.DuckDBPyConnection, question: str) -> dict[str, int]:
    return {
        str(name): int(count) for name, count in connection.sql(question).fetchall()
    }


def _check_rows(connection: duckdb.DuckDBPyConnection, job: Job) -> None:
    """Refuse rows that the tables cannot show correctly. The message names no place."""
    faults = {
        "the rows are not in order": "SELECT count(*) FROM (SELECT pos <"
        " lag(pos) OVER (ORDER BY src_row) AS bad FROM source) WHERE bad",
        "a genotype has more than two copies": "SELECT count(*) FROM source"
        " WHERE len(copies) > 2",
        "a genotype names a form that the row does not have": "SELECT count(*) FROM"
        " source WHERE len([x FOR x IN copies IF x <> '.' AND"
        " coalesce(try_cast(x AS INTEGER), 1000000) > coalesce(len(alts), 0)]) > 0",
        "a row ends before it starts": "SELECT count(*) FROM kinds WHERE last < pos",
    }
    for text, question in faults.items():
        if count := _one(connection, question):
            raise ReadError(f"{job.chrom}: {text}", {job.chrom: {text: count}})
    if _one(connection, "SELECT max(last) FROM kinds") > job.contig.length:
        raise ReadError(f"{job.chrom}: a row ends after the end of the contig")


def _account(connection: duckdb.DuckDBPyConnection, job: Job) -> dict[str, int]:
    """Count each input row and each named form, and refuse a sum that is not right."""
    kinds = _groups(connection, "SELECT kind, count(*) FROM kinds GROUP BY kind")
    forms = _groups(
        connection, "SELECT alt_kind, count(*) FROM forms GROUP BY alt_kind"
    )
    states = _groups(connection, "SELECT state, count(*) FROM changes GROUP BY state")
    used = _one(connection, "SELECT count(DISTINCT src_row) FROM changes")
    blocks = _one(connection, "SELECT count(src_row) FROM coverage")
    asked = connection.execute(BASES_SQL)
    names = [column[0] for column in asked.description or ()]
    bases = dict(zip(names, asked.fetchall()[0], strict=True))
    left_out = {
        kind: kinds.get(kind, 0) for kind in ("other_form", "spanning_deletion")
    }
    equal = {
        "rows in the index and rows read": (job.rows, sum(kinds.values())),
        "rows read and rows used or left out": (
            job.rows,
            used + blocks + sum(left_out.values()),
        ),
        "named forms and rows of the table changes": (
            forms.get("letters", 0),
            sum(states.values()),
        ),
    }
    for text, both in equal.items():
        if both[0] != both[1]:
            raise ReadError(
                f"{job.chrom}: {text} are not equal", {job.chrom: {text: both}}
            )
    return {
        "rows": job.rows,
        "rows_with_a_changed_form": used,
        "rows_reference": blocks,
        **{f"rows_left_out_{kind}": count for kind, count in left_out.items()},
        "gaps": _one(connection, "SELECT count(*) FROM coverage WHERE src_row IS NULL"),
        "forms": forms.get("letters", 0),
        **{
            f"forms_{state}": states.get(state, 0)
            for state in ("carried", "not_carried", "not_read")
        },
        **{
            f"forms_left_out_{kind}": forms.get(kind, 0)
            for kind in ("any_other", "other_form", "spanning_deletion")
        },
        "changes_with_fail_mark": _one(
            connection, "SELECT count(*) FROM changes WHERE filter_pass = false"
        ),
        **{name: int(count or 0) for name, count in bases.items()},
    }


def make_tables(
    connection: duckdb.DuckDBPyConnection,
    bcftools: Path,
    job: Job,
    work: Path,
    parts: Mapping[str, Path],
) -> dict[str, int]:
    """Write the tables of one chromosome.

    Args:
        connection: An empty database of its own.
        bcftools: The program.
        job: The chromosome.
        work: Private folder for files that go away again.
        parts: Path of the new file for each of `changes`, `coverage` and `quality`.

    Returns:
        The count of each kind of row and form.

    Raises:
        ReadError: The rows are not correct, or a row is not accounted for.
    """
    connection.execute("CREATE TABLE shared_regions (chrom TEXT, first INT, last INT)")
    for chrom, regions in SHARED_REGIONS.items():
        for first, last in regions:
            values = [chrom, first, last]
            connection.execute("INSERT INTO shared_regions VALUES (?, ?, ?)", values)
    _read_rows(connection, bcftools, job)
    _check_rows(connection, job)
    _fit_forms(connection, job)
    _place_forms(connection, bcftools, job, work)
    connection.execute(CHANGES_SQL, {"sex": job.sex})
    connection.execute(COVERAGE_SQL, {"chrom": job.chrom, "length": job.contig.length})
    connection.execute(
        "CREATE TABLE regions AS SELECT kind, first, last FROM read_parquet($path)"
        " WHERE chrom = $chrom",
        {"path": str(job.regions), "chrom": job.chrom},
    )
    connection.execute(QUALITY_SQL, dict(job.limits))
    counts = _account(connection, job)
    for table, question in {
        "changes": "FROM changes ORDER BY pos, ref, alt, src_row, allele_no",
        "coverage": 'SELECT * EXCLUDE (src_row) FROM coverage ORDER BY start, "end",'
        " src_row",
        "quality": "FROM quality ORDER BY pos, ref, alt, src_row, allele_no",
    }.items():
        rows = connection.sql(question)
        rows.write_parquet(str(parts[table]), compression="zstd")
    return counts
