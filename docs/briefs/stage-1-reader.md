# Stage 1: reader

**Goal.** Turn a whole-genome VCF into clean tables, and account for each input row.
**Input:** one `.vcf.gz`, GRCh38, one sample, with reference blocks. Below, "a genome file of this form" means such a
file. Fields: `GT, DP, GQ, AD, PL`. `FILTER` is PASS or FAIL. Absent data means "not sequenced".

## Output tables (Parquet, per chromosome)
`changes`, one row for each changed form that an input row names:

| Column | Meaning |
|---|---|
| `chrom, pos, ref, alt` | after split and left-alignment, `chr` names |
| `src_row, src_pos, src_ref, src_alt, allele_no` | the way back to the input row |
| `gt_text` | genotype as written |
| `copies` | 0, 1, 2 or null |
| `state` | `carried`, `not_carried`, `not_read` |
| `zygosity` | `het`, `hom`, `hemi`, `two_forms` (two different changed forms), null |
| `kind` | `snv`, `ins`, `del`, `mnv`, `other` |
| `filter_pass, depth, gq, ad_ref, ad_alt, alt_share, mq` | null when absent |
| `near_change` | another carried change lies within 2 bases: from the last base (in REF) to the next first one |

`coverage`, one row for each block: `chrom, start, end, state (read_pass, read_fail, not_read), min_depth, min_gq`.
A block with no depth is `not_read`, and its `min_depth` stays empty.

## Steps
1. Header: refuse another genome build, more than one sample, or a contig length that differs from the reference.
   A file names the main contigs `chr1` or `1`, and `chrM`, `chrMT`, `MT` or `M`. The tables have `chr1` and `chrM`. Refuse
   two forms for one chromosome. GRCh37 files have short names too, so only the lengths tell the build.
2. Read as a stream with `bcftools`. Keep the 25 main contigs. Count the rest by name; drop nothing in silence.
3. Split and left-align with `bcftools norm -m -any -f <reference>`, and check REF against the reference.
   **Trap:** the split rewrites the genotype of a row with two changed forms. Take `copies` from the original
   genotype and the allele number, not from the split row.
4. Symbolic forms (`<*>`, `<NON_REF>`, `.`) are no changes. They go to `coverage`.
5. Write Parquet with DuckDB, sorted by position, zstd.
6. Haploid calls on X, Y and the mitochondrion: store what the file says. Do not guess the sex of the person.
   The config can name it. Else zygosity on X outside the shared regions is null with the reason.
7. `near_change` only marks. The joint effect of two changes in one codon is stage 7.

## How well the file shows the change (badge 2)
Four facts: `filter_pass`; `depth >= 10`; `gq >= 20`; `alt_share` inside 0.25-0.75 for het and at least 0.85 for
hom. Add the hard-region flags of the GIAB stratifications v3.6: low mappability, segmental duplication, tandem
repeat, extreme GC.

| Word | Rule |
|---|---|
| `clear` | all four facts hold, no hard region |
| `doubtful` | one fact fails, or a hard region |
| `poor` | the FAIL mark, or two facts fail |
| `unknown` | a fact is null |

Show the four facts beside the word. The limits live in `src/varidex/rules/quality.toml`. They are choices of this
project, not published limits; the page says so.

## Tests
- Each case of `truth.json`. Plants: genotype taken after the split; off by one in a block; FAIL dropped in silence.
- Property: for each input row, carried + not_carried + not_read = its named forms. Rows in = rows used + rows counted
  as left out, by reason.
- Public check, outside CI: GIAB HG002 benchmark. Compare changed positions after our normalisation with
  `bcftools norm` plus `bcftools query` run by hand. They must be equal.

## Ready when
- [ ] All tests green, second reader ACCEPT.
- [ ] The public sample has no unexplained row.
- [ ] One run on a genome file of this form: the counts equal the counts of a separate tool. The screen shows only
      "equal" or the name of the count that differs.
- [ ] Agreement with a chip file, when a person has one, at shared positions: one percentage. Limit: 99 % of the `clear` positions.
- [ ] Peak memory below 4 GB, time below 15 minutes.

## Do not
Filter out bad rows (mark them). Print rows of a genome file that is not made up. Keep only positions that ClinVar knows.
