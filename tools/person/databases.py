# SPDX-License-Identifier: Apache-2.0
"""Small made-up databases in the form of the public files, and their right answers."""

from __future__ import annotations

from typing import Any

from person import page_files
from person.genome import GENES, LENGTHS

MAX_NUMBER = 1_400_000  # made-up highest allele number
LOW_NUMBER = 20_000
OTHER_TRANSCRIPT = "ENST90000000099"  # not in the gene file
VCF_FIRST_LINE = "##file" + "format=VCFv4.2\n"
VCF_COLUMNS = "#" + "\t".join("CHROM POS ID REF ALT QUAL FILTER INFO".split()) + "\n"
ANCESTRIES = ("afr", "amr", "asj", "eas", "fin", "mid", "nfe", "sas", "remaining")

GNOMAD_KEYS = (
    ("AC", "A", "Integer"),
    ("AN", "1", "Integer"),
    ("AF", "A", "Float"),
    ("nhomalt", "A", "Integer"),
    ("AC_XY", "A", "Integer"),
    ("AN_XY", "1", "Integer"),
    ("nhomalt_XY", "A", "Integer"),
    ("grpmax", "A", "String"),
    ("AC_grpmax", "A", "Integer"),
    ("AN_grpmax", "A", "Integer"),
    ("AF_grpmax", "A", "Float"),
    ("fafmax_faf95_max", "A", "Float"),
    ("spliceai_ds_max", "1", "Float"),
    ("phylop", "1", "Float"),
    *((f"AF_{name}", "A", "Float") for name in ANCESTRIES),
    *((name, "0", "Flag") for name in ("lcr", "segdup", "non_par")),
)

# Copies of a common, a rare and a filtered change.
COMMON, RARE, FILTERED = 560_000, 14, 3


def _effect(change: dict[str, Any]) -> str:
    """Return the effect inside a gene, else an effect beside one."""
    names = sorted(change["effects"].values(), key=lambda x: "stream_gene" in x)
    return next(iter(names), "")


def _frequency(change: dict[str, Any], number: int) -> dict[str, Any]:
    """Choose the gnomAD answer. The four states come in turn, so each one is there."""
    fixed = {"synonymous_variant": "found", "stop_gained": "absent_and_read"}
    order = ("found", "absent_and_read", "absent_not_read", "filtered")
    state = fixed.get(_effect(change), order[number % len(order)])
    common = _effect(change) == "synonymous_variant"
    copies = {"found": COMMON if common else RARE, "filtered": FILTERED}.get(state)
    return {
        "state": state,
        "ac": copies,
        "an": LOW_NUMBER if state == "absent_not_read" else MAX_NUMBER,
        "af": None if copies is None else copies / MAX_NUMBER,
    }


def _clinvar(change: dict[str, Any]) -> dict[str, Any] | None:
    answers = {
        "stop_gained": ("Pathogenic", "reviewed_by_expert_panel", 3),
        "synonymous_variant": ("Benign", "criteria_provided,_single_submitter", 1),
        "frameshift_variant": (
            "Conflicting_classifications_of_pathogenicity",
            "criteria_provided,_conflicting_classifications",
            1,
        ),
        "missense_variant": (
            "Pathogenic/Likely_pathogenic",
            "criteria_provided,_multiple_submitters,_no_conflicts",
            2,
        ),
        "splice_donor_variant": (
            "Likely_pathogenic",
            "criteria_provided,_multiple_submitters,_no_conflicts",
            2,
        ),
    }
    if _effect(change) not in answers:
        return None
    says, review, stars = answers[_effect(change)]
    return {"says": says, "review": review, "stars": stars}


def add_answers(changes: list[dict[str, Any]]) -> None:
    """Write into each change what each database says about it."""
    for number, change in enumerate(changes):
        change["gnomad"] = _frequency(change, number)
        change["clinvar"] = _clinvar(change)
        missense = _effect(change) == "missense_variant"
        change["revel"] = round(0.5 + number / 100, 3) if missense else None


def _gnomad(changes: list[dict[str, Any]], chrom: str) -> str:
    text = VCF_FIRST_LINE
    for mark in ("PASS", "AC0", "AS_VQSR"):
        text += f'##FILTER=<ID={mark},Description="made-up">\n'
    for key, count, kind in GNOMAD_KEYS:
        text += f'##INFO=<ID={key},Number={count},Type={kind},Description="made-up">\n'
    for name, size in LENGTHS.items():
        text += f"##contig=<ID={name},length={size}>\n"
    text += VCF_COLUMNS
    # A change of other people, so that each contig has a row.
    other = {"state": "found", "ac": RARE, "an": MAX_NUMBER, "af": RARE / MAX_NUMBER}
    first = {"chrom": chrom, "pos": 5, "ref": "A", "alt": "T", "gnomad": other}
    for change in sorted([first, *changes], key=lambda c: (c["pos"], c["alt"])):
        answer = change["gnomad"]
        if change["chrom"] != chrom or answer["ac"] is None:
            continue
        share = f"{answer['af']:.5e}"
        facts = {
            "AC": answer["ac"],
            "AN": answer["an"],
            "AF": share,
            "nhomalt": answer["ac"] // 4,
            "AC_XY": answer["ac"] // 2,
            "AN_XY": answer["an"] // 2,
            "nhomalt_XY": answer["ac"] // 8,
            "grpmax": "nfe",
            "AC_grpmax": answer["ac"],
            "AN_grpmax": answer["an"],
            "AF_grpmax": share,
            "fafmax_faf95_max": share,
            **{f"AF_{name}": share for name in ANCESTRIES},
            "spliceai_ds_max": "0.01",
            "phylop": "2.5",
        }
        info = ";".join(f"{key}={value}" for key, value in facts.items())
        mark = "AS_VQSR" if answer["state"] == "filtered" else "PASS"
        place = f"{chrom}\t{change['pos']}\t.\t{change['ref']}\t{change['alt']}"
        text += f"{place}\t.\t{mark}\t{info}\n"
    return text


def _numbers(changes: list[dict[str, Any]]) -> str:
    """Return the allele number of each position that gnomAD looked at."""
    low = {
        (change["chrom"], change["pos"])
        for change in changes
        if change["gnomad"]["state"] == "absent_not_read"
    }
    text = "locus\tAN\toutside_broad_capture_region\toutside_ukb_capture_region"
    text += "\toutside_broad_calling_region\toutside_ukb_calling_region\n"
    for chrom, size in LENGTHS.items():
        for pos in range(1, size + 1):
            number = LOW_NUMBER if (chrom, pos) in low else MAX_NUMBER
            text += f"{chrom}:{pos}\t{number}\tfalse\tfalse\tfalse\tfalse\n"
    return text


def _clinvar_file(changes: list[dict[str, Any]]) -> str:
    text = VCF_FIRST_LINE + "##fileDate=2027-01-01\n##source=ClinVar\n"
    for key in ("AF_ESP", "AF_EXAC", "AF_TGP"):
        text += f'##INFO=<ID={key},Number=1,Type=Float,Description="made-up">\n'
    for key in (
        "ALLELEID",
        "CLNDN",
        "CLNREVSTAT",
        "CLNSIG",
        "CLNSIGCONF",
        "CLNVC",
        "GENEINFO",
        "MC",
    ):
        kind = "Integer" if key == "ALLELEID" else "String"
        text += f'##INFO=<ID={key},Number=.,Type={kind},Description="made-up">\n'
    for name, size in LENGTHS.items():
        text += f"##contig=<ID={name[3:]},length={size}>\n"
    text += VCF_COLUMNS
    rows = (change for change in changes if change["clinvar"])
    for number, change in enumerate(
        sorted(rows, key=lambda item: (item["chrom"], item["pos"])), start=90_000_001
    ):
        gene = next(iter(change["effects"]))
        answer = change["clinvar"]
        facts = (
            f"ALLELEID={number};CLNDN=Made-up_condition;CLNREVSTAT={answer['review']};"
            f"CLNSIG={answer['says']};CLNVC=Variation;GENEINFO={gene}:{number}"
        )
        if answer["says"].startswith("Conflicting"):
            facts += ";CLNSIGCONF=Pathogenic_(1)|Uncertain_significance_(1)"
        place = f"{change['chrom'][3:]}\t{change['pos']}\t{number}"
        text += f"{place}\t{change['ref']}\t{change['alt']}\t.\t.\t{facts}\n"
    return text


def _protein_reports(changes: list[dict[str, Any]]) -> str:
    """Return the second file of ClinVar, which has the names of protein changes."""
    names = (
        "#AlleleID Type Name GeneID GeneSymbol HGNC_ID ClinicalSignificance"
        " ClinSigSimple LastEvaluated RS#_(dbSNP) nsv/esv_(dbVar) RCVaccession"
        " PhenotypeIDS PhenotypeList Origin OriginSimple Assembly ChromosomeAccession"
        " Chromosome Start Stop ReferenceAllele AlternateAllele Cytogenetic"
        " ReviewStatus NumberSubmitters Guidelines TestedInGTR OtherIDs"
        " SubmitterCategories VariationID PositionVCF ReferenceAlleleVCF"
        " AlternateAlleleVCF"
    ).split()
    text = "\t".join(names).replace("_(", " (") + "\n"
    for number, change in enumerate(changes, start=91_000_001):
        if _effect(change) != "missense_variant":
            continue
        gene, pos = next(iter(change["effects"])), str(change["pos"])
        row = dict.fromkeys(names, "-") | {
            "#AlleleID": str(number),
            "Type": "single nucleotide variant",
            "Name": f"NM_9{number}.1({gene}):c.16G>A (p.Glu6Lys)",
            "GeneSymbol": gene,
            "ClinicalSignificance": "Pathogenic",
            "Assembly": "GRCh38",
            "Chromosome": change["chrom"][3:],
            "ReviewStatus": "reviewed by expert panel",
            "VariationID": str(number),
            "PositionVCF": pos,
            "ReferenceAlleleVCF": change["ref"],
            "AlternateAlleleVCF": change["alt"],
        }
        text += "\t".join(row.values()) + "\n"
    return text


def _mane() -> str:
    text = "#NCBI_GeneID\tEnsembl_Gene\tHGNC_ID\tsymbol\tname\tRefSeq_nuc\tRefSeq_prot"
    text += "\tEnsembl_nuc\tEnsembl_prot\tMANE_status\tGRCh38_chr\tchr_start"
    text += "\tchr_end\tchr_strand\n"
    for gene in GENES:
        text += f"GeneID:9000000{gene.number}\t{gene.id('G')}.1\tHGNC:9000000"
        text += f"{gene.number}\t{gene.symbol}\tmade-up gene\tNM_90000000{gene.number}"
        text += f".1\tNP_90000000{gene.number}.1\t{gene.id('T')}.1\t{gene.id('P')}.1"
        text += f"\tMANE Select\t{gene.chrom}\t{gene.start}\t{gene.end}"
        text += f"\t{gene.strand}\n"
    return text


def _scores(changes: list[dict[str, Any]]) -> tuple[str, str]:
    """Return the REVEL file and the AlphaMissense file."""
    revel = "chr,hg19_pos,grch38_pos,ref,alt,aaref,aaalt,REVEL,Ensembl_transcriptid\n"
    alpha = "# made-up\n#CHROM\tPOS\tREF\tALT\tgenome\tuniprot_id\ttranscript_id"
    alpha += "\tprotein_variant\tam_pathogenicity\tam_class\n"
    transcripts = {gene.symbol: gene.id("T") for gene in GENES}
    # A change of other people on the chromosome that has no gene.
    revel += f"22,.,5,A,T,E,V,0.5,{OTHER_TRANSCRIPT}\n"
    for change in changes:
        if change["revel"] is None:
            continue
        chrom, pos = change["chrom"], change["pos"]
        ref, alt, score = change["ref"], change["alt"], change["revel"]
        name = transcripts[next(iter(change["effects"]))]
        revel += f"{chrom[3:]},.,{pos},{ref},{alt},E,K,{score},{name}\n"
        # Another transcript, and another change at the same place.
        revel += f"{chrom[3:]},.,{pos},{ref},{alt},R,Q,0.99,{OTHER_TRANSCRIPT}\n"
        other = next(letter for letter in "ACGT" if letter not in (ref, alt))
        revel += f"{chrom[3:]},.,{pos},{ref},{other},E,V,0.98,{name}\n"
        alpha += f"{chrom}\t{pos}\t{ref}\t{alt}\thg38\tMADEUP\t{name}.1\tE6K"
        alpha += f"\t{score}\tambiguous\n"
        alpha += (
            f"{chrom}\t{pos}\t{ref}\t{alt}\thg38\tMADEUP\t{OTHER_TRANSCRIPT}.2\tR6Q"
        )
        alpha += "\t0.99\tlikely_pathogenic\n"
    return revel, alpha


def _gene_facts() -> dict[str, str]:
    constraint = "gene\tgene_id\ttranscript\tcanonical\tmane_select\tlof.pLI"
    constraint += "\tlof.oe_ci.upper\tmis.z_score\tmis.oe_ci.upper\tsyn.z_score"
    constraint += "\tgene_flags\tconstraint_flags\n"
    line = '"' + '","'.join(["+" * 9] * 10) + '"\n'
    clingen = '"MADE-UP CLINGEN GENE DISEASE VALIDITY"\n'
    clingen += '"FILE CREATED: 2027-01-01"\n' + line
    clingen += '"GENE SYMBOL","GENE ID (HGNC)","DISEASE LABEL","DISEASE ID (MONDO)",'
    clingen += '"MOI","SOP","CLASSIFICATION","ONLINE REPORT","CLASSIFICATION DATE",'
    clingen += '"GCEP"\n' + line
    gencc = "uuid\tgene_curie\tgene_symbol\tdisease_curie\tdisease_title"
    gencc += "\tclassification_title\tmoi_title\tsubmitter_title"
    gencc += "\tsubmitted_as_disease_id\n"
    for gene, pli, upper, says, way, disease in zip(
        GENES,
        ("0.99", "0.01", "0.50"),
        ("0.20", "1.30", "0.80"),
        ("Definitive", "Moderate", "Limited"),
        ("AD", "AR", "XL"),
        page_files.DISEASES,
        strict=True,
    ):
        constraint += f"{gene.symbol}\t{gene.id('G')}\t{gene.id('T')}\ttrue\ttrue"
        constraint += f"\t{pli}\t{upper}\t1.0\t0.9\t0.5\t[]\t[]\n"
        hgnc, mondo = f"HGNC:9000000{gene.number}", f"MONDO:9000000{gene.number}"
        clingen += f'"{gene.symbol}","{hgnc}","Made-up condition","{mondo}","{way}",'
        clingen += f'"SOP10","{says}","made-up report","2027-01-01","Made-up panel"\n'
        for row, sender, name in (
            (gene.number, "Made-up submitter", mondo),
            (f"{gene.number}-b", "Orphanet", f"Orphanet:{disease[0]}"),
        ):
            gencc += f"made-up-{row}\t{hgnc}\t{gene.symbol}\t{mondo}"
            gencc += f"\tMade-up condition\t{says}\t{way}\t{sender}\t{name}\n"
    return {
        "gnomad.constraint_metrics.tsv": constraint,
        "clingen_gene_validity.csv": clingen,
        "gencc-submissions.tsv": gencc,
    }


def make(changes: list[dict[str, Any]], repeat: tuple[str, int, int]) -> dict[str, str]:
    """Return the text of each database file by its name.

    Args:
        changes: The right answers, already with the answers of the databases.
        repeat: Contig, first and last position of the repeat.
    """
    chrom, first, last = repeat
    places = [(first, last, "(CA)n\tSimple_repeat\tSimple_repeat")]
    # A second repeat holds the last single letter that the person carries there.
    letter = max(
        change["pos"]
        for change in changes
        if (change["chrom"], change["state"]) == (chrom, "carried")
        and len(change["ref"]) == len(change["alt"]) == 1
    )
    places.append((letter - 4, letter + 5, "MADEUP\tLINE\tL1"))
    repeat_rows = "".join(
        f"585\t100\t0\t0\t0\t{chrom}\t{start - 1}\t{end}"
        f"\t-{LENGTHS[chrom] - end}\t+\t{name}\t1\t{end - start + 1}\t0\t1\n"
        for start, end, name in sorted(places)
    )
    revel, alpha = _scores(changes)
    entries = _clinvar_file(changes)
    sent, papers = page_files.clinvar(entries)
    ages, genes = page_files.orphanet()
    return {
        **{
            f"gnomad.exomes.sites.{name}.vcf.bgz": _gnomad(changes, name)
            for name in LENGTHS
        },
        "gnomad.exomes.allele_number_all_sites.tsv.bgz": _numbers(changes),
        "clinvar.vcf.gz": entries,
        "variant_summary.txt.gz": _protein_reports(changes),
        "MANE.GRCh38.v1.5.summary.txt.gz": _mane(),
        "revel_all_chromosomes.csv": revel,
        "AlphaMissense_hg38.tsv.gz": alpha,
        "rmsk.txt.gz": repeat_rows,
        **_gene_facts(),
        "submission_summary.txt.gz": sent,
        "var_citations.txt": papers,
        "en_product9_ages.xml": ages,
        "en_product6.xml": genes,
    }
