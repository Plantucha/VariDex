# SPDX-License-Identifier: Apache-2.0
"""The complete answers of the rules that read gnomAD: each fact with its source."""

from dataclasses import replace

import pytest
from full_answer import full

from varidex.rules import frequency, rulebook
from varidex.rules.disease import Disease, GeneLimits
from varidex.rules.frequency import Frequency

BOOK = rulebook.load()
# Made-up limits of a made-up gene.
SEVERE = Disease(True, frozenset({"recessive"}), GeneLimits("book", 0.002, True))
LATER = Disease(True, frozenset({"recessive"}), GeneLimits("book", 0.002, False))
NO_LIMITS = Disease(True, frozenset({"recessive"}))
NO_MODE = Disease(True, frozenset())
AT = Frequency(
    change="chr1-100-A-G",
    version="4.1",
    state="found",
    alleles=900,
    highest_alleles=1000,
    frequency=0.0005,
    group_frequency=0.01,
    group_alleles=3000,
    lowest_frequency=0.0003,
    homozygotes=3,
    hemizygotes=4,
)
ABSENT = replace(AT, state="absent_and_read")
FILTERED = replace(AT, state="filtered")
NOT_READ = Frequency("chr1-100-A-G", "4.1", "absent_not_read")
LOW = replace(NOT_READ, not_read_reason="low_allele_number")
HIGHEST = "\nbook : highest=0.002"
CHILD = "\nbook : severe_in_children=True"


def test_no_number() -> None:
    """Each of the four rules names the state when gnomAD gives no number."""
    for rule, answers in {
        "BA1": [frequency.ba1(BOOK, at) for at in (FILTERED, NOT_READ, LOW)],
        "BS1": [frequency.bs1(BOOK, at, SEVERE) for at in (FILTERED, NOT_READ, LOW)],
        "BS2": [frequency.bs2(BOOK, at, SEVERE) for at in (FILTERED, NOT_READ, LOW)],
        "PM2": [frequency.pm2(BOOK, at, SEVERE) for at in (FILTERED, NOT_READ, LOW)],
    }.items():
        assert [full(answer) for answer in answers] == [
            f"{rule} cannot_tell filtered_by_gnomad -\ngnomad 4.1: state=filtered",
            (
                f"{rule} cannot_tell not_read_in_gnomad -"
                "\ngnomad 4.1: state=absent_not_read"
            ),
            (
                f"{rule} cannot_tell low_allele_number -"
                "\ngnomad 4.1: state=absent_not_read"
            ),
        ]
    with pytest.raises(ValueError, match=r"^lost is not a state of the frequency$"):
        frequency.ba1(BOOK, replace(AT, state="lost"))


@pytest.mark.parametrize(
    ("at", "expected"),
    [
        (
            replace(AT, change="chr6-26092913-G-A"),
            (
                "BA1 not_met exception_of_clingen -"
                "\nba1_exceptions ACGS 2024 v1.2, file 1: chr6-26092913-G-A"
            ),
        ),
        (
            ABSENT,
            "BA1 not_met absent_from_gnomad -\ngnomad 4.1: state=absent_and_read",
        ),
        (
            replace(AT, group_frequency=None, frequency=0.06),
            "BA1 cannot_tell no_group_with_a_frequency -",
        ),
        (
            # The edge itself is not above the limit.
            replace(AT, group_frequency=None, frequency=0.05, alleles=2000),
            (
                "BA1 not_met not_frequent -"
                "\ngnomad 4.1: frequency=0.05\ngnomad 4.1: alleles=2000"
            ),
        ),
        (
            replace(AT, group_alleles=None),
            (
                "BA1 cannot_tell too_few_people -"
                "\ngnomad 4.1: frequency=0.01\ngnomad 4.1: alleles=None"
            ),
        ),
        (
            AT,
            (
                "BA1 not_met not_frequent -"
                "\ngnomad 4.1: frequency=0.01\ngnomad 4.1: alleles=3000"
            ),
        ),
        (
            replace(AT, group_frequency=0.3),
            (
                "BA1 met frequent_in_one_group alone"
                "\ngnomad 4.1: frequency=0.3\ngnomad 4.1: alleles=3000"
            ),
        ),
    ],
)
def test_ba1(at: Frequency, expected: str) -> None:
    """BA1 names the frequency and the people that it read."""
    assert full(frequency.ba1(BOOK, at)) == expected


@pytest.mark.parametrize(
    ("at", "disease", "expected"),
    [
        (AT, NO_LIMITS, "BS1 cannot_tell no_frequency_of_the_disease -"),
        (
            ABSENT,
            SEVERE,
            (
                "BS1 not_met absent_from_gnomad -"
                f"\ngnomad 4.1: state=absent_and_read{HIGHEST}"
            ),
        ),
        (
            replace(AT, lowest_frequency=None),
            SEVERE,
            "BS1 cannot_tell no_group_with_a_frequency -",
        ),
        (
            AT,
            SEVERE,
            f"BS1 not_met not_too_frequent -\ngnomad 4.1: faf95=0.0003{HIGHEST}",
        ),
        (
            replace(AT, lowest_frequency=0.003),
            SEVERE,
            (
                "BS1 met too_frequent_for_the_disease strong"
                f"\ngnomad 4.1: faf95=0.003{HIGHEST}"
            ),
        ),
    ],
)
def test_bs1(at: Frequency, disease: Disease, expected: str) -> None:
    """BS1 names the frequency and the highest one of the disease."""
    assert full(frequency.bs1(BOOK, at, disease)) == expected


@pytest.mark.parametrize(
    ("at", "disease", "expected"),
    [
        (AT, NO_LIMITS, "BS2 cannot_tell start_of_the_disease_not_known -"),
        (
            AT,
            LATER,
            (
                "BS2 cannot_tell people_can_become_ill_later -"
                "\nbook : severe_in_children=False"
            ),
        ),
        (
            replace(AT, homozygotes=None),
            SEVERE,
            f"BS2 cannot_tell no_number_of_people -{CHILD}",
        ),
        (
            replace(AT, hemizygotes=None),
            SEVERE,
            f"BS2 cannot_tell no_number_of_people -{CHILD}",
        ),
        (
            AT,
            SEVERE,
            (
                "BS2 met healthy_people_have_it strong"
                f"\ngnomad 4.1: homozygotes_and_hemizygotes=7{CHILD}"
            ),
        ),
        (
            ABSENT,
            SEVERE,
            (
                "BS2 not_met too_few_people_have_it -"
                f"\ngnomad 4.1: homozygotes_and_hemizygotes=0{CHILD}"
            ),
        ),
    ],
)
def test_bs2(at: Frequency, disease: Disease, expected: str) -> None:
    """BS2 names the people and what the source says about the disease."""
    assert full(frequency.bs2(BOOK, at, disease)) == expected


FOUND = "\ngnomad 4.1: state=found"
NOBODY = replace(AT, homozygotes=0, hemizygotes=0)


def _share(frequency_: float, people: int = 0) -> str:
    return (
        f"\ngnomad 4.1: frequency={frequency_}"
        f"\ngnomad 4.1: homozygotes_and_hemizygotes={people}"
    )


@pytest.mark.parametrize(
    ("at", "disease", "expected"),
    [
        (AT, NO_MODE, f"PM2 cannot_tell inheritance_not_known -{FOUND}"),
        (
            replace(AT, change=f"chr1-100-A-{'A' * 31}"),
            SEVERE,
            f"PM2 cannot_tell long_insertion_or_deletion -{FOUND}",
        ),
        (
            replace(
                AT, change="chr1-100-A-AT", repeat_classes=frozenset({"Satellite"})
            ),
            SEVERE,
            f"PM2 cannot_tell in_a_repeat -{FOUND}",
        ),
        (
            # A repeat stops PM2 only for a change of length.
            replace(ABSENT, repeat_classes=frozenset({"Satellite"})),
            SEVERE,
            "PM2 met absent_from_gnomad moderate\ngnomad 4.1: state=absent_and_read",
        ),
        (AT, SEVERE, f"PM2 not_met people_with_no_other_copy -{_share(0.01, 7)}"),
        (
            replace(NOBODY, group_frequency=0.06),
            SEVERE,
            f"PM2 not_met frequent_in_one_group -{_share(0.06)}",
        ),
        (
            replace(NOBODY, alleles=499),
            SEVERE,
            f"PM2 cannot_tell low_allele_number -{_share(0.01)}",
        ),
        (
            NOBODY,
            NO_LIMITS,
            (
                "PM2 cannot_tell found_and_no_frequency_of_the_disease -"
                f"{_share(0.01)}"
            ),
        ),
        (
            # The share of all people counts when no group has one.
            replace(NOBODY, group_frequency=None),
            SEVERE,
            f"PM2 not_met not_rare_enough -{_share(0.0005)}{HIGHEST}",
        ),
        (
            replace(NOBODY, frequency=0.0001, group_frequency=0.0002),
            SEVERE,
            f"PM2 met rare_enough moderate{_share(0.0002)}{HIGHEST}",
        ),
    ],
)
def test_pm2(at: Frequency, disease: Disease, expected: str) -> None:
    """PM2 names the largest share, the people and the limit of the disease."""
    assert full(frequency.pm2(BOOK, at, disease)) == expected


@pytest.mark.parametrize(
    "gone",
    [
        {"frequency": None},
        {"frequency": 0.0},
        {"homozygotes": None},
        {"hemizygotes": None},
        {"alleles": None},
        {"highest_alleles": None},
    ],
)
def test_pm2_without_a_number(gone: dict[str, object]) -> None:
    """PM2 cannot tell when one of its numbers is absent."""
    at = replace(NOBODY, **gone)  # type: ignore[arg-type]
    found = full(frequency.pm2(BOOK, at, SEVERE))
    assert found == "PM2 cannot_tell no_group_with_a_frequency -"
