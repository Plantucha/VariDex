# SPDX-License-Identifier: Apache-2.0
"""The reading of a finished run: the words, the page of a finding, the hidden ones."""

from dataclasses import replace
from pathlib import Path

import duckdb
import pytest
from page_reader import Shown

from varidex import config, databases
from varidex.page import changes_sql, results, texts, views
from varidex.page.book import Book
from varidex.page.filters import Filters
from varidex.page.grades import Record, grade
from varidex.page.results import Results
from varidex.rules import rulebook
from varidex.run_folder import RunFolder

ENOUGH = rulebook.load().limits["clinvar.stars"]
CONFLICT = "Conflicting_classifications_of_pathogenicity"


def table(folder: Path, name: str, order: str) -> None:
    """Write one table of a made-up run."""
    path = folder / name / "chrom=made" / "part.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect() as connection:
        connection.execute(f"COPY ({order}) TO '{path}'")


@pytest.fixture
def places(whole_rig: config.Config) -> dict[str, Path]:
    """Return the folder of each database of the page."""
    return databases.find(whole_rig, results.DATABASES).folders


@pytest.fixture
def tables(done: RunFolder, places: dict[str, Path]) -> Results:
    """Return the tables of the made-up person."""
    return Results(done.folder, places)


@pytest.mark.parametrize(
    ("records", "ours", "linked", "said"),
    [
        ([("Pathogenic", 3)], "uncertain", True, "strong differs finding alarming"),
        ([("Pathogenic", 3)], "no_class", False, "moderate finding alarming"),
        ([("Likely_pathogenic", 2)], "pathogenic", True, "moderate finding alarming"),
        ([("Pathogenic", 1)], "uncertain", True, "weak differs few_stars alarming"),
        ([("Pathogenic", None)], "no_class", True, "weak few_stars alarming"),
        ([(CONFLICT, 1)], "uncertain", True, "conflicting differs"),
        (
            [("Benign", 2), ("Pathogenic", 2)],
            "no_class",
            True,
            "conflicting finding alarming",
        ),
        (
            [(CONFLICT, 1), ("Pathogenic", 2)],
            "no_class",
            True,
            "conflicting finding alarming",
        ),
        ([("Benign", 4), ("Uncertain_significance", 1)], "uncertain", True, "weak"),
        ([("Pathogenic/Benign", 2)], "uncertain", True, "conflicting differs"),
        ([("Benign/Likely_benign", 3)], "benign", True, "strong"),
        ([("Benign", 2)], "uncertain", True, "moderate differs"),
        ([("Benign|risk_factor", 2)], "benign", True, "moderate alarming"),
        ([("Uncertain_significance", 1)], "uncertain", True, "weak"),
        ([("Uncertain_significance", 1)], "benign", True, "moderate differs"),
        ([("drug_response", 3)], "uncertain", True, "weak"),
        ([], "uncertain", True, "unknown"),
        ([], "no_class", False, "unknown"),
        ([], "likely_pathogenic", True, "moderate finding alarming"),
    ],
)
def test_grade(
    records: list[tuple[str, int | None]], ours: str, linked: bool, said: str
) -> None:
    """Each word comes from the table of the About page, and no record hides one."""
    made = grade([Record(*record) for record in records], ours, ENOUGH, linked=linked)
    flags = ("differs", "finding", "few_stars", "alarming")
    shown = [made.evidence, *(name for name in flags if getattr(made, name))]
    assert shown == said.split()
    assert (made.clinvar is None) == (not records)


@pytest.mark.parametrize(
    "word", ["risk_factor", "Established_risk_allele", "Likely_risk_allele"]
)
def test_words_of_a_risk(word: str) -> None:
    """A word for a higher risk can tell of a disease of adult life."""
    for said in (word, f"Uncertain_significance|{word}"):
        assert grade([Record(said, 1)], "uncertain", ENOUGH, linked=True).alarming
    assert not grade(
        [Record("Uncertain_risk_allele", 1)], "", ENOUGH, linked=True
    ).alarming


def test_first_record() -> None:
    """A change shows its harmful record, and then the one with more stars."""
    records = [Record("Benign", 3), Record("Pathogenic", 1), Record("Pathogenic", 2)]
    made = grade(records, "uncertain", ENOUGH, linked=True)
    assert (made.clinvar, made.stars) == ("Pathogenic", 2)
    made = grade(records[:1], "uncertain", ENOUGH, linked=True)
    assert (made.clinvar, made.stars, made.side) == ("Benign", 3, "harmless")


@pytest.mark.parametrize(
    ("modes", "held", "harmful", "page"),
    [
        ("dominant", "one", 1, "serious"),
        ("dominant", "one", 2, "serious"),
        ("dominant", "both", 0, "serious"),
        ("recessive", "both", 0, "serious"),
        ("recessive", "only", 0, "serious"),
        ("recessive", "each", 0, "serious"),
        ("recessive", "unknown", 0, "serious"),
        ("recessive", "one", 1, "carrier"),
        ("recessive", "one", 2, "pair"),
        ("recessive dominant", "one", 1, "serious"),
        ("recessive unknown", "one", 1, "serious"),
        ("semidominant", "one", 1, "serious"),
        ("x_linked", "one", 1, "serious"),
        ("", "one", 1, "serious"),
    ],
)
def test_place(modes: str, held: str, harmful: int, page: str) -> None:
    """The copies and the disease together give the page."""
    assert results.place(frozenset(modes.split()), held, harmful) == page


def test_copies() -> None:
    """Two rows that disagree, or a row with no answer, give no number of copies."""
    words = {"het": "one", "two_forms": "one", "hom": "both", "hemi": "only"}
    for zygosity, copies in words.items():
        assert results.copies([{"zygosity": zygosity}]) == copies
    for rows in (None, [], [{"zygosity": None}]):
        assert results.copies(rows) == "unknown"
    assert results.copies([{"zygosity": "het"}, {"zygosity": "hom"}]) == "unknown"


def test_first_list() -> None:
    """The list has its source, and no gene stands there twice."""
    found = results.first_list()
    assert len(found["genes"]) == len(set(found["genes"])) == 84
    assert found["genes"] == sorted(found["genes"])
    assert found["doi"].startswith("10.1016/")


def test_findings(tables: Results) -> None:
    """Each harmful change stands on its page, and the one of adult life on none."""
    shown = {(one.row["gene"], one.place, one.copies) for one in tables.findings()}
    assert shown == {("MADEUP1", "serious", "one"), ("MADEUP2", "pair", "one")}
    assert [one.row["file"] for one in tables.findings()].index("poor") == 5
    assert tables.hidden() == {"findings": 1, "lines": 1}
    before = tables.counts()
    tables.open(on=True)
    opened = [one for one in tables.findings() if one.row["gene"] == "MADEUP3"]
    assert [(one.place, one.copies, one.row["class"]) for one in opened] == [
        ("serious", "only", "no_class")
    ]
    assert tables.hidden() == {"findings": 1, "lines": 1}
    assert tables.counts()["listed"] == before["listed"] + 1
    tables.open(on=False)
    assert tables.counts() == before


def test_gene_without_facts(tables: Results) -> None:
    """A change outside each gene has no known disease, so it needs the notice."""
    assert tables.gene(None).notice.needed
    assert tables.gene("ENSG_ABSENT") == results.NO_GENE
    names = tables.ask("SELECT DISTINCT gene_id FROM visible WHERE gene = 'MADEUP1'")
    assert not tables.gene(names[0]["gene_id"]).notice.needed


def test_related_age(done: RunFolder, places: dict[str, Path], tmp_path: Path) -> None:
    """A disease with no number at Orphanet borrows the age of a related one."""
    with duckdb.connect() as connection:
        connection.execute(
            "COPY (SELECT 'MONDO:1' AS disease_id, '1' AS code) TO"
            f" '{tmp_path}/numbers.parquet'"
        )
    made = Results(done.folder, {**places, "gencc-orphanet": tmp_path})
    found = {one.row["gene"]: one.gene.notice for one in made.findings()}
    assert {name: (x.needed, x.related) for name, x in found.items()} == {
        "MADEUP1": (False, True),
        "MADEUP2": (False, True),
    }


VERDICT = """SELECT 'chr1' AS chrom, 5 AS pos, 'A' AS ref, '{alt}' AS alt,
    '{gene}' AS gene, {gene_id} AS gene_id, 'T' AS transcript, 'c' AS hgvsc,
    'p' AS hgvsp, ['missense_variant', 'made_up'] AS terms, '{own}' AS class,
    'r' AS reason, 8 AS points, [''] AS harmful, [''] AS harmless,
    false AS special_rules_exist,
    [{{'src_row': {row}, 'zygosity': '{held}'}}] AS calls,
    [{{'name': 'x'}}] AS diseases"""


def small_run(
    folder: Path, verdicts: list[dict[str, str]], said: str = "Pathogenic"
) -> Path:
    """Write a run with some verdicts. Gene G1 is young and recessive, G2 is adult."""
    rows = [VERDICT.format(**{"held": "two_forms", **row}) for row in verdicts]
    table(folder, "rules/verdicts", " UNION ALL ".join(rows))
    table(
        folder,
        "annotate/clinvar",
        "SELECT 'chr1' AS chrom, 5 AS pos, 'A' AS ref, 'T' AS alt,"
        f" '{said}' AS significance, 1 AS stars, 0 AS variation_id",
    )
    table(
        folder,
        "read/quality",
        "SELECT 'chr1' AS chrom, 5 AS pos, 'A' AS ref, 'C' AS alt,"
        " unnest(['clear', 'poor']) AS word",
    )
    link = (
        "[{{'disease_id': 'MONDO:9000000{0}', 'inheritance': '{1}', 'disease': 'x',"
        " 'classification': 'Definitive'}}]"
    )
    table(
        folder,
        "annotate/gene_facts",
        " UNION ALL ".join(
            f"SELECT 'G{at}' AS gene_id, 'HGNC:9000000{number}' AS hgnc_id,"
            f" {link.format(number, mode)} AS clingen, NULL::{kind}[] AS gencc"
            for at, number, mode, kind in (
                (1, 2, "AR", "STRUCT(a INTEGER)"),
                (2, 3, "XL", "STRUCT(a INTEGER)"),
            )
        ),
    )
    return folder


def test_two_forms_at_one_place(tmp_path: Path, places: dict[str, Path]) -> None:
    """Two harmful forms of one row stand on the two copies, so nobody asks a parent."""
    row = {"gene": "ONE", "gene_id": "'G1'", "own": "likely_pathogenic"}
    made = Results(
        small_run(
            tmp_path,
            [{**row, "alt": "C", "row": "1"}, {**row, "alt": "G", "row": "1"}],
        ),
        places,
    )
    found = [(one.copies, one.place, one.row["file"]) for one in made.findings()]
    assert found == [("each", "serious", "unknown"), ("each", "serious", "poor")]
    other = small_run(
        tmp_path / "other",
        [{**row, "alt": "C", "row": "1"}, {**row, "alt": "G", "row": "2"}],
    )
    assert [one.place for one in Results(other, places).findings()] == ["pair"] * 2


@pytest.mark.parametrize("other", ["'G2'", "NULL"])
def test_change_in_two_genes(
    other: str, tmp_path: Path, places: dict[str, Path]
) -> None:
    """A change that one gene hides stands in no gene, or its other row shows it."""
    row = {"alt": "C", "row": "1", "own": "pathogenic"}
    run = small_run(
        tmp_path,
        [
            {**row, "gene": "ONE", "gene_id": "'G1'"},
            {**row, "gene": "TWO", "gene_id": other},
        ],
    )
    made = Results(run, places)
    assert (made.findings(), made.counts()["listed"]) == ([], 0)
    assert made.hidden() == {"findings": 2, "lines": 2}
    made.open(on=True)
    assert len(made.findings()) == 2


@pytest.mark.parametrize("gene_id", ["'G2'", "NULL"])
@pytest.mark.parametrize(
    ("forms", "why"),
    [
        (
            "C",
            (
                "This result can tell of a disease of adult life, or we do not know the"
                " disease or its age."
            ),
        ),
        (
            "CG",
            (
                "These results can tell of diseases of adult life, or we do not know"
                " the disease or its age."
            ),
        ),
    ],
)
def test_words_do_not_tell_the_reason(
    book: Book,
    gene_id: str,
    forms: str,
    why: str,
    tmp_path: Path,
    places: dict[str, Path],
) -> None:
    """A known disease of adult life and no known disease give the same words."""
    row = {"gene": "ONE", "gene_id": gene_id, "row": "1", "own": "pathogenic"}
    made = Results(small_run(tmp_path, [{**row, "alt": alt} for alt in forms]), places)
    assert made.hidden()["lines"] == len(forms)
    table(tmp_path, "read/changes", "SELECT 1 AS number")
    answer = views.Views(replace(book, results=made))
    for name in ("start", "all", "notice"):
        shown = " ".join(Shown(answer({"view": name})["main"]).parts)
        assert shown.count(why) == 1, name


def test_gene_with_a_small_letter(tmp_path: Path, places: dict[str, Path]) -> None:
    """A search finds a gene whose name has a small letter, as each open frame has."""
    row = {"alt": "T", "row": "1", "gene_id": "'G1'", "own": "uncertain"}
    made = Results(small_run(tmp_path, [{**row, "gene": "C1orf7"}]), places)
    for word, number in {"c1orf7": 1, "C1orf7": 1, "c1o*": 1, "c1orf": 0}.items():
        values = Filters.of({"gene": word}, texts.load()).values()
        assert made.ask(changes_sql.NUMBER_SQL, **values)[0]["lines"] == number, word


def test_one_copy_beside_both(tmp_path: Path, places: dict[str, Path]) -> None:
    """Only changes on one copy make a pair. A finding is no entry of few stars."""
    row = {"gene": "ONE", "gene_id": "'G1'", "own": "pathogenic"}
    run = small_run(
        tmp_path,
        [
            {**row, "alt": "C", "row": "1", "held": "hom"},
            {**row, "alt": "T", "row": "2", "held": "het"},
        ],
    )
    made = Results(run, places)
    assert {one.copies: one.place for one in made.findings()} == {
        "both": "serious",
        "one": "carrier",
    }
    assert [one.row["few_stars"] for one in made.findings()].count(True) == 1
    assert made.counts()["few_stars"] == 0


@pytest.mark.parametrize(
    "said", [CONFLICT, "Pathogenic/Benign", "Uncertain_significance"]
)
@pytest.mark.parametrize(
    ("sent", "hidden"),
    [
        (["Likely benign", "Pathogenic, low penetrance"], True),
        (["Benign", "Likely risk allele"], True),
        (["Benign", "Pathogenic/Likely pathogenic"], True),
        (["Benign/Likely benign", "Uncertain significance"], False),
        ([], None),
        (["not provided", "conflicting data from submitters", None], None),
    ],
)
def test_conflict_in_a_gene_of_adult_life(
    said: str,
    sent: list[str | None],
    hidden: bool | None,
    tmp_path: Path,
    places: dict[str, Path],
) -> None:
    """A conflict stays hidden when a laboratory says harmful, or when nobody can see.

    None as the answer: only a conflict needs the entries.
    """
    row = {"alt": "T", "row": "1", "gene": "TWO", "gene_id": "'G2'", "own": "uncertain"}
    run = small_run(tmp_path, [row], said)
    with duckdb.connect() as connection:
        connection.execute("CREATE TABLE sent (variation_id INTEGER, says VARCHAR)")
        connection.execute("INSERT INTO sent VALUES (5, 'Pathogenic')")
        for says in sent:
            connection.execute("INSERT INTO sent VALUES (0, ?)", [says])
        connection.execute(f"COPY sent TO '{tmp_path}/submissions.parquet'")
    made = Results(run, {**places, "clinvar-submissions": tmp_path})
    wanted = said != "Uncertain_significance" if hidden is None else hidden
    assert made.hidden()["lines"] == wanted
    assert made.counts()["listed"] == 1 - wanted
    made.open(on=True)
    assert made.ask("SELECT effect FROM visible") == [{"effect": "missense_variant"}]


def test_order_of_the_findings(tables: Results) -> None:
    """Strong evidence stands first, and a poor place in the file stands last."""
    found = [(one.row["file"], one.row["evidence"]) for one in tables.findings()]
    clear = [evidence for file, evidence in found if file != "poor"]
    assert clear == ["strong", *["moderate"] * 4]
    assert found[-1] == ("poor", "strong")


def test_each_row_equals_the_run(tables: Results) -> None:
    """Each shown change has the words of its verdict, and no other change is there."""
    files = tables.files("rules", "verdicts")
    clinvar = tables.files("annotate", "clinvar")
    right = tables.ask(
        "SELECT concat_ws('-', chrom, pos, ref, alt) AS change, gene, class, points,"
        " terms[1] AS effect FROM read_parquet($files) WHERE class <> 'no_class' OR"
        " concat_ws('-', chrom, pos, ref, alt) IN (SELECT concat_ws('-', chrom, pos,"
        " ref, alt) FROM read_parquet($clinvar) WHERE significance IS NOT NULL)"
        " ORDER BY ALL",
        files=files,
        clinvar=clinvar,
    )
    tables.open(on=True)
    order = "SELECT change, gene, class, points, effect FROM visible ORDER BY ALL"
    assert tables.ask(order) == right
    assert len({row["effect"] for row in right}) > 3
    every = tables.ask("SELECT count(*) AS n FROM read_parquet($f)", f=files)
    assert len(right) < every[0]["n"]
    judged = {row["change"] for row in right if row["class"] != "no_class"}
    unsure = {row["change"] for row in right if row["class"] == "uncertain"}
    counts = tables.counts()
    assert (counts["judged"], counts["uncertain"]) == (len(judged), len(unsure))
    assert len(judged) > len(unsure) > 0
