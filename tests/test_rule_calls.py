# SPDX-License-Identifier: Apache-2.0
"""Each rule gets each fact that it needs, and the class gets the facts of the gene."""

from types import ModuleType
from typing import NamedTuple

import pytest

from varidex.rules import (
    combine,
    criteria,
    frequency,
    gene_counts,
    known,
    protein,
    rulebook,
    scores,
    transcript,
)
from varidex.rules.answer import Answer, Evidence, Versions
from varidex.rules.criteria import NOBODY_READ, Case, Gene
from varidex.rules.disease import Disease, GeneLimits
from varidex.rules.frequency import Frequency
from varidex.rules.known import Judged, Other
from varidex.rules.protein import Around, Region
from varidex.rules.scores import Scores
from varidex.rules.transcript import Loss, Transcript

BOOK = rulebook.load()
LIMITS = GeneLimits("made up", dominant_high_penetrance=True)
DISEASE = Disease(proven=True, modes=frozenset({"AD"}), limits=LIMITS, sure=True)
MODEL = Transcript("T1", True, ((1, 20), (31, 50)), 11, 40)
VERSIONS = Versions("c1", "gnomad 2", "r3")
CONSTRAINT = Evidence("gnomad_constraint", "z4", "1.0")
AT = Frequency("chr1-5-A-C", "v", "found", repeat_classes=frozenset({"LINE"}))
RECORD = Other("chr1-6-A-C", 9, frozenset({"Pathogenic"}), 2, (), None, None)
PLACES = {
    protein: ("pvs1", "pm4", "bp3"),
    known: ("ps1", "pm1", "pm5"),
    frequency: ("pm2", "ba1", "bs1", "bs2"),
    scores: ("pp2", "pp3", "bp1", "bp4", "bp7"),
}


class Call(NamedTuple):
    """The name of a function and what it got."""

    name: str
    got: tuple[object, ...]


def case(kind: str) -> Case:
    """Return a change with each fact different from the others."""
    tested = Judged("chr1-5-A-C", "G", frozenset({7}), (Loss(kind),), 0.31, 0.32)
    return Case(tested, AT, 0.33, 0.34, clinvar_harmful=True)


def gene(asked: list[int], disease: Disease = DISEASE) -> Gene:
    """Return a gene that says when a rule reads its records."""

    def others() -> list[Other]:
        asked.append(1)
        return [RECORD]

    return Gene("G", MODEL, disease, VERSIONS, "places", CONSTRAINT, True, 3, others)


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[Call]:
    """Put a recorder in the place of each rule."""
    seen: list[Call] = []

    def record(place: ModuleType, name: str, back: object) -> None:
        def call(*got: object) -> object:
            seen.append(Call(name, got))
            return back

        monkeypatch.setattr(place, name, call)

    for place, names in PLACES.items():
        for name in names:
            record(place, name, Answer(name.upper(), "not_met", "made_up"))
    record(gene_counts, "known_changes", "the counts")
    record(combine, "combine", "the verdict")
    return seen


@pytest.mark.parametrize("kind", [transcript.MISSENSE, transcript.SYNONYMOUS])
def test_each_rule_gets_its_facts(kind: str, calls: list[Call]) -> None:
    """A rule that loses a fact cannot say so, so this test reads each call."""
    asked: list[int] = []
    one = case(kind)
    criteria.answers(BOOK, one, gene(asked))
    reads = kind in criteria.READS_CLINVAR
    others = [RECORD] if reads else []
    counts = "the counts" if reads else NOBODY_READ
    assert len(asked) == len(others)
    losses, tested = one.tested.losses, one.tested
    score = Scores(VERSIONS, "G", 0.31, 0.32, 0.33)
    region = Region("places", frozenset({"LINE"}), 0.34)
    around = Around("places", 0.32, True, 3)
    wanted = [
        Call("pvs1", (BOOK, losses, DISEASE, counts, around)),
        Call("ps1", (BOOK, tested, others, VERSIONS)),
        Call("pm1", (tested,)),
        Call("pm2", (BOOK, AT, DISEASE)),
        Call("pm4", (BOOK, losses, region)),
        Call("pm5", (BOOK, tested, others, VERSIONS)),
        Call("pp2", (BOOK, losses, DISEASE, counts, CONSTRAINT)),
        Call("pp3", (BOOK, losses, score)),
        Call("ba1", (BOOK, AT)),
        Call("bs1", (BOOK, AT, DISEASE)),
        Call("bs2", (BOOK, AT, DISEASE)),
        Call("bp1", (BOOK, losses, DISEASE, counts, score)),
        Call("bp3", (losses, region)),
        Call("bp4", (BOOK, losses, score)),
        Call("bp7", (BOOK, losses, score)),
    ]
    if reads:
        wanted.insert(0, Call("known_changes", (BOOK, "c1", MODEL, tested, others)))
    assert calls == wanted


@pytest.mark.parametrize(
    ("disease", "high"),
    [
        (DISEASE, True),
        (Disease(proven=False, modes=frozenset()), None),
    ],
)
def test_the_class_gets_the_gene(
    disease: Disease, high: bool | None, calls: list[Call]
) -> None:
    """The class counts all rules, also those that one genome never answers."""
    answers, verdict = criteria.judge(BOOK, case(transcript.UTR), gene([], disease))
    never = combine.no_answer(BOOK)
    assert never
    facts = combine.Gene(
        disease_link=disease.proven,
        dominant_high_penetrance=high,
        clinvar_harmful=True,
    )
    assert calls[-1] == Call("combine", (BOOK, [*never, *answers], facts))
    assert verdict == "the verdict"  # type: ignore[comparison-overlap]
