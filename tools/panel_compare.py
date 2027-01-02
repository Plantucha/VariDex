# SPDX-License-Identifier: Apache-2.0
"""Compare our verdicts with the ones of the expert panels of ClinVar.

The set is each record with three stars. Each limit was set before the first run: see
`docs/briefs/stage-3-rules.md` and decision 0018.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb

from varidex.rules import combine, rulebook
from varidex.rules.answer import CANNOT_TELL, MET, Answer, Evidence
from varidex.rules.combine import NO_CLASS

Row = dict[str, Any]
Key = tuple[str, int, str, str, str]

PANEL_STARS = 3
LEAST_CHANGES = 5_000
MOST_OPPOSITE = 0.001
# The floor against a program that says "uncertain" each time.
LEAST_GROUP = 200
LEAST_FOUND = 0.5
LARGEST_GENES = ("BRCA1", "BRCA2")
HARMFUL = ("pathogenic", "likely_pathogenic")
RNA_DECAYS = "the_rna_decays"
NO_NUMBER = "found_and_no_frequency_of_the_disease"
PASSED, FAILED, UNKNOWN = "passed", "failed", "cannot tell"

# The word before the first `|` is the class. The rest names a drug or a risk.
SET_SQL = """
CREATE TABLE panel AS
SELECT chrom, pos, ref, alt, variation_id,
    [split_part(x, ':', 1) FOR x IN string_split(coalesce(genes, ''), '|')] AS genes,
    lower(split_part(significance, '|', 1)) AS word,
    regexp_matches(coalesce(effects, ''), 'nonsense|stop_gained|frameshift') AS cuts,
    CASE WHEN word IN ('pathogenic', 'likely_pathogenic',
            'pathogenic/likely_pathogenic') THEN 'harmful'
        WHEN word IN ('benign', 'likely_benign', 'benign/likely_benign')
            THEN 'harmless'
        WHEN word = 'uncertain_significance' THEN 'uncertain' END AS side
FROM read_parquet($clinvar)
WHERE stars = $stars AND regexp_full_match(ref || alt, '[ACGT]+') AND ref <> alt
"""

# A gene where the loss is a proven cause gives the full strength to RNA that decays.
# The lower line of the guideline gives less, and that can never be a harmful class.
# One row for each record. An opposite verdict wins, so it can never hide.
PAIRS_SQL = """
CREATE TABLE pairs AS
WITH ours AS (
    SELECT * EXCLUDE (class, reason), class, reason FROM read_parquet($verdicts)
), pvs1 AS (
    SELECT chrom, pos, ref, alt, gene_id, strength, reason
    FROM read_parquet($criteria) WHERE rule = 'PVS1'
), found AS (
    SELECT p.*, v.gene, v.gene_id,
        v.class <> 'no_class' AND NOT list_contains(p.genes, v.gene) AS other_gene,
        CASE WHEN v.class IS NULL OR other_gene THEN 'no_class' ELSE v.class END
            AS ours,
        CASE WHEN v.class IS NULL THEN 'not_in_our_result'
            WHEN other_gene THEN 'judged_only_in_another_gene' ELSE v.reason END
            AS reason,
        v.points, v.harmful AS rules_harmful, v.harmless AS rules_harmless,
        v.effects, coalesce(v.special_rules_exist, false) AS special_rules,
        side = 'harmful' AND ours IN ('benign', 'likely_benign')
            OR side = 'harmless' AND ours IN ('pathogenic', 'likely_pathogenic')
            AS opposite,
        coalesce(r.strength = 'very_strong' AND r.reason = $decays
            AND len(v.effects) > 0
            AND list_has_all(['stop_gained', 'frameshift'], v.effects), false)
            AS loses_the_protein,
        r.reason AS pvs1, r.strength AS pvs1_strength,
        coalesce(list_contains(v.effects, 'missense'), false) AS missense
    FROM panel p LEFT JOIN ours v USING (chrom, pos, ref, alt)
    LEFT JOIN pvs1 r USING (chrom, pos, ref, alt, gene_id)
    WHERE side IS NOT NULL
)
FROM found QUALIFY row_number() OVER (PARTITION BY variation_id
    ORDER BY opposite DESC, ours <> 'no_class' DESC, list_position(genes, gene),
        gene_id) = 1
"""

# A rule can only change the class of a change that has such an answer.
ANSWERS_SQL = """
SELECT p.chrom, p.pos, p.ref, p.alt, p.gene_id, p.ours, p.side, p.opposite,
    list(struct_pack(rule := c.rule, state := c.state, reason := c.reason,
        strength := c.strength, evidence := c.evidence) ORDER BY c.rule) AS answers
FROM pairs p JOIN read_parquet($criteria) c USING (chrom, pos, ref, alt, gene_id)
WHERE p.ours <> 'no_class'
GROUP BY ALL
HAVING p.opposite OR bool_or(c.rule = 'PM2' AND c.reason = $no_number)
    OR (bool_or(c.rule = 'PS1' AND c.state = 'met')
        AND bool_or(c.rule = 'PM5' AND c.state = 'met'))
"""


class CompareError(ValueError):
    """The two runs or the two programs do not fit together."""


@dataclass(frozen=True)
class Limit:
    """One limit of the test and what the run gave.

    Attributes:
        name: What has the limit.
        examined: Number of changes that the limit looks at.
        found: The ones that count.
        state: `passed`, `failed` or `cannot tell`.
    """

    name: str
    examined: int
    found: int
    state: str


def rows(connection: duckdb.DuckDBPyConnection) -> list[Row]:
    """Give the rows of the last question, by column name."""
    names = [column[0] for column in connection.description or []]
    return [dict(zip(names, row, strict=True)) for row in connection.fetchall()]


def read_set(connection: duckdb.DuckDBPyConnection, clinvar: Path) -> None:
    """Make the table `panel` from the table of ClinVar."""
    values = {"clinvar": str(clinvar), "stars": PANEL_STARS}
    connection.execute(SET_SQL, values)


def read_pairs(connection: duckdb.DuckDBPyConnection, rules: Path) -> list[Row]:
    """Put our verdict beside each record of the set.

    Args:
        connection: A database with the table `panel`.
        rules: The folder of the finished step `rules`.
    """
    values = {
        "verdicts": f"{rules}/verdicts/*/*.parquet",
        "criteria": f"{rules}/criteria/*/*.parquet",
        "decays": RNA_DECAYS,
    }
    connection.execute(PAIRS_SQL, values)
    connection.execute("FROM pairs ORDER BY chrom, pos, ref, alt, variation_id")
    return rows(connection)


def limits(pairs: Iterable[Row]) -> list[Limit]:
    """Hold the result against each limit."""
    judged = [row for row in pairs if row["ours"] != NO_CLASS]
    sided = [row for row in judged if row["side"] != "uncertain"]
    opposite = sum(row["opposite"] for row in sided)
    lost = [r for r in judged if r["side"] == "harmful" and r["loses_the_protein"]]
    few = len(sided) < LEAST_CHANGES
    wrong = not sided or opposite > MOST_OPPOSITE * len(sided)
    return [
        Limit("changes compared", len(sided), len(sided), FAILED if few else PASSED),
        Limit("opposite verdicts", len(sided), opposite, FAILED if wrong else PASSED),
        _floor("harmful, and the protein is lost", lost),
        _floor("the same without BRCA1 and BRCA2", [r for r in lost if _small(r)]),
    ]


def _small(row: Row) -> bool:
    """Say whether a record names none of the genes that hold most of the set."""
    return not set(LARGEST_GENES) & set(row["genes"])


def _floor(name: str, group: Collection[Row]) -> Limit:
    """Ask for a harmful class in half of a group. A small group proves nothing."""
    found = sum(row["ours"] in HARMFUL for row in group)
    if len(group) < LEAST_GROUP:
        return Limit(name, len(group), found, UNKNOWN)
    enough = found >= LEAST_FOUND * len(group)
    return Limit(name, len(group), found, PASSED if enough else FAILED)


def outside_the_floor(pairs: Iterable[Row]) -> list[Row]:
    """Name each stop and frameshift of ClinVar that the floor does not look at."""
    return [
        {name: row[name] for name in ("chrom", "pos", "ref", "alt", "gene", "ours")}
        | {"effects": row["effects"], "strength": row["pvs1_strength"]}
        | {"reason": row["pvs1"] or row["reason"]}
        for row in pairs
        if row["side"] == "harmful" and row["cuts"] and not row["loses_the_protein"]
    ]


def _share(group: Collection[Row]) -> Row:
    """Count our classes in a group of changes."""
    return {
        "changes": len(group),
        "classes": dict(sorted(Counter(str(row["ours"]) for row in group).items())),
        "opposite": sum(row["opposite"] for row in group),
    }


def groups(pairs: Collection[Row]) -> dict[str, Row]:
    """Count our classes in each group that the report shows."""
    parts: dict[str, Callable[[Row], bool]] = {
        "harmful, missense": lambda r: r["side"] == "harmful" and r["missense"],
        "harmful": lambda r: r["side"] == "harmful",
        "harmless": lambda r: r["side"] == "harmless",
        "uncertain": lambda r: r["side"] == "uncertain",
        "without BRCA1 and BRCA2": _small,
        "genes with special rules": lambda r: r["special_rules"],
        "other genes": lambda r: not r["special_rules"],
    }
    words = sorted({row["word"] for row in pairs})
    table = {
        f"panel: {word}": [r for r in pairs if r["word"] == word] for word in words
    }
    table |= {name: [r for r in pairs if fits(r)] for name, fits in parts.items()}
    return {name: _share(group) for name, group in table.items()}


def _answer(row: Row) -> Answer:
    """Read one answer of the run again."""
    facts = tuple(Evidence(**fact) for fact in row["evidence"] or [])
    return Answer(row["rule"], row["state"], row["reason"], row["strength"], facts)


def _class(
    book: rulebook.Rulebook,
    row: Row,
    other: Mapping[str, Answer],
    *,
    guard: bool = False,
) -> str:
    """Give the class with some answers replaced, or with the guard of BA1."""
    answers = [other.get(a["rule"]) or _answer(a) for a in row["answers"]]
    gene = combine.Gene(disease_link=True, clinvar_harmful=guard)
    return combine.combine(book, answers, gene).name


def what_if(connection: duckdb.DuckDBPyConnection, rules: Path) -> dict[str, int]:
    """Count the changes whose class hangs on an open point. It sets no number.

    Raises:
        CompareError: The rules give another class now than the run did.
    """
    values = {"criteria": f"{rules}/criteria/*/*.parquet", "no_number": NO_NUMBER}
    connection.execute(ANSWERS_SQL, values)
    book, count = rulebook.load(), Counter[str]()
    for row in rows(connection):
        if _class(book, row, {}) != row["ours"]:
            raise CompareError("the rules give another class than the run")
        if row["opposite"] and row["side"] == "harmful":
            count["opposite: we say harmless"] += 1
            if _class(book, row, {}, guard=True) not in combine.BENIGN:
                count["opposite, and the guard of BA1 hides it from a person"] += 1
        answers = {a["rule"]: a for a in row["answers"]}
        if answers["PM2"]["reason"] == NO_NUMBER:
            count["PM2 found the change and has no number"] += 1
            weak = Answer(
                "PM2", MET, "what_if", "supporting", (Evidence("what_if", "", ""),)
            )
            new = _class(book, row, {"PM2": weak})
            if new != row["ours"]:
                count[f"PM2 supporting: {row['ours']} to {new}"] += 1
        if answers["PS1"]["state"] == answers["PM5"]["state"] == MET:
            count["PS1 and PM5 together"] += 1
            less = [
                _class(book, row, {name: Answer(name, CANNOT_TELL, "what_if")})
                for name in ("PS1", "PM5")
            ]
            if row["ours"] in HARMFUL and not any(x in HARMFUL for x in less):
                count["harmful only with PS1 and PM5"] += 1
    return dict(sorted(count.items()))


def report(connection: duckdb.DuckDBPyConnection, rules: Path) -> dict[str, Any]:
    """Compare the run with the set, and give the facts for the result file."""
    pairs = read_pairs(connection, rules)
    left = connection.execute("SELECT count(*) FROM panel WHERE side IS NULL")
    outside = outside_the_floor(pairs)
    absent = Counter(r["reason"] for r in pairs if r["ours"] == NO_CLASS)
    return {
        "limits": [vars(limit) for limit in limits(pairs)],
        "records with another word": left.fetchall()[0][0],
        "groups": groups(pairs),
        "no class": dict(absent.most_common()),
        "why outside the floor": dict(Counter(r["reason"] for r in outside)),
        "stops and frameshifts of ClinVar outside the floor": outside,
        "what if": what_if(connection, rules),
        "opposite": [row for row in pairs if row["opposite"]],
    }
