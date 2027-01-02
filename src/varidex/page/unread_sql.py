# SPDX-License-Identifier: Apache-2.0
"""The questions to DuckDB about the gene regions that the file did not read well."""

# Join places that touch or overlap, for each `name`. A base then counts one time.
MERGED_SQL = """
CREATE MACRO merged(source) AS TABLE (
    WITH marked AS (
        SELECT name, first, last, max(last) OVER (
            PARTITION BY name ORDER BY first, last
            ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
        ) AS before
        FROM query_table(source)
    ), numbered AS (
        SELECT name, first, last,
            count(*) FILTER (WHERE before IS NULL OR first > before + 1)
                OVER (PARTITION BY name ORDER BY first, last
                    ROWS UNBOUNDED PRECEDING) AS number
        FROM marked
    )
    SELECT name, min(first) AS first, max(last) AS last
    FROM numbered GROUP BY name, number
)
"""

# The coding parts of the main transcripts of each gene, as in `judge_sql.py`. The two
# ends of Y are equal to the ends of X, and a genome file counts their reads on X only.
PARTS_SQL = """
CREATE TABLE parts AS
WITH known AS (
    SELECT *, bool_or(mane_select) OVER (PARTITION BY gene_id) AS has_mane_select
    FROM read_parquet($transcripts)
    WHERE biotype = 'protein_coding' AND list_contains($chromosomes, chrom)
), pieces AS (
    SELECT k.gene_id, k.gene, k.chrom, e.coding_first, e.coding_last,
        unnest(e.firsts) AS first, unnest(e.lasts) AS last
    FROM known k JOIN read_parquet($exons) e USING (transcript)
    WHERE e.coding_first IS NOT NULL AND (k.mane_select OR k.mane_plus_clinical
        OR (k.canonical AND NOT k.has_mane_select))
), coding AS (
    SELECT gene_id, gene, chrom, greatest(first, coding_first) AS pos,
        least(last, coding_last) AS last
    FROM pieces WHERE first <= coding_last AND last >= coding_first
)
SELECT gene_id AS name, gene, chrom, pos AS first, last FROM coding
WHERE NOT (chrom = 'chrY'
    AND len([x FOR x IN $ends IF pos BETWEEN x[1] AND x[2]]) > 0)
"""
GENES_SQL = """
CREATE TABLE genes AS
SELECT m.name AS gene_id, any_value(p.gene) AS gene, any_value(p.chrom) AS chrom,
    m.first, m.last
FROM merged('parts') m
JOIN (SELECT DISTINCT name, gene, chrom FROM parts) p USING (name)
GROUP BY m.name, m.first, m.last
"""
LENGTHS_SQL = """
SELECT gene_id, any_value(gene) AS gene, any_value(chrom) AS chrom,
    sum(last - first + 1)::BIGINT AS length
FROM genes GROUP BY gene_id ORDER BY gene_id
"""
# A file with changes only names no place that it read.
KNOWN_SQL = """
SELECT EXISTS (FROM read_parquet($coverage) WHERE state = 'read_pass') AS known
"""
REGIONS_SQL = """
CREATE OR REPLACE TABLE regions AS
SELECT chrom AS name, first, last FROM genes WHERE chrom = $chrom
"""
# A place under a row with a named form stands in `changes` and not in `coverage`. A row
# with no FILTER word gets the answer of a block with no FILTER word, and a row with no
# depth gets the answer of a block with no depth.
BAD_SQL = """
CREATE OR REPLACE TABLE bad AS
WITH places AS (
    SELECT start AS first, "end" AS last FROM read_parquet($coverage)
    WHERE state <> 'read_pass'
    UNION ALL
    SELECT src_pos, src_pos + length(src_ref) - 1 FROM read_parquet($changes)
    WHERE state = 'not_read' OR filter_pass IS NOT TRUE OR coalesce(depth, 0) = 0
), whole AS (
    SELECT * FROM merged('regions')
)
SELECT w.name, greatest(p.first, w.first) AS first, least(p.last, w.last) AS last
FROM places p JOIN whole w ON p.first <= w.last AND p.last >= w.first
"""
UNREAD_SQL = "CREATE OR REPLACE TABLE unread AS SELECT * FROM merged('bad')"
CHROMOSOME_SQL = """
SELECT (SELECT sum(last - first + 1) FROM merged('regions'))::BIGINT AS length,
    coalesce((SELECT sum(last - first + 1) FROM unread), 0)::BIGINT AS unread
"""
GAPS_SQL = """
CREATE OR REPLACE TABLE gaps AS
SELECT g.gene_id, greatest(g.first, u.first) AS first, least(g.last, u.last) AS last
FROM genes g JOIN unread u ON g.first <= u.last AND g.last >= u.first
WHERE g.chrom = $chrom
"""
# The reason counts when it holds for at least half of the gap. Two kinds of regions can
# hold for the same gap: the larger part wins, and then the order of `$kinds`.
REASONS_SQL = """
WITH sizes AS (
    SELECT gene_id, sum(last - first + 1)::BIGINT AS unread FROM gaps GROUP BY gene_id
), hard AS (
    SELECT g.gene_id, r.kind,
        sum(least(g.last, r.last) - greatest(g.first, r.first) + 1) AS size
    FROM gaps g JOIN (FROM read_parquet($regions) WHERE chrom = $chrom) r
        ON g.first <= r.last AND g.last >= r.first
    GROUP BY ALL
)
SELECT s.gene_id, s.unread, arg_max(h.kind, (h.size, -list_position($kinds, h.kind)))
    FILTER (WHERE 2 * h.size >= s.unread) AS reason
FROM sizes s LEFT JOIN hard h USING (gene_id) GROUP BY ALL ORDER BY s.gene_id
"""
# The step `annotate` keeps the facts of a gene with a change only. A gene that the file
# did not read at all has none, so its facts come from the same databases.
FACTS_SQL = """
WITH named AS (
    SELECT split_part(gene_id, '.', 1) AS gene_id, any_value(hgnc_id) AS hgnc_id
    FROM read_parquet($mane) GROUP BY ALL
), linked AS (
    SELECT hgnc_id, list(struct_pack(disease, disease_id, inheritance, classification)
        ORDER BY disease, disease_id, inheritance) AS clingen
    FROM read_parquet($clingen) GROUP BY hgnc_id
), more AS (
    SELECT hgnc_id, list(struct_pack(disease, disease_id, inheritance, classification)
        ORDER BY disease, submitter, inheritance, submission) AS gencc
    FROM read_parquet($gencc) GROUP BY hgnc_id
)
SELECT n.gene_id, n.hgnc_id, l.clingen, m.gencc
FROM named n LEFT JOIN linked l USING (hgnc_id) LEFT JOIN more m USING (hgnc_id)
WHERE list_contains($genes, n.gene_id)
"""
