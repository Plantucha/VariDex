# SPDX-License-Identifier: Apache-2.0
"""Write the genome file of the made-up person and the right answers for the reader.

The form is the one of `bcftools call -m --gvcf 10`: blocks with `END` and `MIN_DP`, and
one row for each position with few reads.
"""

from __future__ import annotations

from typing import Any

from person.changes import GAP, LOW_READS, Row, planned_rows
from person.genome import LENGTHS

SAMPLE = "MADE_UP_PERSON"
FIRST_READ = 101  # the start of each contig has no data
BLOCK = 700
FIFTH = 5
NEAR = 2

HEADER = """##FILTER=<ID=PASS,Description="All filters passed">
##FILTER=<ID=FAIL,Description="Made-up mark for a bad row">
##source=made-up person, no real genome
##INFO=<ID=INDEL,Number=0,Type=Flag,Description="The row is an insertion or deletion">
##INFO=<ID=DP,Number=1,Type=Integer,Description="Raw read depth">
##INFO=<ID=END,Number=1,Type=Integer,Description="Last position of the block">
##INFO=<ID=MIN_DP,Number=1,Type=Integer,Description="Lowest depth in the block">
##INFO=<ID=AC,Number=A,Type=Integer,Description="Copies of each changed form">
##INFO=<ID=AN,Number=1,Type=Integer,Description="Copies in the genotype">
##INFO=<ID=MQ,Number=1,Type=Float,Description="Average mapping quality">
##FORMAT=<ID=GT,Number=1,Type=String,Description="Genotype">
##FORMAT=<ID=PL,Number=G,Type=Integer,Description="Genotype likelihoods">
##FORMAT=<ID=DP,Number=1,Type=Integer,Description="Number of good bases">
##FORMAT=<ID=AD,Number=R,Type=Integer,Description="Good bases of each form">
##FORMAT=<ID=GQ,Number=1,Type=Integer,Description="Genotype quality">
"""


def _copies(genotype: str) -> list[int | None]:
    parts = genotype.replace("|", "/").split("/")
    return [None if part == "." else int(part) for part in parts]


def _likelihoods(genotype: str, forms: int) -> str:
    """Return made-up likelihoods: 0 for the genotype of the row, 200 for the rest."""
    carried = sorted(copy or 0 for copy in _copies(genotype))
    if len(carried) == 1:
        return ",".join("0" if i == carried[0] else "200" for i in range(forms))
    pairs = ([low, high] for high in range(forms) for low in range(high + 1))
    return ",".join("0" if pair == carried else "200" for pair in pairs)


def _change_line(row: Row) -> str:
    alts = (*row.alts, *row.symbolic)
    copies = _copies(row.genotype)
    counts = ",".join(str(copies.count(i + 1)) for i in range(len(alts)))
    called = sum(copy is not None for copy in copies)
    indel = "INDEL;" if any(len(alt) != len(row.ref) for alt in row.alts) else ""
    info = f"{indel}DP={row.depth};AC={counts};AN={called};MQ=60"
    quality = "." if row.quality is None else str(row.quality)
    cells = (
        row.genotype,
        _likelihoods(row.genotype, len(alts) + 1),
        str(row.depth),
        ",".join(map(str, row.counts)),
        quality,
    )
    return "\t".join(
        (
            *(row.chrom, str(row.pos), ".", row.ref, ",".join(alts), "150"),
            *("PASS" if row.passed else "FAIL", info, "GT:PL:DP:AD:GQ"),
            ":".join(cells),
        )
    )


def _block(chrom: str, start: int, end: int, number: int) -> dict[str, Any]:
    """Return one block. Each fifth block has the FAIL mark."""
    return {
        "chrom": chrom,
        "start": start,
        "end": end,
        "state": "read_fail" if number % FIFTH == FIFTH - 1 else "read_pass",
        "min_depth": 10 + number % 7,
        "min_gq": None,
    }


def _blocks(rows: list[Row]) -> list[dict[str, Any]]:
    """Cover each contig between the changes. The gap and the start stay open."""
    blocks: list[dict[str, Any]] = []
    for chrom, size in LENGTHS.items():
        borders = [row.pos for row in rows if row.chrom == chrom]
        edges = [(FIRST_READ, size)]
        if chrom == "chr21":
            edges = [
                (FIRST_READ, GAP[0] - 1),
                (GAP[1] + 1, LOW_READS[0] - 1),
                (LOW_READS[1] + 1, size),
            ]
        for first, last in edges:
            start = first
            stops = [pos for pos in borders if first <= pos <= last]
            for stop in [*stops, last + 1]:
                while start < stop:
                    end = min(start + BLOCK - 1, stop - 1)
                    blocks.append(_block(chrom, start, end, len(blocks)))
                    start = end + 1
                start = stop + 1
    return blocks


def _gaps() -> list[dict[str, Any]]:
    gaps = [(chrom, 1, FIRST_READ - 1) for chrom in LENGTHS] + [("chr21", *GAP)]
    return [
        {"chrom": chrom, "start": start, "end": end, "state": "not_read"}
        for chrom, start, end in sorted(gaps)
    ]


def _zygosity(copies: list[int | None], number: int) -> str | None:
    if number not in copies:
        return None
    if len(copies) == 1:
        return "hemi"
    if copies.count(number) == len(copies):
        return "hom"
    return "het" if 0 in copies else "two_forms"


def _kind(ref: str, alt: str) -> str:
    if len(ref) == len(alt):
        return "snv" if len(ref) == 1 else "mnv"
    return "ins" if len(ref) < len(alt) else "del"


def _distance(one: dict[str, Any], other: dict[str, Any]) -> int:
    """Return the way from the last base of a change to the first base of the next."""
    first, second = sorted((one, other), key=lambda answer: int(answer["pos"]))
    return int(second["pos"]) - int(first["pos"]) - len(first["ref"]) + 1


def _answers(rows: list[Row], file_rows: dict[tuple[str, int], int]) -> list[Any]:
    """Return the right line of the table `changes` for each named form."""
    answers: list[dict[str, Any]] = []
    for row in rows:
        copies = _copies(row.genotype)
        called = None not in copies
        for number, form in enumerate(row.forms, start=1):
            carried = number in copies
            state = "carried" if carried else "not_carried"
            share = row.counts[number] / sum(row.counts)
            answers.append(
                {
                    "cases": list(row.cases),
                    "chrom": row.chrom,
                    "pos": form.pos,
                    "ref": form.ref,
                    "alt": form.alt,
                    "src_row": file_rows[row.chrom, row.pos],
                    "src_pos": row.pos,
                    "src_ref": row.ref,
                    "src_alt": row.alts[number - 1],
                    "allele_no": number,
                    "gt_text": row.genotype,
                    "copies": copies.count(number) if called else None,
                    "state": state if called else "not_read",
                    "zygosity": _zygosity(copies, number),
                    "kind": _kind(form.ref, form.alt),
                    "filter_pass": row.passed,
                    "depth": row.depth,
                    "gq": row.quality,
                    "ad_ref": row.counts[0],
                    "ad_alt": row.counts[number],
                    "alt_share": round(share, 4),
                    "mq": 60.0,
                    "effects": form.effects,
                }
            )
    for answer in answers:
        answer["near_change"] = answer["state"] == "carried" and any(
            other["state"] == "carried"
            and other["chrom"] == answer["chrom"]
            and other["src_row"] != answer["src_row"]
            and _distance(answer, other) <= NEAR
            for other in answers
        )
    return answers


def make(contigs: dict[str, str]) -> tuple[str, dict[str, Any]]:
    """Return the genome file as text, and the right answers for its reader.

    Args:
        contigs: The made-up reference.
    """
    rows = planned_rows()
    lines = []
    for row in rows:
        on_reference = contigs[row.chrom][row.pos - 1 : row.pos - 1 + len(row.ref)]
        if on_reference != row.ref:
            raise ValueError(f"the plan and the reference differ: {row.cases}")
        lines.append((row.chrom, row.pos, _change_line(row)))
    blocks = _blocks(rows)
    for block in blocks:
        chrom, start, copies = block["chrom"], block["start"], "0/0"
        if chrom == "chrX":
            copies = "0"
        mark = "PASS" if block["state"] == "read_pass" else "FAIL"
        info = f"END={block['end']};MIN_DP={block['min_depth']}"
        letter = contigs[chrom][start - 1]
        cells = f"{mark}\t{info}\tGT:DP\t{copies}:{block['min_depth']}"
        lines.append((chrom, start, f"{chrom}\t{start}\t.\t{letter}\t.\t.\t{cells}"))
    single = []
    for pos in range(LOW_READS[0], LOW_READS[1] + 1):
        letter = contigs["chr21"][pos - 1]
        cells = "FAIL\tDP=4;AN=2;MQ=60\tGT:DP:AD\t0/0:4:4"
        lines.append(("chr21", pos, f"chr21\t{pos}\t.\t{letter}\t.\t90\t{cells}"))
        single.append({"chrom": "chr21", "pos": pos, "state": "read_fail", "depth": 4})
    lines.sort(key=lambda line: line[:2])
    numbers = {(chrom, pos): at for at, (chrom, pos, _) in enumerate(lines, start=1)}
    names = "".join(f"##contig=<ID={n},length={s}>\n" for n, s in LENGTHS.items())
    columns = "CHROM POS ID REF ALT QUAL FILTER INFO FORMAT".split()
    head = "##file" + "format=VCFv4.2\n" + HEADER + names
    head += "#" + "\t".join([*columns, SAMPLE]) + "\n"
    text = head + "".join(line + "\n" for _, _, line in lines)
    answers = {
        "rows": {
            "total": len(lines),
            "with_a_changed_form": len(rows),
            "reference_block": len(blocks),
            "reference_position": len(single),
        },
        "changes": _answers(rows, numbers),
        "blocks": blocks,
        "reference_positions": single,
        "gaps": _gaps(),
    }
    return text, answers
