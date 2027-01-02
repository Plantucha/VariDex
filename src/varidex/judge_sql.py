# SPDX-License-Identifier: Apache-2.0
"""The questions of the step `rules`, for one chromosome."""

# A change counts for a gene when it stands inside a main transcript of the gene. This
# is MANE Select, MANE Plus Clinical, or the canonical one of a gene with no MANE
# Select. In any other transcript a "very strong" can come from RNA that no tissue
# needs. A change can stand in two genes, and then it has two cases. If it stands in
# both MANE transcripts of a gene, the one with the stronger effect counts, and MANE
# Select when both are equal. So an exon that only MANE Plus Clinical has is no intron.
CASES_SQL = """
CREATE TABLE cases AS
WITH inside AS (
    SELECT *, list_position($impacts, impact) AS strength
    FROM read_parquet($effects)
    WHERE distance IS NULL AND list_contains($linked, gene_id)
), strongest AS (
    SELECT pos, ref, alt, gene_id, min(strength) AS strongest FROM inside GROUP BY ALL
), numbered AS (
    -- A deletion can have 74,000 letters. Each of its places must not repeat them.
    SELECT row_number() OVER () AS number, pos, ref, alt
    FROM (SELECT DISTINCT pos, ref, alt FROM inside)
), touched AS (
    SELECT number, unnest(range(least(first, last), greatest(first, last) + 1))::INT
        AS place
    FROM (
        SELECT number, pos + length(ref) - 1 AS last,
            pos + (length(ref) <> length(alt) AND ref[1] = alt[1])::INT AS first
        FROM numbered
    )
), kept AS (
    SELECT pos AS place, max(phylop) AS phylop FROM sites
    WHERE length(ref) = 1 AND length(alt) = 1 AND pos IN (SELECT place FROM touched)
    GROUP BY pos
), conserved AS (
    SELECT number,
        CASE WHEN count(*) = count(phylop) THEN max(phylop) END AS phylop_highest,
        CASE WHEN count(*) = count(phylop) THEN avg(phylop) END AS phylop_mean
    FROM touched LEFT JOIN kept USING (place) GROUP BY ALL
), chosen AS (
    SELECT transcript, mane_select FROM (
        SELECT transcript, mane_select, mane_plus_clinical, canonical,
            bool_or(mane_select) OVER (PARTITION BY gene_id) AS has_mane_select
        FROM read_parquet($transcripts) WHERE list_contains($linked, gene_id)
    ) WHERE mane_select OR mane_plus_clinical OR (canonical AND NOT has_mane_select)
), own AS (
    SELECT pos, ref, alt, list(struct_pack(variation_id, significance, stars)
        ORDER BY variation_id) AS reports
    FROM read_parquet($reports) GROUP BY ALL
)
SELECT row_number() OVER (
        ORDER BY e.gene_id, e.transcript, e.pos, e.ref, e.alt
    )::INT AS id,
    e.chrom, e.pos, e.ref, e.alt, e.gene, e.gene_id, e.transcript, e.terms,
    e.hgvsc, e.hgvsp, e.fastvep_class, s.strongest < e.strength AS stronger_elsewhere,
    v.frequency_state, v.not_read_reason, v.allele_number, v.highest_allele_number,
    v.af, v.af_grpmax, v.an_grpmax, v.fafmax_faf95_max, v.nhomalt,
    CASE WHEN v.non_par IS NULL THEN NULL WHEN v.non_par THEN v.ac_xy ELSE 0
        END AS hemizygotes,
    coalesce([x.class FOR x IN v.repeats], []) AS repeat_classes,
    list_max([x.score FOR x IN v.revel_all
        IF list_contains(x.transcripts, e.transcript)]) AS revel,
    list_max([x.score FOR x IN v.revel_all]) AS highest_revel,
    v.spliceai_ds_max AS spliceai, c.phylop_highest, c.phylop_mean,
    coalesce(o.reports, []) AS reports
FROM inside e JOIN chosen h USING (transcript)
JOIN strongest s USING (pos, ref, alt, gene_id)
JOIN read_parquet($evidence) v USING (pos, ref, alt)
JOIN numbered USING (pos, ref, alt)
JOIN conserved c USING (number)
LEFT JOIN own o USING (pos, ref, alt)
QUALIFY row_number() OVER (PARTITION BY e.pos, e.ref, e.alt, e.gene_id
    ORDER BY e.strength, h.mane_select DESC, e.transcript) = 1
"""
CASE_COLUMNS = (
    "id, chrom, pos, ref, alt, gene, gene_id, transcript, fastvep_class,"
    " frequency_state, not_read_reason, allele_number, highest_allele_number, af,"
    " af_grpmax, an_grpmax, fafmax_faf95_max, nhomalt, hemizygotes, repeat_classes,"
    " revel, spliceai, phylop_highest, phylop_mean, reports"
)

# The records of ClinVar that can be evidence. The words of a class come later.
REPORTS_SQL = """
WITH chosen AS (
    SELECT pos, ref, alt, variation_id, significance, stars,
        [split_part(x, ':', 1) FOR x IN string_split(genes, '|')] AS genes
    FROM read_parquet($clinvar)
    WHERE chrom = $chrom AND stars >= $stars AND contains(significance, 'athogenic')
        AND regexp_full_match(ref || alt, '[ACGT]+')
), scores AS (
    SELECT pos, ref, alt, list(struct_pack(score, transcripts)
        ORDER BY score, transcripts) AS revel
    FROM read_parquet($revel) SEMI JOIN chosen USING (pos, ref, alt)
    WHERE chrom = $chrom GROUP BY ALL
)
SELECT c.*, g.spliceai_ds_max AS spliceai, coalesce(s.revel, []) AS revel
FROM chosen c LEFT JOIN scores s USING (pos, ref, alt)
LEFT JOIN sites g USING (pos, ref, alt)
ORDER BY pos, ref, alt, variation_id
"""

# How many other coding transcripts of a gene start at another place, and whether one of
# them is MANE Plus Clinical.
STARTS_SQL = """
WITH starts AS (
    SELECT t.gene_id, t.transcript, t.mane_plus_clinical,
        CASE WHEN e.strand = '+' THEN e.coding_first ELSE e.coding_last END AS start
    FROM read_parquet($transcripts) t
    JOIN read_parquet($exons) e USING (chrom, transcript)
    WHERE chrom = $chrom AND list_contains($linked, t.gene_id)
)
SELECT a.transcript, coalesce(bool_or(b.mane_plus_clinical), false), count(b.start)
FROM starts a LEFT JOIN starts b ON a.gene_id = b.gene_id AND a.start <> b.start
GROUP BY a.transcript
"""

JUDGED_COLUMNS = {
    "id": "INTEGER",
    "class": "VARCHAR",
    "reason": "VARCHAR",
    "points": "INTEGER",
    "harmful": "VARCHAR[]",
    "harmless": "VARCHAR[]",
    "dropped": "STRUCT(rule VARCHAR, reason VARCHAR)[]",
    "against_clinvar": "BOOLEAN",
    "clinvar_harmful": "BOOLEAN",
    "effects": "VARCHAR[]",
    "far_from_fastvep": "BOOLEAN",
    "answers": "STRUCT(rule VARCHAR, state VARCHAR, strength VARCHAR, reason VARCHAR,"
    " evidence STRUCT(source VARCHAR, version VARCHAR, value VARCHAR)[],"
    " not_checked VARCHAR[])[]",
}

# The rules that one genome can never answer have the same answer for each change.
CRITERIA_SQL = """
CREATE TABLE criteria AS
WITH said AS (
    SELECT id, unnest(answers, recursive := true) FROM judged
    UNION ALL BY NAME
    SELECT j.id, n.rule, 'cannot_tell' AS state, n.reason FROM judged j, never n
)
SELECT c.chrom, c.pos, c.ref, c.alt, c.gene, c.gene_id, s.rule, s.state, s.strength,
    s.reason, coalesce(s.evidence, []) AS evidence,
    coalesce(s.not_checked, []) AS not_checked
FROM said s JOIN cases c USING (id)
"""

# Each carried change is here. One without a case has no class, and it says why.
VERDICTS_SQL = """
CREATE TABLE verdicts AS
WITH calls AS (
    SELECT pos, ref, alt, list(struct_pack(src_row, zygosity, zygosity_reason,
        filter_pass, depth, gq, alt_share) ORDER BY src_row) AS calls
    FROM read_parquet($changes) WHERE state = 'carried' GROUP BY ALL
), alone AS (
    SELECT v.chrom, v.pos, v.ref, v.alt, e.gene, e.gene_id, e.transcript, e.terms,
        e.hgvsc, e.hgvsp, e.fastvep_class, 'no_class' AS class,
        CASE WHEN $chrom = 'chrM' THEN 'mitochondrion_has_its_own_rules'
            WHEN e.gene_id IS NULL THEN 'outside_each_gene'
            WHEN e.gene_id IN (SELECT gene_id FROM links)
                THEN 'outside_the_main_transcript'
            ELSE 'gene_without_a_proven_disease_link' END AS reason
    FROM read_parquet($evidence) v ANTI JOIN cases USING (pos, ref, alt)
    LEFT JOIN (
        FROM read_parquet($effects) WHERE main AND distance IS NULL
    ) e USING (pos, ref, alt)
), joined AS (
    SELECT c.* EXCLUDE (id, reports), j.* EXCLUDE (id, answers), d.diseases, d.special
    FROM cases c JOIN judged j USING (id) JOIN links d USING (gene_id)
    UNION ALL BY NAME FROM alone
)
SELECT chrom, pos, ref, alt, gene, gene_id, transcript, terms, hgvsc, hgvsp, effects,
    class, reason, points, harmful, harmless, dropped, clinvar_harmful,
    against_clinvar, diseases, special AS special_rules_exist, stronger_elsewhere,
    revel, highest_revel, fastvep_class, far_from_fastvep, calls,
    $rules_version AS rules_version, $rules_checksum AS rules_checksum
FROM joined LEFT JOIN calls USING (pos, ref, alt)
"""

# Counts that must be equal, or the step lost or doubled a change.
CHECK_SQL = """
SELECT
    (SELECT count(*) FROM read_parquet($evidence)),
    (SELECT count(*) FROM (SELECT DISTINCT pos, ref, alt FROM verdicts)),
    (SELECT count(*) FROM cases),
    (SELECT count(*) FROM verdicts WHERE class <> 'no_class'),
    (SELECT count(*) FROM cases) * $rule_count,
    (SELECT count(*) FROM criteria),
    (SELECT count(*) FROM verdicts),
    (SELECT count(calls) FROM verdicts)
"""
CHECKED = (
    "changes with a verdict",
    "changes in a linked gene with a class",
    "answers of the rules",
    "verdicts with the genotype of the person",
)
