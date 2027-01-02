#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare a run with a private count file, or with a chip file, of the same person.

    private_compare.py counts --run DIR --expected FILE
    private_compare.py chip --run DIR --chip FILE --chain FILE

`counts` prints `equal`, or the names that differ or that the tool left out. `chip`
prints one percentage. The tool prints no count, no position and no genotype, also not
in an error text. The counts of `chip` go into the private folder of the run, file
`compare-chip.json`.

Exit codes: 0 equal or at the limit, 1 different or below the limit, 2 not compared.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

import chip_compare
from chip_compare import CompareError, open_database
from varidex.run_folder import RunFolder

SCHEMA = "varidex.expected-counts/1"
SHA256 = re.compile(r"[0-9a-f]{64}")
STEP, REPORT = "read", "compare-chip.json"

# The counts that need the table `changes`. In the count file a genotype with a dot is
# "not read", also when its other copy names the form. The reader says `carried` then,
# and leaves `copies` open.
FORMS_SQL = """
WITH forms AS (
    SELECT *, contains(gt_text, '.') AS open,
        count(*) OVER (PARTITION BY src_row) AS in_row,
        row_number() OVER (PARTITION BY src_row ORDER BY allele_no) AS number
    FROM read_parquet($path)
)
SELECT
    count(*) FILTER (WHERE in_row > 1 AND number = 1)
        AS rows_with_two_or_more_named_forms,
    count(*) AS named_forms,
    count(*) FILTER (WHERE filter_pass) AS forms_pass,
    count(*) FILTER (WHERE filter_pass IS DISTINCT FROM true) AS forms_fail,
    count(*) FILTER (WHERE length(src_ref) = 1 AND length(src_alt) = 1)
        AS forms_single_letter,
    count(*) FILTER (WHERE copies > 0) AS forms_carried,
    count(*) FILTER (WHERE copies = 0) AS forms_not_carried,
    count(*) FILTER (WHERE open) AS forms_not_read,
    count(*) FILTER (WHERE copies = 1) AS forms_one_copy,
    count(*) FILTER (WHERE copies = 2) AS forms_two_copies
FROM forms
"""
BASES_SQL = """
SELECT state, sum("end" - start + 1)::BIGINT FROM read_parquet($path) GROUP BY state
"""
# How each state of the table `coverage` becomes a count of bases by the words of the
# file. Each entry has the count of the step and its sign.
BASES = {
    "bases_read_pass": (
        "read_pass",
        {"bases_without_reads_pass": 1, "bases_left_out_pass": 1},
    ),
    "bases_read_fail": (
        "read_fail",
        {"bases_without_reads_fail": 1, "bases_left_out_fail": 1},
    ),
    "bases_not_read": (
        "not_read",
        {
            "bases_in_gaps": -1,
            "bases_without_reads_pass": -1,
            "bases_without_reads_fail": -1,
            "bases_left_out_no_genotype": 1,
        },
    ),
}


def reader_counts(step: Path, facts: dict[str, Any]) -> dict[str, int | None]:
    """Return the 18 counts by the rules of the count file, from the tables of a run.

    Args:
        step: Folder of the step `read`.
        facts: Its counts.

    Returns:
        One value for each name. None says that the step has no count for it.
    """
    total = facts["total"]
    other = sum(facts["rows_on_other_contigs"].values())
    named = total["rows_with_a_changed_form"]
    with open_database(step.parent) as connection:
        path = str(step / "changes" / "*" / "part.parquet")
        asked = connection.execute(FORMS_SQL, {"path": path})
        names = [column[0] for column in asked.description or ()]
        forms = dict(zip(names, asked.fetchall()[0], strict=True))
        path = str(step / "coverage" / "*" / "part.parquet")
        states = dict(connection.execute(BASES_SQL, {"path": path}).fetchall())
    bases: dict[str, int | None] = {}
    for name, (state, parts) in BASES.items():
        bases[name] = None
        if parts.keys() <= total.keys():
            more = sum(sign * total[part] for part, sign in parts.items())
            bases[name] = states.get(state, 0) + more
    return {
        "rows_in_the_file": facts["rows_in_the_file"],
        "rows_on_other_contigs": other,
        "rows_on_main_contigs": total["rows"],
        "rows_with_no_named_form": total["rows"] - named,
        "rows_with_a_named_form": named,
        **bases,
        **forms,
    }


def read_expected(path: Path) -> tuple[str, dict[str, int]]:
    """Read the count file.

    Returns:
        The SHA-256 of its genome file, and the counts.

    Raises:
        CompareError: The file has another form.
    """
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        raise CompareError("the count file is no JSON") from None
    if not isinstance(found, dict) or found.keys() != {
        "schema",
        "genome_sha256",
        "counts",
    }:
        raise CompareError("the count file does not have its three keys")
    if found["schema"] != SCHEMA:
        raise CompareError("the count file has another schema")
    genome, counts = found["genome_sha256"], found["counts"]
    if not isinstance(genome, str) or not SHA256.fullmatch(genome):
        raise CompareError("the count file has no SHA-256 of the genome file")
    if not isinstance(counts, dict) or any(
        type(count) is not int or count < 0 for count in counts.values()
    ):
        raise CompareError("a count of the count file is no whole number")
    return genome, counts


def compare_counts(run: RunFolder, expected: Path) -> tuple[list[str], int]:
    """Compare the 18 counts. Return the lines to print and the exit code."""
    facts = run.step_facts(STEP)
    if facts is None:
        raise CompareError("the run has no step `read`")
    genome, right = read_expected(expected)
    if facts["depends_on"]["inputs"]["genome"] != genome:
        raise CompareError("the count file belongs to another genome file")
    found = reader_counts(run.folder / STEP, facts["facts"]["counts"])
    if right.keys() != found.keys():
        raise CompareError("the count file has other names")
    different = [
        f"different: {name}"
        for name, count in found.items()
        if count is not None and count != right[name]
    ]
    absent = [f"not compared: {name}" for name, count in found.items() if count is None]
    if different:
        return different + absent, 1
    return (absent, 2) if absent else (["equal"], 0)


def compare_chip(run: RunFolder, chip: Path, chain: Path) -> tuple[list[str], int]:
    """Compare with the chip file. Return the line to print and the exit code."""
    if run.step_facts(STEP) is None:
        raise CompareError("the run has no step `read`")
    blocks = chip_compare.load_chain(chain)
    found = chip_compare.compare(run.folder / STEP, chip, blocks)
    report = run.folder / REPORT
    report.unlink(missing_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    with os.fdopen(os.open(report, flags, 0o600), "w") as file:
        json.dump(asdict(found), file, indent=2)
    return [f"{found.percent} % of the clear places agree"], 0 if found.passed else 1


def main(arguments: list[str] | None = None) -> int:
    """Run one comparison."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    kinds = parser.add_subparsers(dest="kind", required=True)
    counts, chip = kinds.add_parser("counts"), kinds.add_parser("chip")
    for kind in (counts, chip):
        kind.add_argument("--run", type=Path, required=True)
    counts.add_argument("--expected", type=Path, required=True)
    chip.add_argument("--chip", type=Path, required=True)
    chip.add_argument("--chain", type=Path, required=True)
    asked = parser.parse_args(arguments)
    try:
        if not asked.run.is_dir():
            raise CompareError("the folder of the run does not exist")  # noqa: TRY301
        run = RunFolder(asked.run.parent, asked.run.name)
        if asked.kind == "counts":
            lines, code = compare_counts(run, asked.expected)
        else:
            lines, code = compare_chip(run, asked.chip, asked.chain)
    except CompareError as error:
        lines, code = [f"not compared: {error}"], 2
    except Exception as error:  # noqa: BLE001
        # The text of any other error, or its trace, can repeat a path or a row.
        lines, code = [f"not compared: stopped with {type(error).__name__}"], 2
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    sys.exit(main())
