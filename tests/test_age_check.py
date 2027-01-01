# SPDX-License-Identifier: Apache-2.0
"""The check of the gene lists, with made-up files in the form of the public ones."""

import csv
import tomllib
from pathlib import Path

import pytest

import age_check
from varidex.rules import rulebook

LISTS = """
[[adult]]
name = "first"
genes = "LATE NONE"
[[can_open]]
gene = "EARLY"
[[look]]
name = "children"
genes = "EARLY"
"""
GENCC = (
    "gene_curie gene_symbol disease_curie disease_title classification_title"
    " moi_title submitter_title submitted_as_disease_id"
).split()


def _ages(code: int, age: str) -> str:
    return (
        f"<Disorder><OrphaCode>{code}</OrphaCode><AverageAgeOfOnsetList>"
        f"<AverageAgeOfOnset><Name>{age}</Name></AverageAgeOfOnset>"
        "</AverageAgeOfOnsetList><TypeOfInheritanceList><TypeOfInheritance>"
        "<Name>Autosomal dominant</Name></TypeOfInheritance></TypeOfInheritanceList>"
        "</Disorder>"
    )


def _gene(code: int, number: int, kind: str = "Major susceptibility factor in") -> str:
    def source(name: str, value: str) -> str:
        return (
            "<GeneExternalReferenceSourceAssociation><ExternalReferenceSource>"
            f"<Source>{name}</Source></ExternalReferenceSource>"
            f"<Reference>{value}</Reference></GeneExternalReferenceSourceAssociation>"
        )

    return (
        f"<Disorder><OrphaCode>{code}</OrphaCode><DisorderGeneAssociation><Gene>"
        f"{source('OMIM', '99')}{source('HGNC', str(number))}</Gene>"
        f"<Type><Name>{kind}</Name></Type></DisorderGeneAssociation></Disorder>"
    )


def _write(path: Path, *rows: str) -> None:
    path.parent.mkdir(exist_ok=True)
    text = f"<JDBOR><DisorderList>{''.join(rows)}</DisorderList></JDBOR>"
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def public(tmp_path: Path) -> Path:
    """Write four small files: EARLY and LATE have a proven disease, NONE has not."""
    for name in ("clingen", "gencc"):
        (tmp_path / name).mkdir()
    with (tmp_path / "clingen/clingen_gene_validity.csv").open("w") as file:
        rows = csv.writer(file)
        rows.writerow(["CLINGEN", "a", "line", "of", "the", "head", "here"])
        rows.writerow(["GENE SYMBOL", "GENE ID (HGNC)"])
        rows.writerow(["EARLY", "HGNC:1", "a", "MONDO:1", "AD", "SOP", "Definitive"])
        rows.writerow(["NONE", "HGNC:3", "c", "MONDO:3", "AD", "SOP", "Limited"])
    with (tmp_path / "gencc/submissions-export-tsv").open("w") as file:
        table = csv.writer(file, delimiter="\t")
        table.writerow(GENCC)
        one, two = "Autosomal dominant", "Orphanet"
        table.writerow(["HGNC:1", "EARLY", "MONDO:1", "a", "Strong", one, two, "O:11"])
        table.writerow(["HGNC:2", "LATE", "MONDO:2", "b", "Strong", one, two, "O:12"])
        # Only the row of Orphanet tells the number of a disease at Orphanet.
        table.writerow(["HGNC:2", "LATE", "MONDO:2", "b", "Strong", one, "X", "O:11"])
    _write(
        tmp_path / "o/en_product9_ages.xml", _ages(11, "Infancy"), _ages(12, "Adult")
    )
    _write(
        tmp_path / "o/en_product6.xml",
        _gene(11, 1),
        _gene(12, 2),
        # A gene that only changes the course of a disease does not cause it.
        _gene(12, 1, "Modifying germline mutation in"),
    )
    (tmp_path / "lists.toml").write_text(LISTS, encoding="utf-8")
    return tmp_path


def _check(public: Path) -> tuple[int, list[str]]:
    facts = age_check.read(public, public / "o")
    return age_check.check(facts, public / "lists.toml")


def test_green(public: Path) -> None:
    """Each gene of adult life gives the notice, and the check names the others."""
    end = "not in the files: none"
    assert _check(public) == (
        0,
        [
            f"ok first: 2 genes, open: none; no proven disease: NONE; {end}",
            f"ok can open: 1 genes, open: EARLY; no proven disease: none; {end}",
            f"ok children: 1 genes, open: EARLY; no proven disease: none; {end}",
        ],
    )


def test_a_later_release_opens_a_gene(public: Path) -> None:
    """Orphanet gives a young age to a gene of adult life: red."""
    path = public / "o/en_product9_ages.xml"
    _write(path, _ages(11, "Infancy"), _ages(12, "Childhood"))
    code, lines = _check(public)
    assert code == 1
    assert lines[0].startswith("RED first: 2 genes, open: LATE;")
    # It stays red when another list has a gene that no file names.
    lists = public / "lists.toml"
    lists.write_text(LISTS.replace('genes = "EARLY"', 'genes = "GONE"'))
    assert _check(public)[0] == 1


def test_a_gene_that_no_file_names(public: Path) -> None:
    """A gene with a new name is no pass."""
    lists = public / "lists.toml"
    lists.write_text(LISTS.replace("LATE NONE", "GONE NONE"))
    code, lines = _check(public)
    assert code == 2
    assert lines[0].endswith("not in the files: GONE")


def test_an_age_that_orphanet_does_not_have(public: Path) -> None:
    """The word for "no age" is no age, and so is an absent row."""
    path = public / "o/en_product9_ages.xml"
    for rows in (
        [_ages(11, "No data available")],
        [_ages(11, "Not yet documented")],
        [],
    ):
        _write(path, *rows)
        found = age_check.read(public, public / "o").notice(rulebook.load(), "EARLY")
        assert found is not None
        assert (found.needed, found.reason) == (True, "age_not_known")


def test_main(public: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The command reads our lists. An absent file is no pass."""
    assert age_check.main([str(public), str(public / "o")]) == 2
    assert "ok third: 24 genes" in capsys.readouterr().out
    (public / "o/en_product6.xml").unlink()
    assert age_check.main([str(public), str(public / "o")]) == 2
    assert "CANNOT TELL" in capsys.readouterr().out


def test_lists() -> None:
    """The lists have no gene twice, and each gene that can open has its source."""
    found = tomllib.loads(age_check.LISTS.read_text("utf-8"))
    adult = [gene for row in found["adult"] for gene in row["genes"].split()]
    look = [gene for row in found["look"] for gene in row["genes"].split()]
    can_open = {row["gene"]: row["source"] for row in found["can_open"]}
    assert can_open == {
        "LDLR": "doi:10.1093/eurheartj/ehv157",
        "SDHAF2": "doi:10.1038/s41574-024-01024-5, statement 27",
    }
    every = [*adult, *look, *can_open]
    assert len(adult) == 99
    assert len(every) == len(set(every)) == 119


def test_numbers_of_orphanet(public: Path) -> None:
    """Only a row that Orphanet sent tells the number of a disease at Orphanet."""
    found = age_check.read(public, public / "o").same
    assert found == {"MONDO:1": frozenset({"11"}), "MONDO:2": frozenset({"12"})}
