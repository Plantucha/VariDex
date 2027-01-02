# SPDX-License-Identifier: Apache-2.0
"""The rules file: each limit has a page, and the file cannot say two things."""

import re
import tomllib
from collections import Counter
from dataclasses import astuple
from pathlib import Path

import pytest

import guideline_check
from varidex.rules import rulebook

BOOK = rulebook.load()


def test_points_and_classes() -> None:
    """The points and the classes are those of the guideline, at each edge."""
    assert BOOK.points("PVS1", "very_strong") == 8
    assert BOOK.points("PS1", "strong") == 4
    assert BOOK.points("PM2", "moderate") == 2
    assert BOOK.points("PP3", "supporting") == 1
    assert BOOK.points("BS1", "strong") == -4
    assert BOOK.points("BP4", "supporting") == -1
    assert BOOK.points("BA1", "alone") == 0
    edges = {10: "pathogenic", 9: "likely_pathogenic", 6: "likely_pathogenic"}
    edges |= {5: "uncertain", 0: "uncertain", -1: "likely_benign"}
    edges |= {-5: "likely_benign", -6: "benign"}
    assert {total: BOOK.class_of(total) for total in edges} == edges


def test_all_rules() -> None:
    """The 28 rules are there: 15 computed, 11 with no answer and 2 not used."""
    uses: dict[str, set[str]] = {}
    for rule in BOOK.rules.values():
        uses.setdefault(rule.use, set()).add(rule.name)
    assert uses["not_used"] == {"PP5", "BP6"}
    no_answer = {"PS2", "PS3", "PS4", "PM3", "PM6", "PP1", "PP4"}
    assert uses["cannot_tell"] == no_answer | {"BS3", "BS4", "BP2", "BP5"}
    assert len(uses["computed"]) == 15
    assert len(BOOK.rules) == 28


@pytest.mark.parametrize(
    ("name", "inside", "outside"),
    [
        ("pvs1.nmd_escape_bases", 50, 51),
        ("pvs1.start_bases", 100, 101),
        ("pvs1.protein_share", 0.101, 0.1),
        ("pvs1.plus_2_t_to_c_spliceai", 0.8, 0.79),
        ("pvs1.null_changes", 3, 2),
        ("pvs1.null_share", 0.101, 0.1),
        ("pvs1.null_exons", 2, 1),
        ("pvs1.null_changes_lower", 2, 1),
        ("pm4.single_amino_acid", 1, 2),
        ("pm4.phylop", 0.1, 0.09),
        ("bs1.factor", 1.01, 1),
        ("pm2.factor_below_bs1", 10, 9.9),
        ("pp2.missense_z", 3.09, 3.08),
        ("pp2.missense_changes", 3, 2),
        ("pp2.missense_share", 0.101, 0.1),
        ("bp1.changes", 10, 9),
        ("bp1.null_share", 0.9, 0.89),
        ("bp4.exon_edge", 3, 4),
        ("pp3.revel", 0.7, 0.699),
        ("pp3.spliceai", 0.21, 0.2),
        ("ba1.frequency", 0.0501, 0.05),
        ("ba1.alleles", 2000, 1999),
        ("pm2.share_of_alleles", 0.5, 0.49),
        ("pm2.length_change", 29, 30),
        ("bs2.people", 2, 1),
        ("bp4.revel", 0.399, 0.4),
        ("bp4.spliceai", 0.09, 0.1),
        ("bp7.phylop", 0.09, 0.1),
        ("bp7.after_exon", 7, 6),
        ("bp7.before_exon", 21, 20),
        ("clinvar.stars", 2, 1),
    ],
)
def test_exact_limits(name: str, inside: float, outside: float) -> None:
    """Each limit holds on its own side and not on the other."""
    assert BOOK.limits[name].holds(inside)
    assert not BOOK.limits[name].holds(outside)


def test_no_limit_without_a_test() -> None:
    """A new limit needs a case in the test above."""
    marks = test_exact_limits.pytestmark  # type: ignore[attr-defined]
    assert {case[0] for case in marks[0].args[1]} == set(BOOK.limits)


@pytest.mark.parametrize(
    ("old", "new", "error"),
    [
        ('id = "PS2"', 'id = "PS1"', "PS1: the rule stands there two times"),
        ('use = "not_used"', 'use = "perhaps"', "perhaps is not a use"),
        ('id = "pp3.revel"', 'id = "pp3.spliceai"', "the limit stands there two"),
        ('is = ">="', 'is = "=="', "== is not a sign"),
        ("uncertain = 0", "uncertain = 6", r"^the sums of the classes do not go down$"),
        ('strengths = ["strong"]', 'strengths = ["very_strong"]', "no points for"),
        ('keep = ["PS1"]', 'keep = ["PS9"]', "no such rule"),
        ('when = "always"', 'when = "often"', "often is not a condition"),
        ('class = "likely_benign"', 'class = "likely_good"', "is not a class"),
        ('strength = "strong"', 'strength = "strnog"', "BS1 cannot be strnog"),
        ('needs = "dom', 'needs = "to', "is not a fact of the gene"),
        ("{ very_strong", "{ very_strnog", "wrong strengths for harmful"),
        ("{ strong = -4", "{ strnog = -4", "wrong strengths for harmless"),
        ('drop = ["PM2"]', 'drop = ["PP2"]', r"^\['PP2'\] must leave first$"),
        ('choice = "', 'page = 1\nchoice = "', "give one of page, source and choice"),
        ("page = 7\n", "", "give one of page, source and choice"),
    ],
)
def test_wrong_file(tmp_path: Path, old: str, new: str, error: str) -> None:
    """The rulebook refuses a file that says two things."""
    text = rulebook.RULES_FILE.read_text(encoding="utf-8")
    assert old in text
    path = tmp_path / "rules.toml"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    with pytest.raises(rulebook.RulesError, match=error):
        rulebook.load(path)


def test_checksum(tmp_path: Path) -> None:
    """One changed letter gives another checksum."""
    path = tmp_path / "rules.toml"
    path.write_bytes(rulebook.RULES_FILE.read_bytes() + b"\n")
    assert rulebook.load(path).checksum != BOOK.checksum
    assert BOOK.version == "ACGS 2024 v1.2, file 1"


def test_each_origin_is_read() -> None:
    """The check of the quotes reads `origins`, so no row of the file can be absent."""
    found = tomllib.loads(rulebook.RULES_FILE.read_text(encoding="utf-8"))
    heads = [value for value in found.values() if isinstance(value, dict)]
    lists = [value for value in found.values() if isinstance(value, list)]
    rows = [*heads, *(row for value in lists for row in value)]
    wanted = Counter(
        (
            row.get("page"),
            row.get("quote", ""),
            row.get("source", ""),
            row.get("choice", ""),
        )
        for row in rows
    )
    assert Counter(astuple(origin) for origin in BOOK.origins) == wanted
    assert {bool(origin.source) for origin in BOOK.origins} == {True, False}
    assert any(origin.choice for origin in BOOK.origins)
    for rule in BOOK.rules.values():
        assert bool(rule.why) == (rule.use != rulebook.COMPUTED)


@pytest.mark.parametrize(
    ("mark", "name"),
    [
        ('id = "PVS1"', "PVS1"),
        ('id = "pvs1.nmd_escape_bases"', "pvs1.nmd_escape_bases"),
        ("[[alone]]", "BA1"),
        ("[[exclude]]", "exclude"),
        ("[points]", "head"),
    ],
)
def test_error_names_the_row(tmp_path: Path, mark: str, name: str) -> None:
    """A person finds the row that has no origin."""
    text = rulebook.RULES_FILE.read_text(encoding="utf-8")
    row = text.index(mark)
    after = re.sub(r"(?m)^(page|source|choice) = .*\n", "", text[row:], count=1)
    path = tmp_path / "rules.toml"
    path.write_text(text[:row] + after, encoding="utf-8")
    with pytest.raises(rulebook.RulesError, match=f"^{re.escape(name)}: give one"):
        rulebook.load(path)


def _guideline(shift: int = 0) -> str:
    """Write a text that has each quote on its page, or some pages later."""
    text = dict.fromkeys(range(1, 60), "")
    for origin in BOOK.origins:
        if origin.page is not None:
            text[origin.page + shift] += origin.quote.replace(" ", "\n  ", 1) + "\n"
    foot = "Copyright © ACGS 2024 Page"
    return "".join(f"{words}{foot} {page}\n" for page, words in text.items())


def test_quotes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A quote on another page is red. So is a text with no pages."""
    path = tmp_path / "guideline.txt"
    path.write_text(_guideline(), encoding="utf-8")
    assert guideline_check.main([str(path)]) == 0
    assert "0 not on their page" in capsys.readouterr().out
    path.write_text(_guideline(1), encoding="utf-8")
    assert guideline_check.main([str(path)]) == 1
    assert "RED page 8, found on [9]" in capsys.readouterr().out
    path.write_text("no page", encoding="utf-8")
    assert guideline_check.main([str(path)]) == 1


def test_quotes_are_short() -> None:
    """The guideline has a copyright, so a quote has ten words at most."""
    quotes = [origin.quote for origin in BOOK.origins if origin.page is not None]
    assert len(quotes) > 50
    assert max(len(quote.split()) for quote in quotes) <= 10


def test_weak_revel() -> None:
    """Page 14 names two genes where REVEL works badly."""
    assert BOOK.weak_revel == {"PKD1", "DSG2"}
