# SPDX-License-Identifier: Apache-2.0
"""The questions of the step `annotate`, each with a few rows written by hand."""

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import duckdb
import pytest

from varidex import annotate_sql, fastvep
from varidex.annotate import ask

FAR = "upstream_gene_variant"
# Name, gene, biotype, MANE Select, MANE Plus Clinical, canonical, coding length.
Transcript = tuple[str, str, str, bool, bool, bool, int | None]
SELECT: Transcript = ("T_SELECT", "G1", "protein_coding", True, False, True, 300)
PLUS: Transcript = ("T_PLUS", "G1", "protein_coding", False, True, False, 900)
CANONICAL: Transcript = ("T_CANON", "G2", "protein_coding", False, False, True, 90)
LONG: Transcript = ("T_LONG", "G3", "protein_coding", False, False, False, 800)
SHORT: Transcript = ("T_SHORT", "G3", "protein_coding", False, False, False, 200)
NO_CODE: Transcript = ("T_RNA", "G4", "lncRNA", False, False, False, None)
SECOND: Transcript = ("T_SECOND", "G5", "protein_coding", True, False, True, 100)


def letters(*places: int, state: str = "carried") -> list[tuple[Any, ...]]:
    """Return one change of a single letter at each place."""
    return [("chr1", place, "A", "G", "snv", state) for place in places]


class Questions:
    """A small database and the files that the questions read."""

    def __init__(self, folder: Path) -> None:
        """Use an empty database in memory."""
        self.folder = folder
        self.connection = duckdb.connect()
        self.values: dict[str, object] = {
            "chrom": "chr1",
            "severity": list(annotate_sql.SEVERITY),
            "impacts": annotate_sql.IMPACTS,
        }

    def file(self, name: str, columns: str, rows: list[tuple[Any, ...]]) -> None:
        """Write a table of a source. `columns` has a name and a type for each."""
        self.connection.execute(f"CREATE TEMP TABLE file_{name} ({columns})")
        table = self.connection.table(f"file_{name}")
        for row in rows:
            table.insert(row)
        table.write_parquet(str(self.folder / f"{name}.parquet"))
        self.values[name] = str(self.folder / f"{name}.parquet")

    def ask(self, question: str, **more: object) -> None:
        """Ask one question of the step."""
        ask(self.connection, question, self.values | more)

    def rows(self, table: str, columns: str) -> list[tuple[Any, ...]]:
        """Return columns of a table that a question made."""
        return self.connection.table(table).select(columns).fetchall()

    def changes(self, *rows: tuple[Any, ...]) -> None:
        """Write the changes of the person: chrom, pos, ref, alt, kind and state."""
        self.file(
            "changes",
            "chrom TEXT, pos INT, ref TEXT, alt TEXT, kind TEXT, state TEXT",
            list(rows),
        )
        self.ask(annotate_sql.ASKED_SQL)

    def effects(
        self, *rows: tuple[Transcript | None, str, str, int | None]
    ) -> list[tuple[Any, ...]]:
        """Return the effects of one change, from a transcript and what it says."""
        self.changes(*letters(10))
        self.file(
            "transcripts",
            "transcript TEXT, gene_id TEXT, biotype TEXT, mane_select BOOL,"
            " mane_plus_clinical BOOL, canonical BOOL, coding_length INT,"
            " chrom TEXT, version INT",
            [
                # The shared ends of X and Y give one name on two chromosomes.
                (*row[0], chrom, 1)
                for row in rows
                if row[0]
                for chrom in ("chr1", "chrY")
            ],
        )
        fastvep.load_nothing(self.connection)
        said = self.connection.table("said")
        for transcript, terms, impact, distance in rows:
            facts = dict.fromkeys(said.columns) | {
                "id": 1,
                "terms": terms,
                "impact": impact,
                "distance": distance,
            }
            if transcript:
                facts |= {"transcript": transcript[0], "gene_id": transcript[1]}
            said.insert(list(facts.values()))
        self.ask(annotate_sql.EFFECTS_SQL)
        return self.rows(
            "effects", "transcript, main, main_reason, main_of_gene, stronger_than_main"
        )


@pytest.fixture
def questions(tmp_path: Path) -> Questions:
    """Return a small database."""
    return Questions(tmp_path)


MISSENSE, SILENT = ("missense_variant", "MODERATE"), ("synonymous_variant", "LOW")
STOP, INTRON = ("stop_gained", "HIGH"), ("intron_variant", "MODIFIER")
NEAR = (FAR, "MODIFIER")


@pytest.mark.parametrize(
    ("rows", "name", "reason", "stronger"),
    [
        (
            [(SHORT, *STOP, None), (PLUS, *MISSENSE, None), (SELECT, *SILENT, None)],
            "T_SELECT",
            "mane_select",
            {"T_SHORT", "T_PLUS"},
        ),
        (
            [(CANONICAL, *STOP, None), (PLUS, *SILENT, None)],
            "T_PLUS",
            "mane_plus_clinical",
            {"T_CANON"},
        ),
        ([(LONG, *STOP, None), (CANONICAL, *STOP, None)], "T_CANON", "canonical", ()),
        (
            [(SHORT, *STOP, None), (LONG, *STOP, None), (NO_CODE, *INTRON, None)],
            "T_LONG",
            "longest_coding",
            (),
        ),
        ([(NO_CODE, *INTRON, None)], "T_RNA", "no_coding_transcript", ()),
        ([(None, "intergenic_variant", "MODIFIER", None)], None, "no_transcript", ()),
        # A transcript that holds the change goes before a better one beside it.
        ([(SELECT, *NEAR, 90), (NO_CODE, *INTRON, None)], "T_RNA", None, ()),
        ([(SELECT, *NEAR, 90), (SECOND, *NEAR, 80)], "T_SECOND", "mane_select", ()),
        # Of two main transcripts, the one with the worse effect.
        ([(SELECT, *INTRON, None), (SECOND, *STOP, None)], "T_SECOND", None, ()),
    ],
)
def test_main_transcript(
    questions: Questions,
    rows: list[tuple[Transcript | None, str, str, int | None]],
    name: str | None,
    reason: str | None,
    stronger: set[str],
) -> None:
    """One transcript is the main one, and a stronger effect of another is marked."""
    found = questions.effects(*rows)
    (main,) = (row for row in found if row[1])
    assert main[0] == name
    assert reason in (None, main[2])
    assert [row[2] for row in found if not row[1]] == [None] * (len(rows) - 1)
    assert {row[0] for row in found if row[4]} == set(stronger)
    genes = {transcript[1] for transcript, *_ in rows if transcript}
    assert sum(row[3] for row in found) == len(genes)


def test_new_word_and_unknown_transcript(questions: Questions) -> None:
    """A word that the order does not have is counted, and so is a new transcript."""
    questions.effects((SELECT, "missense_variant&new_word", "MODERATE", None))
    assert questions.rows("effects", "new_terms, in_ensembl, terms") == [
        (1, True, ["missense_variant", "new_word"])
    ]


def test_asked_changes(questions: Questions) -> None:
    """Each carried change is there one time, with the bases that it touches."""
    questions.changes(
        *letters(30, 30),
        ("chr1", 10, "ACT", "A", "del", "carried"),
        ("chr1", 20, "A", "AC", "ins", "carried"),
        ("chr1", 40, "AC", "GT", "mnv", "carried"),
        *letters(50, state="not_carried"),
        *letters(60, state="not_read"),
    )
    assert questions.rows("asked", "id, pos, alt, first, last") == [
        (1, 10, "A", 11, 12),
        (2, 20, "AC", 20, 21),
        (3, 30, "G", 30, 30),
        (4, 40, "GT", 40, 41),
    ]


def _evidence(
    questions: Questions,
    *changes: tuple[Any, ...],
    has_sites: bool = True,
    sites: Sequence[tuple[int, float | None, float | None]] = (),
    revel: Sequence[tuple[int, list[str]]] = (),
    alphamissense: Sequence[tuple[int, str]] = (),
) -> dict[int, tuple[Any, ...]]:
    """Return state, reason and allele number of each position."""
    chrom = changes[0][0]
    questions.values["chrom"] = chrom
    questions.changes(*changes)
    asked = questions.connection.table("asked")
    asked.select("*, pos > 900 AS par").create_view("placed")
    place = "chrom TEXT, pos INT, ref TEXT, alt TEXT"
    numbers = [(chrom, pos, 1000) for pos in range(1, 1000) if pos not in (51, 52, 70)]
    numbers += [
        (chrom, 51, 499),
        (chrom, 70, 500),
        (chrom, 1001, 1000),
        ("chr9", 52, 1000),
    ]
    questions.file("numbers", "chrom TEXT, pos INT, an INT", numbers)
    questions.file(
        "highest",
        "chrom TEXT, par BOOL, highest INT",
        [(chrom, False, 1000), (chrom, True, 2001), ("chr9", False, 1)],
    )
    questions.file(
        "revel",
        f"{place}, score DOUBLE, aa_ref TEXT, aa_alt TEXT, transcripts TEXT[]",
        [(chrom, pos, "A", "G", 0.5, "K", "E", names) for pos, names in revel],
    )
    questions.file(
        "alphamissense",
        f"{place}, score DOUBLE, class TEXT,"
        " transcript_id TEXT, protein_variant TEXT, uniprot_id TEXT",
        [
            (chrom, pos, "A", "G", 0.5, "x", name, "K1E", "P1")
            for pos, name in alphamissense
        ],
    )
    questions.file(
        "repeats",
        "chrom TEXT, first INT, last INT, name TEXT, class TEXT, family TEXT",
        [
            (chrom, 12, 12, "AluY", "SINE", "Alu"),
            (chrom, 50, 50, "AluY", "SINE", "Alu"),
            ("chr9", 1, 999, "no", "no", "no"),
        ],
    )
    connection = questions.connection
    connection.execute(
        f"CREATE TABLE sites ({place}, filter TEXT, phylop DOUBLE,"
        " spliceai_ds_max DOUBLE)"
    )
    connection.table("sites").insert((chrom, 30, "A", "T", "PASS", 1.0, 0.5))
    for pos, phylop, spliceai in sites:
        connection.table("sites").insert(
            (chrom, pos, "A", "G", "PASS", phylop, spliceai)
        )
    connection.execute(
        "CREATE TABLE effects AS SELECT *, 'T' AS transcript, true AS main FROM asked"
    )
    questions.ask(annotate_sql.EVIDENCE_SQL, has_sites=has_sites)
    return {
        row[0]: row[1:]
        for row in questions.rows(
            "evidence",
            "pos, frequency_state, not_read_reason, allele_number, len(repeats)",
        )
    }


def test_absent_from_gnomad(questions: Questions) -> None:
    """Only a place that gnomAD read well supports an absence."""
    found = _evidence(
        questions,
        ("chr1", 10, "ACT", "A", "del", "carried"),
        ("chr1", 12, "A", "AT", "ins", "carried"),
        *letters(13, 30, 52, 70, 1001),
        ("chr1", 40, "AC", "GT", "mnv", "carried"),
        ("chr1", 50, "AC", "A", "del", "carried"),
        ("chr1", 51, "A", "AC", "ins", "carried"),
        ("chr1", 60, "AC", "GTT", "other", "carried"),
    )
    read, not_read = "absent_and_read", "absent_not_read"
    assert found == {
        10: (read, None, 1000, 1),
        12: (read, None, 1000, 1),
        13: (read, None, 1000, None),
        # Another letter at this place is in gnomAD.
        30: (read, None, 1000, None),
        40: (not_read, "gnomad_lists_single_letters", 1000, None),
        50: (not_read, "low_allele_number", 499, None),
        51: (not_read, "no_allele_number", None, None),
        52: (not_read, "no_allele_number", None, None),
        60: (not_read, "gnomad_lists_single_letters", 1000, None),
        70: (read, None, 500, None),
        # The shared ends of X have a higher number.
        1001: (not_read, "low_allele_number", 1000, None),
    }


def test_reason_of_each_absent_score(questions: Questions) -> None:
    """A row of gnomAD with no score, and a score of another transcript, say so."""
    _evidence(
        questions,
        *letters(30, 31, 32, 33),
        sites=[(31, 1.0, None), (32, None, 0.5), (33, 1.0, 0.5)],
        revel=[(31, ["OTHER"]), (32, ["T"])],
        alphamissense=[(32, "OTHER.1"), (33, "T.1")],
    )
    other = "not_for_the_main_transcript"
    assert questions.rows(
        "evidence",
        "pos, no_spliceai_reason, no_phylop_reason, no_revel_reason,"
        " no_alphamissense_reason",
    ) == [
        (30, "not_in_gnomad", "not_in_gnomad", "not_in_revel", "not_in_alphamissense"),
        (31, "no_score_in_gnomad", None, other, "not_in_alphamissense"),
        (32, None, "no_score_in_gnomad", None, other),
        (33, None, None, "not_in_revel", None),
    ]


def test_mitochondrion(questions: Questions) -> None:
    """GnomAD exomes read it and list no site, so an absence says nothing."""
    change = ("chrM", 20, "A", "G", "snv", "carried")
    assert _evidence(questions, change, has_sites=False) == {
        20: ("absent_not_read", "no_sites_for_this_chromosome", 1000, None)
    }


def test_constraint_of_a_gene(questions: Questions) -> None:
    """It comes from the transcript of Ensembl, and not from a row of RefSeq."""
    questions.effects(
        (SELECT, *MISSENSE, None),
        (PLUS, *MISSENSE, None),
        (CANONICAL, *INTRON, None),
        (SHORT, *INTRON, None),
        (NO_CODE, *INTRON, None),
    )
    columns = "gene_id TEXT, transcript TEXT, mane_select BOOL, canonical BOOL,"
    columns += " pli DOUBLE, loeuf INT, mis_z INT, mis_oe_upper INT, syn_z INT,"
    columns += " gene_flags TEXT, constraint_flags TEXT"
    questions.file(
        "constraint",
        columns,
        [
            (gene, name, mane, canonical, pli, loeuf, mis, mis, *[None] * 3)
            for gene, name, mane, canonical, pli, loeuf, mis in (
                ("1", "NM_1", True, True, 0.1, 1, 1),
                ("G1", "T_PLUS", True, True, 0.2, 1, 1),
                ("G1", "T_SELECT", False, False, 0.3, 1, None),
                ("G2", "T_CANON", False, True, None, None, 1),
                ("G3", "T_SHORT", False, False, 0.5, 1, 1),
            )
        ],
    )
    questions.file("mane", "gene_id TEXT, hgnc_id TEXT", [("G1.7", "HGNC:1")])
    links = "hgnc_id TEXT, disease TEXT, disease_id TEXT, inheritance TEXT,"
    links += " classification TEXT, classified TEXT, panel TEXT, report TEXT"
    row = ("HGNC:1", "x", "y", "AD", "Definitive", None, None, None)
    questions.file("validity", links, [row])
    questions.file("gencc", f"{links}, submitter TEXT, submission TEXT", [])
    questions.ask(annotate_sql.GENE_FACTS_SQL)
    found = questions.rows(
        "gene_facts", "gene_id, hgnc_id, constraint_transcript, pli, len(clingen)"
    )
    assert sorted(found) == [
        ("G1", "HGNC:1", "T_SELECT", 0.3, 1),
        ("G2", None, "T_CANON", None, None),
        ("G3", None, None, None, None),
        ("G4", None, None, None, None),
    ]
    reasons = questions.rows(
        "gene_facts",
        "gene_id, no_lof_constraint_reason, no_missense_constraint_reason",
    )
    no_value = "no_value_in_gnomad_constraint"
    assert sorted(reasons) == [
        ("G1", None, no_value),
        ("G2", no_value, None),
        ("G3", *["no_main_transcript_in_gnomad_constraint"] * 2),
        ("G4", *["gene_not_in_gnomad_constraint"] * 2),
    ]


def test_report_of_the_exact_change(questions: Questions) -> None:
    """A report of other letters at the same place belongs to another change."""
    questions.changes(*letters(10))
    place = "chrom TEXT, pos INT, ref TEXT, alt TEXT"
    questions.file(
        "clinvar",
        f"{place}, variation_id INT",
        [
            ("chr1", 10, "A", "T", 1),
            ("chr1", 10, "AC", "G", 2),
            ("chr1", 10, "A", None, 3),
            ("chr2", 10, "A", "G", 4),
            ("chr1", 11, "A", "G", 5),
            ("chr1", 10, "A", "G", 6),
            ("chr1", 10, "A", "G", 7),
        ],
    )
    questions.ask(annotate_sql.CLINVAR_SQL)
    found = questions.rows("clinvar", "id, chrom, variation_id")
    assert sorted(found) == [(1, "chr1", 6), (1, "chr1", 7)]
