# SPDX-License-Identifier: Apache-2.0
"""What is known about the disease of a gene: the link and the inheritance."""

from collections.abc import Iterable
from dataclasses import dataclass

from varidex.rules.rulebook import Rulebook

# ClinGen and GenCC use other words for the same inheritance.
MODES = {
    "AD": "dominant",
    "AR": "recessive",
    "SD": "semidominant",
    "XL": "x_linked",
    "Autosomal dominant": "dominant",
    "Autosomal recessive": "recessive",
    "Semidominant": "semidominant",
    "X-linked": "x_linked",
    "X-linked recessive": "x_linked",
}


@dataclass(frozen=True)
class Link:
    """One row of ClinGen or GenCC: a gene, a disease and how sure the link is."""

    disease_id: str
    inheritance: str
    classification: str
    name: str = ""
    source: str = ""


@dataclass(frozen=True)
class GeneLimits:
    """Facts of one gene that no public table of ours has. They need a source.

    Attributes:
        source: Where the facts stand, with the version.
        highest_frequency: The highest frequency that the disease permits (BS1).
        severe_in_children: With two changed copies the disease is severe and starts
            in childhood (BS2).
        dominant_high_penetrance: The disease is dominant with a high penetrance.
    """

    source: str
    highest_frequency: float | None = None
    severe_in_children: bool | None = None
    dominant_high_penetrance: bool | None = None


@dataclass(frozen=True)
class Disease:
    """The disease facts of one gene.

    Attributes:
        proven: At least one link is moderate, strong or definitive.
        sure: At least one link is strong or definitive.
        modes: The inheritance of the proven links, as far as it is known.
        limits: Facts from a source for this gene, or None.
    """

    proven: bool
    modes: frozenset[str]
    limits: GeneLimits | None = None
    sure: bool = False


def proven_links(
    book: Rulebook, clingen: Iterable[Link], gencc: Iterable[Link]
) -> list[Link]:
    """Keep the links that are moderate, strong or definitive.

    ClinGen wins for a disease that it has judged. A row of GenCC counts only for
    another disease, so a link that ClinGen refuted does not come back.
    """
    judged = list(clingen)
    known = {link.disease_id for link in judged}
    rows = [*judged, *(link for link in gencc if link.disease_id not in known)]
    return [link for link in rows if link.classification in book.proven]


def of_gene(
    book: Rulebook,
    clingen: Iterable[Link],
    gencc: Iterable[Link],
    limits: GeneLimits | None = None,
) -> Disease:
    """Put the proven links of a gene together."""
    proven = proven_links(book, clingen, gencc)
    return Disease(
        proven=bool(proven),
        modes=frozenset(
            MODES[link.inheritance] for link in proven if link.inheritance in MODES
        ),
        limits=limits,
        sure=any(link.classification in book.sure for link in proven),
    )
