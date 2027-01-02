# SPDX-License-Identifier: Apache-2.0
"""Our verdicts beside the ones of the panels, on rows written by hand."""

from dataclasses import asdict
from pathlib import Path
from typing import Any

import duckdb
import pytest

import panel_compare
from varidex.rules import combine, rulebook
from varidex.rules.answer import Answer, Evidence

Row = dict[str, Any]
BOOK = rulebook.load()
RECORD = {"genes": "G1:1", "significance": "Pathogenic", "stars": 3}
OURS = {"gene": "G1", "class": "uncertain", "effects": ["missense"]}


def write(path: Path, rows: list[Row], types: dict[str, str]) -> None:
    """Write rows as a Parquet file with the named columns."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect() as connection:
        columns = ", ".join(f'"{name}" {kind}' for name, kind in types.items())
        connection.execute(f"CREATE TABLE new ({columns})")
        for row in rows:
            values = [row.get(name) for name in types]
            connection.table("new").insert(values)
        connection.table("new").write_parquet(str(path))


FACTS = "STRUCT(source VARCHAR, version VARCHAR, value VARCHAR)[]"
PLACE = {"chrom": "VARCHAR", "pos": "INTEGER", "ref": "VARCHAR", "alt": "VARCHAR"}


def put(folder: Path, records: list[Row], ours: list[Row], answers: list[Row]) -> Path:
    """Write the three tables. The number of a row is its position."""

    def at(row: Row, more: Row) -> Row:
        return {"chrom": "chr1", "ref": "A", "alt": "C", **more, **row}

    write(
        folder / "clinvar.parquet",
        [at(row, {**RECORD, "variation_id": n}) for n, row in enumerate(records)],
        PLACE
        | {"variation_id": "INTEGER", "genes": "VARCHAR"}
        | {"significance": "VARCHAR", "stars": "INTEGER", "effects": "VARCHAR"},
    )
    write(
        folder / "verdicts" / "chrom=chr1" / "part.parquet",
        [at(row, {**OURS, "gene_id": row.get("gene", "G1")}) for row in ours],
        PLACE
        | {"gene": "VARCHAR", "gene_id": "VARCHAR", "class": "VARCHAR"}
        | {"reason": "VARCHAR", "points": "INTEGER", "harmful": "VARCHAR[]"}
        | {"harmless": "VARCHAR[]", "effects": "VARCHAR[]"}
        | {"special_rules_exist": "BOOLEAN", "clinvar_harmful": "BOOLEAN"},
    )
    write(
        folder / "criteria" / "chrom=chr1" / "part.parquet",
        [at(row, {"gene_id": "G1"}) for row in answers],
        PLACE
        | {"gene_id": "VARCHAR", "rule": "VARCHAR", "state": "VARCHAR"}
        | {"reason": "VARCHAR", "strength": "VARCHAR", "evidence": FACTS},
    )
    return folder


def pairs(folder: Path) -> list[Row]:
    """Compare the tables of `put`."""
    with duckdb.connect() as connection:
        panel_compare.read_set(connection, folder / "clinvar.parquet")
        return panel_compare.read_pairs(connection, folder)


@pytest.mark.parametrize(
    ("word", "side"),
    [
        ("Pathogenic", "harmful"),
        ("Likely_pathogenic|drug_response", "harmful"),
        ("Pathogenic/Likely_pathogenic", "harmful"),
        ("Benign", "harmless"),
        ("Benign/Likely_benign", "harmless"),
        ("Uncertain_significance", "uncertain"),
        ("drug_response", None),
        ("Conflicting_classifications_of_pathogenicity", None),
    ],
)
def test_word_of_the_panel(tmp_path: Path, word: str, side: str | None) -> None:
    """Only the word before the first line counts. Another word leaves the set."""
    put(tmp_path, [{"pos": 1, "significance": word}], [{"pos": 1}], [])
    assert [row["side"] for row in pairs(tmp_path)] == ([side] if side else [])


def test_set(tmp_path: Path) -> None:
    """Only three stars and real letters are in the set."""
    records: list[Row] = [
        {"pos": 1},
        {"pos": 2, "stars": 2},
        {"pos": 3, "stars": 4},
        {"pos": 4, "stars": None},
        {"pos": 5, "alt": "N"},
        {"pos": 6, "alt": "A"},
        {"pos": 7, "alt": None},
    ]
    put(tmp_path, records, [], [])
    found = pairs(tmp_path)
    assert [(r["pos"], r["ours"], r["reason"]) for r in found] == [
        (1, "no_class", "not_in_our_result")
    ]


@pytest.mark.parametrize(
    ("panel", "ours", "opposite"),
    [
        ("Pathogenic", "benign", True),
        ("Likely_pathogenic", "likely_benign", True),
        ("Benign", "pathogenic", True),
        ("Likely_benign", "likely_pathogenic", True),
        ("Pathogenic", "uncertain", False),
        ("Pathogenic", "likely_pathogenic", False),
        ("Uncertain_significance", "pathogenic", False),
        ("Uncertain_significance", "benign", False),
        ("Benign", "no_class", False),
    ],
)
def test_opposite(tmp_path: Path, panel: str, ours: str, opposite: bool) -> None:
    """Harmful against harmless is opposite, and nothing else."""
    put(tmp_path, [{"pos": 1, "significance": panel}], [{"pos": 1, "class": ours}], [])
    assert [row["opposite"] for row in pairs(tmp_path)] == [opposite]


def test_gene_of_the_record(tmp_path: Path) -> None:
    """Only a gene of the record counts. An opposite verdict there always shows."""
    put(
        tmp_path,
        [{"pos": 1, "genes": "G1:1|G2:2"}, {"pos": 2}],
        [
            {"pos": 1, "gene": "G1", "class": "likely_pathogenic"},
            {"pos": 1, "gene": "G2", "class": "benign"},
            {"pos": 2, "gene": "G3", "class": "benign"},
        ],
        [],
    )
    first, second = pairs(tmp_path)
    assert (first["gene"], first["ours"], first["opposite"]) == ("G2", "benign", True)
    assert (second["ours"], second["opposite"]) == ("no_class", False)
    assert second["reason"] == "judged_only_in_another_gene"


@pytest.mark.parametrize(
    ("effects", "strength", "reason", "lost"),
    [
        (["stop_gained"], "very_strong", "the_rna_decays", True),
        (["frameshift"], "very_strong", "the_rna_decays", True),
        (["frameshift", "splice"], "very_strong", "the_rna_decays", False),
        (["stop_gained"], "very_strong", "the_rna_stays", False),
        (["stop_gained"], "moderate", "the_rna_decays", False),
        (["stop_gained"], None, "the_rna_decays", False),
        ([], "very_strong", "the_rna_decays", False),
        (None, "very_strong", "the_rna_decays", False),
    ],
)
def test_group_of_the_floor(
    tmp_path: Path,
    effects: list[str] | None,
    strength: str | None,
    reason: str,
    lost: bool,
) -> None:
    """A stop or a frameshift with decay, in a gene with the full proof of the loss."""
    answer = {"pos": 1, "rule": "PVS1", "state": "met" if strength else "cannot_tell"}
    answer |= {"strength": strength, "reason": reason}
    put(tmp_path, [{"pos": 1}], [{"pos": 1, "effects": effects}], [answer])
    assert [row["loses_the_protein"] for row in pairs(tmp_path)] == [lost]


def row(side: str, ours: str, *, lost: bool = False, gene: str = "G1") -> Row:
    """Give one compared change."""
    against = {"harmful": "benign", "harmless": "pathogenic"}.get(side)
    return {
        "side": side,
        "ours": ours,
        "loses_the_protein": lost,
        "genes": [gene],
        "opposite": ours == against,
    }


def test_limit_of_the_number() -> None:
    """5,000 changes with a class are enough, and one less is not.

    A change that the panel calls uncertain cannot be opposite, so it does not count.
    """
    enough = [row("harmless", "uncertain")] * 5_000
    assert panel_compare.limits(enough)[0].state == "passed"
    for other in (row("harmless", "no_class"), row("uncertain", "uncertain")):
        assert panel_compare.limits([*enough[1:], other])[0].state == "failed"


def test_limit_of_the_opposite() -> None:
    """One in 1,000 passes. An uncertain word of the panel is not in the number."""
    one, rest = row("harmful", "benign"), [row("harmful", "uncertain")] * 999
    assert panel_compare.limits([one, *rest])[1].state == "passed"
    vague = [row("uncertain", "uncertain")] * 50
    found = panel_compare.limits([one, *rest[1:], *vague])[1]
    assert (found.examined, found.found, found.state) == (999, 1, "failed")
    assert panel_compare.limits(vague)[1].state == "failed"


def test_floor() -> None:
    """Half of the group must be harmful. Below 200 changes nobody can tell."""
    good = [row("harmful", "likely_pathogenic", lost=True)] * 100
    weak = [row("harmful", "uncertain", lost=True)] * 100
    others = [row("harmful", "uncertain"), row("harmless", "uncertain", lost=True)]
    found = panel_compare.limits([*good, *weak, *others])[2]
    assert (found.examined, found.found, found.state) == (200, 100, "passed")
    silent = [*good[1:], *weak, weak[0]]
    assert panel_compare.limits(silent)[2].state == "failed"
    assert panel_compare.limits([*good, *weak[1:]])[2].state == "cannot tell"


def test_floor_without_the_largest_genes() -> None:
    """A good share in BRCA1 and BRCA2 cannot hide a bad one in the other genes."""
    large = [
        row("harmful", "pathogenic", lost=True, gene=gene)
        for gene in ("BRCA1", "BRCA2")
        for _ in range(500)
    ]
    other = [row("harmful", "uncertain", lost=True)] * 200
    both, small = panel_compare.limits([*large, *other])[2:]
    assert (both.examined, both.found, both.state) == (1_200, 1_000, "passed")
    assert (small.examined, small.found, small.state) == (200, 0, "failed")
    assert panel_compare.limits([*large, *other[1:]])[3].state == "cannot tell"


def test_outside_the_floor(tmp_path: Path) -> None:
    """Each stop of ClinVar that our model reads in another way shows its reason."""
    stop = {"effects": "SO:0001587|nonsense"}
    full = {"rule": "PVS1", "state": "met", "strength": "very_strong"}
    full |= {"reason": "the_rna_decays"}
    put(
        tmp_path,
        [
            {"pos": 1} | stop,
            {"pos": 2} | stop,
            {"pos": 3} | stop,
            {"pos": 4},
            {"pos": 5, "significance": "Benign"} | stop,
        ],
        [{"pos": n, "effects": ["stop_gained"]} for n in (1, 2, 4, 5)],
        [
            {"pos": 1} | full,
            {"pos": 2} | full | {"strength": "moderate", "reason": "last_exon"},
        ],
    )
    found = panel_compare.outside_the_floor(pairs(tmp_path))
    assert [(r["pos"], r["strength"], r["reason"]) for r in found] == [
        (2, "moderate", "last_exon"),
        (3, None, "not_in_our_result"),
    ]


def answers(**met: str) -> list[Answer]:
    """Give one answer for each rule. The named ones are met with a strength."""
    return combine.no_answer(BOOK) + [
        (
            Answer(name, "met", "x", met[name], (Evidence(name, "1", "made up"),))
            if name in met
            else Answer(name, "not_met", "x")
        )
        for name, rule in BOOK.rules.items()
        if rule.use not in (rulebook.NOT_USED, rulebook.CANNOT_TELL)
    ]


def what_if(
    folder: Path,
    found: list[Answer],
    ours: str | None = None,
    panel: str = "Pathogenic",
) -> Row:
    """Ask what hangs on the open points, for one change."""
    now = combine.combine(BOOK, found, combine.Gene(disease_link=True)).name
    told = [
        {"pos": 1, "rule": a.rule, "state": a.state, "reason": a.reason}
        | {"strength": a.strength, "evidence": [asdict(fact) for fact in a.evidence]}
        for a in found
    ]
    change = {"pos": 1, "class": ours or now, "clinvar_harmful": False}
    put(folder, [{"pos": 1, "significance": panel}], [change], told)
    with duckdb.connect() as connection:
        panel_compare.read_set(connection, folder / "clinvar.parquet")
        panel_compare.read_pairs(connection, folder)
        return panel_compare.what_if(connection, folder)


def test_pm2_with_no_number(tmp_path: Path) -> None:
    """A stop with PM2 "supporting" would be likely pathogenic."""
    found = [
        Answer("PM2", "cannot_tell", panel_compare.NO_NUMBER) if a.rule == "PM2" else a
        for a in answers(PVS1="very_strong")
    ]
    assert what_if(tmp_path, found) == {
        "PM2 found the change and has no number": 1,
        "PM2 supporting: uncertain to likely_pathogenic": 1,
    }


def test_ps1_and_pm5(tmp_path: Path) -> None:
    """The count names a class that needs both rules."""
    both = answers(PS1="strong", PM5="moderate")
    assert what_if(tmp_path / "a", both) == {
        "PS1 and PM5 together": 1,
        "harmful only with PS1 and PM5": 1,
    }
    more = answers(PS1="strong", PM5="moderate", PVS1="very_strong", PM2="moderate")
    assert what_if(tmp_path / "b", more) == {"PS1 and PM5 together": 1}
    assert what_if(tmp_path / "c", answers(PS1="strong")) == {}


@pytest.mark.parametrize("panel", ["Pathogenic", "Benign"])
def test_what_the_guard_hides(tmp_path: Path, panel: str) -> None:
    """The blind run shows an opposite verdict that a person would not see."""
    found = what_if(tmp_path, answers(BA1="alone"), panel=panel)
    hidden = {
        "opposite: we say harmless": 1,
        "opposite, and the guard of BA1 hides it from a person": 1,
    }
    assert found == (hidden if panel == "Pathogenic" else {})


def test_what_the_guard_does_not_hide(tmp_path: Path) -> None:
    """The guard looks at BA1 only. Another opposite verdict reaches the person."""
    found = what_if(tmp_path, answers(BS1="strong", BP4="supporting"))
    assert found == {"opposite: we say harmless": 1}


def test_another_class_stops(tmp_path: Path) -> None:
    """The rules of today must give the class of the run."""
    found = answers(PS1="strong", PM5="moderate")
    with pytest.raises(panel_compare.CompareError, match="another class"):
        what_if(tmp_path, found, "benign")


def test_pm2_that_moves_no_class(tmp_path: Path) -> None:
    """The change counts, and the text has no class, when PM2 makes no difference."""
    found = [
        Answer("PM2", "cannot_tell", panel_compare.NO_NUMBER) if a.rule == "PM2" else a
        for a in answers()
    ]
    assert what_if(tmp_path, found) == {"PM2 found the change and has no number": 1}
