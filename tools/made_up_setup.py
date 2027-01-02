#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Make a made-up person with the databases and the config that the program needs.

made_up_setup.py --seed N --out DIR --bcftools FILE
"""

from __future__ import annotations

import argparse
import gzip
import io
import sys
import tarfile
import tempfile
from pathlib import Path

import build_db
import made_up_databases
import make_person

# One small region of each kind, as a BED file counts: from 0, without the end.
HARD_REGIONS = {
    "low_mappability": [("chr21", 1_600, 1_601)],
    "segmental_duplication": [("chr22", 1_900, 1_950), ("chr22", 1_940, 2_001)],
    "tandem_repeat": [("chr21", 9_601, 9_617)],
    "extreme_gc": [("chrX", 0, 100)],
}


def write_regions(target: Path) -> None:
    """Write the made-up regions in the form of the GIAB file."""
    with tarfile.open(target, "w") as packed:
        for kind, rows in HARD_REGIONS.items():
            text = "".join(f"{c}\t{first}\t{stop}\n" for c, first, stop in rows)
            data = gzip.compress(text.encode(), mtime=0)
            name = f"made-up/GRCh38{build_db.REGION_FILES[kind]}"
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            packed.addfile(entry, io.BytesIO(data))


def write_config(
    path: Path,
    genome: Path,
    results: Path,
    databases: Path,
    bcftools: Path,
    fastvep: Path | None = None,
    memory_gb: float = 4.0,
) -> None:
    """Write a config for the steps that are built. It names no other program."""
    tools = ("bgzip", "tabix", "java", "pharmcat")
    lines = [
        f'genome_file = "{genome}"',
        f'results_folder = "{results}"',
        f'database_folder = "{databases}"',
        f"memory_limit_gb = {memory_gb}",
        "workers = 4",
        "[tools]",
        f'bcftools = "{bcftools}"',
        f'fastvep = "{fastvep or "/absent/fastvep"}"',
        *(f'{tool} = "/absent/{tool}"' for tool in tools),
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write(seed: int, out: Path, bcftools: Path, fastvep: Path | None = None) -> Path:
    """Write the person, its databases and a config.

    Args:
        seed: Number that fixes each random letter.
        out: New or empty folder outside each git working tree.
        bcftools: The program.
        fastvep: The program. With it, the databases of the step `annotate` are
            built too.

    Returns:
        The path of the config. The results go to `results` beside it.
    """
    person, databases, results = out / "person", out / "db", out / "results"
    make_person.write(seed, person)
    databases.mkdir()
    results.mkdir(mode=0o700)
    reference, packed = person / "reference.fa", out / "regions.tar"
    write_regions(packed)
    build_db.build(
        "reference-grch38",
        "made-up",
        reference,
        databases,
        lambda folder: build_db.build_reference(
            reference, Path(f"{reference}.fai"), folder
        ),
    )
    build_db.build(
        "giab-stratifications",
        "3.6",
        packed,
        databases,
        lambda folder: build_db.build_regions(packed, folder),
    )
    if fastvep:
        with tempfile.TemporaryDirectory(dir=out) as work:
            made_up_databases.write(person, Path(work), databases, bcftools, fastvep)
    path, genome = out / "config.toml", person / "genome.vcf.gz"
    write_config(path, genome, results, databases, bcftools, fastvep)
    return path


def main(argv: list[str] | None = None) -> int:
    """Run the tool from the command line."""
    parser = argparse.ArgumentParser(description="Write a made-up person and a config.")
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--bcftools", type=Path, required=True)
    parser.add_argument("--fastvep", type=Path)
    options = parser.parse_args(argv)
    options.out.mkdir(parents=True, exist_ok=True)
    write(options.seed, options.out, options.bcftools, options.fastvep)
    return 0


if __name__ == "__main__":
    sys.exit(main())
