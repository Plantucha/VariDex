# SPDX-License-Identifier: Apache-2.0
"""Turn the rows of the tables into the facts that the rules read, gene by gene."""

from bisect import bisect_left, bisect_right
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from varidex.rules import reports, transcript
from varidex.rules.answer import Evidence, Versions
from varidex.rules.combine import NO_CLASS
from varidex.rules.criteria import Case, Gene
from varidex.rules.disease import GeneLimits, Link, of_gene
from varidex.rules.frequency import Frequency
from varidex.rules.known import Judged, Other
from varidex.rules.rulebook import VERDICTS, Rulebook
from varidex.rules.transcript import Loss, Model, Transcript

Row = Mapping[str, Any]
# The short words of fastVEP for the five classes, in our words.
FASTVEP = {
    "P": "pathogenic",
    "LP": "likely_pathogenic",
    "VUS": "uncertain",
    "LB": "likely_benign",
    "B": "benign",
}
FAR = 2
NO_PROTEIN = Loss(transcript.NOT_CLEAR, "transcript_with_no_protein")


@dataclass
class Reports:
    """The records of ClinVar on one chromosome, in the order of their places.

    Attributes:
        rows: The records.
        places: The place of each record.
    """

    rows: list[Row]
    places: list[int] = field(init=False)

    def __post_init__(self) -> None:
        """Keep the places apart, so that a gene finds its records fast."""
        self.places = [row["pos"] for row in self.rows]

    def of_gene(self, name: str, first: int, last: int) -> list[Row]:
        """Give the records of one gene.

        Two genes can stand at one place. A record that names only the other gene
        leaves, if ClinVar uses the name of our gene at all.
        """
        begin, end = bisect_left(self.places, first), bisect_right(self.places, last)
        rows = self.rows[begin:end]
        named = [row for row in rows if name in row["genes"]]
        return named or rows


@dataclass(frozen=True)
class Tables:
    """What the cases of one chromosome share.

    Attributes:
        book: The rules file.
        versions: Version of ClinVar, gnomAD and REVEL.
        constraint: Version of the table of the missense Z score.
        places: Versions of the tables that describe the place of a change.
        transcripts: The coding transcripts.
        starts: For each transcript: does a MANE Plus Clinical transcript start at
            another place, and how many others do.
        reports: The records of ClinVar.
        near: Gives the letters near a transcript.
        blind: The own record of a change does not guard BA1. For a test only.
    """

    book: Rulebook
    versions: Versions
    constraint: str
    places: str
    transcripts: Mapping[str, Transcript]
    starts: Mapping[str, tuple[bool, int]]
    reports: Reports
    near: Callable[[int, int], transcript.Letters]
    blind: bool = False


def links(row: Row) -> tuple[list[Link], list[Link]]:
    """Give the links of ClinGen and of GenCC from a row of the facts of a gene."""
    clingen, gencc = (
        [
            Link(
                disease_id=link["disease_id"],
                inheritance=link["inheritance"],
                classification=link["classification"],
                name=link["disease"],
                source=source,
            )
            for link in row[source] or []
        ]
        for source in ("clingen", "gencc")
    )
    return clingen, gencc


def _model(tables: Tables, name: str | None) -> Model | None:
    """Build the RNA of a transcript, or give None when it makes no protein."""
    found = tables.transcripts.get(name or "")
    if found is None:
        return None
    letters = tables.near(found.exons[0][0], found.exons[-1][1])
    escape = int(tables.book.limits["pvs1.nmd_escape_bases"].value)
    return Model(found, letters, escape)


def change_name(row: Row) -> str:
    """Write a change as `chrom-pos-ref-alt`."""
    return f"{row['chrom']}-{row['pos']}-{row['ref']}-{row['alt']}"


def _others(tables: Tables, model: Model, gene: str, chrom: str) -> list[Other]:
    """Ask our model about each record of ClinVar in the transcript."""
    found, name = [], model.transcript.name
    first, last = model.transcript.exons[0][0], model.transcript.exons[-1][1]
    for row in tables.reports.of_gene(gene, first, last):
        classes = reports.harmful_classes(row["significance"])
        if not classes:
            continue
        scores = [x["score"] for x in row["revel"] if name in x["transcripts"]]
        found.append(
            Other(
                name=change_name({"chrom": chrom, **row}),
                record=row["variation_id"],
                classes=classes,
                stars=row["stars"],
                losses=tuple(model.losses(row["pos"], row["ref"], row["alt"])),
                revel=max(scores, default=None),
                spliceai=row["spliceai"],
            )
        )
    return found


class OneGene:
    """One gene of the person. It reads ClinVar when the first rule asks for it."""

    def __init__(
        self,
        tables: Tables,
        facts: Row,
        chrom: str,
        name: str,
        limits: GeneLimits | None,
    ) -> None:
        """Put the facts of the gene together.

        Args:
            tables: What the chromosome shares.
            facts: The row of the table `gene_facts`.
            chrom: The chromosome.
            name: The main transcript of the gene.
            limits: Facts of the gene that have a source of their own.
        """
        self._tables, self._chrom = tables, chrom
        self._model = _model(tables, name)
        self._read: list[Other] | None = None
        clinical, others = tables.starts.get(name, (False, 0))
        z = facts["mis_z"]
        self.gene = Gene(
            name=facts["gene"] or "",
            model=self._model.transcript if self._model else None,
            disease=of_gene(tables.book, *links(facts), limits),
            versions=tables.versions,
            tables=tables.places,
            constraint=(
                None
                if z is None
                else Evidence("gnomad_constraint", tables.constraint, str(z))
            ),
            clinical_start=clinical,
            other_starts=others,
            others=self.others,
        )

    def others(self) -> list[Other]:
        """Give the records of ClinVar. Our model reads them one time."""
        if self._read is None:
            self._read = (
                _others(self._tables, self._model, self.gene.name, self._chrom)
                if self._model
                else []
            )
        return self._read

    def case(self, row: Row) -> Case:
        """Turn a row of the table `cases` into the facts of one change."""
        losses = (
            tuple(self._model.losses(row["pos"], row["ref"], row["alt"]))
            if self._model
            else (NO_PROTEIN,)
        )
        tested = Judged(
            name=change_name(row),
            gene=self.gene.name,
            records=frozenset(own["variation_id"] for own in row["reports"]),
            losses=losses,
            revel=row["revel"],
            spliceai=row["spliceai"],
        )
        return Case(
            tested=tested,
            at=_frequency(self._tables.versions.gnomad, tested.name, row),
            phylop_highest=row["phylop_highest"],
            phylop_mean=row["phylop_mean"],
            clinvar_harmful=not self._tables.blind
            and is_harmful(self._tables.book, row["reports"]),
        )


def is_harmful(book: Rulebook, rows: Iterable[Row]) -> bool:
    """Say whether ClinVar calls a change harmful, with enough stars."""
    enough = book.limits["clinvar.stars"]
    return any(
        row["stars"] is not None
        and enough.holds(row["stars"])
        and reports.harmful_classes(row["significance"])
        for row in rows
    )


def _frequency(version: str, name: str, row: Row) -> Frequency:
    """Read what gnomAD says about a change."""
    return Frequency(
        change=name,
        version=version,
        state=row["frequency_state"],
        not_read_reason=row["not_read_reason"],
        alleles=row["allele_number"],
        highest_alleles=row["highest_allele_number"],
        frequency=row["af"],
        group_frequency=row["af_grpmax"],
        group_alleles=row["an_grpmax"],
        lowest_frequency=row["fafmax_faf95_max"],
        homozygotes=row["nhomalt"],
        hemizygotes=row["hemizygotes"],
        repeat_classes=frozenset(row["repeat_classes"]),
    )


def far_from_fastvep(ours: str, theirs: str | None) -> bool | None:
    """Say whether fastVEP is two classes or more away. None when one has no class.

    Raises:
        ValueError: fastVEP uses a new word.
    """
    if not theirs or ours == NO_CLASS:
        return None
    if theirs not in FASTVEP:
        raise ValueError("a new word for a class of fastVEP")
    return abs(VERDICTS.index(ours) - VERDICTS.index(FASTVEP[theirs])) >= FAR
