# SPDX-License-Identifier: Apache-2.0
"""The questions of the step `annotate`, for one chromosome."""

# What a change does to a transcript, the worst first (order of Ensembl).
SEVERITY = (
    "transcript_ablation splice_acceptor_variant splice_donor_variant stop_gained"
    " frameshift_variant stop_lost start_lost transcript_amplification"
    " feature_elongation feature_truncation inframe_insertion inframe_deletion"
    " missense_variant protein_altering_variant splice_donor_5th_base_variant"
    " splice_region_variant splice_donor_region_variant"
    " splice_polypyrimidine_tract_variant incomplete_terminal_codon_variant"
    " start_retained_variant stop_retained_variant synonymous_variant"
    " coding_sequence_variant mature_miRNA_variant 5_prime_UTR_variant"
    " 3_prime_UTR_variant non_coding_transcript_exon_variant intron_variant"
    " NMD_transcript_variant non_coding_transcript_variant"
    " coding_transcript_variant upstream_gene_variant downstream_gene_variant"
    " TFBS_ablation TFBS_amplification TF_binding_site_variant"
    " regulatory_region_ablation regulatory_region_amplification"
    " regulatory_region_variant intergenic_variant sequence_variant"
).split()
IMPACTS = ["HIGH", "MODERATE", "LOW", "MODIFIER"]

# `first` and `last` are the bases that the change touches. A deletion or an insertion
# has one letter before it that does not change. An insertion touches both neighbours.
ASKED_SQL = """
CREATE TABLE asked AS
WITH forms AS (
    SELECT DISTINCT chrom, pos, ref, alt, kind FROM read_parquet($changes)
    WHERE state = 'carried'
), places AS (
    SELECT *, pos + (ref[1] = alt[1])::INT AS first, pos + length(ref) - 1 AS last
    FROM forms
)
SELECT row_number() OVER (ORDER BY pos, ref, alt)::INT AS id,
    chrom, pos, ref, alt, kind,
    least(first, last) AS first, greatest(first, last) AS last
FROM places ORDER BY id
"""

# One transcript is the main one of a change, and one is the main one of each gene. A
# transcript that holds the change goes before one that is only near.
EFFECTS_SQL = """
CREATE TABLE effects AS
WITH known AS (
    SELECT s.* EXCLUDE (terms, distance, fastvep_rules),
        string_split(s.terms, '&') AS terms,
        s.distance::INT AS distance,
        string_split(s.fastvep_rules, '&') AS fastvep_rules,
        t.version, t.coding_length,
        t.transcript IS NOT NULL AS in_ensembl,
        CASE WHEN s.transcript IS NULL THEN 'no_transcript'
            WHEN t.mane_select THEN 'mane_select'
            WHEN t.mane_plus_clinical THEN 'mane_plus_clinical'
            WHEN t.canonical THEN 'canonical'
            WHEN t.coding_length IS NOT NULL THEN 'longest_coding'
            ELSE 'no_coding_transcript' END AS reason
    FROM said s
    LEFT JOIN read_parquet($transcripts) t
        ON s.transcript = t.transcript AND t.chrom = $chrom
), ranked AS (
    SELECT *,
        list_min([list_position($severity, x) FOR x IN terms]) AS severity,
        len([x FOR x IN terms IF list_position($severity, x) IS NULL]) AS new_terms,
        list_position($impacts, impact) AS strength,
        list_position(['mane_select', 'mane_plus_clinical', 'canonical',
            'longest_coding', 'no_coding_transcript', 'no_transcript'], reason) AS class
    FROM known
), ordered AS (
    SELECT *, row_number() OVER main_first AS place,
        row_number() OVER (PARTITION BY id, gene_id ORDER BY distance IS NOT NULL,
            class, distance, severity, coding_length DESC, transcript) AS gene_place,
        first_value(strength) OVER main_first AS main_strength
    FROM ranked
    WINDOW main_first AS (PARTITION BY id ORDER BY distance IS NOT NULL,
        class, distance, severity, coding_length DESC, transcript)
)
SELECT a.chrom, a.pos, a.ref, a.alt, a.id,
    o.gene, o.gene_id, o.hgnc_id, o.transcript, o.version, o.biotype, o.terms, o.impact,
    o.place = 1 AS main,
    CASE WHEN o.place = 1 THEN o.reason END AS main_reason,
    o.gene_id IS NOT NULL AND o.gene_place = 1 AS main_of_gene,
    o.strength < o.main_strength AS stronger_than_main,
    o.hgvsg, o.hgvsc, o.hgvsp, o.exon, o.intron, o.cdna_position, o.cds_position,
    o.protein_position, o.amino_acids, o.codons, o.distance,
    o.fastvep_class, o.fastvep_rules,
    o.in_ensembl, o.new_terms, o.strength
FROM ordered o JOIN asked a USING (id)
"""

# gnomAD lists letters that change together as single letters. So a change of several
# letters is never in it, and its absence says nothing. The same is true for a
# chromosome that gnomAD has no sites for, such as chrM. `revel` and `alphamissense` are
# the scores for the main transcript. The lists hold the scores for each transcript.
EVIDENCE_SQL = """
CREATE TABLE evidence AS
WITH touched AS (
    SELECT id, chrom, unnest(range(first, last + 1))::INT AS pos FROM asked
), read_here AS (
    SELECT t.id, CASE WHEN count(*) = count(n.an) THEN min(n.an) END AS allele_number
    FROM touched t
    LEFT JOIN (FROM read_parquet($numbers) WHERE chrom = $chrom) n USING (pos)
    GROUP BY t.id
), main AS (
    SELECT id, pos, ref, alt, transcript FROM effects WHERE main
), scores AS (
    SELECT m.id,
        max(score) FILTER (list_contains(transcripts, m.transcript)) AS revel,
        list(struct_pack(score, aa_ref, aa_alt, transcripts)
            ORDER BY score DESC, aa_ref, aa_alt, transcripts) AS revel_all
    FROM main m JOIN (FROM read_parquet($revel) WHERE chrom = $chrom) s
        USING (pos, ref, alt)
    GROUP BY m.id
), shown AS (
    SELECT m.id,
        max(score) FILTER (split_part(transcript_id, '.', 1) = m.transcript)
            AS alphamissense,
        list(struct_pack(score, class, transcript_id, protein_variant)
            ORDER BY score DESC, transcript_id, uniprot_id) AS alphamissense_all
    FROM main m JOIN (FROM read_parquet($alphamissense) WHERE chrom = $chrom) s
        USING (pos, ref, alt)
    GROUP BY m.id
), repeated AS (
    SELECT a.id, list(struct_pack(first := r.first, last := r.last, name, class, family)
        ORDER BY r.first, r.last, name) AS repeats
    FROM asked a JOIN (FROM read_parquet($repeats) WHERE chrom = $chrom) r
        ON a.first <= r.last AND a.last >= r.first
    GROUP BY a.id
), joined AS (
    SELECT p.chrom, p.pos, p.ref, p.alt, p.id,
        CASE WHEN g.pos IS NOT NULL THEN NULL
            WHEN NOT $has_sites THEN 'no_sites_for_this_chromosome'
            WHEN p.kind IN ('mnv', 'other') THEN 'gnomad_lists_single_letters'
            WHEN h.allele_number IS NULL THEN 'no_allele_number'
            WHEN h.allele_number * 2 < m.highest OR m.highest IS NULL
                THEN 'low_allele_number'
        END AS not_read_reason,
        h.allele_number, m.highest AS highest_allele_number,
        g.pos IS NOT NULL AS in_gnomad, g.* EXCLUDE (chrom, pos, ref, alt),
        s.revel, s.revel_all, d.alphamissense, d.alphamissense_all, r.repeats
    FROM placed p
    JOIN read_here h USING (id)
    LEFT JOIN (FROM read_parquet($highest) WHERE chrom = $chrom) m USING (par)
    LEFT JOIN sites g USING (pos, ref, alt)
    LEFT JOIN scores s USING (id)
    LEFT JOIN shown d USING (id)
    LEFT JOIN repeated r USING (id)
)
SELECT chrom, pos, ref, alt, id,
    CASE WHEN in_gnomad AND filter = 'PASS' THEN 'found'
        WHEN in_gnomad THEN 'filtered'
        WHEN not_read_reason IS NULL THEN 'absent_and_read'
        ELSE 'absent_not_read' END AS frequency_state,
    CASE WHEN spliceai_ds_max IS NOT NULL THEN NULL WHEN in_gnomad
        THEN 'no_score_in_gnomad' ELSE 'not_in_gnomad' END AS no_spliceai_reason,
    CASE WHEN phylop IS NOT NULL THEN NULL WHEN in_gnomad
        THEN 'no_score_in_gnomad' ELSE 'not_in_gnomad' END AS no_phylop_reason,
    CASE WHEN revel IS NOT NULL THEN NULL WHEN revel_all IS NULL
        THEN 'not_in_revel' ELSE 'not_for_the_main_transcript' END AS no_revel_reason,
    CASE WHEN alphamissense IS NOT NULL THEN NULL WHEN alphamissense_all IS NULL
        THEN 'not_in_alphamissense' ELSE 'not_for_the_main_transcript'
        END AS no_alphamissense_reason,
    * EXCLUDE (chrom, pos, ref, alt, id, in_gnomad)
FROM joined
"""

CLINVAR_SQL = """
CREATE TABLE clinvar AS
SELECT a.id, c.*
FROM asked a JOIN (FROM read_parquet($clinvar) WHERE chrom = $chrom) c
    USING (pos, ref, alt)
"""

# A gene of Ensembl has its HGNC number from MANE, else from fastVEP. The constraint is
# joined by transcript: its table also has rows of RefSeq with the same gene names.
GENE_FACTS_SQL = """
CREATE TABLE gene_facts AS
WITH genes AS (
    SELECT gene_id, any_value(gene ORDER BY gene) AS gene,
        any_value(hgnc_id ORDER BY hgnc_id) AS hgnc_id
    FROM effects WHERE gene_id IS NOT NULL GROUP BY gene_id
), names AS (
    SELECT split_part(gene_id, '.', 1) AS gene_id, any_value(hgnc_id) AS mane_hgnc_id
    FROM read_parquet($mane) GROUP BY ALL
), best AS (
    SELECT DISTINCT ON (t.gene_id) t.gene_id, transcript AS constraint_transcript,
        t.mane_select AS constraint_is_mane_select, pli, loeuf, mis_z, mis_oe_upper,
        syn_z, gene_flags, constraint_flags
    FROM read_parquet($constraint) c
    JOIN (FROM read_parquet($transcripts) WHERE chrom = $chrom) t USING (transcript)
    WHERE t.mane_select OR c.mane_select OR c.canonical
    ORDER BY t.gene_id, t.mane_select DESC, c.mane_select DESC, transcript
), listed AS (
    SELECT DISTINCT t.gene_id FROM read_parquet($constraint) c
    JOIN (FROM read_parquet($transcripts) WHERE chrom = $chrom) t USING (transcript)
), links AS (
    SELECT hgnc_id, list(struct_pack(disease, disease_id, inheritance, classification,
        classified, panel, report) ORDER BY disease, disease_id, inheritance) AS clingen
    FROM read_parquet($validity) GROUP BY hgnc_id
), more AS (
    SELECT hgnc_id, list(struct_pack(disease, disease_id, inheritance, classification,
        submitter) ORDER BY disease, submitter, inheritance, submission) AS gencc
    FROM read_parquet($gencc) GROUP BY hgnc_id
)
SELECT $chrom AS chrom, g.gene_id, g.gene,
    coalesce(n.mane_hgnc_id, g.hgnc_id) AS hgnc_id,
    b.* EXCLUDE (gene_id),
    CASE WHEN pli IS NOT NULL AND loeuf IS NOT NULL THEN NULL ELSE absent
        END AS no_lof_constraint_reason,
    CASE WHEN mis_z IS NOT NULL AND mis_oe_upper IS NOT NULL THEN NULL ELSE absent
        END AS no_missense_constraint_reason,
    l.clingen, m.gencc
FROM (
    SELECT g.*, CASE WHEN b.gene_id IS NOT NULL THEN 'no_value_in_gnomad_constraint'
        WHEN t.gene_id IS NOT NULL THEN 'no_main_transcript_in_gnomad_constraint'
        ELSE 'gene_not_in_gnomad_constraint' END AS absent
    FROM genes g LEFT JOIN best b USING (gene_id) LEFT JOIN listed t USING (gene_id)
) g
LEFT JOIN names n USING (gene_id)
LEFT JOIN best b USING (gene_id)
LEFT JOIN links l ON l.hgnc_id = coalesce(n.mane_hgnc_id, g.hgnc_id)
LEFT JOIN more m ON m.hgnc_id = coalesce(n.mane_hgnc_id, g.hgnc_id)
"""

# What our tables hold for each source. fastVEP must have found the same number. It
# reads the conservation and the repeats by position. For an insertion or a deletion it
# looks at one place of its own choice, so these two counts hold single letters only.
SINGLE = "length(ref) = 1 AND length(alt) = 1"
HITS_SQL = """
SELECT
    count(*) FILTER (frequency_state IN ('found', 'filtered')) AS gnomad,
    count(spliceai_ds_max) AS spliceai,
    (SELECT count(*) FROM asked a SEMI JOIN (FROM sites WHERE phylop IS NOT NULL) s
        ON a.pos = s.pos WHERE length(a.ref) = 1 AND length(a.alt) = 1)
        AS phylop_of_single_letters,
    count(revel_all) AS revel,
    (SELECT count(DISTINCT id) FROM clinvar) AS clinvar,
    count(repeats) FILTER (length(ref) = 1 AND length(alt) = 1)
        AS repeats_of_single_letters
FROM evidence
"""

# The databases with no second count from fastVEP. The question returns how many
# changes or genes of the person each one answered.
ONE_COUNT = (
    "alphamissense",
    "gnomad-exomes-an",
    "genes-mane",
    "gnomad-constraint",
    "clingen-validity",
    "gencc",
)
ONE_COUNT_SQL = """
SELECT
    (SELECT count(alphamissense_all) FROM evidence),
    (SELECT count(allele_number + highest_allele_number) FROM evidence),
    (SELECT count(*) FROM gene_facts SEMI JOIN (
        SELECT split_part(gene_id, '.', 1) AS gene_id FROM read_parquet($mane)
    ) USING (gene_id)),
    (SELECT count(constraint_transcript) FROM gene_facts),
    (SELECT count(clingen) FROM gene_facts),
    (SELECT count(gencc) FROM gene_facts)
"""
