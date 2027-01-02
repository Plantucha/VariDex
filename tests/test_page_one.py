# SPDX-License-Identifier: Apache-2.0
"""The view One change: the rules and their reasons, the scale, and the numbers."""

import ast
import re
from dataclasses import replace
from pathlib import Path

import duckdb
import pytest
from page_reader import Shown, only

from varidex import config, rules
from varidex.page import book as page_book
from varidex.page import html, one, one_sql, reasons, texts, views
from varidex.page.book import Book
from varidex.page.results import Row
from varidex.page.server import UnknownViewError
from varidex.rules import rulebook
from varidex.rules.disease import MODES
from varidex.run_folder import RunFolder, StepError

TEXTS = texts.load()
RULES = rulebook.load()
JUDGES = ("protein", "transcript", "frequency", "scores", "known")
PARTS = ("one_exon_is_lost", "the_rna_stays", "a_new_start_is_possible")
# Codes of these modules that are no reason: kinds of effects, states and names.
NO_REASON = {
    *PARTS,
    "very_strong",
    "in_frame",
    "not_clear",
    "start_lost",
    "stop_gained",
    "stop_lost",
    "absent_and_read",
    "absent_not_read",
    "homozygotes_and_hemizygotes",
}


AS_IT_IS = """
FROM read_parquet($files)
WHERE chrom = $chrom AND pos = $pos AND ref = $ref AND alt = $alt
"""


def codes(module: str) -> set[str]:
    """Collect each fixed code of a module of the rules."""
    source = Path(str(rules.__file__)).parent / f"{module}.py"
    return {
        node.value
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and re.fullmatch(r"[a-z0-9]+(_[a-z0-9]+)+", node.value)
    }


def rows(book: Book) -> list[Row]:
    """Return each change that a view can show."""
    return book.results.ask("SELECT * FROM visible ORDER BY id")


def parts(book: Book, row: Row, **state: object) -> list[str]:
    """Show one change, and return its texts."""
    return Shown(one.view(book, {"id": str(row["id"]), **state})).parts


def row_of(book: Book, known: bool) -> Row:
    """Return the first change that stands in ClinVar, or the first that does not."""
    order = "FROM visible WHERE (clinvar IS NOT NULL) = $known ORDER BY id"
    return book.results.ask(order, known=known)[0]


def criterion(rule: str, reason: str, **other: object) -> Row:
    """Make the answer of one rule."""
    return {
        "rule": rule,
        "state": "met",
        "strength": "supporting",
        "reason": reason,
        "evidence": [],
        "not_checked": [],
        **other,
    }


def fact(source: str, value: str) -> dict[str, str]:
    """Make one piece of evidence."""
    return {"source": source, "version": "1", "value": value}


def test_each_reason_has_a_text() -> None:
    """Each code of the rules has its sentence. A new one without a text is a fault."""
    made = {
        f"{part}_and_a_{size}_part_is_lost"
        for part in PARTS
        for size in ("large", "small")
    }
    found = set[str]().union(*(codes(name) for name in JUDGES))
    assert found >= NO_REASON
    needed = (found - NO_REASON) | made | {"conserved"}
    extra = {
        name
        for name in needed
        if TEXTS.has(f"not_checked.{name}") or TEXTS.has(f"evidence.{name}")
    }
    assert not [name for name in needed - extra if not TEXTS.has(f"why.{name}")]
    assert len(needed) > 90


def test_each_rule_has_a_text() -> None:
    """Each rule, class and kind of inheritance of the rules file has its words."""
    assert not [name for name in RULES.rules if not TEXTS.has(f"rule.{name}")]
    assert not [name for name, _ in RULES.classes if not TEXTS.has(f"class.{name}")]
    assert not [mode for mode in MODES.values() if not TEXTS.has(f"one.mode.{mode}")]


def test_each_change_opens(book: Book) -> None:
    """Each change of the made-up person gives a page, also with the hidden one open."""
    book.results.open(on=True)
    shown = rows(book)
    assert len(shown) > 8
    for row in shown:
        seen = parts(book, row)
        assert row["change"] in seen
        assert not [part for part in seen if "None" in part or "{" in part]


def test_numbers_are_those_of_the_tables(book: Book) -> None:
    """Each public number and each number of the file stands under its own name."""
    compared = 0
    for row in rows(book):
        seen = one.Change(book, row)
        files = book.results.files("annotate", "evidence")
        public = seen.ask(AS_IT_IS, files=files)[0]
        said = parts(book, row)
        for name, column in (("spliceai", "spliceai_ds_max"), ("phylop", "phylop")):
            value = public[column]
            word = "no score" if value is None else reasons.number(value)
            assert said[said.index(TEXTS(f"one.{name}")) + 1] == word
            compared += value is not None
        calls = seen.ask(
            one_sql.CALLS_SQL,
            changes=book.results.files("read", "changes"),
            quality=book.results.files("read", "quality"),
        )
        assert calls
        at = [n for n, part in enumerate(said) if part == TEXTS("one.quality")]
        assert [said[n + 1] for n in at] == [
            "not known" if call["gq"] is None else str(call["gq"]) for call in calls
        ]
    assert compared > 2


def test_absent_score_is_no_zero() -> None:
    """A score that is absent says so. A real zero stays a zero."""
    assert one._score(None, TEXTS) == "no score"
    assert one._score(0.0, TEXTS) == "0"
    absent = criterion("PP3", "revel_is_high", evidence=[fact("revel", "None")])
    with pytest.raises(KeyError):
        reasons.sentence(RULES, absent, TEXTS)


@pytest.mark.parametrize(
    ("found", "said"),
    [
        (
            {"state": "found", "af": 0.00012, "ac": 1200, "read": 10_000_000},
            "0.012 % (1,200 of 10,000,000)",
        ),
        ({"state": "absent_and_read"}, "none"),
        ({"state": "filtered"}, "gnomAD marks its own data at this place as bad."),
        (
            {"state": "absent_not_read", "not_read_reason": None},
            "not known: gnomAD did not read this place.",
        ),
        (
            {"state": "absent_not_read", "not_read_reason": "low_allele_number"},
            "not known: gnomAD read too few people here for a sure answer.",
        ),
    ],
)
def test_share(found: Row, said: str) -> None:
    """No share becomes a zero when gnomAD did not read the place."""
    assert one._share(found, TEXTS) == said


@pytest.mark.parametrize(
    ("value", "share", "said"),
    [
        (0.0, False, "0"),
        (0.644, False, "0.644"),
        (0.000015, False, "0.000015"),
        (0.05, True, "5"),
        (0.48213, True, "48.2"),
        (-1.5, False, "\N{MINUS SIGN}1.5"),
        (2000.0, False, "2,000"),
    ],
)
def test_number(value: float, share: bool, said: str) -> None:
    """A number keeps three digits that count."""
    assert reasons.number(value, share=share) == said


@pytest.mark.parametrize(
    ("points", "zone", "said"),
    [
        (12, "Pathogenic", "12 points"),
        (10, "Pathogenic", "10 points"),
        (9, "Likely pathogenic", "9 points"),
        (5, "Uncertain", "5 points"),
        (1, "Uncertain", "1 point"),
        (-1, "Likely benign", "\N{MINUS SIGN}1 point"),
        (-6, "Benign", "\N{MINUS SIGN}6 points"),
    ],
)
def test_scale(points: int, zone: str, said: str) -> None:
    """One zone has the mark, and it is the zone of the points."""
    drawn = reasons.scale(RULES, {"points": points}, TEXTS)
    marked = re.findall(r'<li class="on">(.*?)</li>', drawn)
    assert len(marked) == 1
    seen = Shown(marked[0]).parts
    assert (seen[0], seen[-1]) == (zone, said)
    assert Shown(drawn).parts[:2] == ["Benign", "\N{MINUS SIGN}6 or less"]
    assert {"0 to 5", "6 to 9", "10 or more"} <= set(Shown(drawn).parts)


def test_rules_stand_in_three_parts() -> None:
    """A rule counts, does not count or has no answer. One that is out says why."""
    row = {"points": 3, "reason": "sum_of_points", "class": "uncertain"}
    answers = [
        criterion("PP3", "revel_is_high", evidence=[fact("revel", "0.81")]),
        criterion("PM2", "rare_enough", strength="moderate"),
        criterion("BP7", "not_a_silent_change", state="not_met", strength=None),
        criterion("PS2", "needs_family_data", state="cannot_tell", strength=None),
    ]
    dropped = [{"rule": "PP3", "reason": "not_together_with_PVS1"}]
    shown = reasons.view(RULES, row, answers, dropped, TEXTS)
    seen = Shown(shown).parts
    rest, unknown = seen.index("2 rules that do not count"), seen.index(
        "1 rule that this program cannot answer"
    )
    assert seen.index("PM2") < rest < seen.index("PP3") < unknown < seen.index("PS2")
    assert rest < seen.index("BP7") < unknown
    why = "REVEL is 0.81, and the limit is 0.7. The guideline does not count it"
    assert only(seen, f"{why} together with PVS1.")
    assert only(seen, "With 3 more points, it reaches")
    assert only(seen, "PP5, BP6: ")


def test_a_rule_that_counts() -> None:
    """The line has the points with their sign, the source, and what is open."""
    good = criterion("PM2", "rare_enough", strength="moderate")
    bad = criterion(
        "BP4",
        "revel_is_low",
        evidence=[fact("revel", "0.1")],
        not_checked=["hidden_splice_site"],
    )
    seen = Shown(reasons.counting(RULES, [good, bad], TEXTS)).parts
    assert {"+2", "\N{MINUS SIGN}1", "moderate", "supporting"} <= set(seen)
    assert only(seen, "REVEL 1")
    assert only(seen, "Not checked: another place nearby where the cell can cut")
    assert only(seen, "Guideline, page ", 2)


@pytest.mark.parametrize(
    "reason", ["same_evidence_as_PM1", "the_other_rules_say_benign"]
)
def test_dropped(reason: str) -> None:
    """Each word for a dropped rule has a sentence with the name of the other rule."""
    said = reasons._why_dropped(reason, TEXTS)
    assert ("PM1" in said) == reason.endswith("PM1")


def test_a_rule_that_stands_alone_has_no_scale() -> None:
    """Without points, the page draws no mark on the scale."""
    row = {"points": 0, "reason": "one_rule_that_stands_alone", "class": "benign"}
    shown = reasons.view(
        RULES, row, [criterion("BA1", "exception_of_clingen")], [], TEXTS
    )
    assert "scale" not in shown
    assert only(Shown(shown).parts, "it has no points")


def test_hidden_change_gives_the_notice(book: Book) -> None:
    """A link to a hidden change opens the notice, and the notice names no gene."""
    secret = book.results.ask("SELECT id FROM rows WHERE hidden")[0]
    answer = views.Views(book)
    asked = {"view": "one", "id": str(secret["id"]), "back": "serious"}
    closed = str(answer(asked))
    assert "MADEUP3" not in closed
    assert "chrX" not in closed
    assert "data-hidden" in closed
    answer({"view": "start", "hidden": "show"})
    assert "MADEUP3" in str(answer(asked))


@pytest.mark.parametrize(
    "asked",
    [None, "", "-1", "1 OR 1=1", "\N{SUPERSCRIPT TWO}", "9" * 12, "9" * 50, ["1"]],
)
def test_unknown_change(book: Book, asked: object) -> None:
    """A number that no change has gives no page."""
    with pytest.raises(UnknownViewError):
        one.view(book, {"id": asked})


@pytest.mark.parametrize(
    ("back", "view"),
    [
        ("carrier", "carrier"),
        ("serious", "serious"),
        ("about", "start"),
        (1, "start"),
        (None, "start"),
    ],
)
def test_back(book: Book, back: object, view: str) -> None:
    """The link leads back to a view with findings, and to no other place."""
    shown = one.view(book, {"id": str(rows(book)[0]["id"]), "back": back})
    assert re.findall(r'data-view="(\w+)"', shown) == [view]
    assert "href" not in shown


def test_clinvar_and_papers(book: Book) -> None:
    """The entries have their sender and date, and a paper is no link."""
    seen = parts(book, row_of(book, known=True))
    assert {"Made-up Laboratory 1", "2025-03-04", "no date"} <= set(seen)
    assert only(seen, "Papers, as PubMed numbers: 90000001.")
    bare = parts(book, row_of(book, known=False))
    assert TEXTS("one.clinvar_none") in bare
    assert not only(bare, TEXTS("one.papers_note"))


def test_why_two_classes_differ(book: Book) -> None:
    """Both classes stand there. The page says why they differ and what uncertain is."""
    seen = set()
    for row in rows(book):
        said = parts(book, row)
        sides = [said.count(TEXTS(f"card.{name}")) for name in ("clinvar", "ours")]
        assert sides == [1, 1], row["change"]
        kind = (bool(row["differs"]), row["class"] == "uncertain")
        seen.add(kind)
        words = (TEXTS("one.differ"), TEXTS("card.not_harmless"))
        there = tuple(only(said, one) for one in words)
        assert there == kind, row["change"]
    assert {one for one, _ in seen} == {one for _, one in seen} == {True, False}


def test_long_lists_stay_closed(book: Book, monkeypatch: pytest.MonkeyPatch) -> None:
    """The first entries stand on the page. The others stay behind one line."""
    monkeypatch.setattr(one, "ENTRIES", 1)
    monkeypatch.setattr(one, "PAPERS", 0)
    seen = parts(book, row_of(book, known=True))
    line = seen.index("1 more entry")
    assert (
        seen.index("Made-up Laboratory 1") < line < seen.index("Made-up Laboratory 2")
    )
    assert only(seen, "1 more paper", 2)
    assert only(seen, "numbers: .", 2)


def test_call_with_absent_values() -> None:
    """A line of the file with no value says so."""
    call = {
        "zygosity": None,
        "zygosity_reason": "sex_not_named",
        "depth": None,
        "ad_alt": None,
        "gq": None,
        "filter_pass": None,
        "hard_regions": ["tandem_repeat", "extreme_gc"],
    }
    lines = dict(one._call(call, TEXTS))
    assert lines[TEXTS("one.held")] == TEXTS("one.zygosity.sex_not_named")
    for name in ("reads", "quality", "mark"):
        assert lines[TEXTS(f"one.{name}")] == "not known"
    assert lines[TEXTS("one.region")].count(",") == 1
    full = dict(
        one._call({**call, "depth": 30, "ad_alt": 0, "filter_pass": False}, TEXTS)
    )
    assert full[TEXTS("one.reads")] == "30, and 0 of them have the change"
    assert full[TEXTS("one.mark")] == "bad"


def test_two_files_with_one_table(tmp_path: Path) -> None:
    """A table that stands in two files is a fault, because one would win."""
    paths = [tmp_path / name for name in ("a.toml", "b.toml")]
    for path in paths:
        path.write_text('[one]\ntitle = "A"\n', encoding="utf-8")
    with pytest.raises(ValueError, match=r"b\.toml"):
        texts.load(*paths)


def test_run_of_other_rules(
    whole_rig: config.Config, done: RunFolder, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The page explains a run with the rules file that made it, or not at all."""
    other = replace(RULES, checksum="another")
    monkeypatch.setattr(rulebook, "load", lambda: other)
    with pytest.raises(StepError, match=re.escape(TEXTS("server.other_rules"))):
        page_book.load(whole_rig, done.folder.name, TEXTS)


def test_notes_of_a_gene(book: Book) -> None:
    """A gene with rules of its own, and a stronger effect elsewhere, each say so."""
    row = rows(book)[0]
    bare = one.Change(book, {**row, "special_rules_exist": False})
    assert not list(one._notes(bare, {"stronger_elsewhere": False}))
    full = one.Change(book, {**row, "gene": "SDHAF2", "special_rules_exist": True})
    shown = "".join(one._notes(full, {"stronger_elsewhere": True}))
    wanted = ("one.special", "one.stronger", "one.gene.SDHAF2")
    assert Shown(shown).parts == [TEXTS(name) for name in wanted]


def test_people_of_gnomad(book: Book, monkeypatch: pytest.MonkeyPatch) -> None:
    """Two copies make one person. On the X the page counts copies, not people."""
    found = {
        "state": "found",
        "not_read_reason": None,
        "read": 20_000,
        "ac": 3,
        "af": 0.00015,
        "each": 2,
        "spliceai": 0.4,
        "phylop": 7.1,
    }
    shown = one.Change(book, rows(book)[0])

    def lines(chrom: str, **other: object) -> list[str]:
        monkeypatch.setattr(shown, "ask", lambda *_, **__: [found | other])
        monkeypatch.setattr(shown, "row", shown.row | {"chrom": chrom})
        return Shown("".join(one._public(shown, {"revel": 0.9}))).parts[3:]

    people = lines("chr21")
    assert people[:2] == [TEXTS("one.read_people"), "10,000"]
    assert people[2:6] == [
        TEXTS("one.share"),
        "0.015 % (3 of 20,000)",
        TEXTS("one.each"),
        "2",
    ]
    assert people[7::2] == ["0.9", "0.4", "7.1"]
    assert lines("chrX")[:2] == [TEXTS("one.read_copies"), "20,000"]
    assert lines("chr21", state="absent_and_read", each=None)[3:6:2] == ["none", "0"]
    unread = lines("chr21", state="absent_not_read", each=None, read=None)
    assert (unread[1], unread[5]) == ("not known", "not known")


def test_one_word_with_two_meanings() -> None:
    """A repeat means another thing for each rule, so each rule has its own sentence."""
    said = {
        reasons.sentence(RULES, criterion(rule, "in_a_repeat"), TEXTS)
        for rule in ("PM2", "PM4", "BP3", "PM1")
    }
    assert len(said) == 4


def test_newest_entry_stands_first(book: Book, tmp_path: Path) -> None:
    """The entries stand from new to old, and one without a date stands last."""
    change = one.Change(book, row_of(book, known=True))
    clinvar = book.results.files("annotate", "clinvar")
    number = change.ask(AS_IT_IS, files=clinvar)
    sent = tmp_path / "sent.parquet"
    dates = "(DATE '2020-01-01'), (NULL), (DATE '2026-01-01'), (NULL)"
    days = f"(VALUES {dates}) t(evaluated)"
    table = (
        "SELECT $number AS variation_id, 'A' AS submitter, 'Benign' AS says, evaluated,"
        " '' AS review, 1 AS submission FROM "
    )
    order = f"COPY ({table}{days}) TO '{sent}'"
    book.results.ask(order, number=number[0]["variation_id"])
    found = change.ask(one_sql.ENTRIES_SQL, files=clinvar, submissions=str(sent))
    assert [str(row["evaluated"]) for row in found] == [
        "2026-01-01",
        "2020-01-01",
        "None",
    ]


def ask(order: str, **values: object) -> list[dict[str, object]]:
    """Ask for the made-up change."""
    place = {"chrom": "chr1", "pos": 5, "ref": "A", "alt": "T"}
    with duckdb.connect() as connection:
        found = connection.execute(order, {**place, **values})
        names = [column[0] for column in found.description or []]
        return [dict(zip(names, row, strict=True)) for row in found.fetchall()]


CHANGE = "'chr1' AS chrom, 5 AS pos, 'A' AS ref, 'T' AS alt"


@pytest.mark.parametrize(
    ("number", "other", "read"), [("900", "1000", 900), ("NULL", "1000", 1000)]
)
def test_people_read_at_a_place(
    tmp_path: Path, number: str, other: str, read: int
) -> None:
    """A change that no person has still has a number of people with a read."""
    assert public(tmp_path, an=number, allele_number=other)["read"] == read


@pytest.mark.parametrize(("apart", "people"), [("true", 5), ("false", 2)])
def test_people_with_one_x(tmp_path: Path, apart: str, people: int) -> None:
    """A male has one copy of most of the X, but two copies of its ends."""
    assert public(tmp_path, non_par=apart)["each"] == people


def public(folder: Path, **other: str) -> dict[str, object]:
    """Ask for the public numbers of a change, with some values of its row."""
    row = {
        "frequency_state": "'found'",
        "not_read_reason": "NULL",
        "an": "900",
        "allele_number": "1000",
        "ac": "7",
        "af": "0.1",
        "nhomalt": "2",
        "ac_xy": "3",
        "non_par": "true",
        "spliceai_ds_max": "0.1",
        "phylop": "0.1",
    } | other
    values = ", ".join(f"{value} AS {name}" for name, value in row.items())
    path = str(folder / "public.parquet")
    duckdb.execute(f"COPY (SELECT {CHANGE}, {values}) TO '{path}'")
    (found,) = ask(one_sql.PUBLIC_SQL, files=path)
    return found


def test_row_with_two_changes(tmp_path: Path) -> None:
    """A row that names one change two times gives two lines, each with its quality."""
    paths = {name: str(tmp_path / f"{name}.parquet") for name in ("changes", "quality")}
    numbers = "FROM range(1, 3) t(x)"
    duckdb.execute(
        f"COPY (SELECT {CHANGE}, 1 AS src_row, x AS allele_no, 'het' AS zygosity,"
        " NULL AS zygosity_reason, x * 10 AS depth, 5 AS ad_alt, 30 AS gq,"
        f" true AS filter_pass {numbers}) TO '{paths['changes']}'"
    )
    duckdb.execute(
        f"COPY (SELECT {CHANGE}, 1 AS src_row, x AS allele_no,"
        f" [x::VARCHAR] AS hard_regions {numbers}) TO '{paths['quality']}'"
    )
    found = ask(one_sql.CALLS_SQL, **paths)
    assert [(row["depth"], row["hard_regions"]) for row in found] == [
        (10, ["1"]),
        (20, ["2"]),
    ]


def test_change_that_no_lab_sent(book: Book, monkeypatch: pytest.MonkeyPatch) -> None:
    """With no entry and no paper the page says so, and it shows no empty table."""
    change = one.Change(book, row_of(book, known=True))
    monkeypatch.setattr(one.Change, "ask", lambda *_args, **_values: [])
    assert Shown(html.join(one._entries(change))).parts == [TEXTS("one.clinvar_empty")]
    assert list(one._papers(change)) == []


def test_rule_with_no_page() -> None:
    """A rule that comes from no page of the guideline names only its tables."""
    rule = next(iter(RULES.rules))
    row = criterion(rule, "x", evidence=[fact("made-up", "1")])
    with_page = replace(
        RULES.rules[rule], origin=replace(RULES.rules[rule].origin, page=7)
    )
    for page, found in (
        (7, f"{TEXTS('one.page', page=7)}; made-up 1"),
        (None, "made-up 1"),
    ):
        made = replace(with_page, origin=replace(with_page.origin, page=page))
        book = replace(RULES, rules={**RULES.rules, rule: made})
        assert reasons._source(book, row, TEXTS) == found
