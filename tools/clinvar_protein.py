#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build the table of protein changes that ClinVar calls pathogenic.

    clinvar_protein.py --clinvar DIR --genes DIR --reference DIR --fastvep FILE
        --work DIR --out DIR

Each of the three folders is a complete database. fastVEP names the protein change of
each pathogenic and likely pathogenic row of ClinVar. It uses the gene file of the
program. So the names are the ones that the changes of a person get.
`protein_changes.parquet` has one row for each change and transcript.
`no_protein_change.parquet` has each other change with a reason, so that each row of
ClinVar that goes in also comes out.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

import duckdb

from database_folder import BuildError, new_folder, run_tool, write_source
from varidex import annotate, fastvep, reader
from varidex.fastvep import FastvepError
from varidex.read_source import MAIN_CONTIGS
from varidex.rules.reports import AGAINST, CLASSES
from varidex.step_files import checksum

CHOSEN_SQL = """
CREATE TABLE chosen AS
SELECT row_number() OVER (ORDER BY chrom, pos, ref, alt, variation_id)::INT AS id,
    chrom, pos::INT AS pos, ref, alt, variation_id, significance, stars,
    list_intersect($classes, words) AS classes,
    CASE WHEN NOT list_contains($contigs, chrom) THEN 'other_contig'
        WHEN alt IS NULL THEN 'no_other_allele'
        WHEN NOT regexp_full_match(ref || alt, '[ACGT]+') THEN 'open_letters'
        END AS not_asked
FROM (
    SELECT *, string_split_regex(significance, '[|/]') AS words
    FROM read_parquet($clinvar)
)
WHERE list_has_any(words, $classes) AND NOT list_has_any(words, $against)
"""

# Two amino acids with `/` between them are a change. One alone is a silent change.
PROTEIN_SQL = """
INSERT INTO protein_changes
SELECT c.chrom, c.pos, c.ref, c.alt, c.variation_id, c.significance, c.classes,
    c.stars, s.gene, s.gene_id, s.transcript, string_split(s.terms, '&') AS terms,
    s.protein_position, split_part(s.amino_acids, '/', 1) AS amino_acid,
    split_part(s.amino_acids, '/', 2) AS other_amino_acid, s.hgvsc, s.hgvsp
FROM said s JOIN chosen c USING (id)
WHERE contains(s.amino_acids, '/')
"""

REASON_SQL = """
INSERT INTO no_protein_change
SELECT c.chrom, c.pos, c.ref, c.alt, c.variation_id,
    CASE WHEN bool_or(contains(s.terms, 'splice_donor_variant')
            OR contains(s.terms, 'splice_acceptor_variant')) THEN 'splice_site'
        WHEN bool_or(contains(s.terms, 'synonymous_variant')
            OR contains(s.terms, 'stop_retained_variant')) THEN 'silent'
        WHEN bool_or(s.cds_position IS NOT NULL
            OR contains(s.terms, 'coding_sequence_variant')) THEN 'not_named'
        WHEN bool_or(s.hgvsc LIKE '%:c.%') THEN 'outside_the_coding_sequence'
        ELSE 'no_coding_transcript' END AS reason
FROM said s JOIN chosen c USING (id)
GROUP BY ALL
HAVING NOT coalesce(bool_or(contains(s.amino_acids, '/')), false)
"""
Connection = duckdb.DuckDBPyConnection


def _ask(
    connection: Connection,
    program: Path,
    chrom: str,
    genes: Path,
    reference: Path,
    work: Path,
) -> None:
    """Ask fastVEP for the rows of one chromosome, and add the answers."""
    rows = connection.table("chosen").filter(f"not_asked IS NULL AND chrom = '{chrom}'")
    given = rows.order("pos, id").select("chrom, pos, id, ref, alt").fetchall()
    if not given:
        return
    asked = work / "asked.vcf"
    with asked.open("w", encoding="ascii") as file:
        file.write(f"{annotate.VCF_HEAD}\n")
        file.writelines("\t".join(map(str, row)) + "\t.\t.\t.\n" for row in given)
    fastvep.load(
        connection, fastvep.annotate(program, asked, genes, reference, [], work)
    )
    connection.execute(PROTEIN_SQL)
    connection.execute(REASON_SQL)
    connection.execute("DROP TABLE said")
    connection.execute("DROP TABLE marks")


def fill(
    connection: Connection,
    clinvar: Path,
    genes: Path,
    reference: Path,
    program: Path,
    work: Path,
) -> None:
    """Make the tables `chosen`, `protein_changes` and `no_protein_change`.

    Raises:
        BuildError: A chosen row is in none of the two tables, or in both.
    """
    connection.execute(
        CHOSEN_SQL,
        {
            "classes": list(CLASSES),
            "against": list(AGAINST),
            "contigs": list(MAIN_CONTIGS),
            "clinvar": str(clinvar),
        },
    )
    connection.execute(
        "CREATE TABLE protein_changes (chrom TEXT, pos INT, ref TEXT, alt TEXT,"
        " variation_id INT, significance TEXT, classes TEXT[], stars INT, gene TEXT,"
        " gene_id TEXT, transcript TEXT, terms TEXT[], protein_position TEXT,"
        " amino_acid TEXT, other_amino_acid TEXT, hgvsc TEXT, hgvsp TEXT)"
    )
    connection.execute(
        "CREATE TABLE no_protein_change AS SELECT chrom, pos, ref, alt, variation_id,"
        " not_asked AS reason FROM chosen WHERE not_asked IS NOT NULL"
    )
    for chrom, place in fastvep.split_genes(genes, work / "genes").items():
        with tempfile.TemporaryDirectory(dir=work) as folder:
            _ask(connection, program, chrom, place, reference, Path(folder))
    given = len(connection.table("chosen"))
    named = len(connection.table("protein_changes").select("variation_id").distinct())
    others = len(connection.table("no_protein_change"))
    if given != named + others:
        raise BuildError(f"{given} rows went in, {named} + {others} came out")


def build(
    clinvar: Path, genes: Path, reference: Path, program: Path, work: Path, out: Path
) -> Path:
    """Build the database in a new folder. Give it its name at the end.

    Args:
        clinvar: The finished database of ClinVar. Its version is the one of the result.
        genes: The finished database of the gene file.
        reference: The finished database of the reference.
        program: fastVEP.
        work: A local folder with space for the gene files.
        out: The folder of all databases.

    Returns:
        The finished folder.
    """
    version = clinvar.name.removeprefix("clinvar-")
    table = clinvar / "clinvar.parquet"
    gff, fasta = genes / "genes.gff3", reference / "reference.fa"
    inputs = (table, gff, fasta)
    with (
        new_folder(out / f"clinvar-protein-{version}") as folder,
        tempfile.TemporaryDirectory(dir=work) as place,
        duckdb.connect(config=reader.settings(3000, 4, Path(place))) as connection,
    ):
        fill(connection, table, gff, fasta, program, Path(place))
        for name in ("protein_changes", "no_protein_change"):
            rows = connection.table(name)
            order = "chrom, pos, ref, alt" + (", transcript" * ("gene" in rows.columns))
            rows.order(order).write_parquet(str(folder / f"{name}.parquet"))
        tools = f"duckdb {duckdb.__version__}, "
        tools += run_tool([program, "--version"]).splitlines()[0]
        write_source(
            folder,
            [f"{path.parent.name}/{path.name}" for path in inputs],
            {path.name: checksum(path) for path in inputs},
            "clinvar_protein.py",
            tools,
            len(connection.table("protein_changes")),
        )
    return out / folder.name


def main(argv: list[str] | None = None) -> int:
    """Run the tool from the command line."""
    parser = argparse.ArgumentParser(description="Build the table of protein changes.")
    for name in ("clinvar", "genes", "reference", "fastvep", "work", "out"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    words = parser.parse_args(argv)
    try:
        place = build(
            words.clinvar,
            words.genes,
            words.reference,
            words.fastvep,
            words.work,
            words.out,
        )
    except (BuildError, FastvepError, OSError, ValueError, duckdb.Error) as error:
        print(f"clinvar-protein: {error}", file=sys.stderr)
        return 1
    print(f"built {place.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
