# SPDX-License-Identifier: Apache-2.0
"""The comparison with a private count file finds each wrong count and prints none."""

import gzip
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from made_genome import LENGTHS, Genome, watch_databases

import private_compare
from varidex import reader
from varidex.config import Config
from varidex.run_folder import RunFolder
from varidex.step_files import checksum

NAMES = """rows_in_the_file rows_on_other_contigs rows_on_main_contigs
rows_with_no_named_form rows_with_a_named_form rows_with_two_or_more_named_forms
bases_read_pass bases_read_fail bases_not_read named_forms forms_pass forms_fail
forms_single_letter forms_carried forms_not_carried forms_not_read forms_one_copy
forms_two_copies""".split()
MAIN = re.compile(r"(?:chr)?(?:\d\d?|X|Y|MT?)")


def count_by_hand(genome: Path) -> Counter[str]:
    """Count the rows of a genome file by the rules of the count file, without tools."""
    found: Counter[str] = Counter(dict.fromkeys(NAMES, 0))
    for line in gzip.decompress(genome.read_bytes()).decode().splitlines():
        if line[0] == "#":
            continue
        chrom, pos, _, ref, alts, _, mark, info, _, cells = line.split("\t")
        found["rows_in_the_file"] += 1
        if not MAIN.fullmatch(chrom):
            found["rows_on_other_contigs"] += 1
            continue
        found["rows_on_main_contigs"] += 1
        genotype = re.split(r"[/|]", cells.split(":")[0])
        word = "pass" if mark == "PASS" else "fail"
        named = [
            (number, alt)
            for number, alt in enumerate(alts.split(","), start=1)
            if alt not in (".", "*") and alt[0] != "<"
        ]
        if not named:
            found["rows_with_no_named_form"] += 1
            end = re.search(r"(?:^|;)END=(\d+)", info)
            last = int(end[1]) if end else int(pos) + len(ref) - 1
            kind = "bases_not_read" if "." in genotype else f"bases_read_{word}"
            found[kind] += last - int(pos) + 1
            continue
        found["rows_with_a_named_form"] += 1
        found["rows_with_two_or_more_named_forms"] += len(named) > 1
        for number, alt in named:
            found["named_forms"] += 1
            found[f"forms_{word}"] += 1
            found["forms_single_letter"] += len(ref) == len(alt) == 1
            copies = genotype.count(str(number))
            if "." in genotype:
                found["forms_not_read"] += 1
            elif copies:
                found["forms_carried"] += 1
                found["forms_two_copies" if copies == 2 else "forms_one_copy"] += 1
            else:
                found["forms_not_carried"] += 1
    return found


def write_expected(folder: Path, genome: Path, **changes: object) -> Path:
    """Write a right count file, with some of its parts changed."""
    content: dict[str, Any] = {
        "schema": "varidex.expected-counts/1",
        "genome_sha256": checksum(genome),
        "counts": dict(count_by_hand(genome)),
    }
    path = folder / "expected.json"
    path.write_text(json.dumps(content | changes))
    return path


def each_kind_of_row(genome: Genome) -> RunFolder:
    """Read a genome with a different number behind each name."""
    genome.contigs = {"chrUn_made_up": 900, **LENGTHS}
    row, other = genome.row, genome.other
    lost = ("chrUn_made_up", "5", ".", "A", "C", ".", "PASS", ".", "GT", "0/1")
    third = next(x for x in "ACGT" if x not in genome.letter("chr21", 760) + "AC")
    return genome.read(
        "\t".join(lost),
        row("chr21", 1, ".", "0/0", info="END=100;MIN_DP=9"),
        row("chr21", 101, ".", "0/0", info="END=107;MIN_DP=0"),
        row("chr21", 108, ".", "0/0", mark="FAIL", info="END=120;MIN_DP=0"),
        row("chr21", 121, ".", "0/0", mark="FAIL", info="END=137;MIN_DP=7"),
        row("chr21", 138, ".", "./.", info="END=156;MIN_DP=7"),
        row("chr21", 157, ".", "./.", mark="FAIL", info="END=179;MIN_DP=0"),
        row("chr21", 200, "<*>", "0/0", mark="."),
        row("chr21", 300, "<DEL>", info="END=328"),
        row("chr21", 340, "<DEL>", mark=".", info="END=370"),
        row("chr21", 380, "*", "./1"),
        row("chr21", 500),
        row("chr21", 510, gt="1/1", mark="FAIL"),
        row("chr21", 520, gt="0/0"),
        row("chr21", 530, gt="./1", mark="."),
        row("chr21", 540, gt="./."),
        row("chr21", 550, other("chr21", 550) + "TT"),
        row("chr21", 700, f"{other('chr21', 700)},*", "1/2", cells="30:99:0,9,9"),
        row("chr21", 760, f"{other('chr21', 760)},{third}", "1/2", cells="30:99:0,9,9"),
        row("chr21", 800, other("chr21", 800) + genome.letter("chr21", 801),
            ref=genome.letter("chr21", 800) + genome.letter("chr21", 801)),
        row("chrX", 400, gt="1"),
    )  # fmt: skip


def run_tool(
    capsys: pytest.CaptureFixture[str], run: RunFolder, expected: Path
) -> tuple[int, list[str]]:
    """Run the command and return its exit code and its lines."""
    capsys.readouterr()
    words = ["counts", "--run", str(run.folder), "--expected", str(expected)]
    code = private_compare.main(words)
    answer = capsys.readouterr()
    assert answer.err == ""
    return code, answer.out.splitlines()


def test_made_up_person(
    rig: Config, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The counts of the made-up person are those of a plain count of its rows."""
    run = RunFolder(rig.results_folder, "counted")
    assert reader.read_genome(rig, run)
    expected = write_expected(tmp_path, rig.genome_file)
    assert run_tool(capsys, run, expected) == (0, ["equal"])


def test_each_name(genome: Genome, capsys: pytest.CaptureFixture[str]) -> None:
    """All names agree, and a count that is wrong by one shows its name alone."""
    run = each_kind_of_row(genome)
    file = genome.folder / "genome.vcf.gz"
    right = count_by_hand(file)
    assert list(right) == NAMES
    assert all(right.values())
    expected = write_expected(genome.folder, file)
    assert run_tool(capsys, run, expected) == (0, ["equal"])
    for name in NAMES:
        wrong = {**right, name: right[name] + 1}
        expected = write_expected(genome.folder, file, counts=wrong)
        assert run_tool(capsys, run, expected) == (1, [f"different: {name}"])


def test_name_without_a_count(
    genome: Genome, capsys: pytest.CaptureFixture[str]
) -> None:
    """A name that the step cannot give is not compared, and then nothing is equal."""
    run = each_kind_of_row(genome)
    step = run.folder / "read" / "step.json"
    facts = json.loads(step.read_text())
    del facts["facts"]["counts"]["total"]["bases_in_gaps"]
    step.write_text(json.dumps(facts))
    file = genome.folder / "genome.vcf.gz"
    expected = write_expected(genome.folder, file)
    assert run_tool(capsys, run, expected) == (2, ["not compared: bases_not_read"])
    right = count_by_hand(file)
    right["forms_pass"] += 1
    expected = write_expected(genome.folder, file, counts=right)
    lines = ["different: forms_pass", "not compared: bases_not_read"]
    assert run_tool(capsys, run, expected) == (1, lines)


@pytest.mark.parametrize(
    ("changes", "text"),
    [
        ({"schema": "varidex.expected-counts/2"}, "another schema"),
        ({"genome_sha256": "0" * 64}, "another genome file"),
        ({"genome_sha256": "no hash 7777"}, "no SHA-256"),
        ({"genome_sha256": None}, "no SHA-256"),
        ({"more": 7777}, "three keys"),
        ({"counts": {"rows_in_the_file": 7777}}, "other names"),
        ({"counts": {"rows_in_the_file": 7777.5}}, "no whole number"),
        ({"counts": {"rows_in_the_file": True}}, "no whole number"),
        ({"counts": {"rows_in_the_file": -7777}}, "no whole number"),
        ({"counts": [7777]}, "no whole number"),
    ],
)
def test_wrong_count_file(
    genome: Genome,
    capsys: pytest.CaptureFixture[str],
    changes: dict[str, object],
    text: str,
) -> None:
    """A count file of another form or genome stops, and the text shows no number."""
    run = genome.read(genome.row("chr21", 500))
    expected = write_expected(genome.folder, genome.folder / "genome.vcf.gz", **changes)
    code, (line,) = run_tool(capsys, run, expected)
    assert code == 2
    assert line.startswith("not compared: ")
    assert text in line
    assert "7777" not in line


def test_rows_stay_in_the_run_folder(
    genome: Genome,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """What does not fit into memory goes into the private folder, and leaves it."""
    run = genome.read(genome.row("chr21", 500))
    before = set(run.folder.iterdir())
    folders = watch_databases(monkeypatch)
    expected = write_expected(genome.folder, genome.folder / "genome.vcf.gz")
    assert run_tool(capsys, run, expected) == (0, ["equal"])
    assert [folder.parent for folder in folders] == [run.folder]
    assert set(run.folder.iterdir()) == before


def test_any_other_error_repeats_nothing(
    genome: Genome,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An error that nobody foresaw shows its kind only, and no trace."""

    def broken(*_: object) -> None:
        raise ZeroDivisionError("7777 secret")

    run = genome.read(genome.row("chr21", 500))
    monkeypatch.setattr(private_compare, "read_expected", broken)
    words = "not compared: stopped with ZeroDivisionError"
    assert run_tool(capsys, run, genome.folder) == (2, [words])


def test_errors_repeat_nothing(
    genome: Genome, capsys: pytest.CaptureFixture[str]
) -> None:
    """An absent or broken file stops without its path and without its text."""
    run = genome.read(genome.row("chr21", 500))
    broken = genome.folder / "secret.json"
    words = "not compared: stopped with FileNotFoundError"
    assert run_tool(capsys, run, broken) == (2, [words])
    broken.write_text("7777 secret")
    words = "not compared: the count file is no JSON"
    assert run_tool(capsys, run, broken) == (2, [words])
    empty = RunFolder(genome.folder / "results", "empty")
    words = "not compared: the run has no step `read`"
    assert run_tool(capsys, empty, broken) == (2, [words])
    empty.folder.rmdir()
    words = "not compared: the folder of the run does not exist"
    assert run_tool(capsys, empty, broken) == (2, [words])
    assert not empty.folder.exists()
