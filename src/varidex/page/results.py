# SPDX-License-Identifier: Apache-2.0
"""Read a finished run for the page, and keep the hidden results out of each view.

Each view asks `Results`. It gives no row of a hidden change until the person opens the
notice. This choice stands in the memory of the program only, so each start hides them.
"""

import tomllib
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import astuple, dataclass, replace
from pathlib import Path
from typing import Any

import duckdb

from varidex.judge_case import links
from varidex.page import changes_sql
from varidex.page import results_sql as sql
from varidex.page.grades import RISK, Record, grade
from varidex.rules import age_notice, reports, rulebook
from varidex.rules.age_notice import Ages, Notice
from varidex.rules.disease import MODES, Link, proven_links

Row = dict[str, Any]
# The databases of the page. No step of a run reads them.
DATABASES = ("clinvar-submissions", "gencc-orphanet", "orphanet")
FIRST_FILE = Path(__file__).parent / "reported-first.toml"
FILE_WORDS = ["poor", "unknown", "doubtful", "clear"]
STRENGTH = ("strong", "moderate", "conflicting", "weak", "unknown")
# An entry with one of these words has no class.
NO_CLASS = ["not_provided", "conflicting_data_from_submitters"]
# So many rows of a long answer stand in the memory at once.
GROUP = 10_000
COPIES = {"het": "one", "two_forms": "one", "hom": "both", "hemi": "only"}


@dataclass(frozen=True)
class Gene:
    """What the public databases say about one gene.

    Attributes:
        links: The proven links, one for each disease.
        modes: The ways of inheritance of these links.
        notice: Whether its results need the notice.
    """

    links: tuple[Link, ...]
    modes: frozenset[str]
    notice: Notice


@dataclass(frozen=True)
class Finding:
    """One change among the findings.

    Attributes:
        row: The row of the table `visible`, by the name of its column.
        gene: What the databases say about its gene.
        copies: The copies with the change: one, both, only, each or unknown. `each`
            means that the other copy has another harmful change at the same place.
        place: The page: `serious`, `carrier`, or `pair` for two changes in one gene.
        first: Laboratories report this gene first.
    """

    row: Row
    gene: Gene
    copies: str
    place: str
    first: bool


NO_GENE = Gene((), frozenset(), Notice(needed=True, reason="no_proven_disease"))


def first_list(path: Path = FIRST_FILE) -> dict[str, Any]:
    """Read the list of the genes that laboratories report first."""
    return tomllib.loads(path.read_text(encoding="utf-8"))


def copies(calls: Iterable[Row] | None) -> str:
    """Name the copies with the change. Rows that disagree give no answer."""
    found = {COPIES.get(call["zygosity"] or "", "unknown") for call in calls or ()}
    return found.pop() if len(found) == 1 else "unknown"


def place(modes: frozenset[str], held: str, harmful_in_gene: int) -> str:
    """Give the page of a harmful change.

    Args:
        modes: The ways of inheritance of the gene.
        held: The copies with the change.
        harmful_in_gene: How many harmful changes the file shows on one copy each.
    """
    if modes != {"recessive"} or held != "one":
        return "serious"
    return "pair" if harmful_in_gene > 1 else "carrier"


class Results:
    """The tables of one run and the public databases that the page reads."""

    def __init__(self, run: Path, databases: Mapping[str, Path]) -> None:
        """Read the run once.

        Args:
            run: The folder of the finished run.
            databases: The folder of each one of `DATABASES`.
        """
        self._run, self.databases = run, databases
        self.rulebook = rulebook.load()
        self._connection = duckdb.connect()
        self._connection.execute("SET threads = 4; SET memory_limit = '4GB'")
        self._first = frozenset(first_list()["genes"])
        self._grade()
        alarms = [row["gene_id"] for row in self.ask(sql.ALARMS_SQL)]
        self._genes = self._read_genes(alarms)
        closed = [name for name, gene in self._genes.items() if gene.notice.needed]
        self.ask(sql.ROWS_SQL, closed=closed)
        self.open(on=False)
        self.ask(changes_sql.MATCHING_SQL)

    def ask(self, order: str, **values: object) -> list[Row]:
        """Ask the tables. Each request of the browser has a thread of its own."""
        with self._connection.cursor() as cursor:
            cursor.execute(order, values)
            names = [column[0] for column in cursor.description or ()]
            return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]

    def stream(self, order: str, **values: object) -> Iterator[list[tuple[Any, ...]]]:
        """Give the head of a long answer, and then its rows in small groups."""
        with self._connection.cursor() as cursor:
            cursor.execute(order, values)
            yield [tuple(column[0] for column in cursor.description or ())]
            while rows := cursor.fetchmany(GROUP):
                yield rows

    def files(self, step: str, table: str) -> str:
        """Name the files of one table of the run."""
        return str(self._run / step / table / "*" / "*.parquet")

    def open(self, *, on: bool) -> None:
        """Show the hidden results, or hide them again."""
        self.opened = on
        self.ask(sql.OPENED_SQL if on else sql.CLOSED_SQL)

    def _grade(self) -> None:
        """Give each change its words. Changes with equal facts get equal words."""
        submissions = self.databases["clinvar-submissions"] / "submissions.parquet"
        self.ask(
            sql.SHOWN_SQL,
            clinvar=self.files("annotate", "clinvar"),
            quality=self.files("read", "quality"),
            verdicts=self.files("rules", "verdicts"),
            words=FILE_WORDS,
            submissions=str(submissions),
            harmful=sorted({*reports.CLASSES, *RISK}),
            empty=NO_CLASS,
        )
        self.ask(sql.KINDS_SQL)
        self.ask(sql.GRADES_SQL)
        enough = self.rulebook.limits["clinvar.stars"]
        for kind in self.ask("SELECT * FROM kinds"):
            records = [Record(**record) for record in kind["records"]]
            made = grade(records, kind["class"], enough, linked=kind["linked"])
            made = made.with_entries(accused=kind["accused"], unread=kind["unread"])
            values = [kind["kind"], *astuple(made)]
            self._connection.execute(
                "INSERT INTO grades VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", values
            )
        self.ask(sql.GRADED_SQL)

    def _read_genes(self, names: list[str]) -> dict[str, Gene]:
        """Read the diseases of some genes, and ask for each if it needs the notice."""
        rows = self.ask(
            sql.GENES_SQL, facts=self.files("annotate", "gene_facts"), genes=names
        )
        ages: dict[str, list[Ages]] = defaultdict(list)
        orphanet = self.databases["orphanet"]
        for row in self.ask(
            sql.AGES_SQL,
            genes=str(orphanet / "genes.parquet"),
            ages=str(orphanet / "ages.parquet"),
            wanted=[row["hgnc_id"] for row in rows if row["hgnc_id"]],
        ):
            ways = age_notice.ways(row["ways"])
            found = Ages(row["code"], frozenset(row["ages"]), ways)
            ages[row["hgnc_id"]].append(found)
        same: dict[str, frozenset[str]] = defaultdict(frozenset)
        numbers = str(self.databases["gencc-orphanet"] / "numbers.parquet")
        for row in self.ask(sql.SAME_SQL, numbers=numbers):
            same[row["disease_id"]] |= {row["code"]}
        genes = {}
        for row in rows:
            proven = proven_links(self.rulebook, *links(row))
            genes[row["gene_id"]] = Gene(
                tuple({link.disease_id: link for link in reversed(proven)}.values()),
                frozenset(MODES.get(link.inheritance, "unknown") for link in proven),
                age_notice.notice(proven, ages[row["hgnc_id"]], same),
            )
        return genes

    def gene(self, name: str | None) -> Gene:
        """Give the diseases of a gene. A change outside each gene has none."""
        if name is None:
            return NO_GENE
        if name not in self._genes:
            self._genes |= self._read_genes([name])
        return self._genes.get(name, NO_GENE)

    def hidden(self) -> dict[str, int]:
        """Count what the notice hides: the findings, and all lines with them."""
        return self.ask(sql.HIDDEN_SQL)[0]

    def closed_genes(self) -> set[str]:
        """Name the genes of the changes that the notice hides now."""
        if self.opened:
            return set()
        return {row["gene_id"] for row in self.ask(sql.CLOSED_GENES_SQL)}

    def read(self) -> int:
        """Count the changes that the first step found in the file."""
        files = self.files("read", "changes")
        return int(self.ask(sql.READ_SQL, files=files)[0]["number"])

    def counts(self) -> dict[str, int]:
        """Count the changes that a view can show."""
        return self.ask(sql.COUNTS_SQL)[0]

    def findings(self) -> list[Finding]:
        """Give each finding that a view can show, with its page, in a fixed order."""
        made = [
            Finding(
                row,
                self.gene(row["gene_id"]),
                copies(row["calls"]),
                "",
                row["gene"] in self._first,
            )
            for row in self.ask(sql.FINDINGS_SQL)
        ]
        # Two forms at one place stand on the two copies.
        places = Counter(
            (one.row["gene_id"], call["src_row"])
            for one in made
            for call in one.row["calls"] or ()
        )
        made = [
            (
                replace(one, copies="each")
                if any(
                    places[one.row["gene_id"], call["src_row"]] > 1
                    for call in one.row["calls"] or ()
                )
                else one
            )
            for one in made
        ]
        in_gene = Counter(one.row["gene_id"] for one in made if one.copies == "one")
        made = [
            replace(
                one,
                place=place(one.gene.modes, one.copies, in_gene[one.row["gene_id"]]),
            )
            for one in made
        ]
        return sorted(
            made,
            key=lambda one: (
                one.row["file"] == "poor",
                STRENGTH.index(one.row["evidence"]),
                one.row["gene"] or "",
                one.row["id"],
            ),
        )
