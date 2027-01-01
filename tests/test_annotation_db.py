# SPDX-License-Identifier: Apache-2.0
"""The tables of stage 2 hold what the public files say, or they are not there."""

import json
import shutil
from pathlib import Path
from typing import Any

import duckdb
import pytest
from made_databases import Builder, rows

import annotation_db
import made_up_databases
import site_tables
from database_folder import BuildError
from person.genome import EXON_CDS, GENES, LENGTHS
from varidex import setup_check
from varidex.contigs import par_sql


def test_each_database_is_there(made: Path) -> None:
    """The setup check finds each database of stage 2 in the version it needs."""
    for name, version in setup_check.DATABASES.items():
        if name in ("reference-grch38", "giab-stratifications"):
            continue
        folders = list((made / "db").glob(f"{name}-[0-9]*"))
        assert len(folders) == 1, name
        assert version is None or folders[0].name == f"{name}-{version}"
        facts = json.loads((folders[0] / "SOURCE.json").read_text())
        assert set(facts) == set(setup_check.SOURCE_KEYS)
        assert facts["rows"] > 0


def test_allele_numbers(made: Path, truth: dict[str, Any]) -> None:
    """Each position has its number, and each chromosome its highest one."""
    folder = made / "db" / "gnomad-exomes-an-4.1"
    numbers = {(chrom, pos): an for chrom, pos, an in rows(folder / "numbers.parquet")}
    assert len(numbers) == sum(LENGTHS.values())
    for change in truth["changes"]:
        expected = change["gnomad"]["an"]
        if change["gnomad"]["state"] == "absent_not_read":
            assert numbers[change["chrom"], change["pos"]] == expected
    highest = rows(folder / "highest.parquet")
    assert ("chrX", False, 1_400_000) in highest
    assert {chrom for chrom, *_ in highest} == set(LENGTHS)


def test_highest_number_outside_the_shared_ends(builder: Builder) -> None:
    """The shared ends of X have their own highest number."""
    more = "chrX:10000\t7\tx\tx\tx\tx\nchrX:10001\t2000000\tx\tx\tx\tx\n"
    builder.change(made_up_databases.NUMBERS, lambda text: text + more)
    table = builder.build("gnomad-exomes-an") / "highest.parquet"
    assert [row for row in rows(table) if row[0] == "chrX"] == [
        ("chrX", False, 1_400_000),
        ("chrX", True, 2_000_000),
    ]


@pytest.mark.parametrize(
    ("chrom", "pos", "shared"),
    [
        ("chrX", 10_000, False),
        ("chrX", 10_001, True),
        ("chrX", 2_781_479, True),
        ("chrX", 2_781_480, False),
        ("chrX", 155_701_382, False),
        ("chrX", 155_701_383, True),
        ("chrX", 156_030_895, True),
        ("chrX", 156_030_896, False),
        ("chrY", 2_781_479, True),
        ("chrY", 2_781_480, False),
        ("chrY", 56_887_902, False),
        ("chrY", 56_887_903, True),
        ("chrY", 57_217_415, True),
        ("chrY", 57_217_416, False),
        ("chr1", 20_000, False),
    ],
)
def test_shared_ends(chrom: str, pos: int, shared: bool) -> None:
    """The borders of the pseudoautosomal regions belong to them."""
    with duckdb.connect() as connection:
        place = connection.sql(
            "SELECT $chrom AS chrom, $pos AS pos", params={"chrom": chrom, "pos": pos}
        )
        assert place.select(par_sql()).fetchall() == [(shared,)]


def test_clinvar(made: Path, truth: dict[str, Any]) -> None:
    """Each report has its stars, its conflict, its condition and the file date."""
    table = made / "db" / "clinvar-2027-01-01" / "clinvar.parquet"
    found = {
        row[:4]: row[4:]
        for row in rows(
            table,
            "chrom, pos, ref, alt, significance, review, stars, conflicting,"
            " conditions, file_date::TEXT",
        )
    }
    expected = {
        (c["chrom"], c["pos"], c["ref"], c["alt"]): c["clinvar"]
        for c in truth["changes"]
        if c["clinvar"]
    }
    assert set(found) == set(expected)
    assert {answer["stars"] for answer in expected.values()} == {1, 2, 3}
    assert sum(row[3] is not None for row in found.values()) == 1
    for key, answer in expected.items():
        says, review, stars, conflicting, conditions, date = found[key]
        assert (says, review, stars) == (
            answer["says"],
            answer["review"],
            answer["stars"],
        )
        assert (conflicting is not None) == says.startswith("Conflicting")
        assert (conditions, date) == ("Made-up_condition", "2027-01-01")


def test_stars_of_each_review_state() -> None:
    """Rules ask for two stars, so a change of this table must be a decision."""
    assert site_tables.STARS == {
        "practice_guideline": 4,
        "reviewed_by_expert_panel": 3,
        "criteria_provided,_multiple_submitters,_no_conflicts": 2,
        "criteria_provided,_conflicting_classifications": 1,
        "criteria_provided,_single_submitter": 1,
        "no_assertion_criteria_provided": 0,
        "no_classification_provided": 0,
        "no_classification_for_the_single_variant": 0,
        "no_classifications_from_unflagged_records": 0,
    }


def test_clinvar_report_with_no_alt(builder: Builder) -> None:
    """A report whose change ClinVar does not know stays in the table."""
    builder.change(
        "clinvar.vcf.gz",
        lambda text: text + "MT\t9\t777\tA\t.\t.\t.\tALLELEID=5;CLNVC=Variation\n",
    )
    table = builder.build("clinvar") / "clinvar.parquet"
    keys = "chrom, pos, alt, variation_id, significance, stars"
    assert ("chrM", 9, None, 777, None, None) in rows(table, keys)


@pytest.mark.parametrize(
    ("name", "old", "new", "says"),
    [
        ("clinvar", "=reviewed_by", "=seen_by", "new review state"),
        ("clinvar", "CLNSIG=Path", "CLNXXX=Path", "review state"),
        ("clinvar", "fileDate=2027", "fileDate=2026", "the date"),
        ("clingen-validity", "D: 2027", "D: 2026", "date"),
        ("clingen-validity", '"MOI"', '"WAY"', "one column MOI"),
        ("alphamissense", "am_class", "class", "one column am_class"),
        ("alphamissense", "#CHROM", "CHROM", "no line"),
        ("gnomad-constraint", "0.9\t0.5", "0.9\tNA", "syn_z"),
        ("gnomad-constraint", "mis.z_score", "mis_z", "one column mis.z"),
        ("gnomad-constraint", "syn.z_score", "lof.pLI", "one column lof.pLI"),
        ("genes-mane", "MANE Select", "MANE X", "status"),
        ("genes-mane", "ENST90000000002.1", "ENST90000000001.1", "twice"),
        ("clingen-validity", '"MONDO:90000001"', '""', "no complete key"),
        ("clinvar", "\n21\t", "\n\t", "chromosome"),
        ("genes-ensembl", ",MANE_Select", "", "mane_select"),
        ("genes-ensembl", "Ensembl_canonical,", "", "canon"),
        ("genes-ensembl", "\tCDS\t", "\tXDS\t", "no coding"),
        ("genes-ensembl", "\texon\t", "\tpart\t", "not lie inside the exons"),
        ("gencc", "made-up-2\t", "made-up-1\t", "twice"),
        ("gencc", "\tModerate\t", "\t\t", "no complete key"),
        ("gnomad-exomes-an", "chr21:7\t", "chr21:6\t", "twice"),
        ("gnomad-exomes-an", "chr21:7\t1400000", "chr21:7\t", "allele"),
        ("gnomad-exomes-an", "chr22:", "chr23:", "no row for chr22"),
        ("gnomad-exomes-an", "chr21:7\t", "chr21:x\t", "convert"),
        ("repeatmasker", "\tchr21\t9601\t", "\tchr21\t9999\t", "end before"),
    ],
)
def test_a_wrong_file_gives_no_database(
    builder: Builder, name: str, old: str, new: str, says: str
) -> None:
    """A lost column, a new word, a double row or a hole stops the build."""
    file = made_up_databases.FILES[name][1][0]
    builder.change(file, lambda text: text.replace(old, new))
    builder.refuses(name, says)


def test_revel_keeps_each_transcript(builder: Builder, fastvep: Path) -> None:
    """One change can have two scores. A row with no place on GRCh38 stays out."""
    more = "21,1,77,A,C,L,R,0.013,ENST1\n21,1,77,A,C,C,G,0.225,ENST2;ENST3\n"
    path = builder.public / "revel_all_chromosomes.csv"
    path.write_text(path.read_text() + more + "21,1,.,A,C,C,G,0.5,ENST4\n")
    builder.pack_revel()
    table = builder.build("revel") / "revel.parquet"
    found = [row for row in rows(table) if row[1] == 77]
    assert sorted(found, key=lambda row: row[6]) == [
        ("chr21", 77, "A", "C", "L", "R", 0.013, ["ENST1"]),
        ("chr21", 77, "A", "C", "C", "G", 0.225, ["ENST2", "ENST3"]),
    ]
    assert not [row for row in rows(table) if row[7] == ["ENST4"]]
    path.write_text(path.read_text() + "21,1,78,A,C,C,G,1.5,ENST4\n")
    builder.pack_revel()
    shutil.rmtree(table.parent)
    builder.refuses("revel", "no score between 0 and 1")


def test_scores(made: Path, truth: dict[str, Any]) -> None:
    """REVEL and AlphaMissense have the score of each missense change.

    Each one also has a score of another transcript.
    """
    expected = {
        (c["chrom"], c["pos"], c["ref"], c["alt"], c["revel"])
        for c in truth["changes"]
        if c["revel"] is not None
    }
    assert expected
    keys = "chrom, pos, ref, alt, score"
    places = ("revel-1.3/revel", "alphamissense-2027-01-01/alphamissense")
    for place in places:
        found = set(rows(made / "db" / f"{place}.parquet", keys))
        assert expected <= found
        assert {(*key[:4], 0.99) for key in expected} <= found


def test_gene_tables(made: Path) -> None:
    """Each gene has its values, its disease, its names and its main transcript."""
    databases = made / "db"
    first, *_ = GENES
    hgnc, mondo = "HGNC:90000001", "MONDO:90000001"
    table = databases / "gnomad-constraint-4.1.1" / "constraint.parquet"
    keys = "gene, transcript, mane_select, pli, loeuf, mis_z, mis_oe_upper, syn_z"
    row = (first.symbol, first.id("T"), True, 0.99, 0.2, 1.0, 0.9, 0.5)
    assert row in rows(table, keys)
    table = databases / "clingen-validity-2027-01-01" / "validity.parquet"
    keys = "gene, hgnc_id, disease, disease_id, inheritance, classification"
    validity = (first.symbol, hgnc, "Made-up condition", mondo, "AD", "Definitive")
    assert validity in rows(table, keys)
    assert len(rows(table)) == len(GENES)
    assert validity in rows(databases / "gencc-2027-01-01" / "gencc.parquet", keys)
    table = databases / "genes-mane-1.5" / "mane.parquet"
    keys = "gene, transcript, refseq, status, contig"
    names = (first.symbol, f"{first.id('T')}.1", "NM_900000001.1")
    assert (*names, "MANE Select", first.chrom) in rows(table, keys)


def test_transcripts(made: Path) -> None:
    """A transcript has its gene, its place, its marks and its coding length."""
    folder = made / "db" / "genes-ensembl-116"
    keys = "transcript, version, gene_id, gene, biotype, chrom, first, last, strand,"
    keys += " canonical, mane_select, mane_plus_clinical, coding_length"
    assert set(rows(folder / "transcripts.parquet", keys)) == {
        (
            *(gene.id("T"), 1, gene.id("G"), gene.symbol, "protein_coding"),
            *(gene.chrom, gene.start, gene.end, gene.strand),
            *(True, True, False, sum(EXON_CDS)),
        )
        for gene in GENES
    }
    plain = (made / "work" / "public" / "Homo_sapiens.GRCh38.116.gff3").read_bytes()
    assert (folder / "genes.gff3").read_bytes() == plain


def test_repeats(made: Path) -> None:
    """The table counts from 1 and holds first and last."""
    table = made / "db" / "repeatmasker-2027-01-01" / "repeats.parquet"
    assert rows(table) == [
        ("chr21", 6_671, 6_680, "+", "MADEUP", "LINE", "L1"),
        ("chr21", 9_602, 9_617, "+", "(CA)n", "Simple_repeat", "Simple_repeat"),
    ]


def test_repeats_on_other_contigs(builder: Builder) -> None:
    """A repeat on a contig that is no chromosome stays out."""
    builder.change(
        "rmsk.txt.gz", lambda text: text + text.replace("chr21", "chr21_KI270872v1_alt")
    )
    assert len(rows(builder.build("repeatmasker") / "repeats.parquet")) == 2


def test_a_chromosome_with_no_row(builder: Builder) -> None:
    """The public files of a person have each chromosome."""
    for name in ("revel", "clinvar", "alphamissense", "repeatmasker"):
        builder.refuses(name, "no row for chr1, chr2", all_of_them=True)


def test_another_file(builder: Builder) -> None:
    """A file that is not the one of the list gives no database."""
    path = builder.public / "gencc-submissions.tsv"
    path.write_text(path.read_text() + "more\n")
    builder.refuses("gencc", "another checksum")
    with pytest.raises(BuildError, match=r"is not version 1\.4"):
        builder.build("genes-mane", "1.4")
    with pytest.raises(BuildError, match="is not version 115"):
        builder.build("genes-ensembl", "115")


def test_fastvep_lost_records(builder: Builder, tmp_path: Path, fastvep: Path) -> None:
    """FastVEP says how many records it holds. Another number is a stop."""
    text = tmp_path / "x.bed"
    text.write_text("chr21\t1\t2\ta\nchr21\t5\t6\tb\n")
    words = (fastvep, "custom_bed", text, tmp_path / "x")
    annotation_db.run_sa_build(*words, 2, "--name", "x")
    annotation_db.run_sa_build(*words, None, "--name", "x")
    with pytest.raises(BuildError, match="holds 2 of 3 records"):
        annotation_db.run_sa_build(*words, 3, "--name", "x")
    text.write_text("")
    with pytest.raises(BuildError, match="holds 0 of None records"):
        annotation_db.run_sa_build(*words, None, "--name", "x")


def test_text_for_fastvep(builder: Builder, monkeypatch: pytest.MonkeyPatch) -> None:
    """FastVEP gets the largest REVEL score, and no semicolon inside a disease."""
    given: dict[str, str] = {}

    def keep(_: Path, source: str, text: Path, *more: object) -> None:
        given[source] = given.get(source, "") + text.read_text()

    monkeypatch.setattr(annotation_db, "run_sa_build", keep)
    path = builder.public / "revel_all_chromosomes.csv"
    more = "21,1,77,A,C,L,R,0.013,ENST1\n21,1,77,A,C,C,G,0.225,ENST2;ENST3\n"
    path.write_text(path.read_text() + more)
    builder.pack_revel()
    builder.build("revel")
    found = [line for line in given["revel"].splitlines() if ",77,A,C," in line]
    assert found == ["chr21,.,77,A,C,.,.,0.225"]
    builder.change(
        "clingen_gene_validity.csv",
        lambda text: text.replace("Made-up condition", "Made-up; condition"),
    )
    builder.build("clingen-validity")
    disease = "Made-up, condition (ClinGen Definitive/AD, MONDO:90000001)"
    assert given["omim"].splitlines()[0].split("\t")[-1] == disease


def test_command_line(
    builder: Builder, fastvep: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The tool names the folder, and a second build does not replace it."""
    places = ["--sums", builder.sums, "--work", builder.folder, "--out", builder.folder]
    words = ["--input", builder.public / "gencc-submissions.tsv", *places]
    words += ["--version", "2027-01-01", "--fastvep", fastvep]
    command = ["gencc", *map(str, words)]
    assert annotation_db.main(command) == 0
    assert capsys.readouterr().out == "built gencc-2027-01-01\n"
    assert annotation_db.main(command) == 1
    assert "is there already" in capsys.readouterr().err
    assert annotation_db.main(["clinvar", *command[1:]]) == 1
    assert "needs 2 files, not 1" in capsys.readouterr().err
