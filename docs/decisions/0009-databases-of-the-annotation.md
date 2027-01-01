# 0009: One table of ours and one file for fastVEP, for each public source

**What.** `tools/annotation_db.py` builds the small sources: allele numbers, ClinVar, REVEL, AlphaMissense, gnomAD
constraint, ClinGen, GenCC, MANE, Ensembl and RepeatMasker. Each has a Parquet table that keeps every value of the
public file that we use. Six of them also have a file for fastVEP. The evidence comes from our table (see 0008).

**Why.** fastVEP loses facts that we need: the transcripts of a REVEL score, ClinVar reports with no ALT, and genes
with no constraint value. It gives no message when a database is absent from its folder.

**A build stops when:** the checksum is not the one in `SHA256SUMS`; a column is absent or there twice; a key has a
hole or is there twice; a chromosome has no row; ClinVar has a new review state; the version is another one;
fastVEP holds another number of records than we gave it.

**For fastVEP only.** REVEL: the largest score of a change. Constraint: one transcript for each gene, MANE Select
first. ClinGen: written in the form of OMIM, because fastVEP reads no other. A `;` in a disease becomes a comma.

**Known limit.** fastVEP gives no number that we can check for the protein changes of ClinVar.

**The made-up person** has all these databases too. `made_up_databases.py` builds them in about one second, so CI
asks fastVEP one question for each source.
