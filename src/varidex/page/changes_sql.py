# SPDX-License-Identifier: Apache-2.0
"""The questions of the page All changes. Each one reads only what a view can show."""

# An absent filter is null and lets each line through. The view `visible` keeps the
# hidden changes out, so they stand in no line and in no count.
MATCHING_SQL = """
CREATE OR REPLACE MACRO matching(w_gene, w_begins, w_effects, w_class, w_evidence,
    w_file, w_differs) AS TABLE
SELECT * FROM visible
WHERE (w_gene IS NULL OR upper(gene) = w_gene
        OR (w_begins AND starts_with(upper(gene), w_gene)))
    AND (w_effects IS NULL
        OR list_contains(w_effects, coalesce(effect, 'sequence_variant')))
    AND (w_class IS NULL OR class = w_class)
    AND (w_evidence IS NULL OR evidence = w_evidence)
    AND (w_file IS NULL OR file = w_file)
    AND (NOT w_differs OR differs)
"""
ALL_SQL = "SELECT count(*) AS lines FROM visible"
NUMBER_SQL = """
SELECT count(*) AS lines, count(DISTINCT coalesce(gene, '')) AS genes
FROM matching($gene::VARCHAR, $begins, $effects::VARCHAR[], $class::VARCHAR,
    $evidence::VARCHAR, $file::VARCHAR, $differs)
"""
LINES_SQL = """
SELECT id, change, gene, effect, clinvar, side, stars, class, points, evidence, file,
    differs
FROM matching($gene::VARCHAR, $begins, $effects::VARCHAR[], $class::VARCHAR,
    $evidence::VARCHAR, $file::VARCHAR, $differs)
ORDER BY id LIMIT $number OFFSET $first
"""
GENES_SQL = """
SELECT gene, count(*) AS lines, count(*) FILTER (WHERE side = 'harmful') AS clinvar,
    count(*) FILTER (WHERE class IN ('pathogenic', 'likely_pathogenic')) AS ours,
    count(*) FILTER (WHERE differs) AS differs
FROM matching($gene::VARCHAR, $begins, $effects::VARCHAR[], $class::VARCHAR,
    $evidence::VARCHAR, $file::VARCHAR, $differs)
GROUP BY gene ORDER BY gene NULLS LAST LIMIT $number OFFSET $first
"""
# The names of these columns are the head of the saved table.
SAVED_LINES_SQL = """
SELECT change, gene, gene_id, transcript, hgvsc, hgvsp, effect, clinvar,
    stars AS clinvar_stars, class AS varidex_class, points AS varidex_points, reason,
    evidence, file, differs
FROM matching($gene::VARCHAR, $begins, $effects::VARCHAR[], $class::VARCHAR,
    $evidence::VARCHAR, $file::VARCHAR, $differs)
ORDER BY id
"""
SAVED_GENES_SQL = """
SELECT gene, count(*) AS changes,
    count(*) FILTER (WHERE side = 'harmful') AS clinvar_says_harmful,
    count(*) FILTER (WHERE class IN ('pathogenic', 'likely_pathogenic'))
        AS varidex_says_harmful,
    count(*) FILTER (WHERE differs) AS differs
FROM matching($gene::VARCHAR, $begins, $effects::VARCHAR[], $class::VARCHAR,
    $evidence::VARCHAR, $file::VARCHAR, $differs)
GROUP BY gene ORDER BY gene NULLS LAST
"""
