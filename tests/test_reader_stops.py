# SPDX-License-Identifier: Apache-2.0
"""The reader refuses a file that is not right, and it says so without a genotype."""

import json
import re
import signal
import subprocess
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from made_genome import LENGTHS, Genome

from varidex import cli, quality, read_source, read_tables, reader, workers
from varidex.config import Config
from varidex.databases import DatabaseError
from varidex.read_source import ReadError
from varidex.run_folder import RunFolder

Change = Callable[[Genome], Config]


def _samples(genome: Genome) -> Config:
    genome.samples = ["A", "B"]
    return genome.write(genome.row("chr21", 500) + "\t0/1:9:9:9,9")


def _contigs(**contigs: int) -> Change:
    def change(genome: Genome) -> Config:
        genome.contigs = contigs
        return genome.write()

    return change


def _rows_on_21(**contigs: int) -> Change:
    def change(genome: Genome) -> Config:
        genome.contigs = contigs
        return genome.write(genome.row("chr21", 500))

    return change


def _rows(*rows: dict[str, Any], packed: bool = True) -> Change:
    def change(genome: Genome) -> Config:
        lines = [genome.row("chr21", **row) for row in rows]
        return genome.write(*lines, packed=packed)

    return change


def _wrong_letter(genome: Genome) -> Config:
    other = genome.other("chr21", 500)
    return genome.write(
        genome.row("chr21", 500, "G" if other != "G" else "T", ref=other)
    )


def _no_region_database(genome: Genome) -> Config:
    return replace(genome.write(), database_folder=genome.folder)


def _no_number(genome: Genome) -> Config:
    """Make DuckDB stop on a field. Its own message would repeat the row."""
    settings = genome.write(genome.row("chr21", 500))
    script = genome.folder / "bcftools"
    real = settings.tools.bcftools
    script.write_text(
        f'#!/bin/sh\ncase "$*" in *query*MIN_DP*) printf "chr21\\tSECRET\\n";;'
        f' *) exec {real} "$@";; esac\n'
    )
    script.chmod(0o700)
    return replace(settings, tools=replace(settings.tools, bcftools=script))


@pytest.mark.parametrize(
    ("change", "words"),
    [
        (_samples, "2 samples, not one"),
        (_contigs(chr21=12_001), "another genome build: the length of chr21"),
        (_contigs(chr1=12_000), "another genome build: the length of chr1"),
        (_contigs(scaffold_21=12_000, chrUn=9), "names no main contig, such as chr1"),
        (_contigs(**{"21": 48_129_895, "X": 155_270_560}), "build: the length of 21"),
        (_contigs(chr21=12_000, **{"21": 12_000}), "in two forms: chr21 and 21"),
        (_contigs(M=16_569, MT=16_569), "in two forms: M and MT"),
        (_rows_on_21(chr22=4_000), "there are rows on chr21, and the header"),
        (_rows_on_21(**{"21": 12_000}), "there are rows on chr21, and the header"),
        (_wrong_letter, "a REF letter differs from the reference"),
        (_rows({"pos": 500, "gt": "0/0/1"}), "more than two copies"),
        (_rows({"pos": 500, "gt": "0/2"}), "a form that the row does not have"),
        (_rows({"pos": 500}, {"pos": 400}), "did not work"),
        (
            _rows({"pos": 500, "alt": ".", "gt": "0/0", "info": "END=12001"}),
            "after the",
        ),
        (
            _rows({"pos": 500, "alt": ".", "gt": "0/0", "info": "END=400"}),
            "ends before it starts",
        ),
        (_rows({"pos": 500}, packed=False), "did not work"),
        (_no_region_database, "database reference-grch38: absent"),
        (_no_number, "DuckDB stopped with"),
    ],
)
def test_refusal(
    genome: Genome, change: Change, words: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """The reader refuses a wrong file. The text names no place and no letter."""
    settings = change(genome)
    run = RunFolder(settings.results_folder, "small")
    with pytest.raises((ReadError, DatabaseError), match=re.escape(words)) as caught:
        reader.read_genome(settings, run)
    assert run.step_facts("read") is None
    left = {path.name for path in run.folder.iterdir()}
    with_numbers = isinstance(caught.value, ReadError) and caught.value.numbers
    assert left == ({"read.faults.json"} if with_numbers else set())
    told = str(caught.value) + "".join(capsys.readouterr())
    assert "SECRET" not in told
    # A cause would print the text of DuckDB, and that can repeat a row.
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None or caught.value.__suppress_context__
    assert not re.search(r"(?<!\d)(?:400|500)(?!\d)", told)


def test_fault_stops_the_jobs_that_wait(
    rig: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After a fault in one chromosome, no other one starts."""
    started = []

    def fail(_config: Config, job: read_tables.Job, *_more: object) -> dict[str, int]:
        started.append(job.chrom)
        time.sleep(0.05)
        raise ReadError("made up")

    one = workers.Plan(1, "made up")
    monkeypatch.setattr(workers, "plan", lambda *_words: one)
    monkeypatch.setattr(reader, "_make_chromosome", fail)
    with pytest.raises(ReadError, match=r"^made up$"):
        reader.read_genome(rig, RunFolder(rig.results_folder, "stops"))
    assert len(started) < len(LENGTHS)


@pytest.mark.parametrize(
    ("name", "old", "new", "words"),
    [
        ("SOURCE_SQL", "FROM raw", "FROM raw LIMIT 5", "index and rows read"),
        ("COVERAGE_SQL", "k.kind = 'reference'", ("k.kind = 'reference'"
         " AND s.filter = 'PASS'"), "used or left out"),
        ("CHANGES_SQL", "WHERE f.alt_kind = 'letters'", ("WHERE f.alt_kind = 'letters'"
         " AND f.allele_no = 1"), "named forms and rows"),
    ],
)  # fmt: skip
def test_lost_row_stops_the_step(
    rig: Config,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    old: str,
    new: str,
    words: str,
) -> None:
    """When the program itself loses a row, the count finds it."""
    sql = getattr(read_tables, name)
    assert sql.count(old) == 1
    monkeypatch.setattr(read_tables, name, sql.replace(old, new))
    run = RunFolder(rig.results_folder, "lost")
    with pytest.raises(ReadError, match=words) as caught:
        reader.read_genome(rig, run)
    assert str(caught.value).endswith("are not equal")
    ((chrom, numbers),) = json.loads(
        (run.folder / "read.faults.json").read_text()
    ).items()
    assert str(caught.value).startswith(f"{chrom}: ")
    ((first, second),) = numbers.values()
    assert first != second


def test_second_run_does_nothing_and_a_change_runs_again(
    genome: Genome, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The step is done once. A changed config, file or limit makes it run again."""
    settings = genome.write(genome.row("chrX", 500))
    run = RunFolder(settings.results_folder, "small")
    assert reader.read_genome(settings, run)
    assert not reader.read_genome(settings, run)
    with_sex = replace(settings, sex_chromosomes="XX")
    assert reader.read_genome(with_sex, run)
    assert reader.read_genome(settings, run)
    limits = tmp_path / "quality.toml"
    limits.write_text(quality.QUALITY_FILE.read_text() + "# other\n")
    other = quality.load(limits)
    monkeypatch.setattr(quality, "load", lambda: other)
    assert reader.read_genome(settings, run)
    genome.write(genome.row("chrX", 501))
    assert reader.read_genome(settings, run)


def test_command(rig: Config, capsys: pytest.CaptureFixture[str]) -> None:
    """`varidex read` ends with 0 or 1 and prints no count of the person."""
    words = ["--config", str(rig.results_folder.parent / "config.toml"), "read"]
    assert cli.main([*words, "--run", "command"]) == 0
    told = capsys.readouterr().out
    assert "each input row has its place" in told
    assert cli.main([*words, "--run", "command"]) == 0
    assert "nothing changed" in capsys.readouterr().out
    assert cli.main([*words, "--run", "../out"]) == 1
    assert "not allowed" in capsys.readouterr().err


def test_command_without_a_genome_file(
    rig: Config, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An absent genome file is an error that names no path."""
    path = tmp_path / "config.toml"
    text = (rig.results_folder.parent / "config.toml").read_text()
    path.write_text(text.replace("genome.vcf.gz", "absent.vcf.gz"))
    assert cli.main(["--config", str(path), "read", "--run", "none"]) == 1
    told = capsys.readouterr().err
    assert "not readable" in told
    assert "absent.vcf.gz" not in told


def test_stream_reports_each_program(bcftools: Path) -> None:
    """A fault of the first program counts, also when the last one worked."""
    with (
        pytest.raises(ReadError, match="bcftools stopped"),
        read_source.stream([bcftools, "view", "/absent"], ["cat"]) as path,
    ):
        Path(path).read_bytes()


def test_header_without_a_length() -> None:
    """Without the length nobody knows the genome build, so the reader stops."""
    header = read_source.Header({"chr1": None}, 1)
    with pytest.raises(ReadError, match="gives no length for chr1"):
        read_source.check_header(header, {})


def test_program_without_a_pipe(monkeypatch: pytest.MonkeyPatch) -> None:
    """A program that starts and gives no output does not stay behind."""
    started = []

    class NoPipe(subprocess.Popen[bytes]):
        def __init__(self, words: list[str], **_: object) -> None:
            super().__init__(words, stdin=subprocess.DEVNULL)
            started.append(self)

    monkeypatch.setattr(subprocess, "Popen", NoPipe)
    with pytest.raises(AssertionError), read_source.stream(["sleep", "60"]):
        pass
    assert [job.returncode for job in started] == [-signal.SIGKILL]
