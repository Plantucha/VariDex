# SPDX-License-Identifier: Apache-2.0
"""The questions of the page "One change" to the tables of a run.

Each one gets the place and the letters of a change that a view can show.
"""

# The question for the row comes first. It tells a hidden change from an unknown one.
ROW_SQL = "SELECT * FROM visible WHERE id = $id"
HIDDEN_SQL = "SELECT id FROM rows WHERE id = $id AND hidden"
VERDICT_SQL = """
SELECT dropped, revel, stronger_elsewhere FROM read_parquet($files)
WHERE chrom = $chrom AND pos = $pos
    AND ref = $ref AND alt = $alt AND gene_id IS NOT DISTINCT FROM $gene_id
"""
CRITERIA_SQL = """
SELECT rule, state, strength, reason, evidence, not_checked FROM read_parquet($files)
WHERE chrom = $chrom AND pos = $pos
    AND ref = $ref AND alt = $alt AND gene_id IS NOT DISTINCT FROM $gene_id
"""
PUBLIC_SQL = """
SELECT frequency_state AS state, not_read_reason, coalesce(an, allele_number) AS read,
    ac, af, nhomalt + CASE WHEN non_par THEN ac_xy ELSE 0 END AS each,
    spliceai_ds_max AS spliceai, phylop
FROM read_parquet($files) WHERE chrom = $chrom AND pos = $pos
    AND ref = $ref AND alt = $alt
"""
# One laboratory can send more than one entry. The newest one stands first.
ENTRIES_SQL = """
SELECT DISTINCT submitter, says, evaluated, review, submission
FROM read_parquet($submissions) WHERE variation_id IN (
    SELECT variation_id FROM read_parquet($files) WHERE chrom = $chrom AND pos = $pos
    AND ref = $ref AND alt = $alt)
ORDER BY evaluated DESC NULLS LAST, submitter, submission
"""
PAPERS_SQL = """
SELECT DISTINCT source, number FROM read_parquet($papers) WHERE variation_id IN (
    SELECT variation_id FROM read_parquet($files) WHERE chrom = $chrom AND pos = $pos
    AND ref = $ref AND alt = $alt)
ORDER BY source, length(number), number
"""
CALLS_SQL = """
SELECT c.zygosity, c.zygosity_reason, c.depth, c.ad_alt, c.gq, c.filter_pass,
    q.hard_regions
FROM (FROM read_parquet($changes) WHERE chrom = $chrom AND pos = $pos
    AND ref = $ref AND alt = $alt) c
JOIN (FROM read_parquet($quality) WHERE chrom = $chrom AND pos = $pos
    AND ref = $ref AND alt = $alt) q USING (src_row, allele_no)
ORDER BY c.src_row, c.allele_no
"""
