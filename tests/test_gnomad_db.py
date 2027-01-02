# SPDX-License-Identifier: Apache-2.0
"""A hole reads as "absent from gnomAD". So a chromosome is complete or not there."""

import gzip
import hashlib
import json
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import duckdb
import pytest

import gnomad_db
from database_folder import VCF_COLUMNS, VCF_START, BuildError
from person import bgzf

INTEGERS = (*gnomad_db.COUNTS, *gnomad_db.LARGEST)
SITES = {
    "chr21 100 A G PASS": "AC=3;AN=1000;nhomalt=1;AC_XY=1;AN_XY=400;nhomalt_XY=0;"
    "AF=0.003;AF_grpmax=0.01;AC_grpmax=2;AN_grpmax=200;grpmax=afr;AF_afr=0.01;"
    "fafmax_faf95_max=1.23456e-07;spliceai_ds_max=0.25;phylop=-1.5;lcr",
    "chr21 100 A T AC0;AS_VQSR": "AC=0;AN=0;nhomalt=0;AC_XY=0;AN_XY=0;nhomalt_XY=0;"
    "phylop=-1.5;segdup;non_par",
    "chr21 200 CT C PASS": "AC=1;AN=10;AF=0.1;spliceai_ds_max=0;AF_sas=0",
}


def write_sites(folder: Path, sites: dict[str, str], without: str = "") -> Path:
    """Write a made-up gnomAD file with its list of checksums."""
    lines = [VCF_START.strip(), "##contig=<ID=chr21>", "##contig=<ID=chr22>"]
    lines += [f'##FILTER=<ID={name},Description="x">' for name in ("AC0", "AS_VQSR")]
    for key in gnomad_db.KEYS:
        kind = "Integer" if key in INTEGERS else "Float"
        kind = "String" if key == "grpmax" else kind
        number, kind = ("0", "Flag") if key in gnomad_db.FLAGS else ("A", kind)
        number = "1" if key in ("AN", "AN_XY", *gnomad_db.SCORES) else number
        if key != without:
            text = f'ID={key},Number={number},Type={kind},Description="x"'
            lines.append(f"##INFO=<{text}>")
    lines.append(VCF_COLUMNS.strip())
    for place, info in sites.items():
        chrom, pos, ref, alt, word = place.split()
        lines.append("\t".join((chrom, pos, ".", ref, alt, ".", word, info)))
    path = folder / "sites.vcf.gz"
    path.write_bytes(gzip.compress("\n".join([*lines, ""]).encode(), mtime=0))
    write_sums(path)
    return path


def write_sums(path: Path) -> None:
    """Write the list of checksums beside a file."""
    value = hashlib.sha256(path.read_bytes()).hexdigest()
    (path.parent / "SHA256SUMS").write_text(
        f"{'0' * 64}  ./x\n{value}  ./{path.name}\n"
    )


def build(path: Path, out: Path, bcftools: Path, fastvep: Path) -> int:
    """Run the tool for chromosome 21."""
    words = ["--input", path, "--sums", path.parent / "SHA256SUMS", "--work", out]
    words += ["--bcftools", bcftools, "--fastvep", fastvep, "--out", out]
    return gnomad_db.main(["chromosome", "chr21", *map(str, words)])


def ask_fastvep(
    fastvep: Path, databases: Path, folder: Path, changes: list[str]
) -> list[dict[str, Any]]:
    """Return what fastVEP finds for each change."""
    rows = [
        "\t".join((*c.split()[:2], ".", *c.split()[2:], ".\t.\t.")) for c in changes
    ]
    (folder / "ask.vcf").write_text(VCF_START + VCF_COLUMNS + "\n".join(rows) + "\n")
    command: list[str | Path] = [
        fastvep,
        "annotate",
        "-i",
        folder / "ask.vcf",
        "-o",
        folder / "said",
    ]
    command += ["--sa-only", "--sa-dir", databases, "--output-format", "json"]
    subprocess.run(command, check=True, capture_output=True)
    found = json.loads((folder / "said").read_text())
    return [row["alleles"][0] if row.get("alleles") else {} for row in found]


def test_one_chromosome(tmp_path: Path, bcftools: Path, fastvep: Path) -> None:
    """Each value arrives. What the file does not say is null, and never 0."""
    path = write_sites(tmp_path, SITES)
    assert build(path, tmp_path, bcftools, fastvep) == 0
    folder = tmp_path / "gnomad-exomes-4.1" / "chr21"
    with duckdb.connect() as connection:
        sites = connection.read_parquet(str(folder / "gnomad.parquet"))
        rows = [dict(zip(sites.columns, row, strict=True)) for row in sites.fetchall()]
    first, second, third = rows
    assert first == {
        "chrom": "chr21",
        "pos": 100,
        "ref": "A",
        "alt": "G",
        "filter": "PASS",
        "ac": 3,
        "an": 1000,
        "nhomalt": 1,
        "ac_xy": 1,
        "an_xy": 400,
        "nhomalt_xy": 0,
        "ac_grpmax": 2,
        "an_grpmax": 200,
        "af": 0.003,
        "af_grpmax": 0.01,
        "fafmax_faf95_max": 1.23456e-07,
        "spliceai_ds_max": 0.25,
        "phylop": -1.5,
        "lcr": True,
        "segdup": False,
        "non_par": False,
        "grpmax": "afr",
    } | {f"af_{name}": 0.01 if name == "afr" else None for name in gnomad_db.GROUPS}
    assert (second["filter"], second["an"], second["af"]) == ("AC0;AS_VQSR", 0, None)
    assert (second["lcr"], second["segdup"], second["non_par"]) == (False, True, True)
    assert second["spliceai_ds_max"] is None
    assert (third["spliceai_ds_max"], third["phylop"]) == (0, None)
    assert (third["af_sas"], third["af_afr"], third["nhomalt"]) == (0, None, None)
    facts = json.loads((folder / "SOURCE.json").read_text())
    assert facts["rows"] == 3
    assert facts["checksum"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert not list(tmp_path.glob("gnomad-*[!1]"))

    changes = ["chr21 100 A G", "chr21 100 A T", "chr21 100 A C", "chr21 100 G A"]
    found = ask_fastvep(fastvep, folder, tmp_path, changes)
    assert [row.get("gnomad", {}).get("allAn") for row in found] == [
        1000,
        0,
        None,
        None,
    ]
    assert found[0]["gnomad"]["lcr"] is True
    assert found[1]["gnomad"]["filterVqsr"] is True
    splice = [row.get("spliceAI", {}).get("dsDl") for row in found]
    assert splice == [0.25, None, None, None]
    assert [row.get("phylop") for row in found[:2]] == [-1.5, -1.5]
    assert build(path, tmp_path, bcftools, fastvep) == 1


@pytest.mark.parametrize(
    ("sites", "without", "reason"),
    [
        (SITES | {"chr22 5 A G PASS": "AC=1"}, "", "1 rows are not one plain change"),
        (SITES | {"chr21 300 A G,T PASS": "AC=1"}, "", "1 rows are not one plain"),
        (SITES | {"chr21 300 A G .": "AC=1"}, "", "1 rows are not one plain change"),
        (SITES | {"chr21 200 CT C AC0": "AC=0"}, "", "1 keys are there twice"),
        (SITES, "phylop", "bcftools"),
        ({}, "", "no value for gnomad"),
        ({"chr21 5 A G PASS": "phylop=1"}, "", "no value for spliceai"),
        ({"chr21 5 A G PASS": "spliceai_ds_max=1"}, "", "no value for phylop"),
    ],
)
def test_wrong_file(
    tmp_path: Path,
    bcftools: Path,
    fastvep: Path,
    capsys: pytest.CaptureFixture[str],
    sites: dict[str, str],
    without: str,
    reason: str,
) -> None:
    """A wrong file gives a reason and leaves no folder."""
    path = write_sites(tmp_path, sites, without)
    assert build(path, tmp_path, bcftools, fastvep) == 1
    assert reason in capsys.readouterr().err
    assert not list((tmp_path / "gnomad-exomes-4.1").iterdir())


def test_cut_or_changed_file(
    tmp_path: Path, bcftools: Path, fastvep: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The tool refuses a file that is not the public file, also a readable one."""
    path = write_sites(tmp_path, SITES)
    whole_text = path.read_bytes()
    path.write_bytes(
        path.read_bytes() + gzip.compress(b"chr21\t400\t.\tA\tG\t.\t.\t.\n")
    )
    assert build(path, tmp_path, bcftools, fastvep) == 1
    assert "another checksum" in capsys.readouterr().err
    whole = path.read_bytes()
    path.write_bytes(whole[: len(whole) // 2])
    write_sums(path)
    assert build(path, tmp_path, bcftools, fastvep) == 1
    assert "bcftools" in capsys.readouterr().err
    packed = bgzf.pack(gzip.decompress(whole_text))
    path.write_bytes(packed[: -len(bgzf.END)])
    write_sums(path)
    assert build(path, tmp_path, bcftools, fastvep) == 1
    assert "EOF marker" in capsys.readouterr().err
    silent = tmp_path / "bcftools"
    silent.write_text('#!/bin/sh\ncat > /dev/null\n[ "$1" != query ]\n')
    silent.chmod(0o755)
    assert build(path, tmp_path, silent, fastvep) == 1
    assert "bcftools: no text" in capsys.readouterr().err
    (tmp_path / "SHA256SUMS").write_text("0  ./other\n")
    assert build(path, tmp_path, bcftools, fastvep) == 1
    assert "does not name sites.vcf.gz" in capsys.readouterr().err
    assert not list(tmp_path.glob("gnomad-exomes-4.1/*"))


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("echo 'Wrote: x (2 records)'", "did not take all 3 lines"),
        ("echo 'Wrote: x'", "did not take all 3 lines"),
        ("echo 'no space' >&2; exit 3", "fastvep failed: no space"),
        ("exit 3", "fastvep failed: no text"),
    ],
)
def test_fastvep_loses_rows(
    tmp_path: Path,
    bcftools: Path,
    capsys: pytest.CaptureFixture[str],
    text: str,
    reason: str,
) -> None:
    """A database of fastVEP with fewer records than lines stops the chromosome."""
    tool = tmp_path / "fastvep"
    tool.write_text(f"#!/bin/sh\n{text}\n")
    tool.chmod(0o755)
    assert build(write_sites(tmp_path, SITES), tmp_path, bcftools, tool) == 1
    assert reason in capsys.readouterr().err
    assert not list(tmp_path.glob("gnomad-exomes-4.1/*"))


def test_finish(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The whole database is ready only with each chromosome, from the same tools."""
    whole = tmp_path / "gnomad-exomes-4.1"
    for number, chrom in enumerate(gnomad_db.CHROMOSOMES, 1):
        (whole / chrom).mkdir(parents=True)
        facts = {"input_file": chrom, "checksum": f"sum {chrom}", "rows": number}
        text = json.dumps(facts | {"tool_version": "1"})
        (whole / chrom / "SOURCE.json").write_text(text)
    words = ["finish", "--out", str(tmp_path)]
    good = (whole / "chrX" / "SOURCE.json").read_text()
    (whole / "chrX" / "SOURCE.json").unlink()
    assert gnomad_db.main(words) == 1
    assert "not built: chrX" in capsys.readouterr().err
    (whole / "chrX" / "SOURCE.json").write_text(good.replace('"1"', '"2"'))
    assert gnomad_db.main(words) == 1
    assert "different tools" in capsys.readouterr().err
    assert not (whole / "SOURCE.json").exists()
    (whole / "chrX" / "SOURCE.json").write_text(good)
    assert gnomad_db.main(words) == 0
    facts = json.loads((whole / "SOURCE.json").read_text())
    assert facts["rows"] == 300
    assert facts["checksum"]["chrX"] == "sum chrX"
    assert gnomad_db.main(words) == 1


def test_bcftools_stops_early(tmp_path: Path) -> None:
    """A tool that reads only the start gives its own reason."""
    source, tool = tmp_path / "sites", tmp_path / "tool"
    source.write_bytes(bytes(1 << 20))
    tool.write_text("#!/bin/sh\necho made-up fault >&2\nexit 3\n", encoding="utf-8")
    tool.chmod(0o700)
    with pytest.raises(BuildError, match="bcftools: made-up fault"):
        gnomad_db.read_sites(source, tool, tmp_path / "table")


def test_bcftools_stops_before_a_short_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A short file goes out only at the close. The reason stays the one of the tool."""
    source, tool, gone = tmp_path / "sites", tmp_path / "tool", tmp_path / "gone"
    source.write_bytes(b"short")
    tool.write_text(
        f"#!/bin/sh\nexec 0<&-\n: > '{gone}'\necho made-up fault >&2\nexit 3\n",
        encoding="utf-8",
    )
    tool.chmod(0o700)

    class Waits:
        """A checksum that waits until the tool closed its input."""

        def update(self, _block: bytes) -> None:
            """Wait for the file of the tool, and at most ten seconds."""
            end = time.monotonic() + 10
            while not gone.exists() and time.monotonic() < end:
                time.sleep(0.01)

    monkeypatch.setattr(gnomad_db, "hashlib", SimpleNamespace(sha256=Waits))
    with pytest.raises(BuildError, match="bcftools: made-up fault"):
        gnomad_db.read_sites(source, tool, tmp_path / "table")
    assert gone.exists()
