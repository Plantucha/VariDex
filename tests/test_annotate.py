# SPDX-License-Identifier: Apache-2.0
"""The step `annotate` gives each carried change its answers, or it stops."""

import hashlib
import json
import shutil
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import duckdb
import pytest
from judged import list_again

from varidex import (
    __version__,
    annotate,
    annotate_sql,
    cli,
    config,
    databases,
    fastvep,
    program,
    reader,
    setup_check,
)
from varidex.annotate import AnnotateError, annotate_genome
from varidex.config import Config
from varidex.databases import DatabaseError
from varidex.run_folder import RunFolder, StepError
from varidex.step_files import checksum

Key = tuple[str, int, str, str]


def table(run: RunFolder, name: str) -> list[dict[str, Any]]:
    """Return the rows of a table of the step, in the order of the files."""
    with duckdb.connect() as connection:
        places = str(run.folder / "annotate" / name / "chrom=*" / "part.parquet")
        rows = connection.read_parquet(places, hive_partitioning=False)
        return [dict(zip(rows.columns, r, strict=True)) for r in rows.fetchall()]


def key(row: dict[str, Any]) -> Key:
    """Return the place and the letters of a change."""
    return row["chrom"], row["pos"], row["ref"], row["alt"]


@pytest.fixture(scope="module")
def done(whole_rig: Config) -> RunFolder:
    """Return the run on the made-up person."""
    run = RunFolder(whole_rig.results_folder, "annotated")
    assert reader.read_genome(whole_rig, run)
    assert annotate_genome(whole_rig, run)
    return run


@pytest.fixture(scope="module")
def carried(truth: dict[str, Any]) -> dict[Key, dict[str, Any]]:
    """Return the right answers for each change that the person carries."""
    return {key(c): c for c in truth["changes"] if c["state"] == "carried"}


def test_effects(done: RunFolder, carried: dict[Key, dict[str, Any]]) -> None:
    """Each gene near a change has the right effect, and one row is the main one."""
    found: dict[Key, dict[str, str]] = {name: {} for name in carried}
    for row in table(done, "effects"):
        effects = found[key(row)]
        assert row["gene"] not in effects
        if row["gene"]:
            effects[row["gene"]] = row["terms"][0]
        else:
            assert row["terms"] == ["intergenic_variant"]
            assert (row["main"], row["main_reason"]) == (True, "no_transcript")
    assert found == {name: change["effects"] for name, change in carried.items()}


def test_main_effect(done: RunFolder, carried: dict[Key, dict[str, Any]]) -> None:
    """A transcript that holds the change goes before one that is near."""
    main = [row for row in table(done, "effects") if row["main"]]
    assert [key(row) for row in main] == sorted(carried)
    for row in main:
        inside = [
            gene
            for gene, effect in carried[key(row)]["effects"].items()
            if "stream_gene" not in effect
        ]
        assert not inside or row["gene"] == inside[0]
        assert (row["distance"] is None) == (bool(inside) or not row["gene"])
        assert row["stronger_than_main"] is False
    named = {row["pos"]: (row["hgvsc"], row["hgvsp"]) for row in main}
    assert named[3046] == (
        "ENST90000000001.1:c.16G>A",
        "ENSP90000000001.1:p.Glu6Lys",
    )
    assert named[3063][1] == "ENSP90000000001.1:p.Leu11="


def test_evidence(done: RunFolder, carried: dict[Key, dict[str, Any]]) -> None:
    """Each change has the frequency state and the scores of its own letters."""
    rows = table(done, "evidence")
    assert [key(row) for row in rows] == sorted(carried)
    states = set()
    for row in rows:
        right = carried[key(row)]
        states.add(row["frequency_state"])
        assert row["frequency_state"] == right["gnomad"]["state"]
        assert row["ac"] == right["gnomad"]["ac"]
        assert row["revel"] == row["alphamissense"] == right["revel"]
        in_gnomad = right["gnomad"]["ac"] is not None
        assert (row["spliceai_ds_max"], row["phylop"]) == (
            (0.01, 2.5) if in_gnomad else (None, None)
        )
        for score in ("spliceai", "phylop"):
            reason = None if in_gnomad else "not_in_gnomad"
            assert row[f"no_{score}_reason"] == reason
        for score in ("revel", "alphamissense"):
            reason = None if right["revel"] else f"not_in_{score}"
            assert row[f"no_{score}_reason"] == reason
        low = row["frequency_state"] == "absent_not_read"
        assert row["not_read_reason"] == ("low_allele_number" if low else None)
        if right["revel"]:
            assert [score["score"] for score in row["revel_all"]] == [
                0.99,
                right["revel"],
            ]
        else:
            assert row["revel_all"] is None
    assert states == {"found", "filtered", "absent_and_read", "absent_not_read"}


def test_reports(done: RunFolder, carried: dict[Key, dict[str, Any]]) -> None:
    """Each report is that of the exact change."""
    found = {
        key(row): (row["significance"], row["stars"]) for row in table(done, "clinvar")
    }
    assert found == {
        name: (c["clinvar"]["says"], c["clinvar"]["stars"])
        for name, c in carried.items()
        if c["clinvar"]
    }


def test_gene_facts(done: RunFolder) -> None:
    """Each gene has its constraint and its diseases."""
    found = [
        (
            row["gene"],
            row["hgnc_id"],
            row["pli"],
            row["constraint_is_mane_select"],
            [link["inheritance"] for link in row["clingen"]],
            len(row["gencc"]),
        )
        for row in table(done, "gene_facts")
    ]
    assert found == [
        ("MADEUP1", "HGNC:90000001", 0.99, True, ["AD"], 2),
        ("MADEUP2", "HGNC:90000002", 0.01, True, ["AR"], 2),
        ("MADEUP3", "HGNC:90000003", 0.5, True, ["XL"], 2),
    ]


def test_json_of_the_step(whole_rig: Config, done: RunFolder) -> None:
    """The counts have each source, and the same inputs need no second run."""
    facts = done.step_facts("annotate")
    assert facts
    total = facts["facts"]["counts"]["total"]
    assert total["changes"] == facts["rows"]["evidence/chr21"] + 2
    assert all(total.values())
    assert set(annotate_sql.ONE_COUNT) < set(total)
    assert facts["jobs"]["number"] >= 1
    assert "threads each, set by" in facts["jobs"]["reason"]
    assert set(facts["depends_on"]["databases"]) == set(annotate.SOURCES)
    assert not annotate_genome(whole_rig, done)
    assert not list((done.folder / "annotate").glob(".work*"))


def _own_database(config: Config, folder: Path, source: str) -> tuple[Config, Path]:
    """Return settings with a real copy of one database, and its folder."""
    place = folder / "db"
    shutil.copytree(config.database_folder, place, symlinks=True)
    found = place / databases.find(config, [source]).folders[source].name
    real = found.resolve()
    found.unlink()
    shutil.copytree(real, found)
    return replace(config, database_folder=place), found


def _rewrite(path: Path, columns: str, rows: str = "true") -> None:
    """Write a table again with other columns or fewer rows."""
    with duckdb.connect() as connection:
        found = connection.read_parquet(str(path)).select(columns).filter(rows)
        found.to_table("copy")
        connection.table("copy").write_parquet(str(path))
    list_again(path)


@pytest.mark.parametrize(
    ("source", "fault", "says"),
    [
        (
            "revel",
            lambda p: (p / "revel_chr21.osa2").unlink(),
            "chr21: no file revel_chr21.osa2",
        ),
        (
            "gnomad-exomes",
            lambda p: shutil.rmtree(p / "chrX"),
            "chrX: no file gnomad_chrX.osa2, spliceai_chrX.osa2, phylop_chrX.osa2",
        ),
        (
            "revel",
            lambda p: _rewrite(
                p / "revel.parquet", "* REPLACE (alt AS ref, ref AS alt)"
            ),
            "chr21: not equal: changes that fastVEP found in revel",
        ),
        (
            "gnomad-exomes",
            lambda p: _rewrite(p / "chr21/gnomad.parquet", "*", "filter = 'PASS'"),
            "chr21: not equal: changes that fastVEP found in gnomad",
        ),
        (
            "gnomad-exomes",
            lambda p: _rewrite(
                p / "chrX/gnomad.parquet", "* REPLACE (NULL::DOUBLE AS phylop)"
            ),
            "chrX: not equal: changes that fastVEP found in phylop_of_single_letters",
        ),
        (
            "clinvar",
            lambda p: _rewrite(p / "clinvar.parquet", "*", "stars > 1"),
            "chr21: not equal: changes that fastVEP found in clinvar",
        ),
        (
            "repeatmasker",
            lambda p: _rewrite(
                p / "repeats.parquet", "* REPLACE (1 AS first, 2 AS last)"
            ),
            "changes that fastVEP found in repeats_of_single_letters",
        ),
        (
            "genes-ensembl",
            lambda p: _rewrite(p / "transcripts.parquet", "*", "gene_id NOT LIKE '%2'"),
            "transcripts that Ensembl does not have",
        ),
        (
            "clinvar",
            lambda p: (p / "clinvar.parquet").write_bytes(b"PAR1"),
            "chr21: DuckDB stopped with",
        ),
    ],
)
def test_a_wrong_database_stops_the_step(
    whole_rig: Config,
    done: RunFolder,
    tmp_path: Path,
    source: str,
    fault: Callable[[Path], object],
    says: str,
) -> None:
    """A part that is absent, or a table with other rows, gives no result."""
    settings, folder = _own_database(whole_rig, tmp_path, source)
    fault(folder)
    proof = json.loads((folder / "SOURCE.json").read_text())
    (folder / "SOURCE.json").write_text(json.dumps(proof | {"command": "changed"}))
    with pytest.raises(AnnotateError) as caught:
        annotate_genome(settings, done)
    assert says in str(caught.value)
    assert caught.value.__cause__ is None
    assert str(tmp_path) not in str(caught.value)


@pytest.mark.parametrize(
    ("source", "file"),
    [
        ("alphamissense", "alphamissense"),
        ("gnomad-exomes-an", "numbers"),
        ("gnomad-exomes-an", "highest"),
        ("genes-mane", "mane"),
        ("gnomad-constraint", "constraint"),
        ("clingen-validity", "validity"),
        ("gencc", "gencc"),
    ],
)
def test_an_empty_table_stops_the_step(
    whole_rig: Config, done: RunFolder, tmp_path: Path, source: str, file: str
) -> None:
    """A database with no answer in the whole genome is a fault, not a result."""
    settings, folder = _own_database(whole_rig, tmp_path, source)
    _rewrite(folder / f"{file}.parquet", "*", "false")
    proof = json.loads((folder / "SOURCE.json").read_text())
    (folder / "SOURCE.json").write_text(json.dumps(proof | {"command": "changed"}))
    with pytest.raises(AnnotateError) as caught:
        annotate_genome(settings, done)
    # The disease lists need the gene numbers of MANE.
    lost = [source]
    if source == "genes-mane":
        lost += ["clingen-validity", "gencc"]
    assert str(caught.value) == f"no hit in the whole genome: {', '.join(lost)}"


def test_counts_of_a_fault_are_private(
    whole_rig: Config,
    done: RunFolder,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The screen has the chromosome and the check. The run folder has the numbers."""
    run = RunFolder(whole_rig.results_folder, "fault")
    shutil.copytree(done.folder / "read", run.folder / "read")
    wrong = changed(whole_rig, tmp_path, "s/missense_variant/new_variant/")
    monkeypatch.setattr(config, "load", lambda _path: wrong)
    assert cli.main(["annotate", "--run", "fault"]) == 1
    told = capsys.readouterr().err
    assert told == (
        "annotate: chr21: not equal: new words for an effect\n"
        "the numbers are in annotate.faults.json of the run\n"
    )
    place = run.folder / "annotate.faults.json"
    assert json.loads(place.read_text()) == {
        "chr21": {"new words for an effect": {"wanted": 0, "found": 3}}
    }
    assert place.stat().st_mode & 0o777 == 0o600
    assert annotate_genome(whole_rig, run)
    assert not place.exists()
    shutil.rmtree(run.folder)


def test_absent_database_and_absent_step(
    whole_rig: Config, done: RunFolder, tmp_path: Path
) -> None:
    """The step needs each database and the tables of the step before it."""
    settings, folder = _own_database(whole_rig, tmp_path, "gencc")
    shutil.rmtree(folder)
    with pytest.raises(DatabaseError, match="database gencc: absent"):
        annotate_genome(settings, done)
    run = RunFolder(whole_rig.results_folder, "nothing")
    with pytest.raises(StepError, match="the step read is not done"):
        annotate_genome(whole_rig, run)
    shutil.copytree(done.folder / "read", run.folder / "read")
    shutil.rmtree(run.folder / "read" / "changes" / "chrom=chrX")
    with pytest.raises(
        StepError, match=r"absent.*: changes/chrom=chrX/part\.parquet\. Do"
    ):
        annotate_genome(whole_rig, run)


@pytest.mark.parametrize(
    ("text", "says"),
    [
        ("exit 3", "chr21: fastVEP ended with exit code 3"),
        ("exit 0", "chr21: fastVEP loaded 0 of 9 databases"),
        ("sleep 5", "chr21: fastVEP did not end in 1 seconds"),
        (
            (
                "echo 'Loaded 6 supplementary annotation source(s)' >&2\n"
                "echo 'Loaded 3 gene-level annotation source(s)' >&2\n"
                'cp "$3" "$5"'
            ),
            "chr21: the answer of fastVEP does not name each field",
        ),
    ],
)
def test_fastvep_fails(
    whole_rig: Config,
    done: RunFolder,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    text: str,
    says: str,
) -> None:
    """A fault of fastVEP stops the step, also when its exit code is 0."""
    monkeypatch.setattr(fastvep, "SECONDS", 1)
    tool = tmp_path / "fastvep"
    tool.write_text(f"#!/bin/sh\n{text}\n")
    tool.chmod(0o755)
    settings = replace(whole_rig, tools=replace(whole_rig.tools, fastvep=tool))
    with pytest.raises(AnnotateError) as caught:
        annotate_genome(settings, done)
    assert str(caught.value) == says


def changed(settings: Config, folder: Path, change: str) -> Config:
    """Return settings with a fastVEP whose answer goes through `sed`."""
    tool = folder / "fastvep"
    tool.write_text(
        f"#!/bin/sh\n'{settings.tools.fastvep}' \"$@\" && sed -i '{change}' \"$5\"\n"
    )
    tool.chmod(0o755)
    return replace(settings, tools=replace(settings.tools, fastvep=tool))


# The rows of `sed` that are a deletion.
DELETION = "/\t[ACGT][ACGT][ACGT]*\t[ACGT]\t/"
SWAP = "s/\\(\t[0-9]*\t\\)\\([ACGT]\\)\t\\([ACGT]\\)\t/\\1\\3\t\\2\t/"


@pytest.mark.parametrize(
    ("change", "says"),
    [
        (SWAP, "changes that came back"),
        ("s/missense_variant/new_variant/", "new words for an effect"),
        ("s/|HGVSg|/|Other|/", "does not name each field"),
        ("s/|SOURCE|/|HGVSc|/", "does not name each field"),
        (
            f"{DELETION}s/$/;FV_REPEATMASKER=x/",
            "changes with a repeat that only fastVEP found",
        ),
    ],
)
def test_another_answer(
    whole_rig: Config, done: RunFolder, tmp_path: Path, change: str, says: str
) -> None:
    """Other letters than asked, a new word or a lost field stops the step."""
    with pytest.raises(AnnotateError, match=says):
        annotate_genome(changed(whole_rig, tmp_path, change), done)


@pytest.mark.parametrize(
    "change",
    ["s/$/;FV_PHYLOP=1/", "s/;FV_REPEATMASKER=[^;]*//"],
    ids=["phylop", "repeat"],
)
def test_place_of_a_deletion(
    whole_rig: Config, done: RunFolder, tmp_path: Path, change: str
) -> None:
    """For a deletion, fastVEP looks at one place only. That is not a fault."""
    run = RunFolder(whole_rig.results_folder, "deletion")
    shutil.copytree(done.folder / "read", run.folder / "read", dirs_exist_ok=True)
    (run.folder / "read").chmod(0o700)
    assert annotate_genome(changed(whole_rig, tmp_path, f"{DELETION}{change}"), run)
    shutil.rmtree(run.folder)


def test_a_chromosome_with_no_change(
    whole_rig: Config, done: RunFolder, tmp_path: Path
) -> None:
    """It gives empty tables with the same columns."""
    run = RunFolder(whole_rig.results_folder, "no-change")
    shutil.copytree(done.folder / "read", run.folder / "read")
    part = run.folder / "read" / "changes" / "chrom=chrX" / "part.parquet"
    _rewrite(part, "*", "false")
    assert annotate_genome(whole_rig, run)
    with duckdb.connect() as connection:
        for name in annotate.WRITTEN:
            places = [
                run.folder / "annotate" / name / f"chrom={chrom}" / "part.parquet"
                for chrom in ("chrX", "chr21")
            ]
            empty, full = (connection.read_parquet(str(place)) for place in places)
            assert not empty.fetchall()
            assert full.fetchall()
            assert (empty.columns, empty.types) == (full.columns, full.types)


def test_what_the_step_depends_on(whole_rig: Config, done: RunFolder) -> None:
    """It names the tables of `read`, each program and each database."""
    facts = done.step_facts("annotate")
    assert facts is not None
    total = hashlib.sha256()
    for chrom in ("chr21", "chr22", "chrX"):
        part = done.folder / "read" / "changes" / f"chrom={chrom}" / "part.parquet"
        total.update(checksum(part).encode())
    assert facts["depends_on"] == {
        "inputs": {"changes": total.hexdigest()},
        "tools": {
            "varidex": __version__,
            "fastvep": setup_check.FASTVEP_VERSION,
            "fastvep_program": checksum(whole_rig.tools.fastvep),
            "duckdb": setup_check.DUCKDB_VERSION,
        },
        "databases": databases.find(whole_rig, annotate.SOURCES).versions,
        "rules_version": None,
        "program": program.checksum(),
    }


def test_command(
    whole_rig: Config,
    done: RunFolder,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The command names the state and gives no count of the person."""
    monkeypatch.setattr(config, "load", lambda _path: whole_rig)
    assert cli.main(["annotate", "--run", done.folder.name]) == 0
    assert "annotate: done, nothing changed" in capsys.readouterr().out
    assert cli.main(["annotate", "--run", "never-read"]) == 1
    assert "annotate: the step read is not done" in capsys.readouterr().err


def test_files_for_fastvep(tmp_path: Path) -> None:
    """The mitochondrion needs five files, and each other chromosome four more."""
    names = {source for source, _ in annotate.FOR_EACH} | {"revel", "gnomad-exomes"}
    found = databases.Databases({name: tmp_path / name for name in names}, {})
    for source, name in annotate.FOR_EACH:
        (tmp_path / source).mkdir(exist_ok=True)
        (tmp_path / source / name).touch()
    job = annotate.Job("chrM", tmp_path, tmp_path, found, tmp_path)
    assert [path.name for path in job.for_fastvep()] == [
        name for _, name in annotate.FOR_EACH
    ]
    absent = "revel_chr1.osa2, gnomad_chr1.osa2, spliceai_chr1.osa2, phylop_chr1.osa2"
    with pytest.raises(AnnotateError, match=f"chr1: no file {absent}"):
        replace(job, chrom="chr1").for_fastvep()


@pytest.mark.parametrize("more", ["", "#CHROM\n"])
def test_answer_that_names_no_field(tmp_path: Path, more: str) -> None:
    """An answer with no list of fields stops the step, also when it ends early."""
    answer = tmp_path / "answer"
    answer.write_text("##made up\n" + more, encoding="utf-8")
    with pytest.raises(fastvep.FastvepError, match="does not name each field"):
        fastvep._places(answer)
