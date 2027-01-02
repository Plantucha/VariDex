#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the full-size tests and write one result file for a commit.

    rig_check.py --config FILE --public DIR --out DIR

CI cannot run these tests: they need tools or public files that are too large for it.
`tools/land.py` asks for the result file when a change touches the reader, the
annotation or the rules. No test here reads a real genome of a person who is not public.
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

import duckdb

import csq_compare
import effect_compare
import made_up_setup
import make_person
import measure
import reader_compare
import tool_compare
import transcript_compare
from varidex import config, databases, reader
from varidex.fastvep import FastvepError
from varidex.read_source import ReadError
from varidex.rules import rulebook
from varidex.run_folder import RunFolder

ROOT = Path(__file__).resolve().parents[1]
SEEDS = range(1, 21)
MAIN_CONTIGS = [f"chr{name}" for name in (*range(1, 23), "X", "Y", "M")]
INDEX = "reference/GCA_000001405.15_GRCh38_no_alt_analysis_set.fna.fai"
# Public samples of Genome in a Bottle. They are complete files of a public person.
SAMPLES = {
    "HG002 v5.0q": "giab/HG002-v5.0q/HG002_GRCh38_v5.0q_smvar.vcf.gz",
    "HG002 v4.2.1": "giab/HG002-v4.2.1/HG002_GRCh38_1_22_v4.2.1_benchmark.vcf.gz",
}
# The limits of each step: seconds, and memory in GB.
LIMITS = {"read": (900, 4.0), "annotate": (3600, 8.0), "rules": (900, 8.0)}
MEMORY_GB = 8.0
# Two databases that fastVEP does not count. Each must answer on each of these.
EACH = tuple(f"chr{name}" for name in (*range(1, 23), "X"))
ANSWERS = ("alphamissense", "gnomad-exomes-an")
STEPS = {
    "HG002 v5.0q": ("read", "annotate", "rules"),
    "HG002 v4.2.1": ("read",),
}


@dataclass(frozen=True)
class Result:
    """The result of one test. A test that examined nothing did not pass."""

    name: str
    examined: int
    faults: int

    @property
    def passed(self) -> bool:
        """Tell if the test looked at something and found no fault."""
        return self.examined > 0 and self.faults == 0


def check_person(settings: config.Config, _public: Path) -> list[Result]:
    """Compare bcftools and fastVEP with the right answers, for 20 made-up persons."""
    places = effects = place_faults = effect_faults = 0
    for seed in SEEDS:
        with tempfile.TemporaryDirectory() as name:
            person = Path(name) / "person"
            make_person.write(seed, person)
            truth = json.loads((person / "truth.json").read_text(encoding="utf-8"))
            right_places = tool_compare.right_places(truth)
            found = tool_compare.bcftools_places(settings.tools.bcftools, person)
            places += len(right_places)
            place_faults += len(right_places ^ found)
            right_effects = tool_compare.right_effects(truth)
            said = tool_compare.fastvep_effects(settings.tools.fastvep, person)
            effects += len(right_effects)
            effect_faults += len(right_effects ^ said)
    return [
        Result("bcftools places", places, place_faults),
        Result("fastVEP effects", effects, effect_faults),
    ]


def check_reader(settings: config.Config, _public: Path) -> list[Result]:
    """Compare the reader with the right answers, for 20 made-up persons."""
    examined = faults = 0
    for seed in SEEDS:
        with tempfile.TemporaryDirectory() as name:
            out = Path(name)
            path = made_up_setup.write(seed, out, settings.tools.bcftools)
            run = RunFolder(out / "results", "made-up")
            reader.read_genome(config.load(str(path)), run)
            truth = json.loads((out / "person" / "truth.json").read_text("utf-8"))
            one, wrong = reader_compare.truth_faults(run.folder / "read", truth)
            examined, faults = examined + one, faults + wrong
    return [Result("reader rows", examined, faults)]


def check_effects(
    settings: config.Config, run: Path, reference: Path, name: str
) -> Result:
    """Compare the effects of a finished run with `bcftools csq`, and list the rest.

    Only single letters with two different answers are faults.
    """
    genes = databases.find(settings, ("genes-ensembl",)).folders["genes-ensembl"]
    with tempfile.TemporaryDirectory(dir=settings.results_folder) as work:
        kinds = csq_compare.compare(
            settings.tools.bcftools, run, genes / "genes.gff3", reference, Path(work)
        )
    for kind in kinds:
        if not kind.equal:
            print(f"{name}: fastVEP {kind.ours}, csq {kind.theirs}: {kind.number}")
    title = f"{name}: effects of single letters equal to bcftools csq"
    return Result(title, *csq_compare.too_many(kinds))


def check_public_sample(settings: config.Config, public: Path) -> list[Result]:
    """Run the real commands on public samples. Compare the reader with bcftools."""
    results: list[Result] = []
    bcftools = settings.tools.bcftools
    reference = databases.find(settings, [reader.REFERENCE]).folders[reader.REFERENCE]
    reference /= "reference.fa"
    for name, file in SAMPLES.items():
        with tempfile.TemporaryDirectory(dir=settings.results_folder) as folder:
            work, genome = Path(folder), public / file
            path = work / "config.toml"
            made_up_setup.write_config(
                path,
                genome,
                work,
                settings.database_folder,
                bcftools,
                settings.tools.fastvep,
                MEMORY_GB,
            )
            for step in STEPS[name]:
                words: list[str | Path] = ["-m", "varidex", "--config", path, step]
                words += ["--run", "public"]
                found = measure.run([sys.executable, *words], work / "log")
                if found.code != 0:
                    raise ReadError(f"{name}, {step}: {found.output.strip()}")
                seconds, memory = LIMITS[step]
                slow, large = found.seconds > seconds, found.peak_gb > memory
                megabytes = round(found.peak_gb * 1000)
                results += [
                    Result(f"{name}, {step}: s", math.ceil(found.seconds), int(slow)),
                    Result(f"{name}, {step}: peak MB", megabytes, int(large)),
                    jobs_of(work / "public" / step / "step.json", f"{name}, {step}"),
                ]
            done = work / "public" / "read"
            if "annotate" in STEPS[name]:
                run = work / "public"
                results.append(check_effects(settings, run, reference, name))
                results.append(check_each(run / "annotate" / "step.json", name))
            hand = reader_compare.hand_faults(bcftools, genome, reference, done, work)
        results.append(Result(f"{name}: forms equal to plain bcftools", *hand))
    return results


def jobs_of(path: Path, name: str) -> Result:
    """Return how many jobs a step ran at the same time. It explains a slow run."""
    jobs = json.loads(path.read_text(encoding="utf-8"))["jobs"]
    print(f"{name}: {jobs['reason']}")
    return Result(f"{name}: jobs", jobs["number"], 0)


def check_each(path: Path, name: str) -> Result:
    """Look for a chromosome where a database has no answer at all."""
    facts = json.loads(path.read_text(encoding="utf-8"))["facts"]["counts"]
    found = facts["by_chromosome"]
    silent = [
        f"{chrom} {source}"
        for chrom in EACH
        for source in ANSWERS
        if not found.get(chrom, {}).get(source)
    ]
    for text in silent:
        print(f"{name}: no answer, {text}")
    return Result(
        f"{name}: answers on each chromosome", len(EACH) * len(ANSWERS), len(silent)
    )


def check_names(settings: config.Config, public: Path) -> list[Result]:
    """Compare effects and names with ClinVar, for a fixed sample of each effect."""
    found = databases.find(settings, ("genes-mane", "genes-ensembl", reader.REFERENCE))
    genes = found.folders["genes-ensembl"]
    with (
        tempfile.TemporaryDirectory(dir=settings.results_folder) as folder,
        duckdb.connect(config=reader.settings(3000, 4, Path(folder))) as connection,
    ):
        effect_compare.choose(
            connection,
            public / "clinvar",
            found.folders["genes-mane"] / "mane.parquet",
            genes / "transcripts.parquet",
        )
        examined, faults = effect_compare.compare(
            connection,
            settings.tools.fastvep,
            genes / "genes.gff3",
            found.folders[reader.REFERENCE] / "reference.fa",
            Path(folder),
        )
    return [
        Result(
            f"ClinVar names: {word}",
            examined[word],
            effect_compare.too_many(examined[word], faults[word]),
        )
        for word in effect_compare.WORDS
    ]


def check_transcripts(settings: config.Config, _public: Path) -> list[Result]:
    """Compare the model of a transcript with the names of fastVEP, for ClinVar."""
    names = ("clinvar-protein", "genes-ensembl", reader.REFERENCE)
    folders = databases.find(settings, names).folders
    escape = int(rulebook.load().limits["pvs1.nmd_escape_bases"].value)
    with (
        tempfile.TemporaryDirectory(dir=settings.results_folder) as folder,
        duckdb.connect(config=reader.settings(3000, 4, Path(folder))) as connection,
    ):
        found = transcript_compare.compare(
            connection,
            folders["clinvar-protein"] / "protein_changes.parquet",
            folders["genes-ensembl"] / "exons.parquet",
            folders[reader.REFERENCE] / "reference.fa",
            escape,
        )
    print("transcript model, no clear answer:", dict(found.not_clear), file=sys.stderr)
    print(*found.examples[:20], sep="\n", file=sys.stderr)
    return [
        Result(f"transcript model: {word}", found.examined[word], found.faults[word])
        for word in transcript_compare.KINDS
    ]


def check_reference(_settings: config.Config, public: Path) -> list[Result]:
    """Look for the 25 main contigs in the index of the public reference."""
    lines = (public / INDEX).read_text(encoding="ascii").splitlines()
    names = {line.split("\t")[0] for line in lines}
    absent = [name for name in MAIN_CONTIGS if name not in names]
    return [Result("main contigs", len(names), len(absent))]


TESTS: tuple[Callable[[config.Config, Path], list[Result]], ...] = (
    check_person,
    check_reference,
    check_reader,
    check_names,
    check_transcripts,
    check_public_sample,
)


def clean_commit(root: Path = ROOT) -> str | None:
    """Return the commit hash, or None when the files differ from the commit."""

    def git(*args: str) -> str:
        done = subprocess.run(
            ["git", *args], cwd=root, capture_output=True, text=True, check=True
        )
        return done.stdout.strip()

    return None if git("status", "--porcelain") else git("rev-parse", "HEAD")


def main(argv: list[str] | None = None) -> int:
    """Run each test and write the result file."""
    parser = argparse.ArgumentParser(description="Run the full-size tests.")
    parser.add_argument("--config")
    parser.add_argument("--public", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    options = parser.parse_args(argv)
    commit = clean_commit()
    if commit is None:
        print("the working tree has changes: commit them first", file=sys.stderr)
        return 2
    try:
        settings = config.load(options.config)
        results = [
            result for test in TESTS for result in test(settings, options.public)
        ]
    except (
        config.ConfigError,
        databases.DatabaseError,
        duckdb.Error,
        FastvepError,
        ReadError,
        OSError,
        subprocess.CalledProcessError,
    ) as error:
        print(f"a test could not look: {error}", file=sys.stderr)
        return 2
    passed = bool(results) and all(result.passed for result in results)
    tests = [{**asdict(result), "passed": result.passed} for result in results]
    for test in tests:
        print(json.dumps(test))
    facts = {"commit": commit, "passed": passed, "tests": tests}
    options.out.mkdir(parents=True, exist_ok=True)
    target = options.out / f"{commit}.json"
    new = target.with_suffix(".new")
    new.write_text(json.dumps(facts, indent=2) + "\n", encoding="utf-8")
    new.rename(target)
    print(f"{'PASSED' if passed else 'FAILED'}: {target}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
