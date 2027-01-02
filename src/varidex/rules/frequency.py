# SPDX-License-Identifier: Apache-2.0
"""The rules of the frequency: BA1, BS1, BS2 and PM2. Each one is a pure function."""

from dataclasses import dataclass

from varidex.rules.answer import CANNOT_TELL, MET, NOT_MET, Answer, Evidence
from varidex.rules.disease import Disease
from varidex.rules.rulebook import ALONE, Rulebook

FOUND = "found"
FILTERED = "filtered"
ABSENT = "absent_and_read"
NOT_READ = "absent_not_read"
GNOMAD = "gnomad"


@dataclass(frozen=True)
class Frequency:
    """What gnomAD says about one changed form. An absent number is None.

    Attributes:
        change: The changed form, as `chrom-pos-ref-alt`.
        version: Version of gnomAD.
        state: `found`, `filtered`, `absent_and_read` or `absent_not_read`.
        not_read_reason: Why "absent" says nothing here.
        alleles: Number of copies that gnomAD read at the place.
        highest_alleles: Highest such number on the chromosome.
        frequency: Share of the changed form in all people.
        group_frequency: Share in the ancestry group where it is highest.
        group_alleles: Number of copies that gnomAD read in that group.
        lowest_frequency: The true share is above this one with 95 % certainty (faf95).
        homozygotes: People with two changed copies.
        hemizygotes: People with one X chromosome, and the change on it.
        repeat_classes: Classes of the repeats at the place.
    """

    change: str
    version: str
    state: str
    not_read_reason: str | None = None
    alleles: int | None = None
    highest_alleles: int | None = None
    frequency: float | None = None
    group_frequency: float | None = None
    group_alleles: int | None = None
    lowest_frequency: float | None = None
    homozygotes: int | None = None
    hemizygotes: int | None = None
    repeat_classes: frozenset[str] = frozenset()

    @property
    def length_change(self) -> int:
        """Give the number of letters that the change adds or takes away."""
        ref, alt = self.change.rsplit("-", 2)[1:]
        return abs(len(ref) - len(alt))

    def fact(self, name: str, value: object) -> Evidence:
        """Name one value of gnomAD as evidence."""
        return Evidence(GNOMAD, self.version, f"{name}={value}")


def _no_number(rule: str, at: Frequency) -> Answer | None:
    """Answer `cannot_tell` when gnomAD gives no frequency that we can use."""
    if at.state == FILTERED:
        reason = "filtered_by_gnomad"
    elif at.state == NOT_READ:
        reason = at.not_read_reason or "not_read_in_gnomad"
    elif at.state in {FOUND, ABSENT}:
        return None
    else:
        raise ValueError(f"{at.state} is not a state of the frequency")
    return Answer(rule, CANNOT_TELL, reason, evidence=(at.fact("state", at.state),))


def ba1(book: Rulebook, at: Frequency) -> Answer:
    """BA1: the change is frequent in one large ancestry group."""
    if at.change in book.never_too_frequent:
        fact = Evidence("ba1_exceptions", book.version, at.change)
        return Answer("BA1", NOT_MET, "exception_of_clingen", evidence=(fact,))
    unusable = _no_number("BA1", at)
    if unusable:
        return unusable
    if at.state == ABSENT:
        absent = (at.fact("state", at.state),)
        return Answer("BA1", NOT_MET, "absent_from_gnomad", evidence=absent)
    share, alleles = at.group_frequency, at.group_alleles
    above, enough = book.limits["ba1.frequency"], book.limits["ba1.alleles"]
    if share is None:
        # No large group has the change. Then the share of all people must be low too.
        share, alleles = at.frequency, at.alleles
        if share is None or above.holds(share):
            return Answer("BA1", CANNOT_TELL, "no_group_with_a_frequency")
    facts = (at.fact("frequency", share), at.fact("alleles", alleles))
    if alleles is None or not enough.holds(alleles):
        return Answer("BA1", CANNOT_TELL, "too_few_people", evidence=facts)
    if above.holds(share):
        return Answer("BA1", MET, "frequent_in_one_group", ALONE, facts)
    return Answer("BA1", NOT_MET, "not_frequent", evidence=facts)


def bs1(book: Rulebook, at: Frequency, disease: Disease) -> Answer:
    """BS1: the change is more frequent than the disease permits."""
    unusable = _no_number("BS1", at)
    if unusable:
        return unusable
    limits = disease.limits
    if limits is None or limits.highest_frequency is None:
        return Answer("BS1", CANNOT_TELL, "no_frequency_of_the_disease")
    highest = Evidence(limits.source, "", f"highest={limits.highest_frequency}")
    if at.state == ABSENT:
        facts = (at.fact("state", at.state), highest)
        return Answer("BS1", NOT_MET, "absent_from_gnomad", evidence=facts)
    if at.lowest_frequency is None:
        return Answer("BS1", CANNOT_TELL, "no_group_with_a_frequency")
    facts = (at.fact("faf95", at.lowest_frequency), highest)
    factor = at.lowest_frequency / limits.highest_frequency
    if book.limits["bs1.factor"].holds(factor):
        strength = book.rules["BS1"].strengths[0]
        return Answer("BS1", MET, "too_frequent_for_the_disease", strength, facts)
    return Answer("BS1", NOT_MET, "not_too_frequent", evidence=facts)


def _people(at: Frequency) -> int | None:
    """Count the people who have no copy without the change."""
    if at.homozygotes is None or at.hemizygotes is None:
        return None
    return at.homozygotes + at.hemizygotes


def bs2(book: Rulebook, at: Frequency, disease: Disease) -> Answer:
    """BS2: people of gnomAD have the change on each copy and should be ill."""
    unusable = _no_number("BS2", at)
    if unusable:
        return unusable
    limits = disease.limits
    if limits is None or limits.severe_in_children is None:
        return Answer("BS2", CANNOT_TELL, "start_of_the_disease_not_known")
    severe = Evidence(
        limits.source, "", f"severe_in_children={limits.severe_in_children}"
    )
    if not limits.severe_in_children:
        reason = "people_can_become_ill_later"
        return Answer("BS2", CANNOT_TELL, reason, evidence=(severe,))
    people = 0 if at.state == ABSENT else _people(at)
    if people is None:
        return Answer("BS2", CANNOT_TELL, "no_number_of_people", evidence=(severe,))
    facts = (at.fact("homozygotes_and_hemizygotes", people), severe)
    if book.limits["bs2.people"].holds(people):
        strength = book.rules["BS2"].strengths[0]
        return Answer("BS2", MET, "healthy_people_have_it", strength, facts)
    return Answer("BS2", NOT_MET, "too_few_people_have_it", evidence=facts)


def pm2(book: Rulebook, at: Frequency, disease: Disease) -> Answer:
    """PM2: the change is absent from gnomAD, or rare enough for the disease."""
    unusable = _no_number("PM2", at)
    if unusable:
        return unusable
    moderate = book.rules["PM2"].strengths[0]
    state = (at.fact("state", at.state),)
    if not disease.modes:
        return Answer("PM2", CANNOT_TELL, "inheritance_not_known", evidence=state)
    if not book.limits["pm2.length_change"].holds(at.length_change):
        return Answer("PM2", CANNOT_TELL, "long_insertion_or_deletion", evidence=state)
    if at.length_change and at.repeat_classes & book.copy_repeats:
        return Answer("PM2", CANNOT_TELL, "in_a_repeat", evidence=state)
    if at.state == ABSENT:
        return Answer("PM2", MET, "absent_from_gnomad", moderate, state)
    return _rare(book, at, disease, moderate)


def _rare(book: Rulebook, at: Frequency, disease: Disease, moderate: str) -> Answer:
    """Judge a change that gnomAD has: is it rare enough for the disease?"""
    share, people = at.frequency, _people(at)
    if not share or people is None or not at.alleles or not at.highest_alleles:
        return Answer("PM2", CANNOT_TELL, "no_group_with_a_frequency")
    share = max(share, at.group_frequency or share)
    facts = (
        at.fact("frequency", share),
        at.fact("homozygotes_and_hemizygotes", people),
    )
    if people or book.limits["ba1.frequency"].holds(share):
        reason = "people_with_no_other_copy" if people else "frequent_in_one_group"
        return Answer("PM2", NOT_MET, reason, evidence=facts)
    read = at.alleles / at.highest_alleles
    if not book.limits["pm2.share_of_alleles"].holds(read):
        return Answer("PM2", CANNOT_TELL, "low_allele_number", evidence=facts)
    limits = disease.limits
    if limits is None or limits.highest_frequency is None:
        reason = "found_and_no_frequency_of_the_disease"
        return Answer("PM2", CANNOT_TELL, reason, evidence=facts)
    highest = Evidence(limits.source, "", f"highest={limits.highest_frequency}")
    factor = limits.highest_frequency / share
    if book.limits["pm2.factor_below_bs1"].holds(factor):
        return Answer("PM2", MET, "rare_enough", moderate, (*facts, highest))
    return Answer("PM2", NOT_MET, "not_rare_enough", evidence=(*facts, highest))
