# 0007: how a run is compared with a private count file and a chip file

**Counts.** `tools/private_compare.py counts` counts again by the rules of a count file, from the tables of the run.
The reader keeps its own rules. Its step now also counts the bases that `coverage` shows in another way than the file.

**Places of a chip file** are on GRCh37. The public chain file of Ensembl, pinned by SHA-256, moves them to
GRCh38. No rsID takes part, because one can have merged. No base of the chain file has two places. On all single-letter
variants of ClinVar, 99.8 % got a place, and 410 of 4,293,181 got another one than ClinVar names.
**Rejected:** dbSNP by rsID. It is a very large file, and it would need the history of merged names.

**What counts.** A row with one or two letters, at a carried change of one letter with the word `clear`. The genotypes
must have the same letters. One copy and two equal copies are the same, as a chip writes X of a man in both ways.

**Strand.** The tool turns a letter only where the chain file turns the block. It repairs no other letter. A pair that
reads the same on both strands (A with T, C with G) counts as it stands. To leave out such a pair when it differs
would only make the percentage better than it is.

**No percentage** when fewer than 90 % of the rows with letters get a place, or when fewer than 1,000 are left. The
counts go into `compare-chip.json` in the run folder, never to the screen. For rows with two
different letters and no change row, they say what the tables hold there. `in_no_block` shows a change that got lost.
