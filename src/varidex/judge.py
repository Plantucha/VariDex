# SPDX-License-Identifier: Apache-2.0
"""Step `rules`: ask each rule about each change, and then give the class."""

import json
import multiprocessing
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from itertools import groupby
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import duckdb

from varidex import (
    __version__,
    annotate,
    databases,
    judge_sql,
    reader,
    setup_check,
    transcripts,
    workers,
)
from varidex.annotate_sql import IMPACTS
from varidex.config import Config
from varidex.contigs import MITOCHONDRION
from varidex.judge_case import (
    OneGene,
    Reports,
    Row,
    Tables,
    far_from_fastvep,
    links,
)
from varidex.read_source import MAIN_CONTIGS
from varidex.rules import combine, criteria, gene_overrides, rulebook
from varidex.rules.answer import Versions
from varidex.rules.disease import proven_links
from varidex.rules.rulebook import Rulebook
from varidex.run_folder import (
    PART_FILE,
    Fingerprint,
    RunFolder,
    StepError,
)
from varidex.step_files import checksum

STEP = "rules"
SOURCES = (
    "reference-grch38",
    "genes-ensembl",
    "gnomad-exomes",
    "gnomad-constraint",
    "clinvar",
    "revel",
    "repeatmasker",
)
# The tables of the two steps before, by the name that the questions use.
GIVEN = {
    "changes": (reader.STEP, "changes"),
    "effects": (annotate.STEP, "effects"),
    "evidence": (annotate.STEP, "evidence"),
    "reports": (annotate.STEP, "clinvar"),
    "gene_facts": (annotate.STEP, "gene_facts"),
}
ORDER = {
    "criteria": "pos, ref, alt, gene_id, rule",
    "verdicts": "pos, ref, alt, gene_id",
}
JOB_GB, TABLE_MB, THREADS = 2.0, 1200, 2
BLOCK = 20_000
BLIND = ", without the own record of a change"


class JudgeError(StepError):
    """The step cannot give a complete answer. The text names no change."""


@dataclass(frozen=True)
class Job:
    """What one chromosome needs.

    Attributes:
        chrom: The chromosome.
        given: The table of each step before, by name.
        found: The databases.
        parts: Where each table goes.
        work: Private folder for the files between Python and DuckDB.
        blind: No rule may see the own record of a change. For a test only.
    """

    chrom: str
    given: dict[str, Path]
    found: databases.Databases
    parts: dict[str, Path]
    work: Path
    blind: bool

    def version(self, source: str) -> str:
        """Give the short version of a source."""
        return self.found.versions[source].split()[0]


def _rows(connection: duckdb.DuckDBPyConnection) -> Iterator[dict[str, Any]]:
    """Give the rows of the last question, by column name."""
    names = [column[0] for column in connection.description or []]
    while block := connection.fetchmany(BLOCK):
        for row in block:
            yield dict(zip(names, row, strict=True))


def _tables(
    connection: duckdb.DuckDBPyConnection,
    job: Job,
    book: Rulebook,
    values: dict[str, object],
    reference: transcripts.Reference,
) -> Tables:
    """Read what the genes of the chromosome share."""
    annotate.ask(connection, judge_sql.REPORTS_SQL, values)
    reports = Reports(list(_rows(connection)))
    annotate.ask(connection, judge_sql.STARTS_SQL, values)
    starts = {name: (clinical, n) for name, clinical, n in connection.fetchall()}
    genes, repeats = job.version("genes-ensembl"), job.version("repeatmasker")
    gnomad = f"gnomad {job.version('gnomad-exomes')}"
    return Tables(
        book=book,
        versions=Versions(job.version("clinvar"), gnomad, job.version("revel")),
        constraint=job.version("gnomad-constraint"),
        places=f"genes-ensembl {genes}, {gnomad}, repeatmasker {repeats}",
        transcripts=transcripts.of_chromosome(
            connection, Path(str(values["exons"])), job.chrom
        ),
        starts=starts,
        reports=reports,
        near=lambda first, last: reference.near(job.chrom, first, last),
        blind=job.blind,
    )


def _verdicts(
    connection: duckdb.DuckDBPyConnection,
    tables: Tables,
    genes: dict[str, Row],
    more: gene_overrides.Overrides,
) -> Iterator[dict[str, object]]:
    """Judge each case, gene by gene."""
    rows = connection.execute(
        f"SELECT {judge_sql.CASE_COLUMNS} FROM cases ORDER BY id"  # noqa: S608
    )
    for gene_id, cases in groupby(_rows(rows), key=lambda row: row["gene_id"]):
        one: OneGene | None = None
        name = None
        for row in cases:
            # Two changes of a gene can have two main transcripts.
            if one is None or row["transcript"] != name:
                name, facts = row["transcript"], genes[gene_id]
                limits = more.limits.get(facts["gene"])
                one = OneGene(tables, facts, row["chrom"], name, limits)
            case = one.case(row)
            answers, verdict = criteria.judge(tables.book, case, one.gene)
            yield {
                "id": row["id"],
                "class": verdict.name,
                "reason": verdict.reason,
                "points": verdict.points,
                "harmful": verdict.harmful,
                "harmless": verdict.harmless,
                "dropped": [asdict(rule) for rule in verdict.dropped],
                "against_clinvar": verdict.against_clinvar,
                "clinvar_harmful": case.clinvar_harmful,
                "effects": sorted({loss.kind for loss in case.tested.losses}),
                "far_from_fastvep": far_from_fastvep(
                    verdict.name, row["fastvep_class"]
                ),
                "answers": [asdict(answer) for answer in answers],
            }


def _links(
    connection: duckdb.DuckDBPyConnection,
    book: Rulebook,
    genes: dict[str, Row],
    special: frozenset[str],
) -> list[str]:
    """Make the table `links`: the proven diseases of each gene that has one."""
    connection.execute(
        "CREATE TABLE links (gene_id VARCHAR, special BOOLEAN, diseases"
        " STRUCT(name VARCHAR, disease_id VARCHAR, inheritance VARCHAR,"
        " classification VARCHAR, source VARCHAR)[])"
    )
    linked = []
    for gene_id, row in genes.items():
        if found := proven_links(book, *links(row)):
            linked.append(gene_id)
            connection.execute(
                "INSERT INTO links VALUES (?, ?, ?)",
                [gene_id, row["gene"] in special, [asdict(link) for link in found]],
            )
    return linked


def _check(
    connection: duckdb.DuckDBPyConnection, job: Job, values: dict[str, object]
) -> dict[str, Any]:
    """Count what went in and what came out, and give the counts.

    Raises:
        JudgeError: A change, an answer or a verdict is absent or doubled.
    """
    annotate.ask(connection, judge_sql.CHECK_SQL, values)
    numbers = connection.fetchall()[0]
    pairs = dict(
        zip(
            judge_sql.CHECKED,
            zip(numbers[::2], numbers[1::2], strict=True),
            strict=True,
        )
    )
    if wrong := [name for name, (wanted, found) in pairs.items() if wanted != found]:
        raise JudgeError(
            f"{job.chrom}: not equal: {'; '.join(wrong)}",
            {job.chrom: {name: pairs[name] for name in wrong}},
        )
    classes = connection.execute(
        "SELECT class, count(*) FROM verdicts GROUP BY class ORDER BY class"
    ).fetchall()
    far = connection.execute(
        "SELECT count(*) FROM verdicts WHERE far_from_fastvep"
    ).fetchall()
    return {
        "changes": numbers[0],
        "cases": numbers[2],
        "classes": dict(classes),
        "far_from_fastvep": far[0][0],
    }


def make_tables(connection: duckdb.DuckDBPyConnection, job: Job) -> dict[str, Any]:
    """Write the tables `criteria` and `verdicts` of one chromosome.

    Args:
        connection: An empty database in memory.
        job: What the chromosome needs.

    Returns:
        The counts.
    """
    book, more = rulebook.load(), gene_overrides.load()
    folders, has_sites = job.found.folders, job.chrom != MITOCHONDRION
    annotate.sites(
        connection, folders["gnomad-exomes"] / job.chrom, has_sites=has_sites
    )
    connection.execute("FROM read_parquet(?)", [str(job.given["gene_facts"])])
    genes: dict[str, Row] = {row["gene_id"]: row for row in _rows(connection)}
    # The mitochondrion has its own rules, and we do not have them.
    linked = _links(connection, book, genes, more.special) if has_sites else []
    if not has_sites:
        _links(connection, book, {}, more.special)
    never = combine.no_answer(book)
    values: dict[str, object] = {
        "chrom": job.chrom,
        "linked": linked,
        "impacts": IMPACTS,
        "stars": book.limits["clinvar.stars"].value,
        "clinvar": str(folders["clinvar"] / "clinvar.parquet"),
        "revel": str(folders["revel"] / "revel.parquet"),
        "exons": str(folders["genes-ensembl"] / "exons.parquet"),
        "transcripts": str(folders["genes-ensembl"] / "transcripts.parquet"),
        "rule_count": sum(
            rule.use != rulebook.NOT_USED for rule in book.rules.values()
        ),
        "rules_version": book.version,
        "rules_checksum": book.checksum,
        "judged": str(job.work / f"{job.chrom}.ndjson"),
        **{name: str(path) for name, path in job.given.items()},
    }
    annotate.ask(connection, judge_sql.CASES_SQL, values)
    connection.execute("CREATE TABLE never (rule VARCHAR, reason VARCHAR)")
    connection.executemany(
        "INSERT INTO never VALUES (?, ?)", [(a.rule, a.reason) for a in never]
    )
    place = Path(str(values["judged"]))
    with (
        transcripts.Reference(folders["reference-grch38"] / "reference.fa") as letters,
        place.open("w", encoding="utf-8") as file,
    ):
        tables = _tables(connection, job, book, values, letters)
        for verdict in _verdicts(connection, tables, genes, more):
            file.write(json.dumps(verdict, separators=(",", ":")) + "\n")
    connection.read_json(
        str(place), columns=judge_sql.JUDGED_COLUMNS, format="newline_delimited"
    ).create("judged")
    place.unlink()
    annotate.ask(connection, judge_sql.CRITERIA_SQL, values)
    annotate.ask(connection, judge_sql.VERDICTS_SQL, values)
    counts = _check(connection, job, values)
    for name, order in ORDER.items():
        table = connection.table(name).order(order)
        table.write_parquet(str(job.parts[name]), compression="zstd")
    return counts


def make_chromosome(job: Job) -> dict[str, Any]:
    """Write the tables of one chromosome with a database of its own in memory."""
    try:
        with duckdb.connect(
            ":memory:", config=reader.settings(TABLE_MB, THREADS, job.work)
        ) as connection:
            connection.execute("SET enable_progress_bar = false")
            return make_tables(connection, job)
    except (duckdb.Error, ValueError) as error:
        # The text of both can repeat a row of the person.
        name = type(error).__name__
        raise JudgeError(f"{job.chrom}: the step stopped with {name}") from None


def _given(run: RunFolder) -> dict[str, dict[str, Path]]:
    """Return the tables of the two steps before, for each chromosome.

    The list of the step `annotate` names the chromosomes, and not its folders. So a
    lost folder stops the step.
    """
    run.finished(reader.STEP)
    rows = run.finished(annotate.STEP)["rows"]
    found = {
        chrom: {
            name: run.folder / step / table / f"chrom={chrom}" / PART_FILE
            for name, (step, table) in GIVEN.items()
        }
        for chrom in MAIN_CONTIGS
        if f"evidence/{chrom}" in rows
    }
    for chrom, paths in found.items():
        if absent := [name for name, path in paths.items() if not path.is_file()]:
            raise JudgeError(f"{chrom}: a step lost its table {', '.join(absent)}")
    return found


def judge_genome(config: Config, run: RunFolder, *, blind: bool = False) -> bool:
    """Do the step `rules`.

    Args:
        config: The configuration.
        run: The folder of the run. Its step `annotate` must be done.
        blind: Hide the own ClinVar record of each change from the guard of BA1 too.
            Only the test against the expert panels uses it. No command does.

    Returns:
        False when the step was done before with the same inputs.

    Raises:
        JudgeError: A table is not complete, or a database is not the one of the
            step before.
        StepError: A step before is not done, or its files changed.
        DatabaseError: A database is absent or has another version.
    """
    given = _given(run)
    found = databases.find(config, SOURCES)
    before = (run.step_facts(annotate.STEP) or {})["depends_on"]["databases"]
    if other := [name for name in SOURCES if before[name] != found.versions[name]]:
        raise JudgeError(f"the step annotate used another {', '.join(other)}")
    book = rulebook.load()
    now = Fingerprint(
        inputs={
            f"{name}/{chrom}": checksum(path)
            for chrom, paths in given.items()
            for name, path in paths.items()
        }
        | {path.name: checksum(path) for path in gene_overrides.files()},
        tools={"varidex": __version__, "duckdb": setup_check.DUCKDB_VERSION},
        databases=found.versions,
        rules_version=f"{book.version}, {book.checksum}{BLIND if blind else ''}",
    )
    if run.is_done(STEP, now):
        return False
    with (
        run.write_step(STEP, now) as writer,
        TemporaryDirectory(prefix=".work-", dir=writer.folder) as name,
    ):
        plan = workers.plan(JOB_GB, THREADS, config.workers, config.memory_limit_gb)
        writer.jobs = plan.facts()
        jobs = {
            chrom: Job(
                chrom=chrom,
                given=paths,
                found=found,
                parts={table: writer.part(chrom, table) for table in ORDER},
                work=Path(name),
                blind=blind,
            )
            for chrom, paths in given.items()
        }
        sizes = {
            chrom: paths["effects"].stat().st_size for chrom, paths in given.items()
        }
        spawn = multiprocessing.get_context("spawn")
        with ProcessPoolExecutor(plan.workers, mp_context=spawn) as pool:
            waiting = {
                chrom: pool.submit(make_chromosome, jobs[chrom])
                for chrom in workers.largest_first(sizes)
            }
            try:
                counts = {chrom: waiting[chrom].result() for chrom in given}
            except BaseException:
                pool.shutdown(cancel_futures=True)
                raise
        writer.facts["counts"] = {"by_chromosome": counts}
    return True
