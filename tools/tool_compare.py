# SPDX-License-Identifier: Apache-2.0
"""Compare what outside tools say about the made-up person with its right answers."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

Effects = set[tuple[str, int, str, str, str]]
Places = set[tuple[str, int, str, str]]


def _effect_key(
    change: dict[str, Any], gene: str, effect: str
) -> tuple[str, int, str, str, str]:
    return change["chrom"], change["src_row"], change["src_alt"], gene, effect


def right_effects(truth: dict[str, Any]) -> Effects:
    """Return each effect on a gene that the made-up person was built to have."""
    return {
        _effect_key(change, gene, effect)
        for change in truth["changes"]
        for gene, effect in change["effects"].items()
    }


def _short_form(ref: str, alts: list[str]) -> dict[str, str]:
    """Return each changed form by the short name that fastVEP prints for it."""
    lengths = {len(ref), *(len(alt) for alt in alts if alt[0] != "<")}
    cut = 1 if len(lengths) > 1 else 0
    return {(alt[cut:] or "-") if alt[0] != "<" else alt: alt for alt in alts}


def fastvep_effects(fastvep: Path, person: Path) -> Effects:
    """Annotate the genome file with fastVEP and return each effect on a gene.

    Args:
        fastvep: The program.
        person: Folder that `make_person.py` wrote. The tool writes beside its input,
            so it gets a copy.
    """
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        for file in ("genome.vcf.gz", "genes.gff3", "reference.fa", "reference.fa.fai"):
            shutil.copy(person / file, folder / file)
        command = [str(fastvep), "annotate", "--input", "genome.vcf.gz"]
        command += ["--gff3", "genes.gff3", "--fasta", "reference.fa", "--symbol"]
        command += ["--output-format", "json", "--output", "out.json"]
        subprocess.run(command, cwd=folder, capture_output=True, check=True)
        found = json.loads((folder / "out.json").read_text(encoding="utf-8"))
    truth = json.loads((person / "truth.json").read_text(encoding="utf-8"))
    names: dict[int, dict[str, str]] = {}
    for change in truth["changes"]:
        names.setdefault(change["src_row"], {})
    for row, forms in names.items():
        mine = [change for change in truth["changes"] if change["src_row"] == row]
        alts = [change["src_alt"] for change in mine]
        forms.update(_short_form(mine[0]["src_ref"], alts))
    effects = set()
    for number, record in enumerate(found, start=1):
        for answer in record["transcript_consequences"]:
            gene = answer.get("gene_symbol")
            if gene is None:
                continue
            alt = names[number].get(answer["variant_allele"], answer["variant_allele"])
            for effect in answer["consequence_terms"]:
                effects.add((record["seq_region_name"], number, alt, gene, effect))
    return effects


def right_places(truth: dict[str, Any]) -> Places:
    """Return the left-aligned place of each changed form."""
    return {(c["chrom"], c["pos"], c["ref"], c["alt"]) for c in truth["changes"]}


def bcftools_places(bcftools: Path, person: Path) -> Places:
    """Split and left-align the genome file with bcftools and return each form."""
    command = [str(bcftools), "norm", "--multiallelics", "-any", "--output-type", "v"]
    command += ["--check-ref", "e", "--fasta-ref", str(person / "reference.fa")]
    command.append(str(person / "genome.vcf.gz"))
    norm = subprocess.run(command, capture_output=True, text=True, check=True)
    rows = (row.split("\t") for row in norm.stdout.splitlines() if row[0] != "#")
    return {
        (row[0], int(row[1]), row[3], row[4])
        for row in rows
        if row[4] not in (".", "<*>")
    }
