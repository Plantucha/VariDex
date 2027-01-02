# SPDX-License-Identifier: Apache-2.0
"""The step `rules` on the made-up person, and the command `explain`."""

import json
import shutil
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import duckdb
import pytest
from judged import PART, list_again, rewrite, table

from database_folder import write_list
from varidex import (
    annotate,
    cli,
    config,
    databases,
    explain,
    judge,
    judge_case,
    reader,
    workers,
)
from varidex.config import Config
from varidex.judge import JudgeError, judge_genome
from varidex.rules import rulebook
from varidex.run_folder import STEP_FILE, RunFolder, StepError

Key = tuple[str, int, str, str]
BOOK = rulebook.load()
LINKED = ("MADEUP1", "MADEUP2")


def key(row: dict[str, Any]) -> Key:
    """Return the letters of a change."""
    return row["chrom"], row["pos"], row["ref"], row["alt"]


@pytest.fixture(scope="module")
def carried(truth: dict[str, Any]) -> dict[Key, dict[str, Any]]:
    """Return the right answers for each change that the person carries."""
    return {key(c): c for c in truth["changes"] if c["state"] == "carried"}


@pytest.fixture
def again(whole_rig: Config, done: RunFolder, tmp_path: Path) -> RunFolder:
    """Return a run of its own with the first two steps."""
    run = RunFolder(whole_rig.results_folder, f"again-{tmp_path.name}")
    for step in ("read", "annotate"):
        shutil.copytree(done.folder / step, run.folder / step)
    return run


def test_verdicts(done: RunFolder, carried: dict[Key, dict[str, Any]]) -> None:
    """Each change has a verdict, and only a gene with a proven disease a class."""
    rows = table(done, "verdicts")
    assert sorted(map(key, rows)) == sorted(carried)
    for row in rows:
        judged = row["gene"] in LINKED
        assert (row["class"] != "no_class") is judged
        if judged:
            assert [link["name"] for link in row["diseases"]] == ["Made-up condition"]
            assert row["rules_checksum"] == BOOK.checksum
            says = carried[key(row)]["clinvar"] or {"says": "", "stars": 0}
            harmful = "athogenic" in says["says"] and says["stars"] >= 2
            assert row["clinvar_harmful"] is harmful
        else:
            right = "gene_without_a_proven_disease_link"
            assert row["reason"] == (right if row["gene"] else "outside_each_gene")
    assert {row["gene"] for row in rows} == {*LINKED, "MADEUP3", None}


def test_each_step_follows_the_config(
    whole_rig: Config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each step gives its needs and the limits of the config to the plan."""
    asked: list[tuple[float, ...]] = []

    def plan(*needs: float) -> workers.Plan:
        asked.append(needs)
        return workers.Plan(1, "made up")

    monkeypatch.setattr(workers, "plan", plan)
    large = replace(whole_rig, workers=77, memory_limit_gb=99.0)
    run = RunFolder(whole_rig.results_folder, f"large-{tmp_path.name}")
    assert reader.read_genome(large, run)
    assert annotate.annotate_genome(large, run)
    assert judge_genome(large, run)
    steps = (reader, annotate, judge)
    assert asked == [(s.JOB_GB, s.THREADS, 77, 99.0) for s in steps]


def test_classes(done: RunFolder) -> None:
    """The classes that a person computed from the truth and the guideline."""
    found = {
        (
            row["gene"],
            row["effects"][0],
            row["class"],
            *row["harmful"],
            *row["harmless"],
        )
        for row in table(done, "verdicts")
        if row["gene"] in LINKED
    }
    assert found == {
        ("MADEUP1", "missense", "uncertain"),
        ("MADEUP1", "missense", "uncertain", "PM5"),
        ("MADEUP1", "synonymous", "benign", "BA1", "BP4"),
        ("MADEUP1", "stop_gained", "uncertain", "PM2"),
        ("MADEUP1", "intron", "uncertain", "PM2"),
        ("MADEUP1", "frameshift", "uncertain"),
        ("MADEUP2", "not_clear", "uncertain", "PM2"),
        ("MADEUP2", "stop_gained", "uncertain", "PM2"),
    }


def test_genotype(done: RunFolder, carried: dict[Key, dict[str, Any]]) -> None:
    """The verdict shows what the person carries. The old program lost it."""
    words = set()
    for row in table(done, "verdicts"):
        assert row["calls"][0]["zygosity"] == carried[key(row)]["zygosity"]
        words.add(row["calls"][0]["zygosity"])
    assert len(words) > 1


def test_scores_of_the_transcript(
    done: RunFolder, carried: dict[Key, dict[str, Any]]
) -> None:
    """Our REVEL is that of the transcript. The largest one stands beside it."""
    seen = 0
    for row in table(done, "verdicts"):
        if row["gene"] in LINKED and carried[key(row)]["revel"]:
            assert row["revel"] == carried[key(row)]["revel"]
            assert row["highest_revel"] == 0.99
            seen += 1
    assert seen


def test_criteria(done: RunFolder, carried: dict[Key, dict[str, Any]]) -> None:
    """Each rule in use answers for each judged change, with its own frequency."""
    rows = table(done, "criteria")
    used = sorted(name for name, rule in BOOK.rules.items() if rule.use != "not_used")
    judged = {key(row) for row in table(done, "verdicts") if row["gene"] in LINKED}
    for change in judged:
        mine = {row["rule"]: row for row in rows if key(row) == change}
        assert sorted(mine) == used
        gnomad = carried[change]["gnomad"]
        state = mine["BA1"]["evidence"][0]["value"]
        if gnomad["ac"] is None:
            assert state in ("state=absent_and_read", "state=absent_not_read")
            assert mine["BA1"]["state"] != "met"
        elif state != "state=filtered":
            assert state.startswith("frequency=")
    assert {key(row) for row in rows} == judged
    never = {name for name, rule in BOOK.rules.items() if rule.use == "cannot_tell"}
    assert {row["state"] for row in rows if row["rule"] in never} == {"cannot_tell"}


def test_json_of_the_step(whole_rig: Config, done: RunFolder) -> None:
    """The counts are there, and the same inputs need no second run."""
    facts = done.step_facts("rules")
    assert facts
    counts = facts["facts"]["counts"]["by_chromosome"]["chr21"]
    assert counts["cases"] == 9
    assert sum(counts["classes"].values()) == counts["changes"]
    assert set(facts["depends_on"]["databases"]) == set(judge.SOURCES)
    assert BOOK.checksum in facts["depends_on"]["rules_version"]
    assert not judge_genome(whole_rig, done)


def test_gene_of_a_record() -> None:
    """A record that names only the other gene leaves, if ours has names at all."""
    rows: list[judge_case.Row] = [
        {"pos": place, "genes": genes}
        for place, genes in ((1, ["A"]), (5, ["A"]), (6, ["B"]), (7, ["A", "B"]))
    ]
    reports = judge_case.Reports(rows)
    places = [row["pos"] for row in reports.of_gene("A", 2, 7)]
    assert places == [5, 7]
    assert [row["pos"] for row in reports.of_gene("NEW", 5, 6)] == [5, 6]
    assert reports.of_gene("A", 8, 9) == []


def test_own_report() -> None:
    """Only a harmful record with two stars stands against a common change."""
    row = {"significance": "Pathogenic", "stars": 2}
    assert judge_case.is_harmful(BOOK, [{**row, "stars": 0}, row])
    assert not judge_case.is_harmful(BOOK, [{**row, "stars": 1}])
    # ClinVar has records with no review word that we know.
    assert not judge_case.is_harmful(BOOK, [{**row, "stars": None}])
    assert not judge_case.is_harmful(BOOK, [{**row, "significance": "Benign"}])
    assert not judge_case.is_harmful(BOOK, [])


def test_second_opinion() -> None:
    """Two classes of difference go to the list. A new word stops the step."""
    far = judge_case.far_from_fastvep
    assert far("uncertain", "P") is True
    assert far("uncertain", "LP") is False
    assert far("benign", "VUS") is True
    assert far("benign", "LB") is far("likely_benign", "B") is False
    assert far("pathogenic", "LB") is far("likely_benign", "P") is True
    assert far("no_class", "P") is far("uncertain", None) is None
    with pytest.raises(ValueError, match=r"^a new word for a class of fastVEP$"):
        far("uncertain", "pathogenic")


def test_mitochondrion(whole_rig: Config, again: RunFolder) -> None:
    """Its genes have proven diseases, but not these rules. It gets no class."""
    for step in ("read", "annotate"):
        for folder in (again.folder / step).glob("*/chrom=chr21"):
            shutil.copytree(folder, folder.with_name("chrom=chrM"), dirs_exist_ok=True)
        place = again.folder / step / STEP_FILE
        facts = json.loads(place.read_text("utf-8"))
        facts["rows"]["evidence/chrM"] = 1
        place.write_text(json.dumps(facts), "utf-8")
        list_again(place)
    assert judge_genome(whole_rig, again)
    rows = [
        row
        for row in table(again, "verdicts")
        if row["gene"] in LINKED and row["reason"].startswith("mitochondrion")
    ]
    assert len(rows) == 9
    assert {row["class"] for row in rows} == {"no_class"}


def states(run: RunFolder, rule: str) -> set[tuple[str, str]]:
    """Give each state of a rule with its reason."""
    rows = table(run, "criteria")
    return {(row["state"], row["reason"]) for row in rows if row["rule"] == rule}


def test_the_name_of_the_gene_arrives(whole_rig: Config, again: RunFolder) -> None:
    """REVEL is weak in PKD1, so PP3 and PM5 cannot tell there."""
    rewrite(
        again.folder / "annotate" / "gene_facts" / PART,
        "SELECT * REPLACE ('PKD1' AS gene) FROM old",
    )
    assert judge_genome(whole_rig, again)
    for rule in ("PP3", "PM5"):
        assert ("cannot_tell", "revel_works_badly_in_this_gene") in states(again, rule)


def test_own_numbers_of_clinvar(
    whole_rig: Config, done: RunFolder, again: RunFolder
) -> None:
    """A record with a number of the tested change leaves, whatever its letters are."""
    assert "met" in {state for state, _ in states(done, "PM5")}
    source = next(whole_rig.database_folder.glob("clinvar-2*")) / "clinvar.parquet"
    with duckdb.connect() as connection:
        path = str(again.folder / "annotate" / "clinvar" / PART)
        connection.read_parquet(path).to_table("old")
        connection.read_parquet(str(source)).to_table("each")
        connection.sql(
            "SELECT old.* REPLACE (each.variation_id AS variation_id) FROM old, each"
        ).write_parquet(path)
    list_again(Path(path))
    assert judge_genome(whole_rig, again)
    assert "met" not in {state for state, _ in states(again, "PM5")}


def test_side_transcript(whole_rig: Config, again: RunFolder) -> None:
    """A change outside the main transcript gets no class, and the reason says so."""
    rewrite(
        again.folder / "annotate" / "effects" / PART,
        "SELECT * REPLACE ('ENST0' AS transcript) FROM old",
    )
    assert judge_genome(whole_rig, again)
    rows = [row for row in table(again, "verdicts") if row["gene"] in LINKED]
    assert {(row["class"], row["reason"]) for row in rows} == {
        ("no_class", "outside_the_main_transcript")
    }


def test_gene_with_no_protein(
    whole_rig: Config,
    done: RunFolder,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A transcript with no coding part: the rules of the protein cannot tell."""
    monkeypatch.setattr("varidex.transcripts.of_chromosome", lambda *_words: {})
    keep = Mock(side_effect=judge_case.Tables)
    monkeypatch.setattr(judge, "Tables", keep)
    job = judge.Job(
        chrom="chr21",
        given=judge._given(done)["chr21"],
        found=databases.find(whole_rig, judge.SOURCES),
        parts={name: tmp_path / f"{name}.parquet" for name in judge.ORDER},
        work=tmp_path,
        blind=False,
    )
    assert judge.make_chromosome(job)["cases"] == 9
    # Each transcript of a proven gene has its own line, also with one start only.
    names = ("ENST90000000001", "ENST90000000002")
    assert keep.call_args.kwargs["starts"] == dict.fromkeys(names, (False, 0))
    with duckdb.connect() as connection:
        found = connection.read_parquet(str(job.parts["criteria"]))
        rows = found.filter("rule = 'PVS1'").project("state, reason").fetchall()
    assert set(rows) == {("cannot_tell", "transcript_with_no_protein")}


def test_a_chromosome_with_no_change(whole_rig: Config, again: RunFolder) -> None:
    """It gives empty tables with the same columns."""
    for path in (
        *(again.folder / "read" / "calls").glob("chrom=chr21/*"),
        *(again.folder / "annotate").glob("*/chrom=chr21/*"),
    ):
        rewrite(path, "SELECT * FROM old WHERE false")
    assert judge_genome(whole_rig, again)
    with duckdb.connect() as connection:
        for name in judge.ORDER:
            empty, full = (
                connection.read_parquet(
                    str(again.folder / "rules" / name / f"chrom={chrom}/part.parquet")
                )
                for chrom in ("chr21", "chrX")
            )
            assert not empty.fetchall()
            assert (empty.columns, empty.types) == (full.columns, full.types)


def _lose(run: RunFolder) -> None:
    path = run.folder / "annotate" / "gene_facts" / PART
    path.rename(path.with_suffix(".old"))
    list_again(path)


def _double(run: RunFolder) -> None:
    rewrite(
        run.folder / "annotate" / "evidence" / PART,
        "FROM old UNION ALL FROM (FROM old LIMIT 1)",
    )


def _genotype(run: RunFolder) -> None:
    rewrite(run.folder / "read" / "changes" / PART, "FROM old LIMIT 1")


def _word(run: RunFolder) -> None:
    rewrite(
        run.folder / "annotate" / "effects" / PART,
        "SELECT * REPLACE ('odd' AS fastvep_class) FROM old",
    )


@pytest.mark.parametrize(
    ("fault", "says"),
    [
        (_lose, "chr21: a step lost its table gene_facts"),
        (_double, "chr21: not equal: changes with a verdict"),
        (_genotype, "chr21: not equal: verdicts with the genotype"),
        (_word, "chr21: the step stopped with ValueError$"),
    ],
)
def test_faults(
    whole_rig: Config, again: RunFolder, fault: Callable[[RunFolder], None], says: str
) -> None:
    """A table that is not complete stops the step. The text names no change."""
    fault(again)
    with pytest.raises(JudgeError, match=says):
        judge_genome(whole_rig, again)
    assert again.step_facts("rules") is None


def test_another_database(whole_rig: Config, again: RunFolder, tmp_path: Path) -> None:
    """The step refuses a database that the step before did not use."""
    folder = tmp_path / "db"
    folder.mkdir()
    for place in whole_rig.database_folder.iterdir():
        (folder / place.name).symlink_to(place.resolve())
    old = next(folder.glob("clinvar-2*"))
    new = old.resolve()
    old.unlink()
    shutil.copytree(new, old)
    source = old / "SOURCE.json"
    source.write_text(source.read_text().replace('"rows"', ' "rows"', 1))
    write_list(old)
    settings = replace(whole_rig, database_folder=folder)
    with pytest.raises(JudgeError, match=r"another clinvar$"):
        judge_genome(settings, again)


def test_command(
    whole_rig: Config,
    done: RunFolder,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The command names the state. `explain` shows each rule of one change."""
    monkeypatch.setattr(config, "load", lambda _path: whole_rig)
    name = done.folder.name
    assert cli.main(["rules", "--run", name]) == 0
    assert "rules: done, nothing changed" in capsys.readouterr().out
    assert cli.main(["rules", "--run", "never-read"]) == 1
    assert "rules: the step read is not done" in capsys.readouterr().err
    row = next(
        row for row in table(done, "verdicts") if "BA1" in (row["harmless"] or [])
    )
    change = "-".join(map(str, key(row)))
    assert cli.main(["explain", change, "--run", name]) == 0
    text = capsys.readouterr().out
    for rule, found in BOOK.rules.items():
        assert (f"    {rule}" in text) is (found.use != "not_used")
    for part in (
        f"genotype: {row['calls'][0]['zygosity']}",
        "class: benign (one_rule_that_stands_alone)",
        "BA1 alone: frequent_in_one_group",
        "gnomad gnomad 4.1: frequency=0.4",
        "disease: Made-up condition",
        BOOK.checksum,
        "database: clinvar 2027-01-01",
    ):
        assert part in text
    assert cli.main(["explain", "chr1-5", "--run", name]) == 1
    assert "write a change as chr1-12345-A-G" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("answer", "text"),
    [
        (True, "het"),
        (False, "het, the reader marks this row as not sure"),
        (None, "het, the file does not say if the reader is sure of this row"),
    ],
)
def test_explain_how_sure_the_reader_is(answer: bool | None, text: str) -> None:
    """A row with no FILTER word gets its own sentence."""
    call = {"zygosity": "het", "zygosity_reason": None, "filter_pass": answer}
    assert explain._calls([call]) == text


def test_explain_without_an_answer(whole_rig: Config, done: RunFolder) -> None:
    """A change that the person does not carry, and a step that is not done."""
    for change in ("chr21-1-A-G", "chr1-1-A-G"):
        with pytest.raises(explain.ExplainError, match="no such change") as caught:
            explain.explain(done, change)
        assert change not in str(caught.value)
    with pytest.raises(explain.ExplainError, match="write a change"):
        explain.explain(done, "chr99-1-A-G")
    new = RunFolder(whole_rig.results_folder, "never-judged")
    with pytest.raises(StepError, match="rules is not done"):
        explain.explain(new, "chr21-1-A-G")


def test_explain_a_change_with_no_class(done: RunFolder) -> None:
    """It shows the reason and no rule."""
    row = next(row for row in table(done, "verdicts") if row["gene"] is None)
    text = explain.explain(done, "-".join(map(str, key(row))))
    assert "class: no_class (outside_each_gene)" in text
    assert "points" not in text


def test_explain_names_what_nobody_looked_at() -> None:
    """A rule shows each open point. With none it shows no such line."""
    row: dict[str, object] = {
        "rule": "PM5",
        "strength": None,
        "reason": "x",
        "evidence": [],
    }
    assert explain._rule({**row, "not_checked": []}) == ["    PM5: x"]
    assert explain._rule({**row, "not_checked": ["a", "b"]}) == [
        "    PM5: x",
        "        not checked: a, b",
    ]
