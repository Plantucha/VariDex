# SPDX-License-Identifier: Apache-2.0
"""Made-up files of Orphanet and ClinVar that only the page reads."""

from __future__ import annotations

from person.genome import GENES

DAY = "2027-01-01 08:00:00"
# One number at Orphanet for each gene, its ages and its kind of inheritance.
DISEASES = (
    ("900001", "Childhood", "Autosomal dominant"),
    ("900002", "Infancy", "Autosomal recessive"),
    ("900003", "Adult", "X-linked recessive"),
)
CAUSE = "Disease-causing germline mutation(s) in"


def _named(tag: str, name: str) -> str:
    return f'<{tag}><Name lang="en">{name}</Name></{tag}>'


def _file(rows: list[str]) -> str:
    body = "".join(f"<Disorder>{row}</Disorder>\n" for row in rows)
    head = f'<?xml version="1.0" encoding="UTF-8"?>\n<NJDBOR date="{DAY}">\n'
    return f"{head}<DisorderList>\n{body}</DisorderList>\n</NJDBOR>\n"


def orphanet() -> tuple[str, str]:
    """Return the file of the ages and the file of the genes."""
    ages, genes = [], []
    for gene, (code, age, way) in zip(GENES, DISEASES, strict=True):
        number = f"<OrphaCode>{code}</OrphaCode>"
        ages.append(
            number + _named("AverageAgeOfOnset", age) + _named("TypeOfInheritance", way)
        )
        for source, value in (
            ("Ensembl", gene.id("G")),
            ("HGNC", f"9000000{gene.number}"),
        ):
            number += (
                "<DisorderGeneAssociation><GeneExternalReferenceSourceAssociation>"
                f"<ExternalReferenceSource><Source>{source}</Source>"
                f"</ExternalReferenceSource><Reference>{value}</Reference>"
                "</GeneExternalReferenceSourceAssociation>"
                f"{_named('Type', CAUSE)}</DisorderGeneAssociation>"
            )
        genes.append(number)
    return _file(ages), _file(genes)


def clinvar(entries: str) -> tuple[str, str]:
    """Return who sent each entry, and its papers.

    Args:
        entries: The made-up VCF file of ClinVar.
    """
    names = (
        "VariationID ClinicalSignificance DateLastEvaluated Description"
        " SubmittedPhenotypeInfo ReportedPhenotypeInfo ReviewStatus CollectionMethod"
        " OriginCounts Submitter SCV SubmittedGeneSymbol ExplanationOfInterpretation"
        " SomaticClinicalImpact Oncogenicity ContributesToAggregateClassification"
    ).split()
    sent = "##A made-up file\n#VariationID:   the number\n#" + "\t".join(names) + "\n"
    papers = "#AlleleID\tVariationID\trs\tnsv\tcitation_source\tcitation_id"
    papers += "\torganization_ids\n"
    for line in entries.splitlines():
        if line.startswith("#"):
            continue
        number, facts = line.split("\t")[2], line.split("CLNSIG=")[1].split(";")[0]
        says = facts.split("/")[0].replace("_", " ")
        # An entry with two classes has one laboratory for each of them.
        pair = (
            ("Pathogenic", "Uncertain significance")
            if says.startswith("Conflicting")
            else (says, says)
        )
        for at, (word, day) in enumerate(
            zip(pair, ("Mar 04, 2025", "-"), strict=True), start=1
        ):
            row = dict.fromkeys(names, "-") | {
                "VariationID": number,
                "ClinicalSignificance": word,
                "DateLastEvaluated": day,
                "Description": 'A made-up "text" with one " sign',
                "ReviewStatus": "criteria provided, single submitter",
                "Submitter": f"Made-up Laboratory {at}",
                "SCV": f"SCV{999_999_999 - int(number)}{at}.1",
            }
            sent += "\t".join(row.values()) + "\n"
            # Two laboratories can name one paper.
            papers += f"1\t{number}\t\t\tPubMed\t{number}\t{at}\n"
        papers += f"1\t{number}\t\t\tNCBIBookShelf\tNBK{number}\t1\n"
    return sent, papers
