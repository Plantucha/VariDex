# SPDX-License-Identifier: Apache-2.0
"""Count the gene regions that the file did not read well, in the background.

A genome file has millions of blocks, so this count takes longer than a first page may
take. It has a thread and a connection of its own. Each view shows a ring until it ends.
"""

import sys
import threading
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb

from varidex.contigs import CHROMOSOMES, PAR
from varidex.judge_case import links
from varidex.page import unread_sql as sql
from varidex.rules.disease import Link, proven_links
from varidex.rules.rulebook import Rulebook

Row = dict[str, Any]
Ask = Callable[..., list[Row]]
# The databases of this count. The steps of a run read them too.
DATABASES = (
    "genes-ensembl",
    "genes-mane",
    "clingen-validity",
    "gencc",
    "giab-stratifications",
)
# The kinds of hard regions, in the order that decides between two equal ones.
KINDS = ["segmental_duplication", "low_mappability", "tandem_repeat", "extreme_gc"]
# A person can have no Y, so its share says nothing about the file.
APART = "chrY"
SETTINGS = "SET threads = 4; SET memory_limit = '2GB'"


@dataclass(frozen=True)
class Part:
    """The coding bases of one chromosome or gene, and how many were not read well."""

    name: str
    length: int
    unread: int

    @property
    def share(self) -> float:
        """The part that was not read well, from 0 to 1."""
        return self.unread / self.length


@dataclass(frozen=True)
class Gap(Part):
    """One gene.

    Attributes:
        gene_id: Its number at Ensembl.
        reason: The kind of hard region that holds for most of the gap, or None.
        links: The proven links with a disease, one for each disease.
    """

    gene_id: str
    reason: str | None
    links: tuple[Link, ...]


@dataclass(frozen=True)
class Count:
    """The answer.

    Attributes:
        known: The file names the places that it read. If not, the rest is empty.
        chromosomes: Each chromosome of the file with a gene on it.
        absent: Each chromosome with a gene that has no table in the run.
        genes: Each gene, the largest share first.
    """

    known: bool
    chromosomes: tuple[Part, ...] = ()
    absent: tuple[str, ...] = ()
    genes: tuple[Gap, ...] = ()

    @property
    def whole(self) -> Part | None:
        """All chromosomes together, without `APART`."""
        counted = [one for one in self.chromosomes if one.name != APART]
        if not counted:
            return None
        length = sum(one.length for one in counted)
        return Part("", length, sum(one.unread for one in counted))


class Unread:
    """Counts one time, when a view asks first."""

    def __init__(
        self, run: Path, databases: Mapping[str, Path], rules: Rulebook
    ) -> None:
        """Keep the places of the tables. The count does not start here."""
        self._run, self._databases, self._rules = run, databases, rules
        self._moved = threading.Condition()
        self._thread: threading.Thread | None = None
        self.done, self.total = 0, len(CHROMOSOMES)
        self.answer: Count | None = None
        self.failed = False

    def wait(self, seconds: float) -> Count | None:
        """Start the count when nobody did, and wait for its next step.

        Returns:
            The answer, or None while the count runs and after it failed.
        """
        with self._moved:
            if self._thread is None:
                self._thread = threading.Thread(target=self._work, daemon=True)
                self._thread.start()
            if self.answer is None and not self.failed:
                self._moved.wait(seconds)
            return self.answer

    def _work(self) -> None:
        """Count, and tell each view that waits. An error shows only its kind."""
        try:
            answer = self.count()
        except Exception as error:  # noqa: BLE001 - each view must hear of any error
            sys.stderr.write(f"page: {type(error).__name__}\n")
            with self._moved:
                self.failed = True
                self._moved.notify_all()
            return
        with self._moved:
            self.answer = answer
            self._moved.notify_all()

    def _step(self) -> None:
        with self._moved:
            self.done += 1
            self._moved.notify_all()

    def _table(self, name: str, table: str) -> str:
        return str(self._databases[name] / f"{table}.parquet")

    def _files(self, table: str, chrom: str) -> Path:
        return self._run / "read" / table / f"chrom={chrom}" / "part.parquet"

    def count(self) -> Count:
        """Count each chromosome, then put the genes in order."""
        with duckdb.connect() as connection:

            def ask(order: str, **values: object) -> list[Row]:
                found = connection.execute(order, values)
                names = [column[0] for column in found.description or ()]
                return [dict(zip(names, row, strict=True)) for row in found.fetchall()]

            connection.execute(SETTINGS)
            here = [x for x in CHROMOSOMES if self._files("coverage", x).is_file()]
            files = [str(self._files("coverage", chrom)) for chrom in here]
            if not files or not ask(sql.KNOWN_SQL, coverage=files)[0]["known"]:
                return Count(known=False)
            ask(sql.MERGED_SQL)
            ask(
                sql.PARTS_SQL,
                transcripts=self._table("genes-ensembl", "transcripts"),
                exons=self._table("genes-ensembl", "exons"),
                chromosomes=list(CHROMOSOMES),
                ends=[list(place) for place in PAR["chrY"]],
            )
            ask(sql.GENES_SQL)
            genes = ask(sql.LENGTHS_SQL)
            with_gene = {row["chrom"] for row in genes}
            self.total = len(here)
            parts: list[Part] = []
            gaps: dict[str, Row] = {}
            for chrom in here:
                if chrom in with_gene:
                    part, found = self._chromosome(ask, chrom)
                    parts.append(part)
                    gaps |= {row["gene_id"]: row for row in found}
                self._step()
            facts = {
                row["gene_id"]: row
                for row in ask(
                    sql.FACTS_SQL,
                    mane=self._table("genes-mane", "mane"),
                    clingen=self._table("clingen-validity", "validity"),
                    gencc=self._table("gencc", "gencc"),
                    genes=list(gaps),
                )
            }
        made = [
            self._gap(row, gaps.get(row["gene_id"]), facts.get(row["gene_id"]))
            for row in genes
            if row["chrom"] in here
        ]
        return Count(
            known=True,
            chromosomes=tuple(parts),
            absent=tuple(x for x in CHROMOSOMES if x in with_gene and x not in here),
            genes=tuple(sorted(made, key=lambda one: (-one.share, one.name))),
        )

    def _chromosome(self, ask: Ask, chrom: str) -> tuple[Part, Iterable[Row]]:
        """Count one chromosome, and give each of its genes with a gap."""
        ask(sql.REGIONS_SQL, chrom=chrom)
        ask(
            sql.BAD_SQL,
            coverage=str(self._files("coverage", chrom)),
            changes=str(self._files("changes", chrom)),
        )
        ask(sql.UNREAD_SQL)
        (sizes,) = ask(sql.CHROMOSOME_SQL)
        ask(sql.GAPS_SQL, chrom=chrom)
        regions = self._table("giab-stratifications", "regions")
        found = ask(sql.REASONS_SQL, chrom=chrom, regions=regions, kinds=KINDS)
        return Part(chrom, sizes["length"], sizes["unread"]), found

    def _gap(self, gene: Row, gap: Row | None, facts: Row | None) -> Gap:
        """Put the facts of one gene together."""
        proven = proven_links(self._rules, *links(facts)) if facts else []
        return Gap(
            name=gene["gene"] or gene["gene_id"],
            length=gene["length"],
            unread=gap["unread"] if gap else 0,
            gene_id=gene["gene_id"],
            reason=gap["reason"] if gap else None,
            links=tuple({x.disease_id: x for x in reversed(proven)}.values()),
        )
