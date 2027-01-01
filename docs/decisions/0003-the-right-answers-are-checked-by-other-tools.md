# 0003: other tools check the right answers of the made-up person

**What.** `truth.json` comes from the plan of the made-up person. Code of ours does not compute it from the
genome file. fastVEP says the same effects in CI, and bcftools says the same places, outside CI, for 20 seeds.
The reference has three contigs: `chr21`, `chr22` without genes, and `chrX`.

**Why.** An answer that our own reader computes would repeat a mistake of the reader and stay green.

**Rejected.** bcftools in CI: it has no pinned program file to download, and a package of the runner has another
version. A reader test in stage 1 can compare with `truth.json` and needs no bcftools.
Decision 0006 changes the part about bcftools in CI.
