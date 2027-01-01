# Stage 2: annotation

**Goal.** For each carried change: gene, effect, frequency, scores and known reports, each with its source, and no
silent hole. **Input:** `changes` of stage 1. **Output:** `effects`, `evidence`, `clinvar`, `gene_facts` (Parquet).

## Build the databases first: `tools/gnomad_db.py`, `tools/annotation_db.py <source>`
Read `docs/ACMG_SETUP.md` and `docs/SA_DATABASES.md` in the fastVEP source. Use `fastvep sa-build`.

| Source | Use | Trap |
|---|---|---|
| gnomAD v4.1 exomes | BA1, BS1, BS2, PM2, splice and conservation scores | fastVEP's trimming script drops `spliceai_ds_max`, `phylop` and `nhomalt_XY`. Use our own key list |
| allele numbers, all exome sites | was this position read in gnomAD? | without it, "absent" can mean "never read" |
| ClinVar VCF | "ClinVar says", PS1, PM5 | keep stars, conflicts, conditions, file date |
| REVEL v1.3 | PP3, BP4 | one change can have several transcripts |
| AlphaMissense | shown beside, no points | ACGS 2024 does not use it |
| gnomAD constraint 4.1.1 | PP2, support for PVS1 | check that fastVEP reads the 4.1.1 columns; else convert |
| ClinGen validity, GenCC | disease link and inheritance | several rows for one gene |
| RepeatMasker | BP3 | |

Trim gnomAD to: `AC AN AF nhomalt AC_XY AN_XY nhomalt_XY AF_grpmax fafmax_faf95_max`, the ancestry `AF_*`,
`lcr segdup non_par`, `spliceai_ds_max phylop`, and `FILTER`. Make one database for each chromosome. A chromosome that
failed leaves no file, because a hole reads as "absent from gnomAD".

## Run
1. Write the distinct carried changes of a chromosome as a VCF with no sample column into the run folder.
2. Run `fastvep annotate --gff3 <Ensembl 116> --fasta <reference> --sa-dir <db> --hgvs --hgvsg --canonical --symbol
   --acmg` with JSON output into DuckDB. A plain `.fa` with `.fai` keeps memory low; a `.gz` loads the whole reference.
3. Keep all transcripts in `effects`. Mark one as the main one: MANE Select, else MANE Plus Clinical, else canonical,
   else the longest coding one. Write the reason. If another transcript shows a stronger effect, mark that too.
4. Join by exact `chrom, pos, ref, alt`. Never by position alone, never by rsID. An rsID is a label only.
5. `frequency_state`: `found`, `absent_and_read` (allele number at least half of the maximum), `absent_not_read`,
   `filtered` (gnomAD's own filter failed). Only `absent_and_read` and `found` can support a frequency rule.
6. SpliceAI comes from gnomAD here. A change that gnomAD does not hold has no score: null, reason `not_in_gnomad`.
   A row of gnomAD with no score has the reason `no_score_in_gnomad`. The same for `phylop`. REVEL and AlphaMissense
   have a reason of their own too. Never read an absent score as a low score.

## Checks
- **Stack check:** `scripts/check_acmg_stack.py` of the fastVEP source must exit 0. An incomplete database folder gives
  only one line on stderr, and harmful changes then become "uncertain". Stop the run on that line too.
- Each distinct change has at least one row in `effects`. Each source has answers on each chromosome.
- Plants: a folder without REVEL; an empty chromosome; a join by position only; a swapped allele. Each turns red.
- 50 public ClinVar changes with known HGVS names, spread over effect types: gene, effect and protein name are equal.
- Second opinion on effects: run the public sample through `bcftools csq` and list the differences by type.

## Ready when
- [ ] Checks green on the made-up person in CI and on the public sample.
- [ ] Second reader ACCEPT.
- [x] Stage 2 gives the time, the peak memory and the size for a whole public genome. Limits: 60 minutes, 8 GB.

## Do not
Send a position to an online service. Use fastVEP's class as our class. Fill an absent score.
