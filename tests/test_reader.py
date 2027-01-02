# SPDX-License-Identifier: Apache-2.0
"""The reader gives the right answer for each made-up row and loses no row."""

import gzip
import json
import re
import shutil
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from made_genome import LENGTHS, Genome, counts, table

import reader_compare
import repeat_run
from person import bgzf
from varidex import read_tables, reader
from varidex.config import Config
from varidex.run_folder import RunFolder


@pytest.fixture(scope="module")
def done(rig: Config) -> RunFolder:
    """Return the run on the made-up person."""
    run = RunFolder(rig.results_folder, "whole")
    assert reader.read_genome(rig, run)
    return run


def test_changes_equal_the_right_answers(
    done: RunFolder, truth: dict[str, Any]
) -> None:
    """Each column of each named form is the right one, and there is no other row."""
    found = table(done, "changes")
    columns = set(found[0]) - {"zygosity_reason"}
    right = reader_compare.right_changes(truth, columns)
    places = [(row["chrom"], row["pos"], row["ref"], row["alt"]) for row in found]
    assert places == sorted(places)
    for row in found:
        assert row.pop("zygosity_reason") is None

    def key(row: dict[str, Any]) -> tuple[int, int]:
        return row["src_row"], row["allele_no"]

    assert sorted(found, key=key) == sorted(right, key=key)


def test_coverage_equals_the_right_answers(
    done: RunFolder, truth: dict[str, Any]
) -> None:
    """Each block, each single position and each gap has its borders and its state."""
    assert table(done, "coverage") == reader_compare.right_coverage(truth)


def test_counts_equal_the_right_answers(done: RunFolder, truth: dict[str, Any]) -> None:
    """The counts of the step are those of the file."""
    found, rows = counts(done), truth["rows"]
    total = found["total"]
    assert found["rows_in_the_file"] == total["rows"] == rows["total"]
    assert total["rows_with_a_changed_form"] == rows["with_a_changed_form"]
    blocks = rows["reference_block"] + rows["reference_position"]
    assert total["rows_reference"] == blocks
    assert total["gaps"] == len(truth["gaps"])
    assert total["forms"] == len(truth["changes"])
    assert total["forms_left_out_any_other"] == len(truth["cases"]["symbolic_form"])
    assert total["changes_with_fail_mark"] == len(truth["cases"]["fail_row"])
    facts = done.step_facts("read")
    assert facts is not None
    for name in LENGTHS:
        assert facts["rows"][f"changes/{name}"] == found["by_chromosome"][name]["forms"]


def test_words_of_the_quality(done: RunFolder, truth: dict[str, Any]) -> None:
    """Each carried change has its word, its four facts and its hard regions."""
    found = {(row["src_row"], row["allele_no"]): row for row in table(done, "quality")}
    special = {
        "low_depth": ("doubtful", []),
        "low_quality": ("doubtful", []),
        "fail_row": ("poor", []),
        "phased": ("doubtful", ["low_mappability"]),
        "deletion_in_repeat": ("doubtful", ["tandem_repeat"]),
        "contig_without_annotation": ("doubtful", ["segmental_duplication"]),
    }
    carried = [row for row in truth["changes"] if row["state"] == "carried"]
    assert len(found) == len(carried)
    for row in carried:
        wanted: tuple[str, list[str]] = ("clear", [])
        for case in row["cases"]:
            wanted = special.get(case, wanted)
        answer = found[row["src_row"], row["allele_no"]]
        assert (answer["word"], answer["hard_regions"]) == wanted, row["cases"]
        assert answer["filter_pass"] is row["filter_pass"]
        assert answer["depth_ok"] is (row["depth"] >= 10)
        assert answer["gq_ok"] is (row["gq"] >= 20)


def test_json_of_the_step(done: RunFolder) -> None:
    """The step file is JSON and says what the run depends on."""
    facts = json.loads((done.folder / "read" / "step.json").read_text())
    assert set(facts["depends_on"]["databases"]) == {
        "reference-grch38",
        "giab-stratifications",
    }
    assert facts["depends_on"]["rules_version"].startswith("quality 1 ")
    inputs, tools = facts["depends_on"]["inputs"], facts["depends_on"]["tools"]
    assert set(inputs) == {"genome", "sex_chromosomes"}
    assert set(tools) == {"varidex", "duckdb", "bcftools"}


def test_the_sex_of_the_settings(genome: Genome) -> None:
    """The step file says what the settings name, or that they name nothing."""
    for sex, said in ((None, "not named"), ("XX", "XX")):
        run = genome.read(genome.row("chr21", 500), sex_chromosomes=sex)
        facts = json.loads((run.folder / "read" / "step.json").read_text())
        assert facts["depends_on"]["inputs"]["sex_chromosomes"] == said


def test_settings_of_duckdb(tmp_path: Path) -> None:
    """DuckDB may fetch nothing from another machine, and its files stay with us."""
    assert reader.settings(600, 2, tmp_path) == {
        "memory_limit": "600MB",
        "threads": 2,
        "temp_directory": str(tmp_path),
        "autoinstall_known_extensions": False,
        "autoload_known_extensions": False,
    }


@pytest.mark.parametrize(
    ("chrom", "pos", "gt", "sex", "wanted"),
    [
        ("chr21", 500, "./1", None, ("carried", None, None, "half_called")),
        ("chr21", 500, "0/.", None, ("not_read", None, None, None)),
        ("chr21", 500, ".", None, ("not_read", None, None, None)),
        ("chr21", 500, "1|1", None, ("carried", 2, "hom", None)),
        ("chrX", 500, "0/1", None, ("carried", 1, None, "sex_not_named")),
        ("chrX", 500, "1/1", None, ("carried", 2, None, "sex_not_named")),
        ("chrX", 500, "0/1", "XX", ("carried", 1, "het", None)),
        ("chrX", 500, "1/1", "XX", ("carried", 2, "hom", None)),
        ("chrX", 500, "1/1", "XY", ("carried", 2, "hemi", None)),
        ("chrX", 500, "0/1", "XY", ("carried", 1, None, "two_forms_on_one_copy")),
        ("chrX", 500, "1", None, ("carried", 1, "hemi", None)),
        ("chrX", 500, "0/0", None, ("not_carried", 0, None, None)),
    ],
)
def test_genotype(
    genome: Genome, chrom: str, pos: int, gt: str, sex: str | None, wanted: object
) -> None:
    """State, copies and zygosity come from the genotype, and a doubt has a reason."""
    run = genome.read(genome.row(chrom, pos, gt=gt), sex_chromosomes=sex)
    (row,) = table(run, "changes")
    names = ("state", "copies", "zygosity", "zygosity_reason")
    assert tuple(row[name] for name in names) == wanted
    assert row["gt_text"] == gt


def test_shared_region_of_x(genome: Genome, monkeypatch: pytest.MonkeyPatch) -> None:
    """In a region that X and Y share, each person has two copies."""
    row = genome.row("chrX", 500)
    monkeypatch.setitem(read_tables.SHARED_REGIONS, "chrX", ((400, 500),))
    assert table(genome.read(row), "changes")[0]["zygosity"] == "het"
    monkeypatch.setitem(read_tables.SHARED_REGIONS, "chrX", ((400, 499),))
    shutil.rmtree(genome.folder / "results" / "small")
    assert table(genome.read(row), "changes")[0]["zygosity"] is None


def test_forms_that_are_no_letters(genome: Genome) -> None:
    """A form that is no letter counts by its kind, and its row stays."""
    other = genome.other("chr21", 700)
    run = genome.read(
        genome.row("chr21", 500, "<*>", "0/0", cells="9:50:9,0"),
        genome.row("chr21", 600, "<DEL>", info="END=650"),
        genome.row("chr21", 650, "*", cells="30:99:15,15"),
        genome.row("chr21", 700, f"{other},*", "1/2", cells="30:99:0,15,15"),
        genome.row("chr21", 800, f"{genome.other('chr21', 800)},<*>", "1/2",
                   cells="30:99:0,15,15"),
    )  # fmt: skip
    found = counts(run)["total"]
    assert found["rows"] == 5
    assert found["rows_reference"] == 1
    assert found["rows_left_out_other_form"] == 1
    assert found["rows_left_out_spanning_deletion"] == 1
    assert found["forms_left_out_spanning_deletion"] == 2
    assert found["forms_left_out_any_other"] == 2
    rows = [(row["zygosity"], row["zygosity_reason"]) for row in table(run, "changes")]
    assert rows == [("two_forms", None), (None, "other_copy_not_named")]
    places = [(r["start"], r["end"], r["state"]) for r in table(run, "coverage")]
    assert places[:5] == [
        (1, 499, "not_read"),
        (500, 500, "read_pass"),
        (501, 699, "not_read"),
        (701, 799, "not_read"),
        (801, 12_000, "not_read"),
    ]


def test_blocks(genome: Genome) -> None:
    """A block without reads, without genotype or without PASS is not `read_pass`."""
    letter = genome.letter
    block = {"alt": ".", "gt": "0/0"}
    run = genome.read(
        genome.row("chr21", 1, **block, info="END=100;MIN_DP=0", cells=".:.:."),
        genome.row("chr21", 101, ".", "./.", info="END=200;MIN_DP=9", cells=".:.:."),
        genome.row("chr21", 201, **block, mark=".", info="END=300", cells="8:7:8"),
        genome.row("chr21", 250, **block, info="END=260;MIN_DP=5", cells=".:.:."),
        genome.row("chr21", 302, **block, info="END=12000;MIN_DP=5", cells=".:.:."),
    )
    assert letter("chr21", 1)
    names = ("start", "end", "state", "min_depth", "min_gq")
    found = [
        tuple(row[name] for name in names)
        for row in table(run, "coverage")
        if row["chrom"] == "chr21"
    ]
    assert found == [
        (1, 100, "not_read", 0, None),
        (101, 200, "not_read", 9, None),
        (201, 300, "read_fail", 8, 7),
        (250, 260, "read_pass", 5, None),
        (301, 301, "not_read", None, None),
        (302, 12_000, "read_pass", 5, None),
    ]


def test_block_without_a_depth(genome: Genome) -> None:
    """Only a block that gives its depth is read. The other one keeps an empty depth."""
    block = {"alt": ".", "gt": "0/0"}
    run = genome.read(
        genome.row("chr21", 1, **block, info="END=100", cells=".:50:."),
        genome.row("chr21", 101, **block, info="END=200;MIN_DP=5", cells=".:50:."),
        genome.row("chr21", 201, **block, mark="FAIL", info="END=300", cells=".:50:."),
        genome.row("chr21", 301, **block, info="END=12000", cells="7:50:."),
    )
    found = [
        (row["start"], row["state"], row["min_depth"])
        for row in table(run, "coverage")
        if row["chrom"] == "chr21"
    ]
    assert found == [
        (1, "not_read", None),
        (101, "read_pass", 5),
        (201, "not_read", None),
        (301, "read_pass", 7),
    ]
    total = counts(run)["total"]
    assert total["bases_without_reads_pass"] == 100
    assert total["bases_without_reads_fail"] == 100


def test_kinds_and_neighbours(genome: Genome) -> None:
    """Long forms have their kind. A neighbour counts up to 2 bases and not at 3."""
    ref = genome.letters["chr21"][499:503]
    swapped = "".join("C" if letter != "C" else "A" for letter in ref)
    first, second = genome.other("chr21", 700), genome.other("chr21", 702)
    run = genome.read(
        genome.row("chr21", 500, swapped, ref=ref),
        genome.row("chr21", 600, swapped[:1] + "GTGT", ref=genome.letter("chr21", 600)),
        genome.row("chr21", 700, first),
        genome.row("chr21", 702, second),
        genome.row("chr21", 705),
        genome.row("chr21", 706, gt="0/0"),
    )
    found = {row["src_pos"]: row for row in table(run, "changes")}
    assert found[500]["kind"] == "mnv"
    assert found[600]["kind"] in ("other", "ins")
    near = {pos: row["near_change"] for pos, row in found.items() if pos >= 700}
    assert near == {700: True, 702: True, 705: False, 706: False}


def test_absent_facts_give_the_word_unknown(genome: Genome) -> None:
    """A fact that the file does not have is null, and the word says it."""
    run = genome.read(
        genome.row("chr21", 500, mark=".", info=".", cells="30:99:15,15"),
        genome.row("chr21", 600, cells=".:99:15,15"),
        genome.row("chr21", 700, cells="30:.:15,15"),
        genome.row("chr21", 800, cells="30:99:."),
        genome.row("chr21", 900, cells="30:99:15,."),
        genome.row("chr21", 950, cells="30:99:0,0"),
        genome.row("chr21", 990, cells="3:9:."),
        genome.row("chr21", 995, mark="FAIL", cells=".:.:."),
    )
    words = [row["word"] for row in table(run, "quality")]
    assert words == ["unknown"] * 6 + ["poor"] * 2
    found = table(run, "changes")
    assert found[0]["filter_pass"] is None
    assert found[0]["mq"] is None
    assert [row["alt_share"] for row in found[3:6]] == [None] * 3


@pytest.mark.parametrize(
    ("gt", "counts_text", "word"),
    [
        ("0/1", "75,25", "clear"),
        ("0/1", "76,24", "doubtful"),
        ("0/1", "25,75", "clear"),
        ("0/1", "24,76", "doubtful"),
        ("1/1", "15,85", "clear"),
        ("1/1", "16,84", "doubtful"),
    ],
)
def test_share_limits(genome: Genome, gt: str, counts_text: str, word: str) -> None:
    """The share has other limits for one copy and for two."""
    row = genome.row("chr21", 500, gt=gt, cells=f"100:99:{counts_text}")
    assert table(genome.read(row), "quality")[0]["word"] == word


def test_rows_on_other_contigs(genome: Genome) -> None:
    """Rows outside the main contigs count by name."""
    genome.contigs = {"chrUn_made_up": 900, **LENGTHS}
    lost = "\t".join(
        ("chrUn_made_up", "5", ".", "A", "C", ".", "PASS", ".", "GT", "0/1")
    )
    run = genome.read(lost, genome.row("chr21", 500))
    found = counts(run)
    assert found["rows_on_other_contigs"] == {"chrUn_made_up": 1}
    assert found["rows_in_the_file"] == 2
    assert table(run, "changes")[0]["src_row"] == 2


@pytest.mark.parametrize(
    ("cells", "word"),
    [
        ("10:20:5,5", "clear"),
        ("9:20:5,5", "doubtful"),
        ("10:19:5,5", "doubtful"),
        ("9:19:5,5", "poor"),
    ],
)
def test_depth_and_quality_limits(genome: Genome, cells: str, word: str) -> None:
    """A limit itself is good, one below it is not, and two faults are poor."""
    run = genome.read(genome.row("chr21", 500, cells=cells))
    assert table(run, "quality")[0]["word"] == word


@pytest.mark.parametrize(
    ("sex", "zygosity", "reason"),
    [("XX", None, "y_with_xx"), ("XY", "hemi", None), (None, None, "sex_not_named")],
)
def test_change_on_y(
    genome: Genome, sex: str | None, zygosity: str | None, reason: str | None
) -> None:
    """A change on Y of a person with two X has no zygosity, and the reason says it."""
    genome.rename_contig("chr22", "chrY")
    run = genome.read(genome.row("chrY", 500, gt="1/1"), sex_chromosomes=sex)
    (row,) = table(run, "changes")
    assert (row["state"], row["zygosity"]) == ("carried", zygosity)
    assert row["zygosity_reason"] == reason


def test_short_names_give_the_same_tables(
    rig: Config, done: RunFolder, tmp_path: Path
) -> None:
    """A file with the names 21, 22 and X gives each byte of the tables again."""
    text = gzip.decompress(rig.genome_file.read_bytes()).decode()
    text, count = re.subn(r"(?m)^(##contig=<ID=)?chr(?=\d|X)", r"\1", text)
    assert count > len(LENGTHS)
    path = tmp_path / "short.vcf.gz"
    path.write_bytes(bgzf.pack(text.encode()))
    (tmp_path / "results").mkdir(mode=0o700)
    run = RunFolder(tmp_path / "results", "short")
    assert reader.read_genome(replace(rig, genome_file=path), run)
    assert counts(run) == counts(done)
    for name in reader.TABLES:
        right = repeat_run.read_folder(done.folder / "read" / name)
        assert repeat_run.read_folder(run.folder / "read" / name) == right
        assert len(right) == len(LENGTHS)


@pytest.mark.parametrize("name", ["chrM", "chrMT", "MT", "M"])
def test_names_of_the_mitochondrion(genome: Genome, name: str) -> None:
    """Each name of it becomes chrM, and no row of it counts as another contig."""
    genome.rename_contig("chr22", "chrM")
    row = genome.row("chrM", 300, gt="1", cells="30:99:0,30")
    genome.contigs[name] = genome.contigs.pop("chrM")
    run = genome.read(row.replace("chrM", name, 1))
    assert [found["chrom"] for found in table(run, "changes")] == ["chrM"]
    assert counts(run)["rows_on_other_contigs"] == {}
    assert counts(run)["by_chromosome"]["chrM"]["rows"] == 1
