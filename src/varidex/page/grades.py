# SPDX-License-Identifier: Apache-2.0
"""The words for one change: what ClinVar says, what we say, and the Evidence badge."""

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace

from varidex.rules import reports
from varidex.rules.rulebook import Limit

DISAGREE = "Conflicting_classifications_of_pathogenicity"
HARMLESS = frozenset({"Benign", "Likely_benign"})
UNCERTAIN = frozenset({"Uncertain_significance"})
# These words name a higher risk of a disease and no class. They can tell of a disease
# of adult life too.
RISK = frozenset({"risk_factor", "Established_risk_allele", "Likely_risk_allele"})
OURS = {
    "pathogenic": "harmful",
    "likely_pathogenic": "harmful",
    "uncertain": "uncertain",
    "likely_benign": "harmless",
    "benign": "harmless",
}
# A group of this order hides no worse one when a change has more than one record.
SIDES = frozenset({"harmful", "harmless"})
# The stars of ClinVar: two for laboratories that agree, three for a panel of experts.
AGREED, EXPERTS = 2, 3
ORDER = ("harmful", "disagree", "uncertain", "harmless", "other")


@dataclass(frozen=True)
class Record:
    """One record of ClinVar for a change, with its class and its stars."""

    significance: str
    stars: int | None

    @property
    def words(self) -> frozenset[str]:
        """Each whole word of the class."""
        return frozenset(re.split(r"[|/]", self.significance))

    @property
    def group(self) -> str:
        """Say in one word on which side the record stands."""
        harmful = reports.harmful_classes(self.significance)
        if harmful:
            return "harmful"
        sides = self.words & set(reports.CLASSES), self.words & HARMLESS
        if DISAGREE in self.words or all(sides):
            return "disagree"
        if self.words & UNCERTAIN:
            return "uncertain"
        return "harmless" if sides[1] else "other"


@dataclass(frozen=True)
class Grade:
    """What the page says about a change, in fixed words.

    Attributes:
        clinvar: The class at ClinVar in its own words. None when it has no record.
        side: The side of ClinVar: harmful, harmless, uncertain, disagree or other.
        stars: The stars of that record.
        evidence: The word of the Evidence badge.
        differs: ClinVar and we both have a class, and the two are on other sides.
        finding: The change stands among the findings.
        few_stars: ClinVar calls it harmful, but with too few stars for a finding.
        alarming: The change tells of a risk, so it can need the notice for adult life.
    """

    clinvar: str | None
    side: str | None
    stars: int | None
    evidence: str
    differs: bool
    finding: bool
    few_stars: bool
    alarming: bool

    def with_entries(self, *, accused: bool, unread: bool) -> "Grade":
        """Look at what the laboratories sent, when ClinVar gives no clear side.

        Args:
            accused: At least one laboratory calls the change harmful.
            unread: No entry has a class, so nobody can see who disagrees.
        """
        disputed = self.evidence == "conflicting"
        open_side = disputed or self.side == "uncertain"
        risk = (accused and open_side) or (unread and disputed)
        return replace(self, alarming=self.alarming or risk)


def _evidence(groups: set[str], stars: int, ours: str | None, *, linked: bool) -> str:
    """Give the Evidence word, by the first row of the table on the About page."""
    called = groups & SIDES
    if "disagree" in groups or called == SIDES:
        return "conflicting"
    if called and stars >= EXPERTS and linked:
        return "strong"
    if (called and stars >= AGREED) or ours in SIDES:
        return "moderate"
    return "weak" if groups else "unknown"


def grade(
    records: Sequence[Record], ours: str, enough: Limit, *, linked: bool
) -> Grade:
    """Put the records of ClinVar and our class together.

    Args:
        records: Each record of ClinVar for the change.
        ours: Our class, as in the table `verdicts`.
        enough: The limit of the stars for a finding.
        linked: The gene has a proven link to a disease.
    """
    own = OURS.get(ours)
    ranked = sorted(records, key=lambda x: (ORDER.index(x.group), -(x.stars or 0)))
    first = ranked[0] if ranked else None
    group = first.group if first else None
    stars = (first.stars or 0) if first else 0
    called = group == "harmful"
    words = frozenset[str]().union(*(record.words for record in records))
    return Grade(
        clinvar=first.significance if first else None,
        side=group,
        stars=stars if first else None,
        evidence=_evidence(
            {record.group for record in records}, stars, own, linked=linked
        ),
        differs=own is not None and group not in (None, "other", own),
        finding=(called and enough.holds(stars)) or own == "harmful",
        few_stars=called and not enough.holds(stars),
        alarming=called or own == "harmful" or bool(words & RISK),
    )
