# SPDX-License-Identifier: Apache-2.0
"""The command `explain`: show each rule for one change, from the tables of a run.

It reads local tables only. It prints to the screen and writes no file.
"""

import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import duckdb

from varidex import judge
from varidex.read_source import MAIN_CONTIGS
from varidex.run_folder import PART_FILE, RunFolder, StepError

CHANGE = re.compile(r"(chr[0-9XYM]{1,2})-([0-9]{1,9})-([ACGTN]+)-([ACGTN]+)")
# The states in the order of the page: first what counts.
STATES = {
    "met": "rules that count",
    "not_met": "rules that do not count",
    "cannot_tell": "rules that nobody can answer from one genome or these tables",
}
Row = Mapping[str, Any]


class ExplainError(StepError):
    """The command has nothing to show. The text does not repeat the change."""


def _read(path: Path, change: tuple[str, ...], order: str) -> list[dict[str, Any]]:
    """Read the rows of one change from a table of the step `rules`."""
    with duckdb.connect(":memory:") as connection:
        found = connection.execute(
            "FROM read_parquet(?) WHERE pos = ? AND ref = ? AND alt = ?",
            [str(path), int(change[1]), change[2], change[3]],
        )
        names = [column[0] for column in found.description or []]
        rows = [dict(zip(names, row, strict=True)) for row in found.fetchall()]
    return sorted(rows, key=lambda row: str(row[order]))


def _sure(*, answer: bool | None) -> str:
    """Say what the file says about the quality of the row."""
    if answer is None:
        return ", the file does not say if the reader is sure of this row"
    return "" if answer else ", the reader marks this row as not sure"


def _calls(calls: list[Row] | None) -> str:
    """Say what the person carries."""
    words = [
        f"{call['zygosity'] or 'not known'}"
        + (f" ({call['zygosity_reason']})" if call["zygosity_reason"] else "")
        + _sure(answer=call["filter_pass"])
        for call in calls or []
    ]
    return "; ".join(words) or "not known"


def _rule(row: Row) -> list[str]:
    """Show one rule: strength, reason, evidence, and what nobody looked at."""
    strength = f" {row['strength']}" if row["strength"] else ""
    lines = [f"    {row['rule']}{strength}: {row['reason']}"]
    lines += [
        f"        {found['source']} {found['version']}: {found['value']}"
        for found in row["evidence"]
    ]
    if row["not_checked"]:
        lines.append(f"        not checked: {', '.join(row['not_checked'])}")
    return lines


def _gene(verdict: Row, rules: Sequence[Row]) -> list[str]:
    """Show the verdict of a change in one gene."""
    lines = [
        "",
        f"gene {verdict['gene'] or 'none'}, transcript {verdict['transcript'] or '-'}",
        f"  effect: {', '.join(verdict['terms'] or ['none'])}"
        f" {verdict['hgvsc'] or ''} {verdict['hgvsp'] or ''}".rstrip(),
        f"  class: {verdict['class']} ({verdict['reason']})",
    ]
    if not rules:
        return lines
    lines += [
        f"  points: {verdict['points']}",
        *(
            f"  disease: {link['name']} ({link['disease_id']}), {link['inheritance']},"
            f" {link['classification']} by {link['source']}"
            for link in verdict["diseases"]
        ),
        *(
            f"  {rule['rule']} leaves the sum: {rule['reason']}"
            for rule in verdict["dropped"]
        ),
    ]
    notes = {
        "against_clinvar": "ClinVar says the opposite",
        "far_from_fastvep": f"fastVEP gives {verdict['fastvep_class']}",
        "special_rules_exist": "special rules exist for this gene; we do not have them",
        "stronger_elsewhere": "another transcript of the gene has a stronger effect",
    }
    lines += [f"  note: {text}" for name, text in notes.items() if verdict[name]]
    for state, title in STATES.items():
        lines.append(f"  {title}:")
        for row in rules:
            if row["state"] == state:
                lines += _rule(row)
    return lines


def explain(run: RunFolder, name: str) -> str:
    """Explain the verdict of one change.

    Args:
        run: The folder of the run. Its step `rules` must be done.
        name: The change, as `chr1-12345-A-G`.

    Returns:
        The text for the screen.

    Raises:
        ExplainError: The name is not a change, or the run does not have it.
    """
    match = CHANGE.fullmatch(name)
    if match is None or match[1] not in MAIN_CONTIGS:
        raise ExplainError("write a change as chr1-12345-A-G")
    facts = run.step_facts(judge.STEP)
    if facts is None:
        raise ExplainError("the step rules is not done")
    parts = {
        table: run.folder / judge.STEP / table / f"chrom={match[1]}" / PART_FILE
        for table in judge.ORDER
    }
    change = match.groups()
    verdicts = (
        _read(parts["verdicts"], change, "gene_id")
        if parts["verdicts"].is_file()
        else []
    )
    if not verdicts:
        raise ExplainError("the run has no such change")
    rules = _read(parts["criteria"], change, "rule")
    first = verdicts[0]
    lines = [
        name,
        f"genotype: {_calls(first['calls'])}",
        f"rules file: {first['rules_version']}, {first['rules_checksum']}",
        *(
            f"database: {source} {version}"
            for source, version in facts["depends_on"]["databases"].items()
        ),
    ]
    for verdict in verdicts:
        mine = [row for row in rules if row["gene_id"] == verdict["gene_id"]]
        lines += _gene(verdict, mine)
    return "\n".join([*lines, "", "This is no diagnosis. Show it to a doctor."])
