# SPDX-License-Identifier: Apache-2.0
"""Step `read`: turn a genome file into tables and account for each input row."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from varidex import __version__, databases, quality, read_source, workers
from varidex.config import Config
from varidex.read_source import MAIN_CONTIGS, ReadError
from varidex.read_tables import Job, make_tables
from varidex.reference import read_contigs
from varidex.run_folder import Fingerprint, RunFolder, StepWriter
from varidex.step_files import checksum

STEP = "read"
TABLES = ("changes", "coverage", "quality")
REFERENCE, REGIONS = "reference-grch38", "giab-stratifications"
# The memory of one chromosome: the tables of DuckDB and the two programs beside it.
JOB_GB, TABLE_MB = 0.9, 600
THREADS = 2
Setting = str | bool | int | float | list[str]


def settings(memory_mb: int, threads: int, spill: Path) -> dict[str, Setting]:
    """Return the settings of a DuckDB database in memory for private data."""
    return {
        "memory_limit": f"{memory_mb}MB",
        "threads": threads,
        "temp_directory": str(spill),
        # DuckDB must not fetch an extension from another machine.
        "autoinstall_known_extensions": False,
        "autoload_known_extensions": False,
    }


def _make_chromosome(
    config: Config, job: Job, work: Path, writer: StepWriter
) -> dict[str, int]:
    """Write the tables of one chromosome with a database of its own in memory."""
    own = work / job.chrom
    own.mkdir(mode=0o700)
    parts = {table: writer.part(job.chrom, table) for table in TABLES}
    try:
        with duckdb.connect(
            ":memory:", config=settings(TABLE_MB, THREADS, own)
        ) as connection:
            connection.execute("SET enable_progress_bar = false")
            return make_tables(connection, config.tools.bcftools, job, own, parts)
    except duckdb.Error as error:
        # Its text can repeat a row of the genome file.
        name = type(error).__name__
        raise ReadError(f"{job.chrom}: DuckDB stopped with {name}") from None


def _jobs(
    config: Config, found: databases.Databases, limits: dict[str, float], work: Path
) -> tuple[list[Job], dict[str, int]]:
    """Check the header and return a job for each main contig, and the row counts."""
    bcftools, genome = config.tools.bcftools, config.genome_file
    reference = found.folders[REFERENCE] / "reference.fa"
    index = work / "genome.csi"
    contigs = read_contigs(reference)
    header = read_source.read_header(bcftools, genome)
    names = read_source.check_header(header, contigs)
    read_source.make_index(bcftools, genome, index)
    rows = read_source.count_rows(bcftools, genome, index)
    read_source.check_row_names(rows, names)
    offsets, before = {}, 0
    for name, count in rows.items():
        offsets[name] = before
        before += count
    jobs = [
        Job(
            chrom=chrom,
            name_in_file=name,
            contig=contigs[chrom],
            rows=rows.get(name, 0),
            offset=offsets.get(name, 0),
            genome=read_source.with_index(genome, index),
            reference=reference,
            regions=found.folders[REGIONS] / "regions.parquet",
            limits=limits,
            sex=config.sex_chromosomes,
        )
        for chrom, name in ((chrom, names.get(chrom, chrom)) for chrom in MAIN_CONTIGS)
        if chrom in contigs
    ]
    return jobs, rows


def read_genome(config: Config, run: RunFolder) -> bool:
    """Do the step `read`.

    Args:
        config: The settings.
        run: The folder of the run.

    Returns:
        True when the step ran, False when it was done before with the same inputs.

    Raises:
        ReadError: The file cannot be read, or a row has no place.
    """
    found = databases.find(config, (REFERENCE, REGIONS))
    rules = quality.load()
    now = Fingerprint(
        inputs={
            "genome": checksum(config.genome_file),
            "sex_chromosomes": config.sex_chromosomes or "not named",
        },
        tools={
            "varidex": __version__,
            "duckdb": duckdb.__version__,
            "bcftools": read_source.version(config.tools.bcftools),
        },
        databases=found.versions,
        rules_version=rules.version,
    )
    if run.is_done(STEP, now):
        return False
    with (
        run.write_step(STEP, now) as writer,
        TemporaryDirectory(prefix=".work-", dir=writer.folder) as name,
    ):
        work = Path(name)
        jobs, rows = _jobs(config, found, rules.limits, work)
        plan = workers.plan(JOB_GB, THREADS, config.workers, config.memory_limit_gb)
        writer.jobs = plan.facts()
        sizes = {job.chrom: job.rows for job in jobs}
        by_name = {job.chrom: job for job in jobs}
        with ThreadPoolExecutor(plan.workers) as pool:
            waiting = {
                chrom: pool.submit(
                    _make_chromosome, config, by_name[chrom], work, writer
                )
                for chrom in workers.largest_first(sizes)
            }
            try:
                counts = {chrom: waiting[chrom].result() for chrom in by_name}
            except BaseException:
                pool.shutdown(cancel_futures=True)
                raise
        main = {job.name_in_file for job in jobs}
        other = {name: count for name, count in rows.items() if name not in main}
        total = {
            key: sum(c[key] for c in counts.values()) for key in counts[jobs[0].chrom]
        }
        writer.facts["counts"] = {
            "rows_in_the_file": sum(rows.values()),
            "rows_on_other_contigs": other,
            "total": total,
            "by_chromosome": counts,
        }
    return True
