#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Write a made-up person: reference, genes, genome file, databases, right answers.

    make_person.py --seed N --out DIR

The same seed gives the same bytes. The output goes into a folder outside each git
working tree, because the genome guard refuses files of this form in a repository.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from typing import Any

from person import bgzf, databases, genome, genome_file
from person.changes import FIXED_LETTERS, REPEAT_COUNT, REPEAT_START

PACKED = (".gz", ".bgz")


def make_files(seed: int) -> dict[str, bytes]:
    """Return the content of each file of the made-up person, by its path.

    Args:
        seed: Number that fixes each random letter.
    """
    contigs = genome.make_reference(random.Random(seed), FIXED_LETTERS)
    fasta, index = genome.fasta(contigs)
    text, answers = genome_file.make(contigs)
    changes = answers["changes"]
    databases.add_answers(changes)
    repeat = ("chr21", REPEAT_START + 1, REPEAT_START + 2 * REPEAT_COUNT)
    cases: dict[str, list[Any]] = {}
    for number, change in enumerate(changes):
        for case in change["cases"]:
            cases.setdefault(case, []).append(number)
    cases["reference_block"] = list(range(len(answers["blocks"])))
    cases["gap"] = list(range(len(answers["gaps"])))
    truth = {"made_up": True, "seed": seed, "cases": cases, **answers}
    files = {
        "reference.fa": fasta,
        "reference.fa.fai": index,
        "genes.gff3": genome.gff3(),
        "genome.vcf.gz": text,
        "truth.json": json.dumps(truth, indent=1, sort_keys=True) + "\n",
    }
    for name, content in databases.make(changes, repeat).items():
        files[f"databases/{name}"] = content
    return {
        name: bgzf.pack(content.encode()) if name.endswith(PACKED) else content.encode()
        for name, content in files.items()
    }


def write(seed: int, out: Path) -> int:
    """Write the made-up person into a new or empty folder.

    Args:
        seed: Number that fixes each random letter.
        out: The folder.

    Returns:
        The number of files.

    Raises:
        FileExistsError: The folder holds something. The tool replaces no file.
    """
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise FileExistsError(f"the folder {out} is not empty")
    files = make_files(seed)
    for name, content in files.items():
        path = out / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(content)
    return len(files)


def main(argv: list[str] | None = None) -> int:
    """Run the tool from the command line."""
    parser = argparse.ArgumentParser(description="Write a made-up person.")
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    options = parser.parse_args(argv)
    try:
        count = write(options.seed, options.out)
    except FileExistsError as error:
        print(error, file=sys.stderr)
        return 1
    print(f"made-up person, seed {options.seed}: {count} files in {options.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
