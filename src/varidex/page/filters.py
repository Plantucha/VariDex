# SPDX-License-Identifier: Apache-2.0
"""What a person picks on the page All changes, as the browser sends it."""

from dataclasses import dataclass

from varidex.page.results import FILE_WORDS, STRENGTH
from varidex.page.server import State, UnknownViewError
from varidex.page.texts import Texts

CLASSES = (
    "pathogenic",
    "likely_pathogenic",
    "uncertain",
    "likely_benign",
    "benign",
    "no_class",
)
CHOICES = {"class": CLASSES, "evidence": STRENGTH, "file": tuple(FILE_WORDS)}
SWITCHES = ("differs", "genes")
NAMES = ("gene", "effect", *CHOICES, *SWITCHES)
ON = "on"
# No gene has a longer name.
GENE_LENGTH = 40
# The last sign of a name that stands for each end of it.
REST = "*"


def effects(texts: Texts) -> dict[str, list[str]]:
    """Group the effects by their short name. The first one of a group names it."""
    groups: dict[str, list[str]] = {}
    for code in texts.names("effect"):
        groups.setdefault(texts.row(f"effect.{code}")[0], []).append(code)
    return {codes[0]: codes for codes in groups.values()}


@dataclass(frozen=True)
class Filters:
    """What the person picked. An absent filter lets each line through.

    Attributes:
        picked: The filters with a value, as the browser sent them.
        effects: The effects behind the picked one, or None.
    """

    picked: dict[str, str]
    effects: list[str] | None

    @classmethod
    def of(cls, state: State, texts: Texts) -> "Filters":
        """Read the filters, and refuse a word that the page does not offer.

        Raises:
            UnknownViewError: A filter has an unknown word. To leave it out would show
                more lines than the person asked for.
        """
        groups = effects(texts)
        offered = {**CHOICES, "effect": tuple(groups)}
        offered |= {name: (ON,) for name in SWITCHES}
        picked = {}
        for name in NAMES:
            value = state.get(name, "")
            if not isinstance(value, str) or len(value) > GENE_LENGTH:
                raise UnknownViewError
            if value := value.strip():
                if value not in offered.get(name, (value,)):
                    raise UnknownViewError
                picked[name] = value
        return cls(picked, groups.get(picked.get("effect", "")))

    @property
    def by_gene(self) -> bool:
        """Whether the table has one row for each gene."""
        return "genes" in self.picked

    def values(self) -> dict[str, object]:
        """Give the values of the questions to the tables."""
        gene = self.picked.get("gene", "").upper()
        return {
            "gene": gene.removesuffix(REST) or None,
            "begins": gene.endswith(REST),
            "effects": self.effects,
            "class": self.picked.get("class"),
            "evidence": self.picked.get("evidence"),
            "file": self.picked.get("file"),
            "differs": "differs" in self.picked,
        }

    def without(self, *names: str, **other: str) -> dict[str, str]:
        """Give the filters for a link, without some and with others."""
        kept = {name: text for name, text in self.picked.items() if name not in names}
        return kept | other
