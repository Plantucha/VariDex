# SPDX-License-Identifier: Apache-2.0
"""Ask fastVEP for the effect of each change on each transcript.

fastVEP writes one VCF row for each change. The field `CSQ` has one part for each
transcript. Its JSON has the same facts, but it is 40 times as large.
"""

import os
import re
import subprocess
from pathlib import Path

import duckdb

from varidex.contigs import MITOCHONDRION
from varidex.read_source import MAIN_CONTIGS

THREADS = 4
LINE_BYTES = 1 << 28  # one long allele, written again for each transcript
SECONDS = 3600
VCF_COLUMNS = "chrom pos id ref alt qual filter info".split()
# The names of fastVEP and the names of our table.
FIELDS = {
    "Consequence": "terms",
    "IMPACT": "impact",
    "SYMBOL": "gene",
    "Gene": "gene_id",
    "HGNC_ID": "hgnc_id",
    "Feature": "transcript",
    "BIOTYPE": "biotype",
    "EXON": "exon",
    "INTRON": "intron",
    "HGVSg": "hgvsg",
    "HGVSc": "hgvsc",
    "HGVSp": "hgvsp",
    "cDNA_position": "cdna_position",
    "CDS_position": "cds_position",
    "Protein_position": "protein_position",
    "Amino_acids": "amino_acids",
    "Codons": "codons",
    "DISTANCE": "distance",
    "ACMG": "fastvep_class",
    "ACMG_CRITERIA": "fastvep_rules",
}
# A mark in the answer shows that the source had a value for the change.
MARKS = {
    "gnomad": "FV_GNOMAD",
    "spliceai": "SpliceAI",
    "phylop": "FV_PHYLOP",
    "revel": "FV_REVEL",
    "clinvar": "FV_CLINVAR",
    "repeats": "FV_REPEATMASKER",
    "constraint": "FV_GNOMAD_GENE",
    "validity": "FV_OMIM",
}
LOADED = re.compile(
    r"^Loaded (\d+) (?:supplementary|gene-level) annotation", re.MULTILINE
)


class FastvepError(Exception):
    """fastVEP failed. The text names no content of a file."""


def split_genes(genes: Path, folder: Path) -> dict[str, Path]:
    """Write the genes of each chromosome into a file of its own.

    fastVEP loads a whole file. One chromosome alone needs a fraction of the memory.

    Args:
        genes: The gene file of Ensembl. It writes `21` and `MT` for chromosomes.
        folder: The new folder for the files.

    Returns:
        The file of each chromosome, by the name that the reference uses. It is the
        whole file for a chromosome that has no gene.
    """
    folder.mkdir(mode=0o700)
    places = {chrom: folder / f"{chrom}.gff3" for chrom in MAIN_CONTIGS}
    files = {chrom: place.open("wb") for chrom, place in places.items()}
    names = {chrom.encode(): file for chrom, file in files.items()}
    names |= {chrom[3:].encode(): file for chrom, file in files.items()}
    names[b"MT"] = files[MITOCHONDRION]
    try:
        with genes.open("rb") as rows:
            for row in rows:
                if file := names.get(row.partition(b"\t")[0]):
                    file.write(row)
    finally:
        for file in files.values():
            file.close()
    # fastVEP refuses a file with no gene.
    return {
        chrom: place if place.stat().st_size else genes
        for chrom, place in places.items()
    }


def annotate(
    program: Path,
    asked: Path,
    genes: Path,
    reference: Path,
    databases: list[Path],
    work: Path,
) -> Path:
    """Run fastVEP on the changes of one chromosome.

    Args:
        program: fastVEP.
        asked: VCF with the changes. The column ID has our number of the change.
        genes: The gene file of the chromosome.
        reference: The reference, with its index.
        databases: The files that fastVEP must load.
        work: Private folder for the answer.

    Returns:
        The VCF with the answer.

    Raises:
        FastvepError: fastVEP failed, or it did not load each database.
    """
    links, answer = work / "databases", work / "answer.vcf"
    links.mkdir(mode=0o700)
    for path in databases:
        (links / path.name).symlink_to(path)
    command: list[str | Path] = [program, "annotate", "-i", asked, "-o", answer]
    command += ["--gff3", genes, "--transcript-cache", work / "genes.cache"]
    command += ["--fasta", reference, "--sa-dir", links, "--output-format", "vcf"]
    command += ["--hgvs", "--hgvsg", "--canonical", "--symbol", "--acmg"]
    command += ["--no-escape", "--no-progress"]
    try:
        done = subprocess.run(
            command,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=SECONDS,
            check=False,
            env={**os.environ, "RAYON_NUM_THREADS": str(THREADS)},
        )
    except subprocess.TimeoutExpired:
        raise FastvepError(f"fastVEP did not end in {SECONDS} seconds") from None
    if done.returncode:
        raise FastvepError(f"fastVEP ended with exit code {done.returncode}")
    loaded = sum(int(number) for number in LOADED.findall(done.stderr))
    if loaded != len(databases):
        raise FastvepError(f"fastVEP loaded {loaded} of {len(databases)} databases")
    return answer


def _places(answer: Path) -> dict[str, int]:
    """Return the place of each field inside `CSQ`, from the head of the answer."""
    with answer.open(encoding="utf-8") as rows:
        for row in rows:
            if not row.startswith("##"):
                break
            if row.startswith("##INFO=<ID=CSQ,"):
                names = row.partition("Format: ")[2].partition('"')[0].split("|")
                if all(names.count(name) == 1 for name in FIELDS):
                    return {name: names.index(name) + 1 for name in FIELDS}
    raise FastvepError("the answer of fastVEP does not name each field")


def load_nothing(connection: duckdb.DuckDBPyConnection) -> None:
    """Make the two tables of `load` with no row, for a chromosome with no change."""
    texts = ", ".join(f"NULL::TEXT AS {name}" for name in FIELDS.values())
    words = ", ".join(f"NULL::BOOLEAN AS {name}" for name in MARKS)
    form = connection.table("asked").limit(0)
    form.select(f"id, {texts}").create("said")
    form.select(f"id, pos, ref, alt, {words}").create("marks")


def load(connection: duckdb.DuckDBPyConnection, answer: Path) -> None:
    """Load the answer into the tables `said` and `marks`.

    `said` has a row for each change and transcript, each value as text. `marks` has a
    row for each change, and says which source had a value.

    Raises:
        FastvepError: The answer has another form.
    """
    places = _places(answer)
    # Each thread would hold several blocks as large as the longest line.
    threads = connection.query("SELECT current_setting('threads')").fetchall()[0][0]
    connection.execute("SET threads = 1")
    lines = connection.read_csv(
        str(answer),
        header=False,
        sep="\t",
        quotechar="",
        escapechar="",
        comment="#",
        columns=dict.fromkeys(VCF_COLUMNS, "TEXT"),
        auto_detect=False,
        max_line_size=LINE_BYTES,
    )
    # Each table reads the file again: a copy of the answer does not fit in memory.
    facts = lines.select(
        "id::INT AS id, pos::INT AS pos, ref, alt, string_split(info, ';') AS facts"
    )
    marks = ", ".join(
        f"len([x FOR x IN facts IF starts_with(x, '{mark}=')]) > 0 AS {name}"
        for name, mark in MARKS.items()
    )
    facts.select(f"id, pos, ref, alt, {marks}").create("marks")
    parts = facts.select(
        "id, string_split(unnest(string_split("
        "[x FOR x IN facts IF starts_with(x, 'CSQ=')][1][5:], ',')), '|') AS part"
    )
    fields = ", ".join(
        f"nullif(part[{place}], '') AS {FIELDS[name]}" for name, place in places.items()
    )
    parts.select(f"id, {fields}").create("said")
    connection.execute(f"SET threads = {int(threads)}")
