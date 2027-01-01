# SPDX-License-Identifier: Apache-2.0
"""The rules of the frequency: met, not met, cannot tell, and the exact limit."""

from dataclasses import replace

import pytest

from varidex.rules import frequency, rulebook
from varidex.rules.disease import Disease, GeneLimits, Link, of_gene
from varidex.rules.frequency import Frequency

BOOK = rulebook.load()
# A made-up gene. Its limits come from no source, and they serve the tests only.
LIMITS = GeneLimits("made-up gene", 0.001, True, True)
GENE = Disease(True, frozenset({"recessive"}), LIMITS, sure=True)
PLAIN = Disease(True, frozenset({"dominant"}))
UNKNOWN = Disease(True, frozenset())
RARE = Frequency(
    change="chr1-100-A-G",
    version="4.1",
    state="found",
    alleles=1_000_000,
    highest_alleles=1_400_000,
    frequency=0.00005,
    group_frequency=0.0001,
    group_alleles=30_000,
    lowest_frequency=0.00003,
    homozygotes=0,
    hemizygotes=0,
)
ABSENT = replace(
    Frequency("chr1-100-A-G", "4.1", "absent_and_read"),
    alleles=1_000_000,
    highest_alleles=1_400_000,
)
NOT_READ = Frequency(
    "chr1-100-A-G", "4.1", "absent_not_read", not_read_reason="low_allele_number"
)


def _with(changes: dict[str, object]) -> Frequency:
    return replace(RARE, **changes)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("changes", "state", "reason"),
    [
        ({"group_frequency": 0.0501}, "met", "frequent_in_one_group"),
        ({"group_frequency": 0.05}, "not_met", "not_frequent"),
        (
            {"group_frequency": 0.9, "group_alleles": 2000},
            "met",
            "frequent_in_one_group",
        ),
        (
            {"group_frequency": 0.9, "group_alleles": 1999},
            "cannot_tell",
            "too_few_people",
        ),
        ({"group_frequency": None}, "not_met", "not_frequent"),
        (
            {"group_frequency": None, "alleles": 1999},
            "cannot_tell",
            "too_few_people",
        ),
        (
            {"group_frequency": None, "frequency": 0.2},
            "cannot_tell",
            "no_group_with_a_frequency",
        ),
        (
            {"group_frequency": None, "frequency": None},
            "cannot_tell",
            "no_group_with_a_frequency",
        ),
        (
            {"group_frequency": 0.9, "change": "chr6-26092913-G-A"},
            "not_met",
            "exception_of_clingen",
        ),
        (
            {"group_frequency": 0.9, "change": "chr6-26092913-G-C"},
            "met",
            "frequent_in_one_group",
        ),
    ],
)
def test_ba1(changes: dict[str, object], state: str, reason: str) -> None:
    """BA1 reads the largest group, and only a group with enough people."""
    found = frequency.ba1(BOOK, _with(changes))
    assert (found.state, found.reason) == (state, reason)
    assert found.strength == ("alone" if state == "met" else None)


@pytest.mark.parametrize(
    ("lowest", "state", "reason"),
    [
        (0.00101, "met", "too_frequent_for_the_disease"),
        (0.001, "not_met", "not_too_frequent"),
        (None, "cannot_tell", "no_group_with_a_frequency"),
    ],
)
def test_bs1(lowest: float | None, state: str, reason: str) -> None:
    """BS1 compares the lowest sure frequency with the disease."""
    found = frequency.bs1(BOOK, _with({"lowest_frequency": lowest}), GENE)
    assert (found.state, found.reason) == (state, reason)
    assert found.strength == ("strong" if state == "met" else None)


def test_no_default_for_the_disease() -> None:
    """With no facts of the disease, BS1 and BS2 cannot tell, also for 90 %."""
    often = _with({"frequency": 0.9, "lowest_frequency": 0.9, "homozygotes": 9999})
    empty = Disease(True, frozenset({"recessive"}), GeneLimits("x"))
    for disease in (PLAIN, empty):
        found = frequency.bs1(BOOK, often, disease)
        assert (found.state, found.reason) == (
            "cannot_tell",
            "no_frequency_of_the_disease",
        )
        found = frequency.bs2(BOOK, often, disease)
        assert (found.state, found.reason) == (
            "cannot_tell",
            "start_of_the_disease_not_known",
        )


@pytest.mark.parametrize(
    ("homozygotes", "hemizygotes", "state", "reason"),
    [
        (2, 0, "met", "healthy_people_have_it"),
        (0, 2, "met", "healthy_people_have_it"),
        (1, 1, "met", "healthy_people_have_it"),
        (1, 0, "not_met", "too_few_people_have_it"),
        (None, 0, "cannot_tell", "no_number_of_people"),
        (5, None, "cannot_tell", "no_number_of_people"),
    ],
)
def test_bs2(
    homozygotes: int | None, hemizygotes: int | None, state: str, reason: str
) -> None:
    """BS2 needs two people with no copy that is free of the change."""
    at = _with({"homozygotes": homozygotes, "hemizygotes": hemizygotes})
    found = frequency.bs2(BOOK, at, GENE)
    assert (found.state, found.reason) == (state, reason)
    assert found.strength == ("strong" if state == "met" else None)


def test_bs2_of_a_late_disease() -> None:
    """Healthy people say nothing when the disease can start later."""
    late = replace(GENE, limits=replace(LIMITS, severe_in_children=False))
    found = frequency.bs2(BOOK, _with({"homozygotes": 50}), late)
    assert (found.state, found.reason) == ("cannot_tell", "people_can_become_ill_later")


@pytest.mark.parametrize(
    ("changes", "state", "reason"),
    [
        ({}, "met", "rare_enough"),
        ({"group_frequency": 0.000101}, "not_met", "not_rare_enough"),
        ({"group_frequency": None}, "met", "rare_enough"),
        (
            {"group_frequency": None, "frequency": 0.00011},
            "not_met",
            "not_rare_enough",
        ),
        ({"homozygotes": 1}, "not_met", "people_with_no_other_copy"),
        ({"hemizygotes": 1}, "not_met", "people_with_no_other_copy"),
        ({"group_frequency": 0.06}, "not_met", "frequent_in_one_group"),
        ({"alleles": 700_000}, "met", "rare_enough"),
        ({"alleles": 699_999}, "cannot_tell", "low_allele_number"),
        ({"alleles": None}, "cannot_tell", "no_group_with_a_frequency"),
        ({"homozygotes": None}, "cannot_tell", "no_group_with_a_frequency"),
        ({"frequency": None}, "cannot_tell", "no_group_with_a_frequency"),
    ],
)
def test_pm2_found(changes: dict[str, object], state: str, reason: str) -> None:
    """A change of gnomAD is rare enough at one tenth of the limit of the disease."""
    found = frequency.pm2(BOOK, _with(changes), GENE)
    assert (found.state, found.reason) == (state, reason)
    assert found.strength == ("moderate" if state == "met" else None)


def test_pm2_absent() -> None:
    """Absent counts only when gnomAD read the place and the inheritance is known."""
    found = frequency.pm2(BOOK, ABSENT, PLAIN)
    assert (found.state, found.strength) == ("met", "moderate")
    assert found.reason == "absent_from_gnomad"
    found = frequency.pm2(BOOK, ABSENT, UNKNOWN)
    assert (found.state, found.reason) == ("cannot_tell", "inheritance_not_known")
    found = frequency.pm2(BOOK, RARE, PLAIN)
    assert found.state == "cannot_tell"
    assert found.reason == "found_and_no_frequency_of_the_disease"


def test_pm2_where_gnomad_reads_badly() -> None:
    """A long insertion and a place in a repeat give no PM2."""
    for length, state in ((29, "met"), (30, "cannot_tell")):
        longer = replace(ABSENT, change="chr1-100-A-A" + "C" * length)
        shorter = replace(ABSENT, change="chr1-100-A" + "C" * length + "-A")
        assert frequency.pm2(BOOK, longer, PLAIN).state == state
        assert frequency.pm2(BOOK, shorter, PLAIN).state == state
    for name in ("Simple_repeat", "Low_complexity", "Satellite"):
        at = replace(ABSENT, repeat_classes=frozenset({name, "SINE"}))
        # One other letter does not change the number of copies.
        assert frequency.pm2(BOOK, at, PLAIN).state == "met"
        for change in ("chr1-100-A-AC", "chr1-100-AC-A"):
            longer = replace(at, change=change)
            assert frequency.pm2(BOOK, longer, PLAIN).reason == "in_a_repeat"
    at = replace(ABSENT, change="chr1-100-A-AC", repeat_classes=frozenset({"SINE"}))
    assert frequency.pm2(BOOK, at, PLAIN).state == "met"


def test_no_frequency_is_not_rare() -> None:
    """A filtered site and a place that gnomAD did not read support no rule."""
    filtered = _with({"state": "filtered", "group_frequency": 0.9, "homozygotes": 99})
    for at, reason in (
        (filtered, "filtered_by_gnomad"),
        (NOT_READ, "low_allele_number"),
        (replace(NOT_READ, not_read_reason=None), "not_read_in_gnomad"),
    ):
        answers = [frequency.ba1(BOOK, at)]
        answers += [
            rule(BOOK, at, GENE)
            for rule in (frequency.bs1, frequency.bs2, frequency.pm2)
        ]
        assert [(x.state, x.reason) for x in answers] == [("cannot_tell", reason)] * 4
    with pytest.raises(ValueError, match="rare is not a state"):
        frequency.ba1(BOOK, _with({"state": "rare"}))


def test_absent_is_no_benign_rule() -> None:
    """A change that gnomAD does not have is not frequent."""
    answers = [frequency.ba1(BOOK, ABSENT), frequency.bs1(BOOK, ABSENT, GENE)]
    answers.append(frequency.bs2(BOOK, ABSENT, GENE))
    assert [answer.state for answer in answers] == ["not_met"] * 3


def test_exceptions() -> None:
    """The list of ClinGen has nine changes in seven genes."""
    assert len(BOOK.never_too_frequent) == 9
    genes = {"ACAD9", "ACADS", "BTD", "GJB2", "HFE", "MEFV", "PIBF1"}
    assert set(BOOK.never_too_frequent.values()) == genes


def test_disease_link() -> None:
    """ClinGen wins for its own disease, and GenCC adds the others."""
    refuted = Link("MONDO:1", "AD", "Refuted")
    again = Link("MONDO:1", "Autosomal dominant", "Definitive")
    other = Link("MONDO:2", "Autosomal recessive", "Strong")
    assert of_gene(BOOK, [refuted], [again]) == Disease(False, frozenset())
    found = of_gene(BOOK, [refuted], [again, other], LIMITS)
    assert found == Disease(True, frozenset({"recessive"}), LIMITS, sure=True)
    assert of_gene(BOOK, [], [again]).modes == {"dominant"}
    for weak in ("Limited", "Supportive", "Disputed"):
        assert not of_gene(BOOK, [Link("MONDO:1", "AD", weak)], []).proven
    for level in ("Moderate", "Strong", "Definitive"):
        linked = of_gene(BOOK, [Link("MONDO:1", "XL", level)], [])
        assert linked.modes == {"x_linked"}
        assert linked.sure == (level != "Moderate")
    unknown = of_gene(BOOK, [Link("MONDO:1", "UD", "Definitive")], [])
    assert unknown == Disease(True, frozenset(), sure=True)
