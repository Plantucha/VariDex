# SPDX-License-Identifier: Apache-2.0
"""Made-up answers of the rules, and made-up genes with a made-up change."""

from dataclasses import dataclass
from itertools import pairwise, product
from random import Random

from hostile import tries
from hypothesis import assume, given
from hypothesis import strategies as st
from test_combine import BOOK, answers
from test_transcript import reader
from test_transcript_edges import Gene
from test_transcript_wide import cut

from varidex.rules import combine
from varidex.rules import transcript as model

COMPUTED = [name for name, rule in BOOK.rules.items() if rule.use == "computed"]
GENES = st.builds(
    combine.Gene,
    disease_link=st.booleans(),
    dominant_high_penetrance=st.sampled_from([None, True, False]),
    clinvar_harmful=st.booleans(),
)
# The standard genetic code in its usual order, written here a second time.
AMINO_ACIDS = dict(
    zip(
        map("".join, product("TCAG", repeat=3)),
        "FFLLSSSSYY**CC*WLLLLPPPPHHQQRRRRIIIMTTTTNNKKSSRRVVVVAAAADDEEGGGG",
        strict=True,
    )
)
STOPS = {codon for codon, letter in AMINO_ACIDS.items() if letter == "*"}
CODONS = st.sampled_from(sorted(set(AMINO_ACIDS) - STOPS))


@st.composite
def met_rules(draw: st.DrawFn) -> dict[str, str]:
    """Choose the rules that are met, each with a strength that it can have."""
    names = draw(st.lists(st.sampled_from(COMPUTED), unique=True))
    return {name: draw(st.sampled_from(BOOK.rules[name].strengths)) for name in names}


@tries(400)
@given(met_rules(), GENES, st.booleans(), st.randoms(use_true_random=False))
def test_class(
    met: dict[str, str], gene: combine.Gene, same_source: bool, mixer: Random
) -> None:
    """The order of the answers changes nothing, and the sum names its rules."""
    words = " ".join(f"{name}:{strength}" for name, strength in met.items())
    given_answers = answers(words, "one source" if same_source else "")
    found = combine.combine(BOOK, given_answers, gene)
    mixer.shuffle(given_answers)
    other = combine.combine(BOOK, given_answers, gene)
    assert (other.name, other.reason) == (found.name, found.reason)
    assert set(other.dropped) == set(found.dropped)
    counted = {*found.harmful, *found.harmless}
    assert {*other.harmful, *other.harmless} == counted
    assert counted | {row.rule for row in found.dropped} == set(met)
    assert len(counted) + len(found.dropped) == len(met)
    assert found.points == sum(BOOK.points(name, met[name]) for name in counted)
    assert (found.name == combine.NO_CLASS) == (not gene.disease_link)
    if found.name in {"pathogenic", "likely_pathogenic"}:
        assert len(found.harmful) >= BOOK.smallest_count
        assert found.points > 0
    if found.name in combine.BENIGN:
        assert found.harmless


@dataclass(frozen=True)
class Case:
    """A made-up gene, and the letters that leave it and come in."""

    gene: Gene
    first: int
    last: int
    alt: str
    start_ends: int
    stop_begins: int


@st.composite
def cases(draw: st.DrawFn) -> Case:
    """Make a gene with one to four exons, and a change near one of them."""
    codons = draw(st.lists(CODONS, min_size=4, max_size=60))
    front = draw(st.text("ACGT", min_size=1, max_size=9))
    back = draw(st.text("ACGT", min_size=1, max_size=9))
    # A second stop near the first one gives a shorter protein after a lost stop.
    back = draw(st.sampled_from(["", *sorted(STOPS)])) + back
    text = f"{front}ATG{''.join(codons)}{draw(st.sampled_from(sorted(STOPS)))}{back}"
    edges = draw(st.sets(st.integers(1, len(text) - 1), max_size=3))
    ends = [0, *sorted(edges), len(text)]
    exons = [text[a:b] for a, b in pairwise(ends)]
    start, stop = len(front), len(text) - len(back) - 1
    gene = Gene(*exons, start=start, stop=stop)
    place = gene.at(draw(st.integers(0, len(text) - 1)))
    first = max(2, place + draw(st.integers(-3, 3)))
    last = min(first - 1 + draw(st.integers(0, 7)), len(gene.text) - 1)
    alt = draw(st.text("ACGT", min_size=first > last, max_size=7))
    return Case(gene, first, last, alt, gene.at(start + 2), gene.at(stop - 2))


def protein(text: str) -> str:
    """Translate from the first letter to the first stop. No stop gives no star."""
    found = ""
    for place in range(0, len(text) - 2, 3):
        found += AMINO_ACIDS[text[place : place + 3]]
        if found[-1] == "*":
            break
    return found


def coding(case: Case, *, changed: bool) -> str:
    """Join the exons from the start on, with the change or without it."""
    found = ""
    for first, last in case.gene.exons:
        exon = case.gene.text[first - 1 : last]
        if changed and first <= case.first and case.last <= last:
            before, after = case.first - first, case.last + 1 - first
            exon = exon[:before] + case.alt + exon[after:]
        found += exon
    front = sum(
        min(last, case.gene.row.coding_first - 1) - first + 1
        for first, last in case.gene.exons
        if first < case.gene.row.coding_first
    )
    return found[front:]


def inside(case: Case) -> bool:
    """Say whether the change lies in one exon, after the start, up to the stop."""
    near = any(a < case.first and case.last < b for a, b in case.gene.exons)
    behind = case.stop_begins + 3
    return near and case.start_ends < case.first < behind and case.last < behind


@tries(500)
@given(cases())
def test_both_strands(case: Case) -> None:
    """A gene and its mirror lose the same. The change stands at its left place."""
    text, first, last, alt = case.gene.text, case.first, case.last, case.alt
    ref = text[first - 1 : last]
    assume(ref != alt and not (ref and alt))
    while first > 2 and text[first - 2] == (ref or alt)[-1]:
        first, last = first - 1, last - 1
        alt = alt and alt[-1] + alt[:-1]
        ref = text[first - 1 : last]
    plus = set(cut(first, last, alt, case.gene.row, text)[0])
    while last < len(text) - 1 and text[last] == (ref or alt)[0]:
        first, last = first + 1, last + 1
        alt = alt and alt[1:] + alt[0]
        ref = text[first - 1 : last]
    assert plus == set(cut(first, last, alt, case.gene.row, text)[1])


@tries(500)
@given(cases())
def test_both_strands_with_other_letters(case: Case) -> None:
    """A change of letters has one place, so each strand has one answer."""
    text = case.gene.text[case.first - 1 : case.last]
    assume(text and case.alt and text[0] != case.alt[0] and text[-1] != case.alt[-1])
    plus, minus = cut(case.first, case.last, case.alt, case.gene.row, case.gene.text)
    assert set(plus) == set(minus)


@tries(500)
@given(cases())
def test_protein(case: Case) -> None:
    """The words of the program agree with the two proteins, letter by letter."""
    text = case.gene.text[case.first - 1 : case.last]
    assume(text != case.alt and inside(case))
    old, new = protein(coding(case, changed=False)), protein(coding(case, changed=True))
    plus = model.losses(
        case.gene.row, case.first, text, case.alt, reader(case.gene.text), 50
    )
    loss = plus[0]
    if loss.kind == model.NOT_CLEAR:
        return
    # A letter that equals its neighbour can also come in behind the stop.
    assert (loss.kind in {model.SYNONYMOUS, model.UTR}) == (old == new)
    if loss.kind == model.MISSENSE:
        pairs = enumerate(zip(old, new, strict=True), 1)
        assert loss.amino_acids == tuple((n, a, b) for n, (a, b) in pairs if a != b)
    if loss.kind == model.IN_FRAME:
        assert loss.length_change == len(new) - len(old)
    if loss.kind == model.STOP_LOST:
        assert len(new) > len(old) or new[-1] != "*"
    if loss.kind == model.STOP_GAINED:
        assert len(new) < len(old) or loss.decays
    if loss.kind in {model.STOP_GAINED, model.FRAMESHIFT}:
        assert loss.stops is not False or new[-1] != "*"
        assert loss.new_stop in {None, len(new)}
