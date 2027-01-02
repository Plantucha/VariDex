#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build one database of stage 2 from its public file.

    annotation_db.py SOURCE --input FILE [FILE] --sums SHA256SUMS --version V --work DIR
        --fastvep FILE --out DIR

The result is `DIR/<source>-<V>` with our own table as Parquet, and for most sources the
file that fastVEP reads. The program takes its evidence from our table. The files of
fastVEP serve only its own rules, as a second opinion. gnomAD has its own tool.
"""

from __future__ import annotations

import argparse
import re
import sys
import tempfile
from collections.abc import Callable, Collection
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from zipfile import BadZipFile

import duckdb

import gene_tables
import page_tables
import site_tables
from database_folder import BuildError, new_folder, run_tool, write_source
from public_table import count, fetch

MEMORY = "3GB"
THREADS = 4
Tool = Callable[..., None]
Connection = duckdb.DuckDBPyConnection


@dataclass(frozen=True)
class Source:
    """One public source: its table, its files for fastVEP, its number of inputs."""

    table: Callable[..., int]
    for_fastvep: Callable[[Tool, Connection, Path, list[Path], Path], None] | None = (
        None
    )
    inputs: int = 1


def run_sa_build(
    fastvep: Path, source: str, text: Path, target: Path, given: int | None, *more: str
) -> None:
    """Let fastVEP build one file, and check that it holds all that we gave it.

    Args:
        fastvep: The program.
        source: The name that fastVEP has for the source.
        text: The file to read.
        target: The file to write, without its end.
        given: Number of records or genes in `text`, or None if we cannot know it.
        more: More words for the command.

    Raises:
        BuildError: fastVEP failed, or it holds another number.
    """
    command: list[str | Path] = [fastvep, "sa-build", "--source", source]
    command += ["--input", text, "--output", target, "--assembly", "GRCh38"]
    said = run_tool([*command, "--no-progress", *more])
    held = re.findall(r"(?:\(|Parsed )([\d,]+) (?:interval )?(?:records|genes)", said)
    number = int(held[-1].replace(",", "")) if held else 0
    if number == 0 or (given is not None and number != given):
        raise BuildError(f"fastVEP holds {number} of {given} records of {source}")


def _write(rows: duckdb.DuckDBPyRelation, target: Path) -> int:
    """Write rows of one text column as they are. Return their number."""
    rows.write_csv(str(target), sep="\x01", header=False, quotechar="", escapechar="")
    return count(rows)


def clinvar_for_fastvep(
    build: Tool, db: Connection, folder: Path, files: list[Path], _work: Path
) -> None:
    """Give fastVEP both files of ClinVar. The second has the protein changes."""
    table = db.read_parquet(str(folder / "clinvar.parquet"))
    known = ", ".join(f"'{name}'" for name in site_tables.WITH_MITOCHONDRION)
    usable = table.filter(f"alt IS NOT NULL AND chrom IN ({known})")
    build("clinvar", files[0], folder / "clinvar", count(usable))
    build("clinvar_protein", files[1], folder / "clinvar_protein", None)


def revel_for_fastvep(
    build: Tool, db: Connection, folder: Path, _files: list[Path], work: Path
) -> None:
    """Build one file for each chromosome. So fastVEP stays below 2 GB of memory.

    fastVEP keeps one score for a change and no transcript. It gets the largest one.
    """
    table = db.read_parquet(str(folder / "revel.parquet"))
    for (chrom,) in table.aggregate("chrom", "chrom").order("chrom").fetchall():
        scores = table.filter(f"chrom = '{chrom}'").aggregate(
            "chrom, pos, ref, alt, max(score) AS score", "chrom, pos, ref, alt"
        )
        text = work / "revel.csv"
        rows = scores.order("pos, alt").select(
            "concat_ws(',', chrom, '.', pos, ref, alt, '.', '.', score)"
        )
        build("revel", text, folder / f"revel_{chrom}", _write(rows, text))


def constraint_for_fastvep(
    build: Tool, db: Connection, folder: Path, _files: list[Path], work: Path
) -> None:
    """Give fastVEP one row for each gene: MANE Select, else the canonical one.

    A gene with no value at all stays out, because fastVEP does not take it.
    """
    table = db.read_parquet(str(folder / "constraint.parquet"))
    best = (
        table.filter(
            "gene IS NOT NULL AND (mane_select OR canonical)"
            " AND coalesce(pli, loeuf, mis_z, syn_z) IS NOT NULL"
        )
        .select(
            "*, row_number() OVER (PARTITION BY gene ORDER BY mane_select DESC,"
            " starts_with(transcript, 'ENST') DESC, transcript) AS rank"
        )
        .filter("rank = 1")
    )
    names = ["gene", "canonical", "mane_select", "lof.pLI", "lof.oe_ci.upper"]
    names += ["mis.z_score", "syn.z_score"]
    body, text = work / "body.tsv", work / "constraint.tsv"
    values = ", ".join(
        f"coalesce({name}::TEXT, 'NA')" for name in ("pli", "loeuf", "mis_z", "syn_z")
    )
    given = _write(
        best.order("gene").select(f"concat_ws('\t', gene, 'true', 'true', {values})"),
        body,
    )
    text.write_text("\t".join(names) + "\n" + body.read_text("utf-8"), "utf-8")
    build("gnomad_genes", text, folder / "gnomad_genes", given)


def clingen_for_fastvep(
    build: Tool, db: Connection, folder: Path, _files: list[Path], work: Path
) -> None:
    """Write the links in the form of OMIM, which is the one that fastVEP reads.

    fastVEP finds the class and the inheritance in the brackets after the disease. It
    splits the diseases at each semicolon, so a name must not hold one.
    """
    table = db.read_parquet(str(folder / "validity.parquet"))
    links = table.select(
        "gene, replace(disease, ';', ',') || ' (ClinGen ' || classification || '/'"
        " || inheritance || ', ' || disease_id || ')' AS link"
    ).aggregate("gene, string_agg(link, ';' ORDER BY link) AS links", "gene")
    text = work / "clingen.tsv"
    empty = ", ".join(["'.'"] * 8)
    rows = links.order("gene").select(
        f"concat_ws('\t', {empty}, gene, '.', '.', '.', links)"
    )
    build("omim", text, folder / "omim", _write(rows, text))


def repeats_for_fastvep(
    build: Tool, db: Connection, folder: Path, _files: list[Path], work: Path
) -> None:
    """Write the repeats as a BED file, which counts from 0."""
    table = db.read_parquet(str(folder / "repeats.parquet"))
    text = work / "repeats.bed"
    rows = table.select(
        "concat_ws('\t', chrom, first - 1, last, class || '/' || family || '/' || name)"
    )
    given = _write(rows, text)
    build("custom_bed", text, folder / "repeatmasker", given, "--name", "repeatmasker")


SOURCES = {
    "gnomad-exomes-an": Source(site_tables.allele_numbers),
    "clinvar": Source(site_tables.clinvar, clinvar_for_fastvep, 2),
    "revel": Source(site_tables.revel, revel_for_fastvep),
    "alphamissense": Source(site_tables.alphamissense),
    "gnomad-constraint": Source(gene_tables.constraint, constraint_for_fastvep),
    "clingen-validity": Source(gene_tables.clingen, clingen_for_fastvep),
    "gencc": Source(gene_tables.gencc),
    "repeatmasker": Source(site_tables.repeats, repeats_for_fastvep),
    "genes-mane": Source(gene_tables.mane),
    "genes-ensembl": Source(gene_tables.ensembl),
    "orphanet": Source(page_tables.orphanet, inputs=2),
    "gencc-orphanet": Source(page_tables.gencc_orphanet),
    "clinvar-submissions": Source(page_tables.submissions, inputs=2),
}
# These tables have no place, or the file has more contigs than chromosomes.
BY_GENE = (
    "gnomad-constraint",
    "clingen-validity",
    "gencc",
    "genes-mane",
    "genes-ensembl",
    "orphanet",
    "gencc-orphanet",
    "clinvar-submissions",
)


def build(
    name: str,
    version: str,
    inputs: list[Path],
    sums: Path,
    work: Path,
    fastvep: Path,
    out: Path,
    chromosomes: Collection[str] | None = None,
) -> Path:
    """Build one database in a new folder and give it its name at the end.

    Args:
        name: Name of the source in `SOURCES`.
        version: Version or date of the source.
        inputs: The public files, in the order that the source needs.
        sums: The list of checksums of the public files.
        work: A local folder with space for the plain text of the file.
        fastvep: The program.
        out: The folder of all databases.
        chromosomes: Chromosomes that must have a row. None means all of a person.

    Returns:
        The finished folder.

    Raises:
        BuildError: A file is not the public one, or the table has a fault.
    """
    source, target = SOURCES[name], out / f"{name}-{version}"
    if len(inputs) != source.inputs:
        raise BuildError(f"{name} needs {source.inputs} files, not {len(inputs)}")
    only = (
        {} if chromosomes is None or name in BY_GENE else {"chromosomes": chromosomes}
    )
    with new_folder(target) as folder, tempfile.TemporaryDirectory(dir=work) as place:
        local = Path(place)
        copies = [fetch(file, sums, local) for file in inputs]
        files = [copy for copy, _ in copies]
        settings: dict[str, str | bool | int | float | list[str]] = {
            "memory_limit": MEMORY,
            "threads": THREADS,
            "temp_directory": f"{place}/duckdb",
        }
        tools = [f"duckdb {duckdb.__version__}"]
        with duckdb.connect(config=settings) as connection:
            rows = source.table(connection, files, folder, version, **only)
            if source.for_fastvep:
                start = partial(run_sa_build, fastvep)
                source.for_fastvep(start, connection, folder, files, local)
                tools.append(run_tool([fastvep, "--version"]).splitlines()[0])
        write_source(
            folder,
            [file.name for file in files],
            {copy.name: checksum for copy, checksum in copies},
            f"annotation_db.py {name}",
            ", ".join(tools),
            rows,
        )
    return target


def main(argv: list[str] | None = None) -> int:
    """Run the tool from the command line."""
    parser = argparse.ArgumentParser(description="Build one database of stage 2.")
    parser.add_argument("source", choices=SOURCES)
    parser.add_argument("--input", type=Path, nargs="+", required=True)
    parser.add_argument("--version", required=True)
    for name in ("sums", "work", "fastvep", "out"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    options = parser.parse_args(argv)
    try:
        place = build(
            options.source,
            options.version,
            options.input,
            options.sums,
            options.work,
            options.fastvep,
            options.out,
        )
    except (BuildError, OSError, ValueError, duckdb.Error, BadZipFile) as error:
        print(f"{options.source}: {error}", file=sys.stderr)
        return 1
    print(f"built {place.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
