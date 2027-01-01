# SPDX-License-Identifier: Apache-2.0
"""Check the rule of the age notice with the lists of genes, in public files only.

A later release of Orphanet, ClinGen or GenCC can open a gene of adult life. This check
then turns red. CI has no such files, so a person starts it on a computer that has them.

Exit: 0 each list holds, 1 a gene of adult life opens, 2 a file or a gene is not there.
"""

import argparse
import csv
import sys
import tomllib
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import page_tables
from varidex.rules import age_notice, rulebook
from varidex.rules.age_notice import Ages, Notice
from varidex.rules.disease import Link, proven_links

LISTS = Path(__file__).parent / "age-lists.toml"


@dataclass
class Gene:
    """What the public files say about one gene, by its number at HGNC."""

    clingen: list[Link] = field(default_factory=list)
    gencc: list[Link] = field(default_factory=list)
    orphanet: list[Ages] = field(default_factory=list)


@dataclass
class Facts:
    """All genes, their numbers by name, and the numbers of a disease at Orphanet."""

    genes: dict[str, Gene]
    numbers: dict[str, str]
    same: dict[str, frozenset[str]]

    def notice(self, book: rulebook.Rulebook, name: str) -> Notice | None:
        """Ask the rule about a gene. None when no file names the gene."""
        if name not in self.numbers:
            return None
        gene = self.genes[self.numbers[name]]
        proven = proven_links(book, gene.clingen, gene.gencc)
        return age_notice.notice(proven, gene.orphanet, self.same)


def read(public: Path, orphanet: Path) -> Facts:
    """Read the whole public files.

    Args:
        public: Folder with `clingen/` and `gencc/`.
        orphanet: Folder with the two files of Orphadata.
    """
    genes: dict[str, Gene] = defaultdict(Gene)
    numbers: dict[str, str] = {}
    same: dict[str, set[str]] = defaultdict(set)
    path = public / "clingen/clingen_gene_validity.csv"
    with path.open(encoding="utf-8", newline="") as file:
        for cells in csv.reader(file):
            # The head of the file has other lines.
            if len(cells) > 6 and cells[1].startswith("HGNC:"):
                link = Link(cells[3], cells[4], cells[6], cells[2], "clingen")
                genes[cells[1]].clingen.append(link)
                numbers[cells[0]] = cells[1]
    path = public / "gencc/submissions-export-tsv"
    with path.open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file, delimiter="\t"):
            disease, number = row["disease_curie"], row["gene_curie"]
            words = (row["moi_title"], row["classification_title"])
            link = Link(disease, *words, row["disease_title"], "gencc")
            genes[number].gencc.append(link)
            numbers[row["gene_symbol"]] = number
            if row["submitter_title"] == "Orphanet":
                same[disease].add(row["submitted_as_disease_id"].split(":")[1])
    ages = {
        code: Ages(code, frozenset(found), age_notice.ways(ways))
        for code, found, ways in page_tables.ages(orphanet / "en_product9_ages.xml")
    }
    for number, code in page_tables.linked(orphanet / "en_product6.xml"):
        empty = Ages(code, frozenset(), frozenset())
        genes[number].orphanet.append(ages.get(code, empty))
    return Facts(
        dict(genes), numbers, {name: frozenset(codes) for name, codes in same.items()}
    )


def check(facts: Facts, lists: Path = LISTS) -> tuple[int, list[str]]:
    """Ask the rule about each gene of the lists.

    Returns:
        The exit code, and the lines to print.
    """
    book = rulebook.load()
    found = tomllib.loads(lists.read_text("utf-8"))
    lines, opens_one, one_absent = [], False, False
    rows = [(row["name"], row["genes"].split(), True) for row in found["adult"]]
    rows.append(("can open", [row["gene"] for row in found["can_open"]], False))
    rows += [(row["name"], row["genes"].split(), False) for row in found["look"]]
    for name, genes, adult in rows:
        answers = {gene: facts.notice(book, gene) for gene in genes}
        absent = [gene for gene, answer in answers.items() if answer is None]
        opened = [
            gene for gene, answer in answers.items() if answer and not answer.needed
        ]
        unproven = [
            gene
            for gene, answer in answers.items()
            if answer and answer.reason == "no_proven_disease"
        ]
        red = adult and bool(opened)
        opens_one, one_absent = opens_one or red, one_absent or bool(absent)
        lines.append(
            f"{'RED' if red else 'ok'} {name}: {len(genes)} genes,"
            f" open: {' '.join(opened) or 'none'};"
            f" no proven disease: {' '.join(unproven) or 'none'};"
            f" not in the files: {' '.join(absent) or 'none'}"
        )
    # A gene that opens is worse than one that nobody can look at.
    return 1 if opens_one else 2 * one_absent, lines


def main(argv: list[str] | None = None) -> int:
    """Run the check."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("public", type=Path, help="folder with clingen/ and gencc/")
    parser.add_argument("orphanet", type=Path, help="folder with the Orphadata files")
    args = parser.parse_args(argv)
    try:
        facts = read(args.public, args.orphanet)
    except FileNotFoundError as error:
        print(f"CANNOT TELL: {error.filename} is not there")
        return 2
    code, lines = check(facts)
    print(*lines, sep="\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
