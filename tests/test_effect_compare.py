# SPDX-License-Identifier: Apache-2.0
"""Tests for the comparison with the names of ClinVar."""

from __future__ import annotations

import gzip
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

import duckdb
import pytest

import effect_compare
import rig_check
from varidex import databases
from varidex.config import Config

MISSENSE = "NM_900000001.1(MADEUP1):c.151G>A (p.Ala51Thr)"
STOP = "NM_900000002.1(MADEUP2):c.46C>T (p.Gln16Ter)"
SPLICE = "NM_900000002.1(MADEUP2):c.90+1G>A"
SAID = ("MADEUP1", "missense_variant", "ENST1.1:c.151G>A", "ENSP1.1:p.Ala51Thr")
# Position of the change, word of ClinVar, and the name by hand.
KNOWN = (
    (3381, "missense_variant", MISSENSE),
    (6675, "nonsense", STOP),
    (6630, "splice_donor_variant", SPLICE),
)
Publish = Callable[..., Path]


@pytest.fixture
def publish(truth: dict[str, Any], tmp_path: Path) -> Publish:
    """Return a writer for the two files of ClinVar. It can replace a name."""

    def write(names: dict[str, str] | None = None) -> Path:
        reports = "##made-up\n"
        summary = "VariationID\tAssembly\tPositionVCF\tReferenceAlleleVCF"
        summary += "\tAlternateAlleleVCF\tName\n"
        for number, (place, word, name) in enumerate(KNOWN, 1):
            gene = name.partition("(")[2].partition(")")[0]
            change = next(
                change
                for change in truth["changes"]
                if change["chrom"] == "chr21" and change["pos"] == place
            )
            pos, ref, alt = str(change["pos"]), change["ref"], change["alt"]
            chrom = change["chrom"].removeprefix("chr")
            facts = f"GENEINFO={gene}:1;MC=SO:0000001|{word};ORIGIN=1"
            row = (chrom, pos, str(number), ref, alt, ".", ".", facts)
            reports += "\t".join(row) + "\n"
            title = (names or {}).get(name, name)
            named = (str(number), "GRCh38", pos, ref, alt, title)
            summary += "\t".join(named) + "\n"
        folder = tmp_path / "public" / "clinvar"
        folder.mkdir(parents=True, exist_ok=True)
        for file, text in (
            ("clinvar.vcf.gz", reports),
            ("variant_summary.txt.gz", summary),
        ):
            (folder / file).write_bytes(gzip.compress(text.encode()))
        return folder.parent

    return write


def _counts(settings: Config, public: Path) -> dict[str, tuple[int, int]]:
    results = rig_check.check_names(settings, public)
    return {
        result.name.removeprefix("ClinVar names: "): (result.examined, result.faults)
        for result in results
    }


def test_equal_names(whole_rig: Config, publish: Publish) -> None:
    """Each name by hand is equal. An effect with no change examined nothing."""
    found = _counts(whole_rig, publish())
    assert set(found) == set(effect_compare.WORDS)
    assert {word for word, count in found.items() if count == (1, 0)} == {
        word for _, word, _ in KNOWN
    }
    assert found["synonymous_variant"] == (0, 0)


@pytest.mark.parametrize(
    ("name", "other"),
    [
        (MISSENSE, MISSENSE.replace("Thr", "Val")),
        (STOP, STOP.replace("c.46", "c.47")),
    ],
)
def test_other_name(whole_rig: Config, publish: Publish, name: str, other: str) -> None:
    """One other letter or position in a name is a fault of that effect only."""
    found = _counts(whole_rig, publish({name: other}))
    wrong = {word for word, (_, faults) in found.items() if faults}
    assert wrong == {word for _, word, known in KNOWN if known == name}


@pytest.mark.parametrize(
    "other",
    [
        "NM_900000001.2(MADEUP1):c.151G>A (p.Ala51Thr)",
        "NM_900000001.1(MADEUP1):c.151GCT[3]",
    ],
)
def test_names_that_are_not_comparable(
    whole_rig: Config, publish: Publish, other: str
) -> None:
    """Another transcript, another version and a count of a repeat stay out."""
    found = _counts(whole_rig, publish({MISSENSE: other}))
    assert found["missense_variant"] == (0, 0)
    assert found["nonsense"] == (1, 0)


@pytest.mark.parametrize(("kind", "chosen"), [("NM_", 1), ("NR_", 0)])
def test_gene_with_no_protein(
    whole_rig: Config, publish: Publish, tmp_path: Path, kind: str, chosen: int
) -> None:
    """MANE has transcripts with no protein. Their names have another form."""
    found = databases.find(whole_rig, ("genes-mane", "genes-ensembl"))
    with duckdb.connect() as connection:
        connection.execute(
            "CREATE TABLE mane AS SELECT * REPLACE ($kind || refseq[4:] AS refseq)"
            " FROM read_parquet($path) WHERE gene = 'MADEUP1'",
            {"kind": kind, "path": str(found.folders["genes-mane"] / "mane.parquet")},
        )
        connection.table("mane").write_parquet(str(tmp_path / "mane.parquet"))
        rows = effect_compare.choose(
            connection,
            publish({MISSENSE: MISSENSE.replace("NM_", kind)}) / "clinvar",
            tmp_path / "mane.parquet",
            found.folders["genes-ensembl"] / "transcripts.parquet",
        )
    assert rows == chosen


@pytest.mark.parametrize(
    ("place", "value", "part"),
    [
        (0, "MADEUP2", "gene"),
        (1, "intron_variant", "effect"),
        (1, None, "effect"),
        (2, "ENST1.1:c.152G>A", "coding name"),
        (2, None, "coding name"),
        (3, "ENSP1.1:p.Ala51Val", "protein name"),
        (3, None, "protein name"),
    ],
)
def test_each_part(place: int, value: str | None, part: str) -> None:
    """The tool compares each part. An absent answer is a difference."""
    right = ("missense_variant", MISSENSE, "MADEUP1")
    assert effect_compare.differences(*right, SAID) == []
    said = (*SAID[:place], value, *SAID[place + 1 :])
    assert effect_compare.differences(*right, said) == [part]


@pytest.mark.parametrize(
    ("word", "clinvar", "said", "same"),
    [
        ("frameshift_variant", "Lys5fs", "Lys5AsnfsTer12", True),
        ("frameshift_variant", "Lys5fs", "Lys6AsnfsTer12", False),
        ("stop_lost", "Ter9Gln", "Ter9GlnextTer4", True),
        ("stop_lost", "Ter9Gln", "Ter9LysextTer4", False),
        ("initiator_codon_variant", "Met1Val", "Met1?", True),
        ("initiator_codon_variant", "Met1Val", "Met10Val", False),
        ("inframe_insertion", "Lys5dup", "Lys5_Ala6insLys", True),
    ],
)
def test_forms_of_a_protein_name(
    word: str, clinvar: str, said: str, same: bool
) -> None:
    """The other form of the same change is equal, and another change is not."""
    name = f"NM_900000001.1(MADEUP1):c.1A>G (p.{clinvar})"
    answer = ("MADEUP1", effect_compare.WORDS[word], "T:c.1A>G", f"P:p.{said}")
    found = effect_compare.differences(word, name, "MADEUP1", answer)
    assert found == ([] if same else ["protein name"])


def test_name_that_cannot_be_read() -> None:
    """A name in no known form is a difference in each part."""
    found = effect_compare.differences("nonsense", "made up", "MADEUP1", SAID)
    assert found == list(effect_compare.PARTS)


def test_share_of_differences() -> None:
    """Nine of 300 keep the limit, and ten do not. The parts do not add up."""
    assert effect_compare.too_many(300, Counter()) == 0
    assert effect_compare.too_many(300, Counter(gene=9, effect=9)) == 0
    assert effect_compare.too_many(300, Counter(gene=10, effect=9)) == 10
