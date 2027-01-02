# SPDX-License-Identifier: Apache-2.0
"""The questions to DuckDB that turn the rows of a genome file into tables."""

SOURCE_SQL = """
CREATE TABLE source AS
SELECT
    $offset + row_number() OVER () AS src_row,
    * EXCLUDE (gt, ad) REPLACE ($chrom::VARCHAR AS chrom),
    coalesce(gt, '.') AS gt_text,
    string_split(replace(coalesce(gt, '.'), '|', '/'), '/') AS copies,
    [try_cast(x AS INTEGER) FOR x IN string_split(ad, ',')] AS ad,
    string_split(alt, ',') AS alts,
    [CASE
        WHEN regexp_full_match(x, '[ACGTNacgtn]+') THEN 'letters'
        WHEN x IN ('<*>', '<NON_REF>', '.') THEN 'any_other'
        WHEN x = '*' THEN 'spanning_deletion'
        ELSE 'other_form'
    END FOR x IN string_split(alt, ',')] AS alt_kinds
FROM raw
"""

ROW_KIND_SQL = """
CREATE TABLE kinds AS
SELECT
    src_row, pos,
    CASE
        WHEN list_contains(alt_kinds, 'letters') THEN 'change'
        WHEN list_contains(alt_kinds, 'other_form') THEN 'other_form'
        WHEN list_contains(alt_kinds, 'spanning_deletion') THEN 'spanning_deletion'
        ELSE 'reference'
    END AS kind,
    CASE WHEN kind = 'change' THEN pos + length(ref) - 1
        ELSE coalesce(block_end, pos + length(ref) - 1) END AS last
FROM source
"""

# The program works with capitals. The columns `src_ref` and `src_alt` keep the form of
# the file.
FORMS_SQL = """
CREATE TABLE forms AS
SELECT * FROM (
    SELECT src_row, pos, upper(ref) AS ref, upper(unnest(alts)) AS alt,
        unnest(alt_kinds) AS alt_kind, unnest(range(1, len(alts) + 1)) AS allele_no
    FROM source WHERE alt IS NOT NULL
)
"""

# A change reaches from its first to its last base in REF. Two changes are near when at
# most one base lies between them, or when they touch or overlap. The forms of one row
# are no neighbours of each other. Near changes share a cell of 64 bases. The cells only
# save time: without them, DuckDB compares each change with each other one.
CHANGES_SQL = """
CREATE TABLE changes AS
WITH joined AS (
    SELECT
        s.chrom, p.pos, p.ref, p.alt, s.src_row, s.pos AS src_pos, s.ref AS src_ref,
        s.alts[f.allele_no] AS src_alt, f.allele_no::INTEGER AS allele_no, s.gt_text,
        s.copies AS gt, s.alt_kinds, s.filter = 'PASS' AS filter_pass, s.dp AS depth,
        s.gq, s.ad[1] AS ad_ref, s.ad[f.allele_no + 1] AS ad_alt,
        CASE WHEN len([x FOR x IN s.ad IF x IS NULL]) = 0 AND list_sum(s.ad) > 0
            THEN round(s.ad[f.allele_no + 1] / list_sum(s.ad), 4) END AS alt_share,
        s.mq, list_contains(s.copies, '.') AS part_open,
        len([x FOR x IN s.copies IF x = f.allele_no::VARCHAR]) AS found,
        [x FOR x IN s.copies IF x <> f.allele_no::VARCHAR] AS others,
        s.chrom IN ('chrX', 'chrY') AND len(s.copies) = 2 AND NOT EXISTS (
            FROM shared_regions r
            WHERE r.chrom = s.chrom AND p.pos BETWEEN r.first AND r.last
        ) AS one_copy_in_xy
    FROM forms f
    JOIN source s USING (src_row)
    JOIN placed p ON p.src_row = f.src_row AND p.allele_no = f.allele_no
    WHERE f.alt_kind = 'letters'
), judged AS (
    SELECT *,
        CASE WHEN found > 0 THEN 'carried' WHEN part_open THEN 'not_read'
            ELSE 'not_carried' END AS state,
        CASE
            WHEN found = 0 THEN NULL
            WHEN part_open THEN 'half_called'
            WHEN one_copy_in_xy AND $sex IS NULL THEN 'sex_not_named'
            WHEN one_copy_in_xy AND $sex = 'XX' AND chrom = 'chrY' THEN 'y_with_xx'
            WHEN one_copy_in_xy AND $sex = 'XY' AND found = 1
                THEN 'two_forms_on_one_copy'
            WHEN len(others) = 1 AND others[1] <> '0'
                AND alt_kinds[try_cast(others[1] AS INTEGER)] = 'any_other'
                THEN 'other_copy_not_named'
        END AS zygosity_reason
    FROM joined
), spans AS (
    SELECT src_row, allele_no, pos AS first, pos + length(ref) - 1 AS last
    FROM judged WHERE state = 'carried'
), cells AS (
    SELECT *, unnest(range(first // 64, (last + 2) // 64 + 1)) AS cell FROM spans
), near AS (
    SELECT DISTINCT a.src_row, a.allele_no
    FROM cells a JOIN cells b USING (cell)
    WHERE b.first <= a.last + 2 AND b.last + 2 >= a.first AND a.src_row <> b.src_row
)
SELECT
    chrom, pos, ref, alt, src_row, src_pos, src_ref, src_alt, allele_no, gt_text,
    CASE WHEN NOT part_open THEN found::INTEGER END AS copies,
    state,
    CASE
        WHEN state <> 'carried' OR zygosity_reason IS NOT NULL THEN NULL
        WHEN len(gt) = 1 OR (one_copy_in_xy AND $sex = 'XY') THEN 'hemi'
        WHEN len(others) = 0 THEN 'hom'
        WHEN others[1] = '0' THEN 'het'
        ELSE 'two_forms'
    END AS zygosity,
    zygosity_reason,
    CASE
        WHEN length(ref) = length(alt) AND length(ref) = 1 THEN 'snv'
        WHEN length(ref) = length(alt) THEN 'mnv'
        WHEN length(ref) = 1 AND starts_with(alt, ref) THEN 'ins'
        WHEN length(alt) = 1 AND starts_with(ref, alt) THEN 'del'
        ELSE 'other'
    END AS kind,
    filter_pass, depth, gq, ad_ref, ad_alt, alt_share, mq,
    n.src_row IS NOT NULL AS near_change
FROM judged LEFT JOIN near n USING (src_row, allele_no)
"""

# A row with a named form has no row here, also when its genotype is open. Its state is
# in the table `changes`. So a question about one place asks both tables. A block that
# gives no depth does not show that the machine read it.
COVERAGE_SQL = """
CREATE TABLE coverage AS
WITH covered AS (
    SELECT pos, max(last) OVER (
        ORDER BY pos, src_row ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
    ) AS before
    FROM kinds WHERE kind IN ('change', 'reference')
), gaps AS (
    SELECT coalesce(before, 0) + 1 AS first, pos - 1 AS last FROM covered
    UNION ALL
    SELECT coalesce(max(last), 0) + 1, $length
    FROM kinds WHERE kind IN ('change', 'reference')
), blocks AS (
    SELECT s.pos AS first, k.last,
        coalesce(s.min_dp, s.dp) AS min_depth, s.gq AS min_gq,
        CASE
            WHEN list_contains(s.copies, '.') OR coalesce(min_depth, 0) = 0
                THEN 'not_read'
            WHEN s.filter = 'PASS' THEN 'read_pass'
            ELSE 'read_fail'
        END AS state,
        s.src_row
    FROM source s JOIN kinds k USING (src_row) WHERE k.kind = 'reference'
)
SELECT $chrom AS chrom, first AS start, last AS "end", state, min_depth, min_gq, src_row
FROM blocks
UNION ALL
SELECT $chrom, first, last, 'not_read', NULL, NULL, NULL FROM gaps WHERE first <= last
"""

# The bases that the table `coverage` shows in another way than the words of the file
# do, or not at all. With them, a test can count each base of a row with no named form
# again from the table.
BASES_SQL = """
WITH rows AS (
    SELECT k.kind = 'reference' AS in_table, k.last - k.pos + 1 AS size,
        list_contains(s.copies, '.') AS open,
        coalesce(s.filter = 'PASS', false) AS pass,
        coalesce(s.min_dp, s.dp, 0) = 0 AS empty
    FROM kinds k JOIN source s USING (src_row) WHERE k.kind <> 'change'
)
SELECT
    sum(size) FILTER (WHERE NOT in_table AND NOT open AND pass) AS bases_left_out_pass,
    sum(size) FILTER (WHERE NOT in_table AND NOT open AND NOT pass)
        AS bases_left_out_fail,
    sum(size) FILTER (WHERE NOT in_table AND open) AS bases_left_out_no_genotype,
    sum(size) FILTER (WHERE in_table AND NOT open AND empty AND pass)
        AS bases_without_reads_pass,
    sum(size) FILTER (WHERE in_table AND NOT open AND empty AND NOT pass)
        AS bases_without_reads_fail,
    (SELECT sum("end" - start + 1) FROM coverage WHERE src_row IS NULL) AS bases_in_gaps
FROM rows
"""

OPEN_FORMS_SQL = """
SELECT src_row, allele_no, pos, ref, alt FROM forms
WHERE alt_kind = 'letters' AND (
    regexp_matches(ref, '[^ACGTacgt]')
    OR len([x FOR x IN $places::BIGINT[]
        IF x BETWEEN pos AND pos + length(ref) - 1]) > 0
)
"""

# The regions of one kind do not overlap. So the last region that starts before the end
# of a change is the only one that can hold a part of it.
QUALITY_SQL = """
CREATE TABLE quality AS
WITH carried AS (
    SELECT chrom, pos, ref, alt, src_row, allele_no, pos + length(ref) - 1 AS last,
        filter_pass,
        depth >= $depth AS depth_ok,
        gq >= $gq AS gq_ok,
        CASE
            WHEN zygosity IN ('het', 'two_forms')
                THEN alt_share BETWEEN $het_low AND $het_high
            WHEN zygosity IN ('hom', 'hemi') THEN alt_share >= $hom_share
        END AS share_ok
    FROM changes WHERE state = 'carried'
), asked AS (
    SELECT src_row, allele_no, pos, last, k.kind
    FROM carried CROSS JOIN (SELECT DISTINCT kind FROM regions) k
), hard AS (
    SELECT a.src_row, a.allele_no, list(a.kind ORDER BY a.kind) AS hard_regions
    FROM asked a ASOF JOIN regions r ON a.kind = r.kind AND a.last >= r.first
    WHERE r.last >= a.pos
    GROUP BY ALL
), facts AS (
    SELECT c.*, coalesce(h.hard_regions, []::VARCHAR[]) AS hard_regions,
        len([x FOR x IN [filter_pass, depth_ok, gq_ok, share_ok] IF x = false]) AS bad,
        len([x FOR x IN [filter_pass, depth_ok, gq_ok, share_ok] IF x IS NULL]) AS open
    FROM carried c LEFT JOIN hard h USING (src_row, allele_no)
)
SELECT chrom, pos, ref, alt, src_row, allele_no, filter_pass, depth_ok, gq_ok, share_ok,
    hard_regions,
    CASE
        WHEN filter_pass = false OR bad >= 2 THEN 'poor'
        WHEN open > 0 THEN 'unknown'
        WHEN bad = 1 OR len(hard_regions) > 0 THEN 'doubtful'
        ELSE 'clear'
    END AS word
FROM facts
"""
