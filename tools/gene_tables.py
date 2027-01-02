# SPDX-License-Identifier: Apache-2.0
"""Tables with one row for each transcript, gene or link of a gene with a disease.

Each function gets local copies of the public files, writes its Parquet files into the
new folder, and returns the number of rows.
"""

from __future__ import annotations

import gzip
import shutil
from pathlib import Path

import duckdb

from database_folder import BuildError
from public_table import check_key, count, head, is_packed, open_table, write_table
from site_tables import named

CONSTRAINT = {
    "lof.pLI": "pli",
    "lof.oe_ci.upper": "loeuf",
    "mis.z_score": "mis_z",
    "mis.oe_ci.upper": "mis_oe_upper",
    "syn.z_score": "syn_z",
}
CLINGEN = {
    "GENE SYMBOL": "gene",
    "GENE ID (HGNC)": "hgnc_id",
    "DISEASE LABEL": "disease",
    "DISEASE ID (MONDO)": "disease_id",
    "MOI": "inheritance",
    "SOP": "sop",
    "CLASSIFICATION": "classification",
    "ONLINE REPORT": "report",
    "CLASSIFICATION DATE": "classified",
    "GCEP": "panel",
}
GENCC = {
    "uuid": "submission",
    "gene_symbol": "gene",
    "gene_curie": "hgnc_id",
    "disease_title": "disease",
    "disease_curie": "disease_id",
    "moi_title": "inheritance",
    "classification_title": "classification",
    "submitter_title": "submitter",
}
MANE = {
    "symbol": "gene",
    "HGNC_ID": "hgnc_id",
    "Ensembl_Gene": "gene_id",
    "Ensembl_nuc": "transcript",
    "RefSeq_nuc": "refseq",
    "Ensembl_prot": "protein",
    "RefSeq_prot": "refseq_protein",
    "MANE_status": "status",
    "GRCh38_chr": "contig",
}
GFF_COLUMNS = "contig source type first last score strand phase facts".split()


def _renamed(columns: dict[str, str]) -> str:
    return ", ".join(f'"{old}" AS {new}' for old, new in columns.items())


def constraint(
    connection: duckdb.DuckDBPyConnection,
    files: list[Path],
    folder: Path,
    _version: str,
) -> int:
    """Write how well each transcript bears a loss or a change, from gnomAD.

    Raises:
        BuildError: No transcript of MANE Select has a value.
    """
    wanted = ("gene", "gene_id", "transcript", "canonical", "mane_select")
    flags = ("gene_flags", "constraint_flags")
    lines = open_table(
        connection, files[0], "gene\t", (*wanted, *CONSTRAINT, *flags), absent="NA"
    )
    values = ", ".join(f'"{old}"::DOUBLE AS {new}' for old, new in CONSTRAINT.items())
    table = write_table(
        connection,
        lines.select(
            "gene, gene_id, transcript, (canonical = 'true') AS canonical,"
            f" (mane_select = 'true') AS mane_select, {values}, {', '.join(flags)}"
        ),
        folder / "constraint.parquet",
    )
    check_key(table, "gene_id, transcript")
    for name in CONSTRAINT.values():
        if not count(table.filter(f"mane_select AND {name} IS NOT NULL")):
            raise BuildError(f"no transcript of MANE Select has a value for {name}")
    return count(table)


def clingen(
    connection: duckdb.DuckDBPyConnection, files: list[Path], folder: Path, version: str
) -> int:
    """Write how sure ClinGen is that a gene causes a disease. A gene can have several.

    Raises:
        BuildError: The file has another date.
    """
    start = '"GENE SYMBOL"'
    if not any(f"FILE CREATED: {version}" in line for line in head(files[0], start)):
        raise BuildError(f"the ClinGen file does not have the date {version}")
    lines = open_table(connection, files[0], start, CLINGEN, sep=",", quote='"')
    table = write_table(
        connection,
        # A line of plus signs stands below the names.
        lines.select(_renamed(CLINGEN)).filter("NOT starts_with(gene, '+++')"),
        folder / "validity.parquet",
    )
    check_key(table, "gene, hgnc_id, disease_id, inheritance, classification, report")
    return count(table)


def gencc(
    connection: duckdb.DuckDBPyConnection,
    files: list[Path],
    folder: Path,
    _version: str,
) -> int:
    """Write what each group says about a gene and a disease."""
    lines = open_table(connection, files[0], "uuid\t", GENCC, quote='"')
    table = write_table(
        connection, lines.select(_renamed(GENCC)), folder / "gencc.parquet"
    )
    check_key(table, "submission")
    check_key(table, "submission, gene, hgnc_id, classification, inheritance")
    return count(table)


def mane(
    connection: duckdb.DuckDBPyConnection, files: list[Path], folder: Path, version: str
) -> int:
    """Write the transcripts of MANE with their names at Ensembl and RefSeq.

    Raises:
        BuildError: The name of the file has another version, or a status is new.
    """
    if f"v{version}." not in files[0].name:
        raise BuildError(f"{files[0].name} is not version {version}")
    lines = open_table(connection, files[0], "#NCBI_GeneID\t", MANE)
    table = write_table(
        connection, lines.select(_renamed(MANE)), folder / "mane.parquet"
    )
    check_key(table, "transcript")
    if count(table.filter("status NOT IN ('MANE Select', 'MANE Plus Clinical')")):
        raise BuildError("MANE has a new status")
    return count(table)


def ensembl(
    connection: duckdb.DuckDBPyConnection, files: list[Path], folder: Path, version: str
) -> int:
    """Write the transcripts of Ensembl, and the plain gene file that fastVEP reads.

    Raises:
        BuildError: The name of the file has another version, or a coding transcript has
            no coding part.
    """
    if f".{version}." not in files[0].name:
        raise BuildError(f"{files[0].name} is not version {version}")
    plain = folder / "genes.gff3"
    packed = is_packed(files[0])
    with (
        gzip.open(files[0], "rb") if packed else files[0].open("rb") as file,
        plain.open("wb") as out,
    ):
        shutil.copyfileobj(file, out, 1 << 22)
    connection.read_csv(
        str(plain),
        header=False,
        sep="\t",
        quotechar="",
        escapechar="",
        comment="#",
        columns=dict.fromkeys(GFF_COLUMNS, "TEXT"),
        auto_detect=False,
    ).create("gff")

    def fact(name: str) -> str:
        return f"nullif(regexp_extract(facts, '(?:^|;){name}=([^;]*)', 1), '')"

    connection.sql("FROM gff WHERE starts_with(facts, 'ID=gene:')").select(
        f"{fact('gene_id')} AS gene_id, {fact('Name')} AS gene"
    ).create("genes")
    connection.sql("FROM gff WHERE type = 'CDS'").aggregate(
        f"substr({fact('Parent')}, 12) AS transcript,"
        " sum(last::INT - first::INT + 1)::INT AS coding_length"
    ).create("coding")
    tags = f"string_split(coalesce({fact('tag')}, ''), ',')"
    transcripts = connection.sql("FROM gff WHERE starts_with(facts, 'ID=transcript:')")
    transcripts.select(
        f"{fact('transcript_id')} AS transcript, {fact('version')}::INT AS version,"
        f" substr({fact('Parent')}, 6) AS gene_id, {fact('biotype')} AS biotype,"
        f" {named('contig')} AS chrom, first::INT AS first, last::INT AS last, strand,"
        f" list_contains({tags}, 'Ensembl_canonical') AS canonical,"
        f" list_contains({tags}, 'MANE_Select') AS mane_select,"
        f" list_contains({tags}, 'MANE_Plus_Clinical') AS mane_plus_clinical"
    ).create("transcripts")
    table = write_table(
        connection,
        connection.sql(
            "SELECT * FROM transcripts LEFT JOIN genes USING (gene_id)"
            " LEFT JOIN coding USING (transcript) ORDER BY chrom, first, transcript"
        ),
        folder / "transcripts.parquet",
    )
    check_key(table, "transcript, gene_id, chrom")
    if wrong := count(
        table.filter("biotype = 'protein_coding' AND coding_length IS NULL")
    ):
        raise BuildError(f"{wrong} coding transcripts have no coding part")
    for mark in ("canonical", "mane_select"):
        if not count(table.filter(mark)):
            raise BuildError(f"no transcript has the mark {mark}")
    _exons(connection, folder / "exons.parquet")
    return count(table)


def _exons(connection: duckdb.DuckDBPyConnection, target: Path) -> None:
    """Write the exons and the coding part of each coding transcript.

    The table of Ensembl stands in `gff`. The coding part includes the stop.

    Raises:
        BuildError: A coding part has no exons, or it goes past them.
    """
    parts = connection.sql("FROM gff WHERE type IN ('exon', 'CDS')").select(
        "regexp_extract(facts, '(?:^|;)Parent=transcript:([^;]*)', 1) AS transcript,"
        f" {named('contig')} AS chrom, strand, type,"
        " first::INT AS first, last::INT AS last"
    )
    table = write_table(
        connection,
        parts.aggregate(
            "transcript, chrom, strand,"
            " list(first ORDER BY first) FILTER (type = 'exon') AS firsts,"
            " list(last ORDER BY first) FILTER (type = 'exon') AS lasts,"
            " min(first) FILTER (type = 'CDS') AS coding_first,"
            " max(last) FILTER (type = 'CDS') AS coding_last"
        )
        .filter("coding_first IS NOT NULL")
        .order("chrom, coding_first, transcript"),
        target,
    )
    check_key(table, "transcript, chrom")
    inside = "coalesce(firsts[1] <= coding_first AND lasts[-1] >= coding_last, false)"
    if wrong := count(table.filter(f"NOT {inside}")):
        raise BuildError(f"{wrong} coding parts do not lie inside the exons")
