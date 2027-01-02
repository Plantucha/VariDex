# SPDX-License-Identifier: Apache-2.0
"""Writes small genome files, and reads the tables that the program makes of them."""

import shutil
from dataclasses import replace
from pathlib import Path
from typing import Any

import duckdb
import pytest

import reader_compare
from database_folder import write_list
from person import bgzf
from varidex import reader
from varidex.config import Config
from varidex.run_folder import RunFolder

LENGTHS = {"chr21": 12_000, "chr22": 4_000, "chrX": 8_000}


def table(run: RunFolder, name: str) -> reader_compare.Rows:
    """Return the rows of one table of the step `read`."""
    return reader_compare.read_table(run.folder / "read", name)


def counts(run: RunFolder) -> dict[str, Any]:
    """Return the counts of the step."""
    facts = run.step_facts("read")
    assert facts is not None
    return dict(facts["facts"]["counts"])


def watch_databases(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """Return a list that gets the temporary folder of each database opened next."""
    folders = []
    connect = duckdb.connect

    def watched(*words: Any, **names: Any) -> Any:  # noqa: ANN401
        connection = connect(*words, **names)
        asked = connection.execute("SELECT current_setting('temp_directory')")
        ((folder,),) = asked.fetchall()
        folders.append(Path(folder))
        assert folders[-1].is_dir()
        return connection

    monkeypatch.setattr(duckdb, "connect", watched)
    return folders


class Genome:
    """Writes a small genome file with the rows of one test."""

    def __init__(self, rig: Config, folder: Path) -> None:
        """Use the databases of the made-up person."""
        self.rig, self.folder = rig, folder
        (folder / "results").mkdir(mode=0o700)
        found = (
            rig.database_folder / "reference-grch38-made-up" / "reference.fa"
        ).read_text()
        parts = [part.partition("\n") for part in found.split(">")[1:]]
        self.letters = {
            head.split()[0]: body.replace("\n", "") for head, _, body in parts
        }
        self.contigs = dict(LENGTHS)
        self.samples = ["MADE_UP"]

    def rename_contig(self, old: str, new: str) -> None:
        """Give a contig a shorter name, in databases of this test alone."""
        databases = self.folder / "db"
        shutil.copytree(self.rig.database_folder, databases)
        self.rig = replace(self.rig, database_folder=databases)
        for path in (databases / "reference-grch38-made-up").glob("reference.fa*"):
            text = path.read_text()
            # A space instead of the lost letter keeps each place of the index right.
            text = text.replace(f">{old}", f">{new}".ljust(len(old) + 1))
            path.write_text(text.replace(f"{old}\t", f"{new}\t"))
        self.letters[new] = self.letters.pop(old)
        self.contigs[new] = self.contigs.pop(old)

    def own_databases(self) -> Path:
        """Copy the databases, so that this test alone can change them."""
        databases = self.folder / "db"
        shutil.copytree(self.rig.database_folder, databases)
        self.rig = replace(self.rig, database_folder=databases)
        return databases

    def small_letters(self) -> None:
        """Write the reference in small letters, in databases of this test alone."""
        path = self.own_databases() / "reference-grch38-made-up" / "reference.fa"
        lines = path.read_text().splitlines(keepends=True)
        path.write_text("".join(x if x[0] == ">" else x.lower() for x in lines))

    def letter(self, chrom: str, pos: int) -> str:
        """Return the letter of the reference."""
        return self.letters[chrom][pos - 1]

    def other(self, chrom: str, pos: int) -> str:
        """Return a letter that the reference does not have there."""
        return "C" if self.letter(chrom, pos) != "C" else "A"

    def row(
        self,
        chrom: str,
        pos: int,
        alt: str | None = None,
        gt: str = "0/1",
        ref: str | None = None,
        mark: str = "PASS",
        info: str = "MQ=60",
        cells: str = "30:99:15,15",
    ) -> str:
        """Return one row. Without `alt` it is a change of one letter."""
        words = (chrom, pos, ".", ref or self.letter(chrom, pos))
        alt = alt or self.other(chrom, pos)
        return "\t".join(
            map(str, (*words, alt, "9", mark, info, "GT:DP:GQ:AD", f"{gt}:{cells}"))
        )

    def write(self, *rows: str, packed: bool = True) -> Config:
        """Write the file and return the settings for it."""
        lines = ["##file" + "format=VCFv4.2"]
        lines += [f"##contig=<ID={n},length={s}>" for n, s in self.contigs.items()]
        lines += ['##FILTER=<ID=FAIL,Description="Made-up mark">']
        for name, kind in (("END", "Integer"), ("MIN_DP", "Integer"), ("MQ", "Float")):
            lines.append(f'##INFO=<ID={name},Number=1,Type={kind},Description="x">')
        for name, number, kind in (
            ("GT", "1", "String"),
            ("DP", "1", "Integer"),
            ("GQ", "1", "Integer"),
            ("AD", "R", "Integer"),
        ):
            lines.append(
                f'##FORMAT=<ID={name},Number={number},Type={kind},Description="x">'
            )
        names = "CHROM POS ID REF ALT QUAL FILTER INFO FORMAT".split()
        lines += ["#" + "\t".join(names + self.samples), *rows]
        text = ("\n".join(lines) + "\n").encode()
        # A test can change its own copies of the databases.
        for copy in (self.folder / "db").glob("*"):
            write_list(copy)
        path = self.folder / "genome.vcf.gz"
        path.write_bytes(bgzf.pack(text) if packed else text)
        return replace(
            self.rig, genome_file=path, results_folder=self.folder / "results"
        )

    def read(self, *rows: str, **changes: Any) -> RunFolder:  # noqa: ANN401
        """Write the file. Read it with the program."""
        settings = replace(self.write(*rows), **changes)
        run = RunFolder(settings.results_folder, "small")
        assert reader.read_genome(settings, run)
        return run
