# SPDX-License-Identifier: Apache-2.0
"""All rules together for one change. The faults of the old program stay away."""

from dataclasses import replace
from pathlib import Path

import pytest

from varidex.rules import criteria, gene_overrides, rulebook
from varidex.rules import transcript as model
from varidex.rules.answer import Answer, Evidence, Versions
from varidex.rules.criteria import Case, Gene
from varidex.rules.disease import MODES, Link, of_gene, proven_links
from varidex.rules.frequency import Frequency
from varidex.rules.known import Judged, Other
from varidex.rules.rulebook import RulesError
from varidex.rules.transcript import Loss, Transcript

BOOK = rulebook.load()
LINK = Link("MONDO:1", "AD", "Definitive", "made-up condition", "clingen")
OTHER = Loss(model.MISSENSE, amino_acids=((5, "A", "G"),))
THIRD = Loss(model.MISSENSE, amino_acids=((5, "A", "V"),))
TESTED = Judged("chr1-40-A-G", "G1", frozenset({7}), (OTHER,), 0.8, 0.0)
# State, and the numbers of a common change.
ABSENT = Frequency("chr1-40-A-G", "gnomad 4.1", "absent_and_read")
COMMON = replace(
    ABSENT,
    state="found",
    alleles=1_000_000,
    highest_alleles=1_000_000,
    frequency=0.2,
    group_frequency=0.4,
    group_alleles=100_000,
    lowest_frequency=0.1,
    homozygotes=9,
    hemizygotes=0,
)
RECORDS = [
    Other("chr1-40-A-C", 8, frozenset({"Pathogenic"}), 2, (OTHER,), 0.7, 0.0),
    Other("chr1-41-A-C", 9, frozenset({"Pathogenic"}), 2, (THIRD,), 0.7, 0.0),
    *(
        Other(
            f"chr1-{place}-A-T",
            place,
            frozenset({"Pathogenic"}),
            2,
            (Loss(model.STOP_GAINED, decays=True),),
            None,
            None,
        )
        for place in range(31, 50)
    ),
]


def gene(*records: Other, name: str = "G1", links: tuple[Link, ...] = (LINK,)) -> Gene:
    """Give a gene with one proven disease."""
    return Gene(
        name=name,
        model=Transcript("T1", True, ((1, 20), (31, 50), (61, 80)), 11, 70),
        disease=of_gene(BOOK, links, (), None),
        versions=Versions("2027-01-01", "gnomad 4.1", "1.3"),
        tables="made up",
        constraint=Evidence("gnomad_constraint", "4.1.1", "1.0"),
        clinical_start=False,
        other_starts=0,
        others=lambda: records,
    )


def by_rule(found: list[Answer]) -> dict[str, tuple[str, str]]:
    """Give the state and the reason of each rule."""
    return {answer.rule: (answer.state, answer.reason) for answer in found}


def test_each_rule_answers() -> None:
    """Each computed rule answers one time, before the class exists."""
    computed = {name for name, rule in BOOK.rules.items() if rule.use == "computed"}
    found, verdict = criteria.judge(BOOK, Case(TESTED, ABSENT), gene(*RECORDS))
    assert sorted(answer.rule for answer in found) == sorted(computed)
    states = by_rule(found)
    met = {rule for rule, (state, _) in states.items() if state == "met"}
    assert met == {"PS1", "PM2", "PM5", "PP3"}
    assert set(verdict.harmful) | {drop.rule for drop in verdict.dropped} == met


KINDS = sorted(
    {
        model.SYNONYMOUS,
        model.INTRON,
        model.UTR,
        model.OUTSIDE,
        model.NOT_CLEAR,
        model.IN_FRAME,
    }
)


@pytest.mark.parametrize("kind", KINDS)
def test_a_kind_that_does_not_read_clinvar(
    kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No rule changes its answer when the program does read the records."""
    after, before = (20, 40) if kind == model.INTRON else (None, None)
    loss = Loss(kind, "why", length_change=1, after_exon=after, before_exon=before)
    tested = replace(TESTED, losses=(loss,))
    case = Case(tested, ABSENT, 1.0, 1.0)
    saved = criteria.answers(BOOK, case, gene(*RECORDS))
    monkeypatch.setattr(criteria, "READS_CLINVAR", frozenset({kind}))
    found = criteria.answers(BOOK, case, gene(*RECORDS))
    assert by_rule(saved) == by_rule(found)


def test_a_kind_that_reads_clinvar() -> None:
    """The other kinds and the unread ones are all kinds that exist."""
    all_kinds = {
        getattr(model, name)
        for name in (
            *("STOP_GAINED", "FRAMESHIFT", "SPLICE", "START_LOST", "STOP_LOST"),
            *("IN_FRAME", "MISSENSE", "SYNONYMOUS", "INTRON", "UTR", "OUTSIDE"),
            "NOT_CLEAR",
        )
    }
    assert all_kinds - criteria.READS_CLINVAR == set(KINDS)


@pytest.mark.parametrize("name", ["PKD1", "DSG2"])
def test_the_name_of_the_gene_arrives(name: str) -> None:
    """PP3, BP4 and PM5 do not use REVEL in two genes."""
    case = Case(TESTED, ABSENT)
    usual = by_rule(criteria.answers(BOOK, case, gene(*RECORDS)))
    tested = replace(case, tested=replace(TESTED, gene=name))
    found = by_rule(criteria.answers(BOOK, tested, gene(*RECORDS, name=name)))
    assert (usual["PP3"][0], usual["PM5"][0]) == ("met", "met")
    assert (found["PP3"][0], found["PM5"][0]) == ("cannot_tell", "cannot_tell")


def test_common_change() -> None:
    """BA1 alone is benign. Beside a harmful ClinVar record nobody can say."""
    silent = replace(TESTED, losses=(Loss(model.SYNONYMOUS),), spliceai=None)
    case = Case(silent, COMMON)
    _, alone = criteria.judge(BOOK, case, gene())
    assert (alone.name, alone.harmless) == ("benign", ("BA1",))
    _, both = criteria.judge(BOOK, replace(case, clinvar_harmful=True), gene())
    assert (both.name, both.reason) == (
        "uncertain",
        "conflict_of_frequency_and_clinvar",
    )


def test_no_frequency_is_not_rare() -> None:
    """A place that gnomAD did not read supports no rule."""
    unread = replace(ABSENT, state="absent_not_read", not_read_reason="low_coverage")
    found = by_rule(criteria.answers(BOOK, Case(TESTED, unread), gene()))
    assert {found[rule][0] for rule in ("PM2", "BA1", "BS1", "BS2")} == {"cannot_tell"}


def test_a_score_is_no_laboratory_result() -> None:
    """The highest scores give one supporting rule, and never PS3."""
    tested = replace(TESTED, revel=1.0, spliceai=1.0)
    found, verdict = criteria.judge(BOOK, Case(tested, ABSENT), gene())
    strengths = {answer.rule: answer.strength for answer in found if answer.strength}
    assert strengths == {"PM2": "moderate", "PP3": "supporting"}
    assert "PS3" not in verdict.harmful


def test_gene_with_no_proven_disease() -> None:
    """It gets no class, however harmful the change looks."""
    links = (replace(LINK, classification="Limited"),)
    _, verdict = criteria.judge(BOOK, Case(TESTED, ABSENT), gene(*RECORDS, links=links))
    assert verdict.name == "no_class"


@pytest.mark.parametrize(
    ("word", "mode"),
    [
        ("AD", "dominant"),
        ("Autosomal dominant", "dominant"),
        ("AR", "recessive"),
        ("Autosomal recessive", "recessive"),
        ("SD", "semidominant"),
        ("Semidominant", "semidominant"),
        ("XL", "x_linked"),
        ("X-linked", "x_linked"),
        ("X-linked recessive", "x_linked"),
    ],
)
def test_each_word_for_an_inheritance(word: str, mode: str) -> None:
    """ClinGen and GenCC write the same inheritance in other words."""
    assert MODES[word] == mode
    assert len(MODES) == 9


def test_proven_links() -> None:
    """ClinGen wins for its disease. The name and the source stay."""
    same = replace(LINK, source="gencc")
    other = replace(same, disease_id="MONDO:2")
    weak = replace(LINK, classification="Limited")
    assert proven_links(BOOK, [LINK], [same, other]) == [LINK, other]
    assert proven_links(BOOK, [weak], [same, other]) == [other]


def test_file_of_a_gene(tmp_path: Path) -> None:
    """A gene file gives its facts and names the source."""
    file = tmp_path / "G1.toml"
    file.write_text('source = "made up"\ndominant_high_penetrance = true\n')
    found = gene_overrides.load(tmp_path)
    assert found.limits["G1"].dominant_high_penetrance is True
    assert found.limits["G1"].highest_frequency is None
    assert file in gene_overrides.files(tmp_path)
    for text in ('source = "x"\nhigh = 1\n', "severe_in_children = true\n"):
        file.write_text(text)
        with pytest.raises(RulesError, match=r"G1\.toml"):
            gene_overrides.load(tmp_path)


def test_list_of_special_rules() -> None:
    """The list names genes of the public Evidence Repository."""
    found = gene_overrides.load()
    assert {"PTEN", "TP53"} <= found.special
    assert not found.limits
    assert gene_overrides.GENES_FOLDER.name == "genes"
