# SPDX-License-Identifier: Apache-2.0
"""Say if a result about a gene stands behind a notice until the person opens it.

A disease of adult life needs the notice, and so does one whose age nobody gives. The
page and the check of the gene lists ask this one function. It never looks at a class.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from varidex.rules.disease import Link

YOUNG = frozenset({"Antenatal", "Neonatal", "Infancy", "Childhood"})
# Orphanet also knows "Adult", "Elderly" and "All ages". Each of them gives the notice.
EARLY = YOUNG | {"Adolescent"}
# One letter for each way: recessive, dominant, X, Y and mitochondrion. A semidominant
# disease has two ways. Another word is not in the table, so its way is not known.
WAYS = {
    "AR": "R",
    "AD": "D",
    "XL": "X",
    "SD": "DR",
    "MT": "M",
    "Autosomal recessive": "R",
    "Autosomal dominant": "D",
    "X-linked": "X",
    "X-linked recessive": "X",
    "X-linked dominant": "X",
    "Semidominant": "DR",
    "Semi-dominant": "DR",
    "Mitochondrial": "M",
    "Mitochondrial inheritance": "M",
    "Y-linked": "Y",
    "Y-linked inheritance": "Y",
}


@dataclass(frozen=True)
class Ages:
    """What Orphanet says about one disease that it links with the gene.

    Attributes:
        code: Number of the disease at Orphanet.
        ages: Each age at which the disease begins. Empty when nobody gives one.
        ways: Each way in which a family passes the disease on, as in `WAYS`.
    """

    code: str
    ages: frozenset[str]
    ways: frozenset[str]


@dataclass(frozen=True)
class Notice:
    """The answer for one gene.

    Attributes:
        needed: The result stays hidden until the person opens the notice.
        reason: Why, in one fixed word.
        related: At least one age comes from a related disease, and the page says so.
    """

    needed: bool
    reason: str
    related: bool = False


def ways(words: Iterable[str]) -> frozenset[str]:
    """Give the ways that some words for an inheritance name."""
    return frozenset("".join(WAYS.get(word, "") for word in words))


def _young(row: Ages) -> bool:
    """Say whether a disease begins before adult life, by each age that it has."""
    return bool(row.ages & YOUNG) and row.ages <= EARLY


def notice(
    proven: Iterable[Link], orphanet: Iterable[Ages], same: dict[str, frozenset[str]]
) -> Notice:
    """Say whether a gene needs the notice. One of its diseases is enough for it.

    One disease can have an inheritance that the table knows and one that it does not.
    Only the known one then counts for the search of a related disease.

    Args:
        proven: The proven links of the gene with a disease.
        orphanet: The diseases that Orphanet links with the same gene.
        same: The numbers at Orphanet for a disease, by its number at Mondo.
    """
    inherited: dict[str, set[str]] = {}
    for link in proven:
        inherited.setdefault(link.disease_id, set()).update(ways([link.inheritance]))
    # Without this line, a gene with no proven disease has "each disease is young".
    if not inherited:
        return Notice(needed=True, reason="no_proven_disease")
    rows = list(orphanet)
    related = False
    for disease, mine in inherited.items():
        found = [row for row in rows if row.code in same.get(disease, frozenset())]
        if not found:
            # A related disease lends its age only if it has each way of this one.
            found = [row for row in rows if mine and mine <= row.ways]
            related = True
        if not any(row.ages for row in found):
            return Notice(needed=True, reason="age_not_known")
        if not all(_young(row) for row in found):
            return Notice(needed=True, reason="adult_life_or_one_age_not_known")
    return Notice(needed=False, reason="before_adult_life", related=related)
