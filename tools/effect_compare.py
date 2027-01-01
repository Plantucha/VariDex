# SPDX-License-Identifier: Apache-2.0
"""Compare the effects and names of fastVEP with the ones that ClinVar publishes.

ClinVar names a change with its own program. So it is a second opinion on the gene, the
effect, the name in the coding DNA and the name in the protein. The sample is fixed: the
same public files give the same changes. It holds no change of a person.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import duckdb

from varidex import annotate, fastvep

# A word of ClinVar, and the word of fastVEP for the same effect.
WORDS = {
    "missense_variant": "missense_variant",
    "synonymous_variant": "synonymous_variant",
    "nonsense": "stop_gained",
    "frameshift_variant": "frameshift_variant",
    "inframe_deletion": "inframe_deletion",
    "inframe_insertion": "inframe_insertion",
    "initiator_codon_variant": "start_lost",
    "stop_lost": "stop_lost",
    "splice_donor_variant": "splice_donor_variant",
    "splice_acceptor_variant": "splice_acceptor_variant",
    "intron_variant": "intron_variant",
    "5_prime_UTR_variant": "5_prime_UTR_variant",
    "3_prime_UTR_variant": "3_prime_UTR_variant",
}
EACH = 300
# The two programs write some rare insertions and deletions in other forms, such as
# `delins` or a new stop. Of 300 changes, five is the highest number for one effect.
# A wrong transcript table or a wrong position gives far more.
ALLOWED = 0.03
PARTS = ("gene", "effect", "coding name", "protein name")
NAME = re.compile(r"^NM_[0-9.]+\([^)]+\):(c\.\S+)(?: \(p\.(.+)\))?$")

# ClinVar lists the words of all transcripts together. One word alone is the word for
# the named one. A lost start is never alone, so there the protein name decides. A name
# with `[` counts the units of a repeat, which is another form. Some MANE transcripts
# are not in the gene file, because their gene is only right on a patch of GRCh38.
# ClinVar puts a deletion at the right end of a repeat and a VCF file at the left end.
# At the edge of an exon that gives two effects. So only the effects that need more than
# one letter have insertions and deletions here.
CHOSEN_SQL = """
CREATE TABLE chosen AS
WITH effects AS (
    SELECT id::INT AS id, 'chr' || chrom AS chrom, pos::INT AS pos, ref, alt,
        CASE WHEN contains(info, '|initiator_codon_variant')
            THEN 'initiator_codon_variant'
            ELSE regexp_extract(info, '(?:^|;)MC=[^;|,]*\\|([^;,]*)(?:;|$)', 1)
            END AS word
    FROM reports
), names AS (
    SELECT DISTINCT VariationID::INT AS id, PositionVCF::INT AS pos,
        ReferenceAlleleVCF AS ref, AlternateAlleleVCF AS alt, Name AS name
    FROM summary
    WHERE Assembly = 'GRCh38' AND PositionVCF <> '-1' AND Name LIKE 'NM~_%' ESCAPE '~'
)
SELECT e.*, n.name, m.gene, split_part(m.transcript, '.', 1) AS transcript
FROM effects e
JOIN names n USING (id, pos, ref, alt)
JOIN read_parquet($mane) m
    ON m.refseq = split_part(n.name, '(', 1) AND m.status = 'MANE Select'
SEMI JOIN read_parquet($transcripts) t
    ON t.transcript = split_part(m.transcript, '.', 1)
WHERE list_contains($words, word) AND NOT contains(n.name, '[')
    AND (word <> 'initiator_codon_variant' OR regexp_matches(n.name, 'p\\.Met1[^0-9]'))
    AND (length(ref) = 1 AND length(alt) = 1 OR word IN (
        'frameshift_variant', 'inframe_deletion', 'inframe_insertion'))
QUALIFY row_number() OVER (PARTITION BY word ORDER BY md5(id::TEXT), id) <= $each
"""


def _protein(name: str | None, word: str) -> str | None:
    """Return the part of a protein name that both programs write in the same way."""
    if name is None:
        return None
    short = name.rpartition("p.")[2]
    if word == "frameshift_variant":  # ClinVar: Lys5fs. fastVEP: Lys5AsnfsTer12.
        return re.sub(r"^([A-Z][a-z]{2}\d+)(?:[A-Z][a-z]{2})?fs.*$", r"\1fs", short)
    if word == "stop_lost":  # fastVEP adds the length of the new end.
        return short.partition("ext")[0]
    if word == "initiator_codon_variant":  # ClinVar: Met1Val. fastVEP: Met1?.
        return re.sub(r"^Met1(?!\d).*$", "Met1?", short)
    return short


def differences(
    word: str, name: str, gene: str, said: tuple[str | None, ...]
) -> list[str]:
    """Return the parts that are not equal for one change.

    Args:
        word: The effect of ClinVar.
        name: The name of ClinVar.
        gene: The gene of the transcript.
        said: Gene, effects, coding name and protein name of fastVEP.
    """
    found = NAME.match(name)
    if found is None:
        return list(PARTS)
    said_gene, terms, coding, protein = said
    equal = [
        gene == said_gene,
        WORDS[word] in (terms or "").split("&"),
        found[1] == (coding or "").rpartition(":")[2],
        # An insertion has two names: `ins` with the letters, or `dup`.
        found[2] is None
        or word == "inframe_insertion"
        or _protein(found[2], word) == _protein(protein, word),
    ]
    return [part for part, same in zip(PARTS, equal, strict=True) if not same]


def too_many(examined: int, faults: Counter[str]) -> int:
    """Return the largest count of one difference, or 0 when that share is allowed."""
    worst = max(faults.values(), default=0)
    return worst if worst > ALLOWED * examined else 0


def choose(
    connection: duckdb.DuckDBPyConnection,
    clinvar: Path,
    mane: Path,
    transcripts: Path,
    each: int = EACH,
) -> int:
    """Make the table `chosen` with a fixed sample, and return its number of rows.

    Args:
        connection: An empty database.
        clinvar: Folder with `clinvar.vcf.gz` and `variant_summary.txt.gz`.
        mane: The table of MANE.
        transcripts: The table of the transcripts of Ensembl.
        each: Number of changes for each effect.
    """
    connection.read_csv(
        str(clinvar / "clinvar.vcf.gz"),
        header=False,
        sep="\t",
        quotechar="",
        escapechar="",
        comment="#",
        columns=dict.fromkeys(fastvep.VCF_COLUMNS, "TEXT"),
        auto_detect=False,
    ).create_view("reports")
    connection.read_csv(
        str(clinvar / "variant_summary.txt.gz"),
        header=True,
        sep="\t",
        quotechar="",
        escapechar="",
        all_varchar=True,
    ).create_view("summary")
    values = {
        "mane": str(mane),
        "transcripts": str(transcripts),
        "words": list(WORDS),
        "each": each,
    }
    connection.execute(CHOSEN_SQL, values)
    return len(connection.table("chosen"))


def compare(
    connection: duckdb.DuckDBPyConnection,
    program: Path,
    genes: Path,
    reference: Path,
    work: Path,
) -> tuple[Counter[str], dict[str, Counter[str]]]:
    """Ask fastVEP for the table `chosen`, and compare each answer.

    Returns:
        For each effect, the number of changes, and the number of each difference.
    """
    connection.table("chosen").select("id, pos, ref, alt").create("asked")
    rows = connection.table("chosen").order("chrom, pos, id")
    asked = work / "asked.vcf"
    with asked.open("w", encoding="ascii") as file:
        file.write(f"{annotate.VCF_HEAD}\n")
        for row in rows.select("chrom, pos, id, ref, alt").fetchall():
            file.write("\t".join(map(str, row)) + "\t.\t.\t.\n")
    answer = fastvep.annotate(program, asked, genes, reference, [], work)
    fastvep.load(connection, answer)
    found = connection.sql(
        "SELECT c.word, c.name, c.gene, s.gene, s.terms, s.hgvsc, s.hgvsp"
        " FROM chosen c LEFT JOIN said s ON s.id = c.id AND s.transcript = c.transcript"
        " ORDER BY c.id"
    )
    examined: Counter[str] = Counter()
    faults: dict[str, Counter[str]] = {word: Counter() for word in WORDS}
    for word, name, gene, *said in found.fetchall():
        examined[word] += 1
        faults[word].update(differences(word, name, gene, tuple(said)))
    return examined, faults
