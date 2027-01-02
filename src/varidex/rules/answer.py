# SPDX-License-Identifier: Apache-2.0
"""The answer of one rule for one change."""

from dataclasses import dataclass

MET = "met"
NOT_MET = "not_met"
CANNOT_TELL = "cannot_tell"
STATES = (MET, NOT_MET, CANNOT_TELL)


@dataclass(frozen=True)
class Evidence:
    """One fact behind an answer.

    `source` names the source of the claim itself, such as `clinvar`. It never names a
    table that only helped to find it, such as the transcripts. Two rules with the same
    source count as one piece of evidence.
    """

    source: str
    version: str
    value: str


@dataclass(frozen=True)
class Versions:
    """The version of each table that holds a fact of one change.

    Attributes:
        clinvar: Date of ClinVar.
        gnomad: Version of gnomAD. SpliceAI and PhyloP stand in its table.
        revel: Version of REVEL.
    """

    clinvar: str
    gnomad: str
    revel: str

    def score(self, name: str, value: float | None) -> Evidence:
        """Name a score as evidence. One that is absent stands there as `None`."""
        version = {"revel": self.revel, "spliceai": self.gnomad, "phylop": self.gnomad}
        return Evidence(name, version[name], str(value))


@dataclass(frozen=True)
class Answer:
    """The answer of one rule.

    Attributes:
        rule: Name of the rule.
        state: `met`, `not_met` or `cannot_tell`.
        reason: Why, in one fixed word.
        strength: Strength of a rule that is met. Else None.
        evidence: The facts behind the answer.
        not_checked: What the guideline asks for and the program did not look at.
    """

    rule: str
    state: str
    reason: str
    strength: str | None = None
    evidence: tuple[Evidence, ...] = ()
    not_checked: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Refuse an answer that says two things.

        Raises:
            ValueError: The state is not known, or there is no reason. Or the strength
            and the state do not agree, or a rule is met with no evidence.
        """
        if self.state not in STATES:
            raise ValueError(f"{self.rule}: {self.state} is not a state")
        if not self.reason:
            raise ValueError(f"{self.rule}: an answer needs a reason")
        if (self.state == MET) != (self.strength is not None):
            raise ValueError(f"{self.rule}: only a rule that is met has a strength")
        if self.state == MET and not self.evidence:
            raise ValueError(f"{self.rule}: a rule that is met needs evidence")
