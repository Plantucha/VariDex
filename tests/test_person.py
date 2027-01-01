# SPDX-License-Identifier: Apache-2.0
"""The made-up person is equal for one seed, and its right answers are right."""

import gzip
import json
from pathlib import Path
from typing import Any

import pytest
from conftest import SEED

import make_person
import tool_compare
from person import genome, genome_file

# Each case that the brief of stage 0 names, and how truth.json calls it.
CASES = {
    "single letters": "single_letter",
    "insertions": "insertion",
    "deletions": "deletion",
    "two changed forms in one row": "two_forms_in_one_row",
    "a deletion in a repeat, not left-aligned": "deletion_in_repeat",
    "FAIL rows": "fail_row",
    "depth below 10": "low_depth",
    "quality below 20": "low_quality",
    "./.": "not_called",
    "haploid calls on X": "haploid_x",
    "reference blocks": "reference_block",
    "a gap with no data": "gap",
    "two changes next to each other": "next_to_each_other",
    "a contig without annotation": "contig_without_annotation",
}
COMPLEMENT = str.maketrans("ACGT", "TGCA")


def read_contigs(person: Path) -> dict[str, str]:
    """Read the reference."""
    parts = (person / "reference.fa").read_text(encoding="ascii").split(">")[1:]
    return {
        part.split("\n", 1)[0]: part.split("\n", 1)[1].replace("\n", "")
        for part in parts
    }


def read_rows(person: Path) -> list[list[str]]:
    """Read the rows of the genome file."""
    text = gzip.decompress((person / "genome.vcf.gz").read_bytes()).decode()
    return [line.split("\t") for line in text.splitlines() if line[0] != "#"]


def change_letters(letters: str, pos: int, ref: str, alt: str) -> str:
    """Put one change into a contig."""
    assert letters[pos - 1 : pos - 1 + len(ref)] == ref
    return letters[: pos - 1] + alt + letters[pos - 1 + len(ref) :]


def test_same_seed_same_bytes(person: Path) -> None:
    """One seed gives the same files, another seed gives another genome."""
    files = make_person.make_files(SEED)
    assert len(files) == 22
    for name, content in files.items():
        assert (person / name).read_bytes() == content
    other = make_person.make_files(SEED + 1)
    assert other["reference.fa"] != files["reference.fa"]


def test_each_case_is_there(truth: dict[str, Any]) -> None:
    """truth.json covers each case of the brief, with its defining fact."""
    for name, key in CASES.items():
        assert truth["cases"].get(key), name

    def of(case: str) -> list[dict[str, Any]]:
        return [truth["changes"][number] for number in truth["cases"][case]]

    assert all(not change["filter_pass"] for change in of("fail_row"))
    assert all(change["depth"] < 10 for change in of("low_depth"))
    assert all(change["gq"] < 20 for change in of("low_quality"))
    assert all(
        (change["state"], change["copies"]) == ("not_read", None)
        for change in of("not_called")
    )
    assert {change["gt_text"] for change in of("haploid_x")} == {"0", "1"}
    assert {change["kind"] for change in of("insertion")} == {"ins"}
    assert {change["kind"] for change in of("deletion")} == {"del"}
    assert all(change["pos"] < change["src_pos"] for change in of("deletion_in_repeat"))
    assert all(change["near_change"] for change in of("next_to_each_other"))
    assert sum(change["near_change"] for change in truth["changes"]) == 2
    assert all(change["effects"] == {} for change in of("contig_without_annotation"))


def test_copies_and_zygosity(truth: dict[str, Any]) -> None:
    """The copies of a form come from the genotype of the row."""
    found = {
        (change["gt_text"], change["allele_no"]): (
            change["copies"],
            change["state"],
            change["zygosity"],
        )
        for change in truth["changes"]
    }
    assert found == {
        ("0/1", 1): (1, "carried", "het"),
        ("1|0", 1): (1, "carried", "het"),
        ("1/1", 1): (2, "carried", "hom"),
        ("1/2", 1): (1, "carried", "two_forms"),
        ("1/2", 2): (1, "carried", "two_forms"),
        ("0/2", 1): (0, "not_carried", None),
        ("0/2", 2): (1, "carried", "het"),
        ("0/0", 1): (0, "not_carried", None),
        ("./.", 1): (None, "not_read", None),
        ("1", 1): (1, "carried", "hemi"),
        ("0", 1): (0, "not_carried", None),
    }


def test_left_aligned_form_is_the_same_change(
    person: Path, truth: dict[str, Any]
) -> None:
    """Both spellings of a change give the same letters, and no form is further left."""
    contigs = read_contigs(person)
    for change in truth["changes"]:
        letters = contigs[change["chrom"]]
        pos, ref, alt = change["pos"], change["ref"], change["alt"]
        source = (change["src_pos"], change["src_ref"], change["src_alt"])
        assert change_letters(letters, pos, ref, alt) == change_letters(
            letters, *source
        )
        if len(ref) == len(alt):
            continue
        assert ref[0] == alt[0]
        assert min(len(ref), len(alt)) == 1
        assert ref[-1] != alt[-1]


def test_rows_are_accounted_for(person: Path, truth: dict[str, Any]) -> None:
    """Each row of the file is in one group, and each position in one state."""
    rows = read_rows(person)
    counts = truth["rows"]
    assert len(rows) == counts["total"]
    assert counts["total"] == sum(n for key, n in counts.items() if key != "total")
    assert [(r[0], int(r[1])) for r in rows] == sorted((r[0], int(r[1])) for r in rows)
    for change in truth["changes"]:
        row = rows[change["src_row"] - 1]
        assert (row[0], int(row[1]), row[3]) == (
            change["chrom"],
            change["src_pos"],
            change["src_ref"],
        )
        assert row[4].split(",")[change["allele_no"] - 1] == change["src_alt"]
        assert row[9].split(":")[0] == change["gt_text"]
    seen: dict[tuple[str, int], int] = {}
    spans = [(b["chrom"], b["start"], b["end"]) for b in truth["blocks"]]
    spans += [(g["chrom"], g["start"], g["end"]) for g in truth["gaps"]]
    spans += [(p["chrom"], p["pos"], p["pos"]) for p in truth["reference_positions"]]
    spans += [
        (c, p, p) for c, p in {(c["chrom"], c["src_pos"]) for c in truth["changes"]}
    ]
    for chrom, start, end in spans:
        for pos in range(start, end + 1):
            seen[chrom, pos] = seen.get((chrom, pos), 0) + 1
    size = sum(genome.LENGTHS.values())
    assert len(seen) == size
    assert set(seen.values()) == {1}


def test_genes_code_for_a_protein(person: Path) -> None:
    """Each CDS in the gene file starts with ATG, ends with a stop, and has no other."""
    contigs = read_contigs(person)
    lines = (person / "genes.gff3").read_text(encoding="ascii").splitlines()
    parts: dict[str, list[list[str]]] = {}
    for line in lines:
        cells = line.split("\t")
        if len(cells) == 9 and cells[2] == "CDS":
            parts.setdefault(cells[8].split(";")[0], []).append(cells)
    assert len(parts) == len(genome.GENES)
    for cells_of_gene in parts.values():
        ordered = sorted(cells_of_gene, key=lambda cells: int(cells[3]))
        letters = "".join(
            contigs[f"chr{cells[0]}"][int(cells[3]) - 1 : int(cells[4])]
            for cells in ordered
        )
        if ordered[0][6] == "-":
            letters = letters.translate(COMPLEMENT)[::-1]
        codons = [letters[at : at + 3] for at in range(0, len(letters), 3)]
        assert codons[0] == "ATG"
        assert codons[-1] in genome.STOPS
        assert not set(codons[:-1]) & set(genome.STOPS)


def test_databases_hold_the_right_answers(person: Path, truth: dict[str, Any]) -> None:
    """A frequency, an absent one, a filtered one and an unread place are there."""
    states = {change["gnomad"]["state"] for change in truth["changes"]}
    assert states == {"found", "absent_and_read", "absent_not_read", "filtered"}
    folder = person / "databases"
    lines = {}
    for name in genome.LENGTHS:
        packed = (folder / f"gnomad.exomes.sites.{name}.vcf.bgz").read_bytes()
        for line in gzip.decompress(packed).decode().splitlines():
            if line[0] != "#":
                cells = line.split("\t")
                lines[cells[0], int(cells[1]), cells[3], cells[4]] = cells[6]
    for change in truth["changes"]:
        key = (change["chrom"], change["pos"], change["ref"], change["alt"])
        found = {"PASS": "found", "AS_VQSR": "filtered"}.get(lines.get(key, ""))
        state = change["gnomad"]["state"]
        assert found == (state if state in ("found", "filtered") else None)
    numbers = gzip.decompress(
        (folder / "gnomad.exomes.allele_number_all_sites.tsv.bgz").read_bytes()
    )
    assert numbers.count(b"\n") == 1 + sum(genome.LENGTHS.values())
    assert b"Pathogenic" in gzip.decompress((folder / "clinvar.vcf.gz").read_bytes())


def test_fastvep_says_the_right_effects(
    fastvep: Path, person: Path, truth: dict[str, Any], tmp_path: Path
) -> None:
    """The outside tool reads the files and agrees. A wrong gene turns this red."""
    right = tool_compare.right_effects(truth)
    assert len(right) > 30
    assert tool_compare.fastvep_effects(fastvep, person) == right
    for name in ("genome.vcf.gz", "reference.fa", "reference.fa.fai", "truth.json"):
        (tmp_path / name).write_bytes((person / name).read_bytes())
    genes = (person / "genes.gff3").read_text(encoding="ascii")
    lines = [line for line in genes.splitlines() if "MADEUP2" not in line]
    (tmp_path / "genes.gff3").write_text("\n".join(lines) + "\n", encoding="ascii")
    assert tool_compare.fastvep_effects(fastvep, tmp_path) != right


def test_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The command writes the folder, and never into a folder with content."""
    out = tmp_path / "out"
    words = ["--seed", "3", "--out", str(out)]
    assert make_person.main(words) == 0
    assert json.loads((out / "truth.json").read_text(encoding="utf-8"))["seed"] == 3
    before = (out / "truth.json").stat().st_mtime_ns
    assert make_person.main(words) == 1
    assert (out / "truth.json").stat().st_mtime_ns == before
    assert "not empty" in capsys.readouterr().err


def test_plan_that_does_not_fit_stops() -> None:
    """A planned change that is not on the reference is an error."""
    contigs = {name: "A" * size for name, size in genome.LENGTHS.items()}
    with pytest.raises(ValueError, match="differ"):
        genome_file.make(contigs)
