# SPDX-License-Identifier: Apache-2.0
"""Step `annotate`: add the effect, the frequency, scores and reports to each change."""

import hashlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from varidex import (
    __version__,
    annotate_sql,
    databases,
    fastvep,
    reader,
    setup_check,
    workers,
)
from varidex.config import Config
from varidex.contigs import MITOCHONDRION, par_sql
from varidex.fastvep import FastvepError
from varidex.read_source import MAIN_CONTIGS
from varidex.run_folder import (
    PART_FILE,
    Fingerprint,
    RunFolder,
    StepError,
    StepWriter,
    checksum,
)

STEP = "annotate"
SOURCES = (
    "reference-grch38",
    "genes-ensembl",
    "genes-mane",
    "gnomad-exomes",
    "gnomad-exomes-an",
    "gnomad-constraint",
    "clinvar",
    "revel",
    "alphamissense",
    "clingen-validity",
    "gencc",
    "repeatmasker",
)
# The table of each question, and its source.
TABLES = {
    "transcripts": ("genes-ensembl", "transcripts"),
    "mane": ("genes-mane", "mane"),
    "numbers": ("gnomad-exomes-an", "numbers"),
    "highest": ("gnomad-exomes-an", "highest"),
    "constraint": ("gnomad-constraint", "constraint"),
    "clinvar": ("clinvar", "clinvar"),
    "revel": ("revel", "revel"),
    "alphamissense": ("alphamissense", "alphamissense"),
    "validity": ("clingen-validity", "validity"),
    "gencc": ("gencc", "gencc"),
    "repeats": ("repeatmasker", "repeats"),
}
# The files of fastVEP that serve each chromosome.
FOR_EACH = (
    ("clinvar", "clinvar.osa2"),
    ("clinvar", "clinvar_protein.oga"),
    ("repeatmasker", "repeatmasker.osi"),
    ("gnomad-constraint", "gnomad_genes.oga"),
    ("clingen-validity", "omim.oga"),
)
# The tables that the step writes, the columns only for its checks, and the order.
WRITTEN = {
    "effects": ("id, in_ensembl, new_terms, strength", "pos, ref, alt, transcript"),
    "evidence": ("id", "pos, ref, alt"),
    "clinvar": ("id", "pos, ref, alt, variation_id"),
    "gene_facts": ("", "gene_id"),
}
# The memory of one chromosome: fastVEP first, and then the tables of DuckDB.
JOB_GB, TABLE_MB = 3.5, 1500
THREADS = fastvep.THREADS
VCF_HEAD = "##file" + "format=VCFv4.2\n#" + "\t".join(fastvep.VCF_COLUMNS).upper()


class AnnotateError(StepError):
    """The step cannot give a complete answer. The text names no change."""


@dataclass(frozen=True)
class Job:
    """What one chromosome needs."""

    chrom: str
    changes: Path
    genes: Path
    found: databases.Databases
    program: Path

    @property
    def sites(self) -> Path:
        """Return the gnomAD folder of the chromosome."""
        return self.found.folders["gnomad-exomes"] / self.chrom

    def for_fastvep(self) -> list[Path]:
        """Return the files that fastVEP must load."""
        folders, chrom = self.found.folders, self.chrom
        files = [folders[source] / name for source, name in FOR_EACH]
        # These two have no value on the chromosome of the mitochondrion.
        if chrom != MITOCHONDRION:
            files.append(folders["revel"] / f"revel_{chrom}.osa2")
            names = ("gnomad", "spliceai", "phylop")
            files += [self.sites / f"{name}_{chrom}.osa2" for name in names]
        if absent := [path.name for path in files if not path.is_file()]:
            raise AnnotateError(f"{chrom}: no file {', '.join(absent)}")
        return files


def ask(
    connection: duckdb.DuckDBPyConnection, question: str, values: dict[str, object]
) -> None:
    """Ask a question with the values that it names. DuckDB refuses any other value."""
    used = {name: value for name, value in values.items() if f"${name}" in question}
    connection.execute(question, used)


def _count(rows: duckdb.DuckDBPyRelation) -> int:
    return int(rows.aggregate("count(*)").fetchall()[0][0])


def _write_asked(connection: duckdb.DuckDBPyConnection, path: Path) -> None:
    """Write the changes as a VCF with no sample column."""
    rows = connection.execute("SELECT chrom, pos, id, ref, alt FROM asked ORDER BY id")
    with path.open("w", encoding="ascii") as file:
        file.write(f"{VCF_HEAD}\n")
        while block := rows.fetchmany(50_000):
            file.writelines("\t".join(map(str, row)) + "\t.\t.\t.\n" for row in block)


def _check(connection: duckdb.DuckDBPyConnection, chrom: str) -> dict[str, int]:
    """Check the tables of one chromosome against each other.

    fastVEP and our own join look for the same changes in the same sources. So a
    database that one of them did not read, or a wrong join, gives two other counts.

    Returns:
        The count of changes for each source.

    Raises:
        AnnotateError: Two counts are not equal.
    """
    asked, marks, effects = map(connection.table, ("asked", "marks", "effects"))
    hits = connection.sql(annotate_sql.HITS_SQL)
    ours = dict(zip(hits.columns, hits.fetchall()[0], strict=True))
    changes = _count(asked)
    one_main = effects.aggregate("id, count(*) FILTER (main) AS n", "id").filter(
        "n = 1"
    )
    pairs = {
        "changes that came back": (
            changes,
            _count(marks.join(asked, "id, pos, ref, alt")),
        ),
        "changes with one main effect": (changes, _count(one_main)),
        "rows of evidence": (changes, _count(connection.table("evidence"))),
        "transcripts that Ensembl does not have": (
            0,
            _count(effects.filter("transcript IS NOT NULL AND NOT in_ensembl")),
        ),
        "changes with a repeat that only fastVEP found": (
            0,
            _count(
                marks.filter("repeats").join(
                    connection.table("evidence").filter("repeats IS NULL"),
                    "id",
                    how="semi",
                )
            ),
        ),
        "new words for an effect": (
            0,
            _count(effects.filter("new_terms > 0 OR strength IS NULL")),
        ),
    }
    for name, count in ours.items():
        source, _, part = name.partition("_of_")
        some = marks.filter(annotate_sql.SINGLE) if part else marks
        theirs = _count(some.filter(source))
        pairs[f"changes that fastVEP found in {name}"] = (count, theirs)
    if wrong := [name for name, (wanted, found) in pairs.items() if wanted != found]:
        numbers = {
            name: {"wanted": pairs[name][0], "found": pairs[name][1]} for name in wrong
        }
        raise AnnotateError(f"{chrom}: not equal: {'; '.join(wrong)}", {chrom: numbers})
    return {"changes": changes, **ours}


def _check_hits(total: dict[str, int]) -> None:
    """Refuse a database that answered nothing in the whole genome.

    The answer of fastVEP gives no second count for these, so nothing would show an
    empty table.
    """
    if silent := [name for name in annotate_sql.ONE_COUNT if total[name] == 0]:
        raise AnnotateError(f"no hit in the whole genome: {', '.join(silent)}")


def sites(
    connection: duckdb.DuckDBPyConnection, folder: Path, *, has_sites: bool
) -> None:
    """Make the view `sites` of gnomAD. It is empty for a chromosome without sites.

    Args:
        connection: The database that gets the view.
        folder: The gnomAD folder of the chromosome.
        has_sites: False when gnomAD has no sites there, or nobody needs them.
    """
    if not has_sites:
        # An empty table with the same columns, from any other chromosome.
        folder = min(path.parent for path in folder.parent.glob("*/gnomad.parquet"))
    table = connection.read_parquet(str(folder / "gnomad.parquet"))
    (table if has_sites else table.limit(0)).create_view("sites")


def make_tables(
    connection: duckdb.DuckDBPyConnection,
    job: Job,
    work: Path,
    parts: dict[str, Path],
) -> dict[str, int]:
    """Write the tables of one chromosome.

    Args:
        connection: An empty database in memory.
        job: What the chromosome needs.
        work: Private folder for the files between fastVEP and DuckDB.
        parts: Where each table goes.

    Returns:
        The counts of changes.
    """
    files = {
        name: str(job.found.folders[source] / f"{table}.parquet")
        for name, (source, table) in TABLES.items()
    }

    def make(question: str, **more: object) -> None:
        ask(connection, question, {"chrom": job.chrom, **files, **more})

    make(annotate_sql.ASKED_SQL, changes=str(job.changes))
    connection.table("asked").select(f"*, {par_sql()} AS par").create_view("placed")
    some = _count(connection.table("asked")) > 0
    if some:
        asked = work / "asked.vcf"
        _write_asked(connection, asked)
        reference = job.found.folders["reference-grch38"] / "reference.fa"
        answer = fastvep.annotate(
            job.program, asked, job.genes, reference, job.for_fastvep(), work
        )
        fastvep.load(connection, answer)
        answer.unlink()
    else:
        fastvep.load_nothing(connection)
    make(
        annotate_sql.EFFECTS_SQL,
        severity=list(annotate_sql.SEVERITY),
        impacts=annotate_sql.IMPACTS,
    )
    connection.execute("DROP TABLE said")
    has_sites = some and job.chrom != MITOCHONDRION
    sites(connection, job.sites, has_sites=has_sites)
    make(annotate_sql.EVIDENCE_SQL, has_sites=has_sites)
    make(annotate_sql.CLINVAR_SQL)
    make(annotate_sql.GENE_FACTS_SQL)
    counts = _check(connection, job.chrom)
    make(annotate_sql.ONE_COUNT_SQL)
    counts |= dict(zip(annotate_sql.ONE_COUNT, connection.fetchall()[0], strict=True))
    for name, (hidden, order) in WRITTEN.items():
        shown = f"* EXCLUDE ({hidden})" if hidden else "*"
        table = connection.table(name).order(order).select(shown)
        table.write_parquet(str(parts[name]), compression="zstd")
    return counts


def _make_chromosome(job: Job, work: Path, writer: StepWriter) -> dict[str, int]:
    """Write the tables of one chromosome with a database of its own in memory."""
    own = work / job.chrom
    own.mkdir(mode=0o700)
    parts = {table: writer.part(job.chrom, table) for table in WRITTEN}
    try:
        with duckdb.connect(
            ":memory:", config=reader.settings(TABLE_MB, THREADS, own)
        ) as connection:
            connection.execute("SET enable_progress_bar = false")
            return make_tables(connection, job, own, parts)
    except duckdb.Error as error:
        # Its text can repeat a row of the person.
        name = type(error).__name__
        raise AnnotateError(f"{job.chrom}: DuckDB stopped with {name}") from None
    except FastvepError as error:
        raise AnnotateError(f"{job.chrom}: {error}") from None


def _changes(run: RunFolder) -> dict[str, Path]:
    """Return the changes of each chromosome from the step `read`."""
    facts = run.step_facts(reader.STEP)
    if facts is None:
        raise AnnotateError("the step read is not done")
    folder = run.folder / reader.STEP / "changes"
    places = {
        chrom: folder / f"chrom={chrom}" / PART_FILE
        for chrom in MAIN_CONTIGS
        if f"changes/{chrom}" in facts["rows"]
    }
    if absent := [chrom for chrom, path in places.items() if not path.is_file()]:
        raise AnnotateError(f"the step read lost its table for {', '.join(absent)}")
    return places


def annotate_genome(config: Config, run: RunFolder) -> bool:
    """Do the step `annotate`.

    Args:
        config: The configuration.
        run: The folder of the run. Its step `read` must be done.

    Returns:
        False when the step was done before with the same inputs.

    Raises:
        AnnotateError: A table is not complete.
        DatabaseError: A database is absent or has another version.
    """
    changes = _changes(run)
    found = databases.find(config, SOURCES)
    total = hashlib.sha256()
    for path in changes.values():
        total.update(checksum(path).encode())
    now = Fingerprint(
        inputs={"changes": total.hexdigest()},
        tools={
            "varidex": __version__,
            "fastvep": setup_check.FASTVEP_VERSION,
            "fastvep_program": checksum(config.tools.fastvep),
            "duckdb": setup_check.DUCKDB_VERSION,
        },
        databases=found.versions,
    )
    if run.is_done(STEP, now):
        return False
    with (
        run.write_step(STEP, now) as writer,
        TemporaryDirectory(prefix=".work-", dir=writer.folder) as name,
    ):
        work = Path(name)
        genes = found.folders["genes-ensembl"] / "genes.gff3"
        by_chrom = fastvep.split_genes(genes, work / "genes")
        plan = workers.plan(JOB_GB, THREADS, config.workers, config.memory_limit_gb)
        writer.jobs = plan.facts()
        sizes = {chrom: path.stat().st_size for chrom, path in changes.items()}
        with ThreadPoolExecutor(plan.workers) as pool:
            waiting = {}
            for chrom in workers.largest_first(sizes):
                job = Job(
                    chrom, changes[chrom], by_chrom[chrom], found, config.tools.fastvep
                )
                waiting[chrom] = pool.submit(_make_chromosome, job, work, writer)
            try:
                counts = {chrom: waiting[chrom].result() for chrom in changes}
            except BaseException:
                pool.shutdown(cancel_futures=True)
                raise
        total_counts = {
            key: sum(c[key] for c in counts.values())
            for key in next(iter(counts.values()))
        }
        _check_hits(total_counts)
        writer.facts["counts"] = {"total": total_counts, "by_chromosome": counts}
    return True
