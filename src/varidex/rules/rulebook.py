# SPDX-License-Identifier: Apache-2.0
"""Read the rules file: each limit, each point and the page where it stands."""

import hashlib
import operator
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

RULES_FILE = Path(__file__).parent / "acgs-2024-v1.2.toml"
ALONE = "alone"
COMPUTED = "computed"
CANNOT_TELL = "cannot_tell"
NOT_USED = "not_used"
HARMFUL_STRENGTHS = {"very_strong", "strong", "moderate", "supporting"}
HARMLESS_STRENGTHS = {"strong", "moderate", "supporting"}
CLASSES = ("pathogenic", "likely_pathogenic", "uncertain", "likely_benign")
VERDICTS = (*CLASSES, "benign")
NEEDS = {None, "dominant_high_penetrance"}
WHEN = ("always", "same_evidence", "rest_is_benign")
COMPARE: dict[str, Callable[[float, float], bool]] = {
    ">=": operator.ge,
    ">": operator.gt,
    "<=": operator.le,
    "<": operator.lt,
}


class RulesError(ValueError):
    """The rules file is not complete, or it says two things."""


@dataclass(frozen=True)
class Origin:
    """Where a number comes from: one of the three, and never none.

    Attributes:
        page: Page of the guideline that has the quote.
        quote: Words of that page, or of the other source.
        source: Another published source.
        choice: Why we chose the number, when no source gives it.
    """

    page: int | None
    quote: str = ""
    source: str = ""
    choice: str = ""


@dataclass(frozen=True)
class Limit:
    """One limit with its direction, so that the code names no sign."""

    value: float
    sign: str
    origin: Origin

    def holds(self, number: float) -> bool:
        """Say whether a number is on the side of the limit that the rule asks for."""
        return COMPARE[self.sign](number, self.value)


@dataclass(frozen=True)
class Rule:
    """One rule of the guideline.

    Attributes:
        name: Name of the rule, such as PVS1.
        use: `computed`, `cannot_tell` or `not_used`.
        strengths: Each strength that the rule can have.
        why: Reason of a rule with no answer.
        origin: Where the rule stands.
    """

    name: str
    use: str
    strengths: tuple[str, ...]
    why: str
    origin: Origin

    @property
    def harmful(self) -> bool:
        """Say whether the rule speaks for a harmful change."""
        return self.name.startswith("P")


@dataclass(frozen=True)
class Alone:
    """A rule that gives a class with no second rule."""

    rule: str
    strength: str | None
    verdict: str
    needs: str | None
    origin: Origin


@dataclass(frozen=True)
class Exclude:
    """Rules that leave the sum when another rule is met."""

    keep: tuple[str, ...]
    drop: tuple[str, ...]
    when: str
    origin: Origin


@dataclass(frozen=True)
class Rulebook:
    """The whole rules file.

    Attributes:
        version: Name and version of the guideline, and version of the file.
        checksum: SHA-256 of the file.
        harmful: Points of each strength for harmful.
        harmless: Points of each strength for harmless. They are below zero.
        classes: The lowest sum of each class, the highest first.
        smallest_count: Number of rules that a class needs.
        proven: Words of ClinGen and GenCC for a proven link of gene and disease.
        sure: The words among them that PVS1 needs for its full strength.
        copy_repeats: Repeats whose number of copies changes from person to person.
        weak_revel: Genes where REVEL works badly.
        never_too_frequent: Changes that BA1 does not meet, with their gene.
    """

    version: str
    checksum: str
    harmful: Mapping[str, int]
    harmless: Mapping[str, int]
    classes: tuple[tuple[str, int], ...]
    smallest_count: int
    proven: frozenset[str]
    sure: frozenset[str]
    copy_repeats: frozenset[str]
    weak_revel: frozenset[str]
    rules: Mapping[str, Rule]
    alone: tuple[Alone, ...]
    excludes: tuple[Exclude, ...]
    limits: Mapping[str, Limit]
    never_too_frequent: Mapping[str, str]
    origins: tuple[Origin, ...]

    def points(self, rule: str, strength: str) -> int:
        """Give the points of a rule at one strength."""
        if strength == ALONE:
            return 0
        side = self.harmful if self.rules[rule].harmful else self.harmless
        return side[strength]

    def class_of(self, total: int) -> str:
        """Give the class of a sum."""
        for name, lowest in self.classes:
            if total >= lowest:
                return name
        return "benign"


def _origin(row: Mapping[str, Any], name: str) -> Origin:
    """Read where a row comes from: a page, another source or a choice."""
    if sum(key in row for key in ("page", "source", "choice")) != 1:
        raise RulesError(f"{name}: give one of page, source and choice")
    if "choice" in row:
        return Origin(None, choice=str(row["choice"]))
    page = int(row["page"]) if "page" in row else None
    return Origin(page, str(row["quote"]), str(row.get("source", "")))


def _rules(rows: list[dict[str, Any]]) -> dict[str, Rule]:
    """Read the rules, each one time."""
    found: dict[str, Rule] = {}
    for row in rows:
        name = row["id"]
        if name in found:
            raise RulesError(f"{name}: the rule stands there two times")
        use = row["use"]
        if use not in {COMPUTED, CANNOT_TELL, NOT_USED}:
            raise RulesError(f"{name}: {use} is not a use")
        computed = use == COMPUTED
        found[name] = Rule(
            name=name,
            use=use,
            strengths=tuple(row["strengths"]) if computed else (),
            why="" if computed else row["why"],
            origin=_origin(row, name),
        )
    return found


def _limits(rows: list[dict[str, Any]]) -> dict[str, Limit]:
    """Read the limits, each one time."""
    found: dict[str, Limit] = {}
    for row in rows:
        name = row["id"]
        if name in found:
            raise RulesError(f"{name}: the limit stands there two times")
        if row["is"] not in COMPARE:
            raise RulesError(f"{name}: {row['is']} is not a sign")
        found[name] = Limit(row["value"], row["is"], _origin(row, name))
    return found


def _check(book: Rulebook) -> None:
    """Refuse a name or a strength that no other part of the file knows."""
    if set(book.harmful) != HARMFUL_STRENGTHS:
        raise RulesError(f"wrong strengths for harmful: {sorted(book.harmful)}")
    if set(book.harmless) != HARMLESS_STRENGTHS:
        raise RulesError(f"wrong strengths for harmless: {sorted(book.harmless)}")
    sums = [lowest for _, lowest in book.classes]
    if sums != sorted(sums, reverse=True) or len(set(sums)) != len(sums):
        raise RulesError("the sums of the classes do not go down")
    for name, rule in book.rules.items():
        side = book.harmful if rule.harmful else book.harmless
        unknown = set(rule.strengths) - set(side) - {ALONE}
        if unknown:
            raise RulesError(f"{name}: no points for {sorted(unknown)}")
    _check_words(book)
    _check_order(book)


def _check_words(book: Rulebook) -> None:
    """Refuse a word that is not in a fixed list, so that no typing error counts."""
    named = {row.rule for row in book.alone}
    for exclude in book.excludes:
        named |= {*exclude.keep, *exclude.drop}
        if exclude.when not in WHEN:
            raise RulesError(f"{exclude.when} is not a condition")
    if named - set(book.rules):
        raise RulesError(f"no such rule: {sorted(named - set(book.rules))}")
    for row in book.alone:
        if row.verdict not in VERDICTS:
            raise RulesError(f"{row.rule}: {row.verdict} is not a class")
        if row.strength not in {None, *book.rules[row.rule].strengths}:
            raise RulesError(f"{row.rule} cannot be {row.strength}")
        if row.needs not in NEEDS:
            raise RulesError(f"{row.rule}: {row.needs} is not a fact of the gene")


def _check_order(book: Rulebook) -> None:
    """Refuse a row that removes a rule after this rule removed another one."""
    for place, row in enumerate(book.excludes):
        later = {rule for other in book.excludes[place + 1 :] for rule in other.drop}
        if later & set(row.keep):
            raise RulesError(f"{sorted(later & set(row.keep))} must leave first")


def load(path: Path = RULES_FILE) -> Rulebook:
    """Read the rules file.

    Raises:
        KeyError: A value is absent. No default stands in for it.
        RulesError: The file says two things, or it names a rule that is not there.
    """
    data = path.read_bytes()
    found = tomllib.loads(data.decode("utf-8"))
    points, classes, count = found["points"], found["classes"], found["smallest_count"]
    rules, limits = _rules(found["rule"]), _limits(found["limit"])
    alone = tuple(
        Alone(
            rule=row["rule"],
            strength=row.get("strength"),
            verdict=row["class"],
            needs=row.get("needs"),
            origin=_origin(row, row["rule"]),
        )
        for row in found["alone"]
    )
    excludes = tuple(
        Exclude(
            keep=tuple(row["keep"]),
            drop=tuple(row["drop"]),
            when=row["when"],
            origin=_origin(row, "exclude"),
        )
        for row in found["exclude"]
    )
    exceptions = found["ba1_exceptions"]
    link, loss = found["disease_link"], found["loss_mechanism"]
    repeats, weak = found["copy_repeats"], found["weak_revel"]
    heads = (points, classes, count, exceptions, link, loss, repeats, weak)
    origins = [_origin(part, "head") for part in heads]
    origins += [rule.origin for rule in rules.values()]
    origins += [limit.origin for limit in limits.values()]
    origins += [row.origin for row in alone] + [row.origin for row in excludes]
    book = Rulebook(
        version=f"{found['name']} v{found['version']}, file {found['file_version']}",
        checksum=hashlib.sha256(data).hexdigest(),
        harmful=points["pathogenic"],
        harmless=points["benign"],
        classes=tuple((name, classes[name]) for name in CLASSES),
        smallest_count=count["value"],
        proven=frozenset(link["proven"]),
        sure=frozenset(loss["sure"]),
        copy_repeats=frozenset(repeats["classes"]),
        weak_revel=frozenset(weak["genes"]),
        rules=rules,
        alone=alone,
        excludes=excludes,
        limits=limits,
        never_too_frequent=exceptions["changes"],
        origins=tuple(origins),
    )
    _check(book)
    return book
