# SPDX-License-Identifier: Apache-2.0
"""Build each database of stage 2 from the files of a made-up person.

The same tools build the real databases. So CI sees the real steps.
"""

from __future__ import annotations

import hashlib
import shutil
import zipfile
from pathlib import Path

import annotation_db
import clinvar_protein
import gnomad_db
from person.genome import LENGTHS
from site_tables import REVEL_MEMBER

DATE = "2027-01-01"
NUMBERS = "gnomad.exomes.allele_number_all_sites.tsv.bgz"
# The source, its version, and its files below `databases`.
FILES = {
    "gnomad-exomes-an": ("4.1", [NUMBERS]),
    "clinvar": (DATE, ["clinvar.vcf.gz", "variant_summary.txt.gz"]),
    "revel": ("1.3", ["revel.zip"]),
    "alphamissense": (DATE, ["AlphaMissense_hg38.tsv.gz"]),
    "gnomad-constraint": ("4.1.1", ["gnomad.constraint_metrics.tsv"]),
    "clingen-validity": (DATE, ["clingen_gene_validity.csv"]),
    "gencc": (DATE, ["gencc-submissions.tsv"]),
    "repeatmasker": (DATE, ["rmsk.txt.gz"]),
    "genes-mane": ("1.5", ["MANE.GRCh38.v1.5.summary.txt.gz"]),
    "orphanet": (DATE, ["en_product9_ages.xml", "en_product6.xml"]),
    "gencc-orphanet": (DATE, ["gencc-submissions.tsv"]),
    "clinvar-submissions": (DATE, ["submission_summary.txt.gz", "var_citations.txt"]),
    "genes-ensembl": ("116", ["Homo_sapiens.GRCh38.116.gff3"]),
}


def pack_revel(folder: Path) -> None:
    """Pack the REVEL scores as the public file does."""
    # This name has a fixed date. So the packed file is equal on each day.
    member = zipfile.ZipInfo(REVEL_MEMBER)
    member.compress_type = zipfile.ZIP_DEFLATED
    with zipfile.ZipFile(folder / "revel.zip", "w") as packed:
        packed.writestr(member, (folder / "revel_all_chromosomes.csv").read_bytes())


def public_files(person: Path, out: Path) -> Path:
    """Give the made-up files the form and the names of the public ones.

    Args:
        person: The folder of the made-up person.
        out: New folder for the files.

    Returns:
        The list of their checksums.
    """
    shutil.copytree(person / "databases", out)
    shutil.copyfile(person / "genes.gff3", out / "Homo_sapiens.GRCh38.116.gff3")
    pack_revel(out)
    sums = "".join(
        f"{hashlib.sha256(path.read_bytes()).hexdigest()}  ./{path.name}\n"
        for path in sorted(out.iterdir())
    )
    (out / "SHA256SUMS").write_text(sums, "utf-8")
    return out / "SHA256SUMS"


def write(person: Path, work: Path, out: Path, bcftools: Path, fastvep: Path) -> None:
    """Build the databases.

    Args:
        person: The folder of the made-up person.
        work: Folder for the public files and for the work of the tools.
        out: The folder of all databases.
        bcftools: The program.
        fastvep: The program.
    """
    sums = public_files(person, work / "public")
    out.mkdir(exist_ok=True)
    for chrom in LENGTHS:
        source = sums.parent / f"gnomad.exomes.sites.{chrom}.vcf.bgz"
        gnomad_db.build_chromosome(chrom, source, sums, work, bcftools, fastvep, out)
    gnomad_db.finish(out, tuple(LENGTHS))
    for name, (version, files) in FILES.items():
        inputs = [sums.parent / file for file in files]
        annotation_db.build(name, version, inputs, sums, work, fastvep, out, ())
    clinvar_protein.build(
        out / f"clinvar-{DATE}", out / "genes-ensembl-116", person, fastvep, work, out
    )
