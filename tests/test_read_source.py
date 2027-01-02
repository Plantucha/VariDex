# SPDX-License-Identifier: Apache-2.0
"""How the program reads what bcftools says."""

import subprocess
from pathlib import Path

import pytest

from varidex import read_source

# One program that never stops by itself. It ends when nobody reads any more.
ENDLESS = ("yes",)


def _program(folder: Path, text: str) -> Path:
    """Write a program that takes the place of bcftools."""
    path = folder / "bcftools"
    path.write_text(f"#!/bin/sh\n{text}\n", encoding="utf-8")
    path.chmod(0o700)
    return path


@pytest.mark.parametrize("name", ["chr23", "chr0", "chrUn", "24", "chrZ"])
def test_no_main_contig(name: str) -> None:
    """A person has 22 numbered chromosomes, X, Y and the small one."""
    assert read_source.main_name(name) is None


def test_the_contigs() -> None:
    """The program reads 25 contigs in this order."""
    assert (
        *(f"chr{number}" for number in range(1, 23)),
        "chrX",
        "chrY",
        "chrM",
    ) == read_source.MAIN_CONTIGS


def test_header(tmp_path: Path) -> None:
    """A line of a contig gives the name and the length. A sample is a last column."""
    head = (
        "##contig=<ID=chr1,length=12>\n"
        "##contig=<length=34,ID=chr2>\n"
        "##contig=<ID=chr3,length=x>\n"
        "##contig=<ID=chr4>\n"
        "##contig=<length=56,ID=chrX>\n"
    )
    (tmp_path / "head").write_text(head, encoding="utf-8")
    program = _program(tmp_path, f"cat {tmp_path}/head")
    found = read_source.read_header(program, Path("x"))
    contigs = {"chr1": 12, "chr2": 34, "chr3": None, "chr4": None, "chrX": 56}
    assert found == read_source.Header(contigs, 0)


@pytest.mark.parametrize("length", ["\u00b2", "9" * 19, "9" * 5000, "-1", ""])
def test_length_that_is_no_usual_number(tmp_path: Path, length: str) -> None:
    """A small raised 2 counts as a digit in Python, and 5,000 digits stop it."""
    (tmp_path / "head").write_text(
        f"##contig=<ID=chr1,length={length}>\n", encoding="utf-8"
    )
    program = _program(tmp_path, f"cat {tmp_path}/head")
    assert read_source.read_header(program, Path("x")).contigs == {"chr1": None}


@pytest.mark.parametrize("letter", ["\v", "\f", "\x1c", "\x85", "\u2028"])
def test_name_with_the_end_of_a_line(tmp_path: Path, letter: str) -> None:
    """Python ends a line at more letters than bcftools does."""
    name = f"odd{letter}name"
    (tmp_path / "head").write_text(f"##contig=<ID={name},length=7>\n", "utf-8")
    (tmp_path / "rows").write_text(f"{name}\t7\t3\n", encoding="utf-8")
    program = _program(
        tmp_path,
        f'case "$1" in view) cat {tmp_path}/head;; *) cat {tmp_path}/rows;; esac',
    )
    assert read_source.read_header(program, Path("x")).contigs == {name: 7}
    assert read_source.count_rows(program, Path("x"), Path("y")) == {name: 3}


@pytest.mark.parametrize("people", [0, 1, 3])
def test_people_of_a_file(tmp_path: Path, people: int) -> None:
    """Each column after the first nine is one person."""
    columns = ["#CHROM", *"abcdefgh", *(f"person{n}" for n in range(people))]
    (tmp_path / "head").write_text("\t".join(columns) + "\n", encoding="utf-8")
    program = _program(tmp_path, f"cat {tmp_path}/head")
    assert read_source.read_header(program, Path("x")).samples == people


def test_header_with_a_strange_letter(tmp_path: Path) -> None:
    """A byte that is no text stops nothing."""
    program = _program(tmp_path, r"printf '##a=\377\n##contig=<ID=chr1,length=5>\n'")
    assert read_source.read_header(program, Path("x")).contigs == {"chr1": 5}


def test_the_name_of_the_fault(tmp_path: Path) -> None:
    """The message names the part of bcftools that stopped."""
    program = _program(tmp_path, "exit 3")
    with pytest.raises(read_source.ReadError, match=r"^bcftools view did not work$"):
        read_source.read_header(program, Path("x"))


@pytest.mark.parametrize("commands", [(ENDLESS,), (ENDLESS, ("true",))])
def test_nobody_reads_the_rest(
    commands: tuple[tuple[str, ...], ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A program gets its end when the next one stops. So nothing waits for ever."""
    wait = subprocess.Popen.wait
    monkeypatch.setattr(subprocess.Popen, "wait", lambda job: wait(job, timeout=5))
    with (
        pytest.raises(read_source.ReadError, match=r"^bcftools stopped"),
        read_source.stream(*commands),
    ):
        pass
