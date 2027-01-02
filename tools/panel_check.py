#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the program on the changes of the expert panels, and compare the verdicts.

panel_check.py --config FILE --out DIR

The set is public. First it proves that no rule sees the own record of a change. For
that, the step `rules` runs again after one record of each gene left all its tables.
Only then it compares our verdicts with the panels.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import duckdb

import database_folder
import panel_compare
from panel_compare import FAILED, UNKNOWN, CompareError
from run_list import name_databases, write_list
from varidex import annotate, config, databases, judge, reader
from varidex.annotate import annotate_genome
from varidex.config import Config
from varidex.run_folder import RunFolder, StepError

MEMORY = "2GB"
TABLE = "clinvar.parquet"
REPORTS = "clinvar"
VCF_FIRST_LINE = "##file" + "format=VCFv4.2"
HEADER = (
    VCF_FIRST_LINE,
    "##source=public changes of ClinVar, no person",
    '##FILTER=<ID=PASS,Description="All filters passed">',
    '##FORMAT=<ID=GT,Number=1,Type=String,Description="Genotype">',
)
CELLS = "'.', 'PASS', '.', 'GT', '0/1'"

# One record of each gene: the harmful one with the lowest number, because the counts
# for a gene read only harmful ones. The changes that cut the protein and the others ask
# other rules, so each group has its own run. A record with two genes could change the
# counts of another gene.
GROUPS = {"cut": True, "other": False}
SAMPLE_SQL = """
CREATE OR REPLACE TABLE sample AS
SELECT * FROM panel WHERE side IS NOT NULL AND len(genes) = 1 AND cuts = $cuts
QUALIFY row_number() OVER (PARTITION BY genes[1]
    ORDER BY side = 'harmful' DESC, variation_id) = 1
"""

# What the rules said in the two runs. The opinion of fastVEP is not a part: it reads
# ClinVar by itself.
SAME = {
    "criteria": "gene_id, rule, state, strength, reason, evidence",
    "verdicts": "gene_id, class, reason, points, harmful, harmless, dropped,"
    " clinvar_harmful, against_clinvar",
}


def write_genome(
    connection: duckdb.DuckDBPyConnection, settings: Config, target: Path
) -> None:
    """Write the changes of the set as a genome file, each with one copy.

    Args:
        connection: A database with the table `panel`.
        settings: The configuration. It names bcftools and the reference.
        target: The new file.
    """
    found = databases.find(settings, [reader.REFERENCE])
    index = found.folders[reader.REFERENCE] / "reference.fa.fai"
    sizes = [line.split("\t")[:2] for line in index.read_text("utf-8").splitlines()]
    connection.execute("CREATE OR REPLACE TABLE contigs (chrom VARCHAR, n INTEGER)")
    connection.executemany(
        "INSERT INTO contigs VALUES (?, ?)", [(c, n) for n, (c, _) in enumerate(sizes)]
    )
    names = "CHROM POS ID REF ALT QUAL FILTER INFO FORMAT public".split()
    lines = [*HEADER, *(f"##contig=<ID={c},length={size}>" for c, size in sizes)]
    plain = target.with_suffix(".txt")
    changes = connection.table("panel").join(connection.table("contigs"), "chrom")
    rows = changes.order("n, pos, ref, alt").project(
        f"chrom, pos, '.', ref, alt, {CELLS}"
    )
    with plain.open("w", encoding="utf-8") as file:
        file.write("\n".join([*lines, "#" + "\t".join(names)]) + "\n")
        for row in rows.fetchall():
            file.write("\t".join(map(str, row)) + "\n")
    command: list[str | Path] = [
        settings.tools.bcftools,
        "view",
        "-Oz",
        "--write-index=tbi",
    ]
    subprocess.run([*command, "-o", target, plain], check=True, capture_output=True)
    plain.unlink()


def without_databases(
    connection: duckdb.DuckDBPyConnection, settings: Config, target: Path
) -> Config:
    """Make a database folder where ClinVar does not have the records of the sample."""
    clinvar = databases.find(settings, ["clinvar"]).folders["clinvar"]
    _links(settings.database_folder, target, clinvar.name)
    ours = target / clinvar.name
    shutil.copytree(clinvar, ours, ignore=shutil.ignore_patterns(TABLE))
    _without(connection, clinvar / TABLE, ours / TABLE)
    database_folder.write_list(ours)
    return replace(settings, database_folder=target)


def without_reports(
    connection: duckdb.DuckDBPyConnection, run: RunFolder, name: str
) -> RunFolder:
    """Copy a run up to `annotate`, and take the records of the sample out of it.

    With the database of `without_databases` this is all that `rules` can know of them.
    """
    other = RunFolder(run.folder.parent, name)
    _links(run.folder, other.folder, annotate.STEP, judge.STEP)
    shutil.copytree(
        run.folder / annotate.STEP,
        other.folder / annotate.STEP,
        ignore=shutil.ignore_patterns(REPORTS),
    )
    for part in (run.folder / annotate.STEP / REPORTS).rglob("*.parquet"):
        new = other.folder / part.relative_to(run.folder)
        new.parent.mkdir(parents=True)
        _without(connection, part, new)
    write_list(other.folder / annotate.STEP)
    return other


def _links(source: Path, target: Path, *left_out: str) -> None:
    """Make a folder with a link to each part of another one, but not to some."""
    target.mkdir(parents=True, exist_ok=True)
    for place in source.iterdir():
        if place.name not in left_out:
            (target / place.name).symlink_to(place)


def _without(connection: duckdb.DuckDBPyConnection, old: Path, new: Path) -> None:
    """Write a table again without the records of the sample."""
    connection.read_parquet(str(old), hive_partitioning=False).filter(
        "variation_id NOT IN (SELECT variation_id FROM sample)"
    ).write_parquet(str(new), compression="zstd")


def differences(
    connection: duckdb.DuckDBPyConnection, blind: Path, without: Path
) -> dict[str, int]:
    """Count the rows that only one of the two runs has, for the sample.

    Raises:
        CompareError: There is no row to compare.
    """
    found = {}
    for table, columns in SAME.items():
        first, second = (
            connection.read_parquet(f"{folder}/{table}/*/*.parquet")
            .join(connection.table("sample"), "chrom, pos, ref, alt", how="semi")
            .project(f"chrom, pos, ref, alt, {columns}")
            for folder in (blind, without)
        )
        if not len(first) or not len(second):
            raise CompareError(f"the table {table} has no change of the sample")
        found[table] = len(first.except_(second)) + len(second.except_(first))
    return found


def check(settings: Config, out: Path) -> dict[str, Any]:
    """Prove the removal, and then compare with the panels.

    Raises:
        CompareError: A rule saw the own record of a change.
    """
    clinvar = databases.find(settings, ["clinvar"])
    with duckdb.connect(config={"memory_limit": MEMORY, "threads": 2}) as connection:
        connection.execute("SET enable_progress_bar = false")
        panel_compare.read_set(connection, clinvar.folders["clinvar"] / TABLE)
        genome = out / "panel.vcf.gz"
        write_genome(connection, settings, genome)
        mine = replace(settings, genome_file=genome, results_folder=out)
        full = RunFolder(out, "panel")
        reader.read_genome(mine, full)
        annotate_genome(mine, full)
        judge.judge_genome(mine, full, blind=True)
        rules = full.folder / judge.STEP
        proved = {}
        for group, cuts in GROUPS.items():
            connection.execute(SAMPLE_SQL, {"cuts": cuts})
            other = without_reports(connection, full, f"without-{group}")
            less = without_databases(connection, mine, out / f"databases-{group}")
            versions = databases.find(less, ["clinvar"]).versions
            name_databases(other.folder / annotate.STEP, versions)
            judge.judge_genome(less, other)
            wrong = differences(connection, rules, other.folder / judge.STEP)
            if any(wrong.values()):
                raise CompareError(f"a rule sees the own record of a change: {wrong}")
            proved[group] = len(connection.table("sample"))
        print(f"the proof of the removal, one change of each gene: {proved}")
        facts = panel_compare.report(connection, rules)
    return {"databases": clinvar.versions, "proved with": proved, **facts}


def main(argv: Sequence[str] | None = None) -> int:
    """Run the test. Write the result file."""
    parser = argparse.ArgumentParser(description="Compare with the expert panels.")
    parser.add_argument("--config")
    parser.add_argument("--out", type=Path, required=True)
    options = parser.parse_args(argv)
    out: Path = options.out.resolve()
    try:
        settings = config.load(options.config)
        out.mkdir(parents=True)
        facts = check(settings, out)
    except (
        CompareError,
        StepError,
        config.ConfigError,
        databases.DatabaseError,
        duckdb.Error,
        OSError,
        subprocess.CalledProcessError,
    ) as error:
        print(f"the test could not look: {error}", file=sys.stderr)
        return 2
    text = json.dumps(facts, indent=2, default=str)
    (out / "result.json").write_text(text + "\n", encoding="utf-8")
    states = []
    for row in facts["limits"]:
        print(f"{row['state']}: {row['name']}: {row['found']} of {row['examined']}")
        states.append(row["state"])
    if FAILED in states:
        return 1
    return 2 if UNKNOWN in states else 0


if __name__ == "__main__":
    sys.exit(main())
