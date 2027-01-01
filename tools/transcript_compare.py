# SPDX-License-Identifier: Apache-2.0
"""Compare our model of a transcript with the names that fastVEP gives.

The sample is public: changes of ClinVar. A name such as `p.Arg97ProfsTer23` holds the
place of the new stop, so it tests the place that the rule PVS1 uses.
"""

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import duckdb

from varidex import transcripts
from varidex.rules import transcript as model
from varidex.rules.transcript import Loss

# The kinds that fit each effect of fastVEP.
KINDS = {
    "frameshift_variant": {model.FRAMESHIFT, model.STOP_LOST},
    "stop_gained": {model.STOP_GAINED, model.FRAMESHIFT},
    "inframe_deletion": {model.IN_FRAME},
    "inframe_insertion": {model.IN_FRAME},
    "start_lost": {model.START_LOST},
    "stop_lost": {model.STOP_LOST},
    "missense_variant": {model.MISSENSE},
}
SHIFT = re.compile(r":p\.\D+(\d+)\D+fsTer(\d+)$")
STOP = re.compile(r":p\.[A-Z][a-z]{2}(\d+)Ter$")
OTHER = re.compile(r":p\.([A-Z][a-z]{2})(\d+)([A-Z][a-z]{2})$")
LONGER = re.compile(r":p\.Ter\d+\D+extTer(\d+)$")


# The name of each amino acid, in the order of its one letter.
LETTERS = dict(
    zip(
        "Ala Arg Asn Asp Cys Gln Glu Gly His Ile Leu Lys Met Phe Pro Ser Thr Trp Tyr"
        " Val".split(),
        "ARNDCQEGHILKMFPSTWYV",
        strict=True,
    )
)


@dataclass
class Found:
    """The numbers of the comparison, for each effect.

    Attributes:
        examined: Changes with a clear answer of our model.
        not_clear: Changes where our model gives no answer at one of the places.
        faults: Changes with another kind or another place of the stop.
        examples: Names of the first faults.
    """

    examined: Counter[str] = field(default_factory=Counter)
    not_clear: Counter[str] = field(default_factory=Counter)
    faults: Counter[str] = field(default_factory=Counter)
    examples: list[str] = field(default_factory=list)


def fits(effect: str, name: str, loss: Loss) -> bool:
    """Say whether an answer has the kind and the numbers of the name."""
    if loss.kind not in KINDS[effect]:
        return False
    if shift := SHIFT.search(name):
        return loss.new_stop == int(shift[1]) + int(shift[2]) - 1
    if stop := STOP.search(name):
        return loss.new_stop == int(stop[1])
    if longer := LONGER.search(name):
        return loss.length_change == int(longer[1])
    if loss.kind == model.MISSENSE and (other := OTHER.search(name)):
        old, number, new = other.groups()
        return loss.amino_acids == ((int(number), LETTERS[old], LETTERS[new]),)
    return True


def compare(
    connection: duckdb.DuckDBPyConnection,
    changes: Path,
    exons: Path,
    reference: Path,
    escape: int,
    size: int = 4000,
) -> Found:
    """Ask our model for a fixed sample of each effect."""
    sample = (
        connection.read_parquet(str(changes))
        .filter("len(terms) = 1")
        .select(
            "chrom, pos, ref, alt, split_part(transcript, '.', 1) AS transcript,"
            " terms[1] AS effect, coalesce(hgvsp, '') AS name, row_number() OVER"
            " (PARTITION BY terms[1] ORDER BY hash(chrom, pos, ref, alt, transcript),"
            " chrom, pos, ref, alt, transcript) AS place"
        )
        .filter(duckdb.ColumnExpression("effect").isin(*map(_constant, KINDS)))
        .filter(f"place <= {size:d}")
        .order("chrom, pos, ref, alt, transcript")
        .fetchall()
    )
    found = Found()
    models: dict[str, model.Transcript] = {}
    now = ""
    with transcripts.Reference(reference) as letters:
        for chrom, pos, ref, alt, transcript, effect, name, _ in sample:
            if chrom != now:
                now, models = chrom, transcripts.of_chromosome(connection, exons, chrom)

            def read(first: int, last: int, chrom: str = chrom) -> str:
                return letters.letters(chrom, first, last)

            answers = model.losses(models[transcript], pos, ref, alt, read, escape)
            if any(answer.kind == model.NOT_CLEAR for answer in answers):
                found.not_clear[effect] += 1
                continue
            found.examined[effect] += 1
            # A deletion at an edge has a second answer, which fastVEP does not give.
            if not any(fits(effect, name, answer) for answer in answers):
                found.faults[effect] += 1
                found.examples.append(f"{chrom}-{pos}-{ref}-{alt} {transcript} {name}")
    return found


def _constant(value: str) -> duckdb.Expression:
    """Turn a word into a constant of DuckDB."""
    return duckdb.ConstantExpression(value)
