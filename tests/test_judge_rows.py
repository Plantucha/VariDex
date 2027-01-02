# SPDX-License-Identifier: Apache-2.0
"""Each fact goes through the step `rules` to its own place, with nothing lost."""

import shutil
from dataclasses import asdict, replace
from pathlib import Path

import duckdb
import pytest
from judged import PART, rewrite

from varidex import annotate, databases, judge, judge_case
from varidex.config import Config
from varidex.rules import criteria, gene_overrides, rulebook
from varidex.rules.answer import Answer, Versions
from varidex.rules.combine import Dropped, Verdict
from varidex.rules.criteria import Case, Gene
from varidex.rules.disease import GeneLimits, Link
from varidex.rules.frequency import Frequency
from varidex.rules.rulebook import Rulebook
from varidex.rules.transcript import Letters, Transcript
from varidex.run_folder import RunFolder

BOOK = rulebook.load()
SITE = {"pos": 100, "ref": "A", "alt": "C"}
MODEL = Transcript("T1", True, ((11, 40), (61, 90), (111, 140)), 11, 139)
LINK = {
    "disease_id": "MONDO:1",
    "inheritance": "AD",
    "classification": "Definitive",
    "disease": "Made-up condition",
}
FACTS = {"gene": "G", "mis_z": 1.5, "clingen": [LINK], "gencc": None}
LIMITS = GeneLimits("made up", highest_frequency=0.5)


def tables(
    rows: list[judge_case.Row], asked: list[tuple[int, int]]
) -> judge_case.Tables:
    """Return the shared facts of a made-up chromosome. Each letter is an A."""

    def near(first: int, last: int) -> Letters:
        asked.append((first, last))
        return lambda begin, end: "A" * (end - begin + 1)

    return judge_case.Tables(
        book=BOOK,
        versions=Versions("c1", "gnomad 2", "r3"),
        constraint="z4",
        places="p5",
        transcripts={"T1": MODEL},
        starts={"T1": (True, 3)},
        reports=judge_case.Reports(rows),
        near=near,
    )


def report(pos: int, words: str, **more: object) -> judge_case.Row:
    """Return one record of ClinVar."""
    row = {"pos": pos, "ref": "A", "alt": "C", "genes": ["G"], "variation_id": pos}
    revel = [
        {"score": 0.9, "transcripts": ["T2"]},
        {"score": 0.3, "transcripts": ["T1"]},
        {"score": 0.4, "transcripts": ["T1", "T2"]},
    ]
    scores = {"stars": 2, "revel": revel, "spliceai": 0.07}
    return {**row, "significance": words, **scores, **more}


def test_links() -> None:
    """Each field of a link stays, and the table gives its source."""
    other = {**LINK, "disease_id": "MONDO:2", "inheritance": "AR"}
    assert judge_case.links({"clingen": [LINK], "gencc": [other]}) == (
        [Link("MONDO:1", "AD", "Definitive", "Made-up condition", "clingen")],
        [Link("MONDO:2", "AR", "Definitive", "Made-up condition", "gencc")],
    )


def test_gene_with_special_rules() -> None:
    """Only a gene on the list says that its own rules exist."""
    genes: dict[str, judge_case.Row] = {
        "E1": {**FACTS, "gene": "G"},
        "E2": {**FACTS, "gene": "H"},
    }
    with duckdb.connect() as made:
        linked = judge._links(made, BOOK, genes, frozenset({"G"}))
        rows = made.sql("SELECT gene_id, special FROM links ORDER BY 1").fetchall()
    assert linked == ["E1", "E2"]
    assert rows == [("E1", True), ("E2", False)]


def test_gene() -> None:
    """The gene has its transcript, its disease, its versions and its limits."""
    asked: list[tuple[int, int]] = []
    one = judge_case.OneGene(tables([], asked), FACTS, "chr1", "T1", LIMITS)
    gene = one.gene
    assert asked == [(11, 140)]
    assert (gene.name, gene.model, gene.tables) == ("G", MODEL, "p5")
    assert gene.versions == Versions("c1", "gnomad 2", "r3")
    assert gene.disease.proven
    assert gene.disease.limits == LIMITS
    assert gene.constraint
    assert asdict(gene.constraint) == {
        "source": "gnomad_constraint",
        "version": "z4",
        "value": "1.5",
    }
    assert (gene.clinical_start, gene.other_starts) == (True, 3)


def test_gene_with_few_facts() -> None:
    """A transcript that makes no protein has no start, and no Z score is None."""
    facts = {**FACTS, "gene": None, "mis_z": None}
    gene = judge_case.OneGene(tables([], []), facts, "chr1", "T9", None).gene
    assert (gene.name, gene.model, gene.constraint) == ("", None, None)
    assert (gene.clinical_start, gene.other_starts) == (False, 0)
    assert gene.others() == []


def test_others() -> None:
    """Each harmful record in the transcript is there, with the scores of ours."""
    rows = [
        report(10, "Pathogenic"),
        report(11, "Pathogenic"),
        report(12, "Benign"),
        report(13, "Pathogenic", genes=["H"]),
        report(62, "Likely_pathogenic", revel=[], spliceai=None, stars=None),
        report(140, "Pathogenic"),
        report(141, "Pathogenic"),
    ]
    one = judge_case.OneGene(tables(rows, []), FACTS, "chr1", "T1", None)
    found = one.gene.others()
    assert [(other.name, other.record, other.stars) for other in found] == [
        ("chr1-11-A-C", 11, 2),
        ("chr1-62-A-C", 62, None),
        ("chr1-140-A-C", 140, 2),
    ]
    assert [(other.revel, other.spliceai) for other in found] == [
        (0.4, 0.07),
        (None, None),
        (0.4, 0.07),
    ]
    assert all(other.losses and other.classes for other in found)


def test_case() -> None:
    """Each number of gnomAD goes to the field with its name."""
    row = {
        "chrom": "chr1",
        **SITE,
        "reports": [{"variation_id": 7, "significance": "Pathogenic", "stars": 2}],
        "revel": 0.21,
        "spliceai": 0.22,
        "phylop_highest": 0.23,
        "phylop_mean": 0.24,
        "frequency_state": "found",
        "not_read_reason": "a reason",
        "allele_number": 31,
        "highest_allele_number": 32,
        "af": 0.33,
        "af_grpmax": 0.34,
        "an_grpmax": 35,
        "fafmax_faf95_max": 0.36,
        "nhomalt": 37,
        "hemizygotes": 38,
        "repeat_classes": ["LINE"],
    }
    case = judge_case.OneGene(tables([], []), FACTS, "chr1", "T1", None).case(row)
    assert case.at == Frequency(
        change="chr1-100-A-C",
        version="gnomad 2",
        state="found",
        not_read_reason="a reason",
        alleles=31,
        highest_alleles=32,
        frequency=0.33,
        group_frequency=0.34,
        group_alleles=35,
        lowest_frequency=0.36,
        homozygotes=37,
        hemizygotes=38,
        repeat_classes=frozenset({"LINE"}),
    )
    assert (case.tested.name, case.tested.gene) == ("chr1-100-A-C", "G")
    assert case.tested.records == {7}
    assert (case.tested.revel, case.tested.spliceai) == (0.21, 0.22)
    assert (case.phylop_highest, case.phylop_mean) == (0.23, 0.24)
    assert case.clinvar_harmful


@pytest.fixture
def job(whole_rig: Config, done: RunFolder, tmp_path: Path) -> judge.Job:
    """Return the work for chr21, where each second change has another transcript."""
    found = databases.find(whole_rig, judge.SOURCES)
    genes = tmp_path / "genes"
    shutil.copytree(found.folders["genes-ensembl"], genes)
    rewrite(
        genes / "transcripts.parquet",
        "SELECT * REPLACE (true AS mane_select, false AS mane_plus_clinical) FROM old"
        " UNION ALL SELECT * REPLACE ('A2' || transcript AS transcript,"
        " false AS mane_select, true AS mane_plus_clinical) FROM old",
    )
    rewrite(
        genes / "exons.parquet",
        "FROM old UNION ALL SELECT * REPLACE ('A2' || transcript AS transcript)"
        " FROM old",
    )
    given = {
        name: done.folder / step / part / PART
        for name, (step, part) in judge.GIVEN.items()
    }
    given["effects"] = tmp_path / "effects.parquet"
    shutil.copy(done.folder / annotate.STEP / "effects" / PART, given["effects"])
    rewrite(
        given["effects"],
        "SELECT * REPLACE (CASE WHEN pos % 2 = 0 THEN 'A2' ELSE '' END"
        " || transcript AS transcript) FROM old",
    )
    parts = {name: tmp_path / "run" / "rules" / name / PART for name in judge.ORDER}
    for place in parts.values():
        place.parent.mkdir(parents=True)
    folders = {**found.folders, "genes-ensembl": genes}
    return judge.Job(
        "chr21", given, replace(found, folders=folders), parts, tmp_path, blind=False
    )


def test_each_field_of_a_verdict(
    job: judge.Job, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The table has what the judge said, and the judge had the facts of the gene."""
    asked: list[tuple[Case, Gene]] = []
    real = criteria.judge
    nowhere = tmp_path / "nowhere"
    # A private row in the folder of the person who starts the program is a fault.
    nowhere.mkdir(mode=0o500)
    monkeypatch.chdir(nowhere)

    def spy(book: Rulebook, case: Case, gene: Gene) -> tuple[list[Answer], Verdict]:
        asked.append((case, gene))
        answers, verdict = real(book, case, gene)
        number = len(asked)
        mine = replace(
            verdict,
            name="benign",
            reason=f"reason {number}",
            points=number,
            harmful=(f"harmful {number}",),
            harmless=(f"harmless {number}",),
            dropped=(Dropped("PM2", f"made up {number}"),),
            against_clinvar=number % 2 == 0,
        )
        return answers, mine

    monkeypatch.setattr(criteria, "judge", spy)
    with duckdb.connect() as connection:
        genes = connection.read_parquet(str(job.given["gene_facts"]))
        names = [name for (name,) in genes.select("gene").fetchall()]
    limits = {name: GeneLimits(f"source of {name}") for name in names}
    mine = gene_overrides.Overrides(limits, frozenset())
    monkeypatch.setattr(gene_overrides, "load", lambda: mine)
    with duckdb.connect() as connection:
        counts = judge.make_tables(connection, job)
    with duckdb.connect() as connection:
        found = connection.read_parquet(f"{tmp_path}/run/rules/verdicts/*/*.parquet")
        rows = {
            row["points"]: row
            for row in (
                dict(zip(found.columns, values, strict=True))
                for values in found.fetchall()
            )
            if row["points"] is not None
        }
    assert sorted(rows) == list(range(1, len(asked) + 1))
    assert len({gene.model.name for _, gene in asked if gene.model}) == 4
    for number, (case, gene) in enumerate(asked, 1):
        row = rows[number]
        assert judge_case.change_name(row) == case.tested.name
        assert gene.model
        assert (row["transcript"], row["gene"]) == (gene.model.name, gene.name)
        assert row["class"] == "benign"
        assert row["reason"] == f"reason {number}"
        assert row["harmful"] == [f"harmful {number}"]
        assert row["harmless"] == [f"harmless {number}"]
        assert row["dropped"] == [{"rule": "PM2", "reason": f"made up {number}"}]
        assert row["against_clinvar"] is (number % 2 == 0)
        assert row["clinvar_harmful"] is case.clinvar_harmful
        theirs = row["fastvep_class"]
        assert row["far_from_fastvep"] is judge_case.far_from_fastvep("benign", theirs)
        assert row["effects"] == sorted({loss.kind for loss in case.tested.losses})
    far = sum(bool(row["far_from_fastvep"]) for row in rows.values())
    assert counts["far_from_fastvep"] == far > 0
    assert counts["classes"]["benign"] == counts["cases"] == len(asked)
    assert counts["changes"] > counts["cases"]
    versions = {name: text.split()[0] for name, text in job.found.versions.items()}
    for _, gene in asked:
        assert gene.versions == Versions(
            versions["clinvar"],
            f"gnomad {versions['gnomad-exomes']}",
            versions["revel"],
        )
        assert gene.tables == (
            f"genes-ensembl {versions['genes-ensembl']},"
            f" gnomad {versions['gnomad-exomes']},"
            f" repeatmasker {versions['repeatmasker']}"
        )
        assert gene.disease.limits == limits[gene.name]
        assert all(other.name.startswith("chr21-") for other in gene.others())
        if gene.constraint:
            assert gene.constraint.version == versions["gnomad-constraint"]
    assert any(gene.constraint for _, gene in asked)
    assert any(gene.others() for _, gene in asked)
    # The conservation of a place comes from the sites of gnomAD.
    assert any(case.phylop_highest is not None for case, _ in asked)
    assert not list(tmp_path.glob("*.ndjson"))
