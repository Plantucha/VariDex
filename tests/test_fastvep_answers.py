# SPDX-License-Identifier: Apache-2.0
"""fastVEP reads the databases that we build, and finds the right values in them."""

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from database_folder import VCF_COLUMNS, VCF_START
from person.genome import GENES

Answers = dict[tuple[str, int, str, str], dict[str, Any]]


@pytest.fixture(scope="module")
def answers(
    made: Path,
    person: Path,
    truth: dict[str, Any],
    tmp_path_factory: pytest.TempPathFactory,
    fastvep: Path,
) -> Answers:
    """Ask for each change of the made-up person, with all databases in one folder."""
    folder = tmp_path_factory.mktemp("ask")
    databases = folder / "databases"
    databases.mkdir()
    for path in (made / "db").rglob("*.o*"):
        (databases / path.name).symlink_to(path)
    keys = sorted(
        {
            (c["chrom"], c["pos"], c["ref"], c["alt"])
            for c in truth["changes"]
            if set(c["alt"]) <= set("ACGT")
        }
    )
    rows = "".join(
        f"{chrom}\t{pos}\t{chrom}:{pos}:{ref}:{alt}\t{ref}\t{alt}\t.\t.\t.\n"
        for chrom, pos, ref, alt in keys
    )
    (folder / "ask.vcf").write_text(VCF_START + VCF_COLUMNS + rows)
    command: list[str | Path] = [fastvep, "annotate", "-i", folder / "ask.vcf"]
    command += ["-o", folder / "said", "--output-format", "json"]
    command += ["--gff3", made / "db" / "genes-ensembl-116" / "genes.gff3"]
    command += ["--transcript-cache", folder / "genes.cache"]
    command += ["--fasta", person / "reference.fa", "--sa-dir", databases, "--symbol"]
    subprocess.run(command, check=True, capture_output=True)
    said = {row["id"]: row for row in json.loads((folder / "said").read_text())}
    return {key: said[":".join(map(str, key))] for key in keys}


def values(answer: dict[str, Any], name: str) -> list[Any]:
    """Return what one source says about one change, once for each transcript."""
    return [t[name] for t in answer["transcript_consequences"] if name in t]


def test_scores_and_reports(answers: Answers, truth: dict[str, Any]) -> None:
    """A change has its own REVEL score and ClinVar report, and no other has one."""
    scores, reports = 0, 0
    for change in truth["changes"]:
        key = (change["chrom"], change["pos"], change["ref"], change["alt"])
        if key not in answers:
            continue
        found = {row["score"] for row in values(answers[key], "revel")}
        # fastVEP knows no transcript. Our file gives it the largest score, here the
        # one of another transcript. The step `annotate` chooses by transcript.
        assert found == (set() if change["revel"] is None else {0.99}), key
        scores += bool(found)
        said = {
            (*row["significance"], row["reviewStatus"])
            for row in values(answers[key], "clinvar")
        }
        report = change["clinvar"]
        assert bool(said) == bool(report), key
        reports += bool(said)
    assert scores > 1
    assert reports > 1


def test_each_source_answers(answers: Answers) -> None:
    """A source that fastVEP does not find gives no message. So ask each one."""
    for name in ("gnomad", "spliceAI", "phylop", "revel", "clinvar", "repeatmasker"):
        assert any(values(answer, name) for answer in answers.values()), name


def test_genes_answer(answers: Answers) -> None:
    """Each gene has its constraint, its disease and its ClinVar proteins."""
    genes: dict[str, Any] = {}
    for answer in answers.values():
        genes |= answer.get("genes", {})
    assert set(genes) == {gene.symbol for gene in GENES}
    first = genes[GENES[0].symbol]
    wanted = {"pLI": 0.99, "loeuf": 0.2, "misZ": 1.0, "synZ": 0.5}
    assert first["gnomad_genes"] == wanted
    assert all(gene["omim"]["phenotypes"] for gene in genes.values())
    assert first["clinvar_protein"]["proteinVariants"]
