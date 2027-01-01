# SPDX-License-Identifier: Apache-2.0
"""Put the answers of all rules together: exclusions, points and the class."""

from collections.abc import Iterable
from dataclasses import dataclass

from varidex.rules.answer import CANNOT_TELL, MET, Answer
from varidex.rules.rulebook import CANNOT_TELL as NEVER_COMPUTED
from varidex.rules.rulebook import NOT_USED, Exclude, Rulebook

UNCERTAIN = "uncertain"
NO_CLASS = "no_class"
BENIGN = ("benign", "likely_benign")
STRONG = ("very_strong", "strong")


class CombineError(ValueError):
    """The answers are not complete, or one of them cannot be right."""


@dataclass(frozen=True)
class Gene:
    """What the class needs to know about the gene and the change.

    Attributes:
        disease_link: The gene has a proven link to a disease.
        dominant_high_penetrance: The disease is dominant, and most people with the
            change get it. None when no source says so.
        clinvar_harmful: ClinVar has the change as (likely) pathogenic, with enough
            stars. It never gives a class. It only shows a conflict.
    """

    disease_link: bool
    dominant_high_penetrance: bool | None = None
    clinvar_harmful: bool = False


@dataclass(frozen=True)
class Dropped:
    """A rule that is met and does not count."""

    rule: str
    reason: str


@dataclass(frozen=True)
class Verdict:
    """The class of one change and how it came.

    Attributes:
        name: The class, or `no_class`.
        reason: Why this class, in one fixed word.
        points: Sum of the rules that count.
        harmful: The rules that count for harmful.
        harmless: The rules that count for harmless.
        dropped: The rules that are met and do not count.
        against_clinvar: The rules say (likely) benign, and ClinVar says harmful.
        answered: Number of rules that gave an answer before the class.
        version: Version of the rules file.
        checksum: Checksum of the rules file.
    """

    name: str
    reason: str
    points: int
    harmful: tuple[str, ...]
    harmless: tuple[str, ...]
    dropped: tuple[Dropped, ...]
    against_clinvar: bool
    answered: int
    version: str
    checksum: str


def no_answer(book: Rulebook) -> list[Answer]:
    """Give the answer of each rule that one genome can never answer."""
    return [
        Answer(rule.name, CANNOT_TELL, rule.why)
        for rule in book.rules.values()
        if rule.use == NEVER_COMPUTED
    ]


def _complete(book: Rulebook, answers: Iterable[Answer]) -> dict[str, Answer]:
    """Check that each rule answered one time, with a strength that it can have."""
    found: dict[str, Answer] = {}
    for answer in answers:
        if answer.rule in found:
            raise CombineError(f"{answer.rule} answered two times")
        found[answer.rule] = answer
    expected = {name for name, rule in book.rules.items() if rule.use != NOT_USED}
    if set(found) != expected:
        raise CombineError(
            f"no answer: {sorted(expected - set(found))}, "
            f"not expected: {sorted(set(found) - expected)}"
        )
    for name, answer in found.items():
        if book.rules[name].use == NEVER_COMPUTED and answer.state != CANNOT_TELL:
            raise CombineError(f"{name}: one genome cannot tell, not {answer.state}")
        if answer.state == MET and answer.strength not in book.rules[name].strengths:
            raise CombineError(f"{name} cannot be {answer.strength}")
    return found


def _sum(book: Rulebook, counted: dict[str, Answer]) -> int:
    """Add the points."""
    return sum(book.points(name, a.strength or "") for name, a in counted.items())


def _by_points(
    book: Rulebook, counted: dict[str, Answer], gene: Gene
) -> tuple[str, str]:
    """Give the class of the rules that count, and its reason.

    The guideline asks for a second rule that agrees. A rule of the other side does
    not agree, so it does not count as the second one.
    """
    if not counted:
        return UNCERTAIN, "no_rule_is_met"
    name = book.class_of(_sum(book, counted))
    harmful = name not in BENIGN
    agree = sum(book.rules[rule].harmful == harmful for rule in counted)
    if name != UNCERTAIN and agree >= book.smallest_count:
        by_sum = name, "sum_of_points"
    else:
        enough = name == UNCERTAIN
        by_sum = UNCERTAIN, "sum_of_points" if enough else "no_second_rule_that_agrees"
    against = any(book.rules[rule].harmful for rule in counted)
    for row in book.alone:
        answer = counted.get(row.rule)
        if answer is None or row.strength not in {None, answer.strength}:
            continue
        if row.needs is None:
            return row.verdict, "one_rule_that_stands_alone"
        if getattr(gene, row.needs) is True and not against and agree == 1:
            return row.verdict, "one_rule_that_stands_alone"
    return by_sum


def _leaves(
    book: Rulebook, row: Exclude, rule: str, counted: dict[str, Answer], gene: Gene
) -> str | None:
    """Say why a rule leaves the sum, or None when it stays."""
    if row.when == "rest_is_benign":
        rest = {name: a for name, a in counted.items() if name != rule}
        if any(book.rules[name].harmful for name in rest):
            return None
        moved = _by_points(book, counted, gene)[0] == UNCERTAIN
        benign = _by_points(book, rest, gene)[0] in BENIGN
        return "the_other_rules_say_benign" if moved and benign else None
    for keep in row.keep:
        if keep not in counted:
            continue
        if row.when == "always":
            return f"not_together_with_{keep}"
        sources = {fact.source for fact in counted[keep].evidence}
        if sources & {fact.source for fact in counted[rule].evidence}:
            return f"same_evidence_as_{keep}"
    return None


def combine(book: Rulebook, answers: Iterable[Answer], gene: Gene) -> Verdict:
    """Give the class of one change, after each rule has answered.

    Args:
        book: The rules file.
        answers: One answer for each rule that the file uses.
        gene: What is known about the gene and the change.

    Raises:
        CombineError: A rule gave no answer, two answers or a wrong strength.
    """
    found = _complete(book, answers)
    counted = {name: a for name, a in found.items() if a.state == MET}
    dropped: list[Dropped] = []
    for row in book.excludes:
        for rule in row.drop:
            reason = rule in counted and _leaves(book, row, rule, counted, gene)
            if reason:
                del counted[rule]
                dropped.append(Dropped(rule, reason))
    name, reason = _class(book, counted, gene)
    return Verdict(
        name=name,
        reason=reason,
        points=_sum(book, counted),
        harmful=tuple(r for r in counted if book.rules[r].harmful),
        harmless=tuple(r for r in counted if not book.rules[r].harmful),
        dropped=tuple(dropped),
        against_clinvar=gene.clinvar_harmful
        and _by_points(book, counted, gene)[0] in BENIGN,
        answered=len(found),
        version=book.version,
        checksum=book.checksum,
    )


def _class(book: Rulebook, counted: dict[str, Answer], gene: Gene) -> tuple[str, str]:
    """Give the class and its reason."""
    if not gene.disease_link:
        return NO_CLASS, "gene_without_a_proven_disease_link"
    if "BA1" in counted and gene.clinvar_harmful:
        return UNCERTAIN, "conflict_of_frequency_and_clinvar"
    strong = {
        book.rules[name].harmful
        for name, answer in counted.items()
        if answer.strength in STRONG
    }
    if len(strong) > 1 and "BA1" not in counted:
        return UNCERTAIN, "conflicting_evidence"
    return _by_points(book, counted, gene)
