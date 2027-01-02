#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build the gnomAD database, one chromosome at a time.

    gnomad_db.py chromosome chr21 --input VCF --sums SHA256SUMS --work DIR
        --bcftools FILE --fastvep FILE --out DIR
    gnomad_db.py finish --out DIR

`DIR/gnomad-exomes-4.1/chr21` holds `gnomad.parquet` and three files for fastVEP. A
chromosome that failed leaves no folder, because a hole reads as "absent from gnomAD".
`finish` writes the `SOURCE.json` of the whole database when each chromosome is there.

The files of fastVEP round a small frequency, and for an insertion or a deletion fastVEP
looks at one place only. So the program takes its evidence from `gnomad.parquet` only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from contextlib import suppress
from pathlib import Path
from typing import IO, cast

import duckdb

from database_folder import (
    VCF_COLUMNS,
    VCF_START,
    BuildError,
    known_checksum,
    new_folder,
    run_tool,
    write_list,
    write_source,
)
from public_table import check_key

NAME = "gnomad-exomes-4.1"
CHROMOSOMES = tuple(f"chr{name}" for name in (*range(1, 23), "X", "Y"))
GROUPS = ("afr", "amr", "asj", "eas", "fin", "mid", "nfe", "remaining", "sas")
COUNTS = ("AC", "AN", "nhomalt", "AC_XY", "AN_XY", "nhomalt_XY")
# The largest group needs its counts, because a rule asks for enough people in it.
LARGEST = ("AC_grpmax", "AN_grpmax")
SHARES = ("AF", "AF_grpmax", "fafmax_faf95_max", *(f"AF_{name}" for name in GROUPS))
FLAGS = ("lcr", "segdup", "non_par")
SCORES = ("spliceai_ds_max", "phylop")
KEYS = (*COUNTS, *LARGEST, *SHARES, *SCORES, *FLAGS, "grpmax")
# fastVEP does not know these keys, or it reads them from a file of their own.
NOT_FOR_FASTVEP = ("nhomalt_XY", "grpmax", *LARGEST, "AF_grpmax", *SCORES)
BLOCK = 1 << 22
MEMORY = "2GB"
THREADS = 4


def read_sites(source: Path, bcftools: Path, table: Path) -> str:
    """Write one line for each site of the file and return the checksum of the file.

    The file is read once. So the checksum belongs to the bytes that bcftools read.
    """
    columns = ["%CHROM", "%POS", "%REF", "%ALT", "%FILTER"]
    form = "\\t".join(columns + [f"%INFO/{key}" for key in KEYS]) + "\\n"
    digest = hashlib.sha256()
    with (
        source.open("rb") as file,
        table.open("wb") as out,
        tempfile.TemporaryFile() as errors,
    ):
        command = [str(bcftools), "query", "--format", form, "-"]
        tool = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=out, stderr=errors
        )
        entry = cast(IO[bytes], tool.stdin)
        # The tool can stop early. Its exit code and its text say why.
        with suppress(BrokenPipeError):
            while block := file.read(BLOCK):
                digest.update(block)
                entry.write(block)
        with suppress(BrokenPipeError):
            entry.close()
        code = tool.wait()
        errors.seek(0)
        text = errors.read().decode(errors="replace").strip()
    if code or text:
        last = text.splitlines()[-1:] or ["no text"]
        raise BuildError(f"bcftools: {last[0]}")
    return digest.hexdigest()


def make_table(
    connection: duckdb.DuckDBPyConnection, table: Path, chrom: str, target: Path
) -> int:
    """Turn the lines into the table of the program. Return the number of its rows."""
    places = {"chrom": "TEXT", "pos": "INT", "ref": "TEXT", "alt": "TEXT"}
    types = (
        places
        | {"filter": "TEXT"}
        | {
            key: "INT" if key in COUNTS + LARGEST else "DOUBLE"
            for key in KEYS
            if key not in FLAGS
        }
        | {"grpmax": "TEXT"}
        | dict.fromkeys(FLAGS, "TEXT")
    )
    names = [*places, "filter", *KEYS]
    shown = [
        f"{key} IS NOT NULL AS {key}" if key in FLAGS else f'"{key}" AS {key.lower()}'
        for key in names
    ]
    sites = connection.read_csv(
        str(table),
        header=False,
        sep="\t",
        quotechar="",
        escapechar="",
        na_values=".",
        columns={key: types[key] for key in names},
        auto_detect=False,
    )
    sites.select(", ".join(shown)).write_parquet(str(target), compression="zstd")
    rows, wrong = connection.execute(
        "SELECT count(*), count(*) FILTER (WHERE chrom IS DISTINCT FROM $chrom"
        " OR pos IS NULL OR ref IS NULL OR alt IS NULL OR contains(alt, ',')"
        " OR filter IS NULL) FROM read_parquet($path)",
        {"chrom": chrom, "path": str(target)},
    ).fetchall()[0]
    if wrong:
        raise BuildError(f"{wrong} rows are not one plain change on {chrom}")
    check_key(connection.read_parquet(str(target)), "pos, ref, alt")
    return int(rows)


def fastvep_texts(
    sites: duckdb.DuckDBPyRelation, header: str
) -> dict[str, tuple[str, str, duckdb.DuckDBPyRelation]]:
    """Return for each fastVEP source: the end of its file, its head and its lines."""
    wanted = [key for key in KEYS if key not in NOT_FOR_FASTVEP]
    info = [
        line + "\n"
        for key in wanted
        for line in re.findall(rf"^##INFO=<ID={key},.*$", header, re.MULTILINE)
    ]
    parts = ", ".join(
        f"CASE WHEN {key} THEN '{key}' END" if key in FLAGS else f"'{key}=' || {key}"
        for key in wanted
    )
    place = "chrom, pos, '.', ref, alt, '.'"
    score = "'SpliceAI=' || alt || '|gnomad'" + " || '|' || spliceai_ds_max" * 4
    splice = (
        "##INFO=<ID=SpliceAI,Number=.,Type=String,Description="
        '"Largest score of gnomAD in each score field. The places are not known.">\n'
    )
    # The score belongs to a place. Two values are not expected. If so, the larger one
    # is the careful choice, because it says "conserved".
    conserved = sites.filter("phylop IS NOT NULL").aggregate(
        "chrom, pos, max(phylop) AS phylop", "chrom, pos"
    )
    return {
        "gnomad": (
            "vcf",
            VCF_START + "".join(info) + VCF_COLUMNS,
            sites.select(f"concat_ws('\t', {place}, filter, concat_ws(';', {parts}))"),
        ),
        "spliceai": (
            "vcf",
            VCF_START + splice + VCF_COLUMNS,
            sites.filter("spliceai_ds_max IS NOT NULL").select(
                f"concat_ws('\t', {place}, '.', {score} || '|0|0|0|0')"
            ),
        ),
        "phylop": (
            "tsv",
            "",
            conserved.order("pos").select("concat_ws('\t', chrom, pos, phylop)"),
        ),
    }


def build_for_fastvep(
    sites: duckdb.DuckDBPyRelation,
    fastvep: Path,
    header: str,
    chrom: str,
    work: Path,
    folder: Path,
) -> None:
    """Build the three files of fastVEP. Each one must hold each line we gave it."""
    for name, (end, head, lines) in fastvep_texts(sites, header).items():
        body, text = work / f"{name}.txt", work / f"{name}.{end}"
        lines.write_csv(
            str(body), sep="\x01", header=False, quotechar="", escapechar=""
        )
        given = 0
        with body.open("rb") as file, text.open("wb") as out:
            out.write(head.encode())
            while block := file.read(BLOCK):
                given += block.count(b"\n")
                out.write(block)
        body.unlink()
        if given == 0:
            raise BuildError(f"{chrom} has no value for {name}")
        command: list[str | Path] = [fastvep, "sa-build", "--source", name]
        command += ["--input", text, "--output", folder / f"{name}_{chrom}"]
        command += ["--assembly", "GRCh38", "--chunk-bits", "16", "--no-progress"]
        said = run_tool(command)
        held = re.search(r"\(([\d,]+) records\)", said)
        if held is None or int(held[1].replace(",", "")) != given:
            raise BuildError(f"fastVEP did not take all {given} lines of {name}")
        text.unlink()


def build_chromosome(
    chrom: str,
    source: Path,
    sums: Path,
    work: Path,
    bcftools: Path,
    fastvep: Path,
    out: Path,
) -> Path:
    """Build the folder of one chromosome.

    Args:
        chrom: Name of the chromosome, such as `chr21`.
        source: The complete public file of this chromosome.
        sums: The list of checksums of the public files.
        work: A local folder with space for three times the text of the chromosome.
        bcftools: The program.
        fastvep: The program.
        out: The folder of all databases.

    Returns:
        The finished folder.

    Raises:
        BuildError: The file is not the public file, or a step lost rows.
    """
    wanted = known_checksum(sums, source)
    header = run_tool([bcftools, "view", "--header-only", source])
    whole = out / NAME
    whole.mkdir(exist_ok=True)
    with (
        tempfile.TemporaryDirectory(prefix="gnomad-", dir=work) as name,
        new_folder(whole / chrom) as folder,
        duckdb.connect(
            config={
                "memory_limit": MEMORY,
                "threads": THREADS,
                "temp_directory": f"{name}/duckdb",
            }
        ) as connection,
    ):
        lines = Path(name) / "sites.tsv"
        found = read_sites(source, bcftools, lines)
        if found != wanted:
            raise BuildError("the file is not the public file: another checksum")
        table = folder / "gnomad.parquet"
        rows = make_table(connection, lines, chrom, table)
        lines.unlink()
        sites = connection.read_parquet(str(table))
        build_for_fastvep(sites, fastvep, header, chrom, Path(name), folder)
        versions = [run_tool([tool, "--version"]) for tool in (bcftools, fastvep)]
        tools = [text.splitlines()[0] for text in versions]
        write_source(
            folder,
            source.name,
            found,
            f"gnomad_db.py chromosome {chrom}",
            ", ".join([*tools, f"duckdb {duckdb.__version__}"]),
            rows,
        )
    return whole / chrom


def finish(out: Path, chromosomes: tuple[str, ...] = CHROMOSOMES) -> int:
    """Write the `SOURCE.json` of the whole database. Return the number of its rows.

    Raises:
        BuildError: A chromosome is absent, or two were built with other tools.
    """
    whole = out / NAME
    if (whole / "SOURCE.json").exists():
        raise FileExistsError(f"{NAME} is complete already")
    absent = [
        chrom for chrom in chromosomes if not (whole / chrom / "SOURCE.json").is_file()
    ]
    if absent:
        raise BuildError(f"not built: {', '.join(absent)}")
    facts = {
        chrom: json.loads((whole / chrom / "SOURCE.json").read_text("utf-8"))
        for chrom in chromosomes
    }
    tools = {fact["tool_version"] for fact in facts.values()}
    if len(tools) > 1:
        raise BuildError("the chromosomes were built with different tools")
    rows = sum(fact["rows"] for fact in facts.values())
    write_source(
        whole,
        [fact["input_file"] for fact in facts.values()],
        {chrom: fact["checksum"] for chrom, fact in facts.items()},
        "gnomad_db.py finish",
        tools.pop(),
        rows,
    )
    write_list(whole)
    return rows


def main(argv: list[str] | None = None) -> int:
    """Run the tool from the command line."""
    parser = argparse.ArgumentParser(description="Build the gnomAD database.")
    steps = parser.add_subparsers(dest="step", required=True)
    one = steps.add_parser("chromosome")
    one.add_argument("chrom", choices=CHROMOSOMES)
    for name in ("input", "sums", "work", "bcftools", "fastvep"):
        one.add_argument(f"--{name}", type=Path, required=True)
    for step in (one, steps.add_parser("finish")):
        step.add_argument("--out", type=Path, required=True)
    options = parser.parse_args(argv)
    try:
        if options.step == "finish":
            print(f"built {NAME}, {finish(options.out)} rows")
        else:
            place = build_chromosome(
                options.chrom,
                options.input,
                options.sums,
                options.work,
                options.bcftools,
                options.fastvep,
                options.out,
            )
            print(f"built {NAME} {place.name}")
    except (BuildError, OSError, ValueError, duckdb.Error) as error:
        print(f"gnomad: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
