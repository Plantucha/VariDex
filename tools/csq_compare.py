# SPDX-License-Identifier: Apache-2.0
"""Compare the effects of a finished run with the ones of `bcftools csq`.

The two programs share no code. For a single letter both must name the same effect in a
coding transcript. For an insertion or a deletion they use other words in rare
cases, so the test counts and lists those, and they are no fault.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

import duckdb

from varidex import annotate, reader
from varidex.read_source import ReadError

# A few genes have a stop codon that fastVEP reads as selenocysteine, or start with
# another codon than ATG. There the two programs differ: 7 of 277,678 in HG002.
ALLOWED = 0.0001
# A word of bcftools, and the word of fastVEP for the same effect.
WORDS = {
    "missense": "missense_variant",
    "synonymous": "synonymous_variant",
    "stop_gained": "stop_gained",
    "stop_lost": "stop_lost",
    "stop_retained": "stop_retained_variant",
    "start_lost": "start_lost",
    "start_retained": "start_retained_variant",
    "frameshift": "frameshift_variant",
    "inframe_deletion": "inframe_deletion",
    "inframe_insertion": "inframe_insertion",
    "inframe_altering": "protein_altering_variant",
    "coding_sequence": "coding_sequence_variant",
    "splice_donor": "splice_donor_variant",
    "splice_acceptor": "splice_acceptor_variant",
}

SITES_SQL = """
SELECT DISTINCT chrom, pos, '.', ref, alt, '.', '.', '.'
FROM read_parquet($changes)
WHERE state = 'carried' AND regexp_full_match(ref || alt, '[ACGT]+')
ORDER BY chrom, pos, ref, alt
"""

# A star before the word tells that a stop comes earlier in the same transcript.
# bcftools says nothing for a codon that is not complete. There fastVEP says only
# "coding sequence". It also says nothing for a splice site of a transcript with no
# protein.
BOTH_SQL = """
CREATE TABLE both_programs AS
WITH meaning AS (
    SELECT unnest($words) AS word, unnest($terms) AS term
), sites AS (
    SELECT chrom, pos::BIGINT AS pos, ref, alt, unnest(string_split(
        regexp_extract(info, '(?:^|;)BCSQ=([^;]*)', 1), ',')) AS answer
    FROM said_by_bcftools
), words AS (
    SELECT chrom, pos, ref, alt, split_part(answer, '|', 3) AS transcript,
        unnest(string_split(ltrim(split_part(answer, '|', 1), '*'), '&')) AS word
    FROM sites
), bcftools AS (
    SELECT chrom, pos, ref, alt, transcript,
        list_sort(list(DISTINCT term)) AS theirs
    FROM words JOIN meaning USING (word)
    GROUP BY ALL
), fastvep AS (
    SELECT chrom, pos, ref, alt, transcript,
        list_sort(list_intersect(terms, $terms)) AS ours
    FROM read_parquet($effects)
    WHERE list_has_any(terms, $terms)
        AND NOT list_contains(terms, 'non_coding_transcript_variant')
)
SELECT *, length(ref) = 1 AND length(alt) = 1 AS single
FROM fastvep FULL JOIN bcftools USING (chrom, pos, ref, alt, transcript)
WHERE theirs IS NOT NULL OR ours <> ['coding_sequence_variant']
"""

COUNT_SQL = """
SELECT single, coalesce(array_to_string(ours, '&'), '-') AS ours,
    coalesce(array_to_string(theirs, '&'), '-') AS theirs, count(*) AS number
FROM both_programs
GROUP BY ALL
ORDER BY single DESC, number DESC, ours, theirs
"""


@dataclass(frozen=True)
class Kind:
    """One pair of answers, and the number of changes and transcripts with it."""

    single: bool
    ours: str
    theirs: str
    number: int

    @property
    def equal(self) -> bool:
        """Tell if both programs name the same effects."""
        return self.ours == self.theirs


def too_many(kinds: list[Kind]) -> tuple[int, int]:
    """Count the single letters: how many there are, and how many differ.

    The second number is 0 when the share keeps the limit.
    """
    single = [kind for kind in kinds if kind.single]
    examined = sum(kind.number for kind in single)
    differ = sum(kind.number for kind in single if not kind.equal)
    return examined, differ if differ > ALLOWED * examined else 0


def compare(
    bcftools: Path, run: Path, genes: Path, reference: Path, work: Path
) -> list[Kind]:
    """Ask bcftools for each carried change of a run, and count the pairs of answers.

    Args:
        bcftools: The program.
        run: Folder of a run with the steps `read` and `annotate`.
        genes: The gene file, as plain GFF3.
        reference: The reference, as plain FASTA.
        work: An empty folder.
    """
    sites, answer = work / "sites.vcf", work / "csq.vcf"
    with duckdb.connect(config=reader.settings(3000, 4, work)) as connection:
        changes = str(run / "read" / "changes" / "*" / "*.parquet")
        rows = connection.execute(SITES_SQL, {"changes": changes})
        with sites.open("w", encoding="ascii") as file:
            first, _, columns = annotate.VCF_HEAD.partition("\n")
            file.write(f"{first}\n")
            for line in Path(f"{reference}.fai").read_text("ascii").splitlines():
                contig, length, *_ = line.split("\t")
                file.write(f"##contig=<ID={contig},length={length}>\n")
            file.write(f"{columns}\n")
            while block := rows.fetchmany(50_000):
                file.writelines("\t".join(map(str, row)) + "\n" for row in block)
        command: list[str | Path] = [bcftools, "csq", "--local-csq"]
        command += ["--unify-chr-names", "chr,-,chr", "--allow", "missing-in-GFF"]
        command += ["--fasta-ref", reference, "--gff-annot", genes]
        command += ["--output-type", "v", "--output", answer, sites]
        done = subprocess.run(command, capture_output=True, text=True, check=False)
        if done.returncode != 0:
            last = done.stderr.strip().rpartition("\n")[2]
            raise ReadError(f"bcftools csq did not work: {last}")
        connection.read_csv(
            str(answer),
            header=False,
            sep="\t",
            quotechar="",
            escapechar="",
            comment="#",
            columns=dict.fromkeys(
                ("chrom", "pos", "id", "ref", "alt", "qual", "filter", "info"), "TEXT"
            ),
            auto_detect=False,
        ).create_view("said_by_bcftools")
        effects = str(run / "annotate" / "effects" / "*" / "*.parquet")
        values = {
            "words": list(WORDS),
            "terms": list(WORDS.values()),
            "effects": effects,
        }
        connection.execute(BOTH_SQL, values)
        return [Kind(*row) for row in connection.sql(COUNT_SQL).fetchall()]
