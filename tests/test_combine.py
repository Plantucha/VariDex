# SPDX-License-Identifier: Apache-2.0
"""The points: the class comes last, and each rule counts at most one time."""

import pytest

from varidex.rules import combine, rulebook
from varidex.rules.answer import Answer, Evidence

BOOK = rulebook.load()
LINKED = combine.Gene(disease_link=True)
DOMINANT = combine.Gene(disease_link=True, dominant_high_penetrance=True)


def answers(met: str, source: str = "") -> list[Answer]:
    """Answer all rules. `met` names the rules that are met, such as `PM2:moderate`.

    A rule with no strength gets the first strength of the file.
    """
    words = [word.partition(":") for word in met.split()]
    wanted = {name: strength for name, _, strength in words}
    found = combine.no_answer(BOOK)
    for name, rule in BOOK.rules.items():
        if rule.use != "computed":
            continue
        if name in wanted:
            fact = Evidence(source or name, "1", "value")
            strength = wanted[name] or rule.strengths[0]
            found.append(Answer(name, "met", "test", strength, (fact,)))
        else:
            found.append(Answer(name, "not_met", "test"))
    return found


def verdict(met: str, gene: combine.Gene = LINKED, source: str = "") -> combine.Verdict:
    """Give the class of a change with these rules."""
    return combine.combine(BOOK, answers(met, source), gene)


@pytest.mark.parametrize(
    ("met", "points", "name", "reason"),
    [
        ("", 0, "uncertain", "no_rule_is_met"),
        ("PVS1 PM2", 10, "pathogenic", "sum_of_points"),
        ("PVS1 PM2:supporting", 9, "likely_pathogenic", "sum_of_points"),
        ("PVS1:strong PM2", 6, "likely_pathogenic", "sum_of_points"),
        ("PS1 PP3", 5, "uncertain", "sum_of_points"),
        ("PVS1", 8, "uncertain", "no_second_rule_that_agrees"),
        ("PVS1 BP4", 7, "uncertain", "no_second_rule_that_agrees"),
        ("BP4", -1, "uncertain", "no_second_rule_that_agrees"),
        ("BP4 BP7", -2, "likely_benign", "sum_of_points"),
        ("BS1 BP4", -5, "likely_benign", "sum_of_points"),
        ("BS1 BP4 BP7", -6, "benign", "sum_of_points"),
        ("BS1 BS2", -8, "benign", "sum_of_points"),
        ("BS1 PP3", -3, "uncertain", "no_second_rule_that_agrees"),
        ("BA1", 0, "benign", "one_rule_that_stands_alone"),
        ("BA1 BP4", -1, "benign", "one_rule_that_stands_alone"),
        ("BA1 BS2 PVS1", 4, "benign", "one_rule_that_stands_alone"),
        ("PVS1 BS1", 4, "uncertain", "conflicting_evidence"),
    ],
)
def test_classes(met: str, points: int, name: str, reason: str) -> None:
    """Each class, with the two rules that it needs."""
    found = verdict(met)
    assert (found.points, found.name, found.reason) == (points, name, reason)
    assert (found.version, found.checksum) == (BOOK.version, BOOK.checksum)


def test_strong_frequency_alone() -> None:
    """BS1 stands alone only for a dominant disease with high penetrance."""
    assert verdict("BS1").name == "uncertain"
    unknown = combine.Gene(disease_link=True, dominant_high_penetrance=None)
    assert verdict("BS1", unknown).name == "uncertain"
    alone = verdict("BS1", DOMINANT)
    assert (alone.name, alone.reason) == (
        "likely_benign",
        "one_rule_that_stands_alone",
    )
    assert verdict("BS1 BP4 BP7", DOMINANT).name == "benign"
    assert verdict("BS1 PP3", DOMINANT).name == "uncertain"


@pytest.mark.parametrize(
    ("met", "source", "dropped", "points"),
    [
        (
            "PVS1 PM1 PM2 PM4 PP2 PP3",
            "",
            dict.fromkeys(("PM1", "PM4", "PP2", "PP3"), "not_together_with_PVS1"),
            10,
        ),
        ("PS1 PM4", "", {"PM4": "not_together_with_PS1"}, 4),
        ("PM1 PM5", "list", {"PM1": "same_evidence_as_PM5"}, 2),
        ("PM1 PP2", "list", {"PM1": "same_evidence_as_PP2"}, 1),
        ("PM1 PM5", "", {}, 4),
        ("PP2 BS1", "", {"PP2": "not_together_with_BS1"}, -4),
        ("BA1 BS1", "", {"BS1": "not_together_with_BA1"}, 0),
        ("PP2 BA1", "", {"PP2": "not_together_with_BA1"}, 0),
        ("PM2 BP4 BP7", "", {"PM2": "the_other_rules_say_benign"}, -2),
        ("PM2 BP4", "", {}, 1),
        ("PM2 PP3 BP4 BP7", "", {}, 1),
        ("PM2 BP3 BP4 BP7", "", {}, -1),
    ],
)
def test_excluded(met: str, source: str, dropped: dict[str, str], points: int) -> None:
    """The answer names a rule that does not count, and the sum leaves it out."""
    found = verdict(met, source=source)
    assert {row.rule: row.reason for row in found.dropped} == dropped
    assert found.points == points
    assert not set(dropped) & {*found.harmful, *found.harmless}


def test_rare_silent_change_stays_harmless() -> None:
    """PM2 does not move a likely harmless change to uncertain."""
    assert verdict("PM2 BP4 BP7").name == "likely_benign"


def test_the_rest_reads_the_gene() -> None:
    """In a dominant gene, BS1 alone says likely benign. PM2 then leaves the sum."""
    found = verdict("PM2 BS1", DOMINANT)
    assert (found.name, found.points) == ("likely_benign", -4)
    assert [(row.rule, row.reason) for row in found.dropped] == [
        ("PM2", "the_other_rules_say_benign")
    ]
    assert verdict("PM2 BS1").name == "uncertain"


def test_conflicts() -> None:
    """Two strong sides, or a frequency against ClinVar, are shown and not hidden."""
    found = verdict("PVS1 PS1 PM2 BS1")
    assert (found.points, found.name) == (10, "uncertain")
    assert found.reason == "conflicting_evidence"
    assert (found.harmful, found.harmless) == (("PVS1", "PS1", "PM2"), ("BS1",))
    clinvar = combine.Gene(disease_link=True, clinvar_harmful=True)
    found = verdict("BA1 BP4", clinvar)
    assert found.name == "uncertain"
    assert found.reason == "conflict_of_frequency_and_clinvar"
    assert verdict("BP4 BP7", clinvar).name == "likely_benign"
    assert verdict("", clinvar).name == "uncertain"


@pytest.mark.parametrize("met", ["PVS1 PM2", "BA1", ""])
def test_gene_without_a_disease(met: str) -> None:
    """A gene with no proven disease gets no class. The points stay in view."""
    found = verdict(met, combine.Gene(disease_link=False))
    assert found.name == "no_class"
    assert found.reason == "gene_without_a_proven_disease_link"


def test_the_class_comes_last() -> None:
    """The class counts 26 answers. With one answer less there is no class."""
    full = answers("PVS1 PM2")
    assert combine.combine(BOOK, full, LINKED).answered == 26
    for place, answer in enumerate(full):
        rest = full[:place] + full[place + 1 :]
        with pytest.raises(combine.CombineError, match=f"no answer: .'{answer.rule}'"):
            combine.combine(BOOK, rest, LINKED)


def test_wrong_answers() -> None:
    """The sum refuses two answers, a rule with no use and a wrong strength."""
    full = answers("")
    with pytest.raises(combine.CombineError, match="answered two times"):
        combine.combine(BOOK, [*full, full[0]], LINKED)
    fact = (Evidence("clinvar", "1", "value"),)
    copied = Answer("PP5", "met", "clinvar", "supporting", fact)
    with pytest.raises(combine.CombineError, match=r"not expected: .'PP5'"):
        combine.combine(BOOK, [*full, copied], LINKED)
    with pytest.raises(combine.CombineError, match="PP3 cannot be strong"):
        verdict("PP3:strong")


def test_no_answer_from_one_genome() -> None:
    """A rule that needs other data says which data, and it can never be met."""
    found = {answer.rule: answer.reason for answer in combine.no_answer(BOOK)}
    assert len(found) == 11
    assert found["PS2"] == "needs_family_data"
    assert found["PS3"] == "needs_laboratory_test"
    full = [a for a in answers("PM2") if a.rule != "PS3"]
    fact = (Evidence("revel", "1", "0.9"),)
    score = Answer("PS3", "met", "a_score_is_not_a_test", "strong", fact)
    for wrong in (score, Answer("PS3", "not_met", "test")):
        with pytest.raises(combine.CombineError, match="PS3: one genome cannot tell"):
            combine.combine(BOOK, [*full, wrong], LINKED)


def test_no_conflict_is_lost_by_the_order() -> None:
    """PP2 leaves because of BS1, so it cannot remove PM1 first."""
    found = verdict("BS1 PM1 PP2", DOMINANT, source="one list")
    assert {row.rule for row in found.dropped} == {"PP2"}
    assert (found.harmful, found.name) == (("PM1",), "uncertain")
    assert verdict("BS1 PM1 PP2", DOMINANT).name == "uncertain"


def test_mark_against_clinvar() -> None:
    """A harmless class beside a harmful record of ClinVar carries a mark."""
    clinvar = combine.Gene(disease_link=True, clinvar_harmful=True)
    for met in ("BS1 BS2", "BP4 BP7", "BA1"):
        assert verdict(met, clinvar).against_clinvar
        assert not verdict(met).against_clinvar
    assert verdict("BS1 BS2", clinvar).name == "benign"
    for met in ("PVS1 PM2", "", "BP4"):
        assert not verdict(met, clinvar).against_clinvar


@pytest.mark.parametrize(
    ("state", "reason", "strength", "error"),
    [
        ("perhaps", "x", None, "not a state"),
        ("met", "", "strong", "needs a reason"),
        ("met", "x", None, "only a rule that is met"),
        ("cannot_tell", "x", "strong", "only a rule that is met"),
        ("met", "x", "strong", "needs evidence"),
    ],
)
def test_wrong_answer(
    state: str, reason: str, strength: str | None, error: str
) -> None:
    """An answer cannot say two things."""
    with pytest.raises(ValueError, match=error):
        Answer("PM2", state, reason, strength)
