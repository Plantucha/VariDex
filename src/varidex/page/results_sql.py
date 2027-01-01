# SPDX-License-Identifier: Apache-2.0
"""The questions of the page to the tables of a finished run."""

# Each change with a class or with a record of ClinVar. The others have nothing to read.
SHOWN_SQL = """
CREATE TABLE shown AS
WITH entries AS (
    -- What the laboratories sent. An entry with no class tells nothing.
    SELECT variation_id,
        bool_or(list_has_any(string_split(replace(says, ' ', '_'), '/'), $harmful))
            AS accused
    FROM read_parquet($submissions)
    WHERE says IS NOT NULL
        AND NOT list_contains($empty, replace(says, ' ', '_'))
        AND variation_id IN (SELECT variation_id FROM read_parquet($clinvar))
    GROUP BY ALL
), said AS (
    SELECT chrom, pos, ref, alt, list(struct_pack(significance, stars)
        ORDER BY significance, stars) AS records,
        bool_or(coalesce(accused, false)) AS accused,
        bool_or(accused IS NULL) AS unread
    FROM read_parquet($clinvar) LEFT JOIN entries USING (variation_id)
    WHERE significance IS NOT NULL GROUP BY ALL
), words AS (
    -- The worst word counts when the file names a change in more than one row.
    SELECT chrom, pos, ref, alt, min(list_position($words, word)) AS word
    FROM read_parquet($quality) GROUP BY ALL
)
SELECT v.chrom, v.pos, v.ref, v.alt, v.gene, v.gene_id, v.transcript, v.hgvsc, v.hgvsp,
    v.terms[1] AS effect, v.class, v.reason, v.points, v.harmful, v.harmless,
    v.special_rules_exist, v.calls, v.diseases IS NOT NULL AS linked,
    coalesce(s.records, []) AS records, coalesce(s.accused, false) AS accused,
    coalesce(s.unread, false) AS unread, coalesce($words[w.word], 'unknown') AS file
FROM read_parquet($verdicts) v
LEFT JOIN said s USING (chrom, pos, ref, alt)
LEFT JOIN words w USING (chrom, pos, ref, alt)
WHERE v.class <> 'no_class' OR s.records IS NOT NULL
"""
KINDS_SQL = """
CREATE TABLE kinds AS
SELECT row_number() OVER (ORDER BY class, linked, records, accused, unread) AS kind, *
FROM (SELECT DISTINCT class, linked, records, accused, unread FROM shown)
"""
GRADES_SQL = """
CREATE TABLE grades (kind BIGINT, clinvar VARCHAR, side VARCHAR, stars INTEGER,
    evidence VARCHAR, differs BOOLEAN, finding BOOLEAN, few_stars BOOLEAN,
    alarming BOOLEAN)
"""
GRADED_SQL = """
CREATE TABLE graded AS
SELECT s.* EXCLUDE (records, accused, unread), g.* EXCLUDE (kind)
FROM shown s JOIN kinds k USING (class, linked, records, accused, unread)
    JOIN grades g USING (kind)
"""
ALARMS_SQL = (
    "SELECT DISTINCT gene_id FROM graded WHERE alarming AND gene_id IS NOT NULL"
)
# A change outside each gene has no known disease, so it stands behind the notice too.
# A change in two genes stands behind it in both, or the other gene would show it.
ROWS_SQL = """
CREATE TABLE rows AS
SELECT row_number() OVER (ORDER BY length(chrom), chrom, pos, ref, alt, gene_id) AS id,
    concat_ws('-', chrom, pos, ref, alt) AS change, *,
    bool_or(alarming AND (gene_id IS NULL OR list_contains($closed, gene_id)))
        OVER (PARTITION BY chrom, pos, ref, alt) AS hidden
FROM graded
"""
# Each view reads `visible`, so no view can forget the hidden results.
CLOSED_SQL = "CREATE OR REPLACE VIEW visible AS SELECT * FROM rows WHERE NOT hidden"
OPENED_SQL = "CREATE OR REPLACE VIEW visible AS SELECT * FROM rows"
# A change in two genes is two findings and two lines on each page, so it is two here.
HIDDEN_SQL = """
SELECT count(*) FILTER (WHERE finding) AS findings, count(*) AS lines
FROM rows WHERE hidden
"""
CLOSED_GENES_SQL = """
SELECT DISTINCT gene_id FROM rows WHERE hidden AND gene_id IS NOT NULL
"""
READ_SQL = "SELECT count(*) AS number FROM read_parquet($files)"
FINDINGS_SQL = "SELECT * FROM visible WHERE finding ORDER BY id"
COUNTS_SQL = """
SELECT count(DISTINCT change) FILTER (WHERE class <> 'no_class') AS judged,
    count(DISTINCT change) AS listed,
    count(DISTINCT change) FILTER (WHERE class = 'uncertain') AS uncertain,
    count(DISTINCT change) FILTER (WHERE few_stars AND NOT finding) AS few_stars
FROM visible
"""
GENES_SQL = """
SELECT gene_id, hgnc_id, clingen, gencc FROM read_parquet($facts)
WHERE list_contains($genes, gene_id)
"""
AGES_SQL = """
SELECT g.hgnc_id, a.code, a.ages, a.ways
FROM read_parquet($genes) g JOIN read_parquet($ages) a USING (code)
WHERE list_contains($wanted, g.hgnc_id) ORDER BY ALL
"""
SAME_SQL = "SELECT disease_id, code FROM read_parquet($numbers) ORDER BY ALL"
