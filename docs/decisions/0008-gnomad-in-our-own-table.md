# 0008: The evidence of gnomAD comes from our own table

**What.** `tools/gnomad_db.py` reads each public exome file once and writes `gnomad.parquet` with the values as
gnomAD gives them. From this table it makes the three files of fastVEP (`gnomad`, `spliceai`, `phylop`). The program
takes its evidence from the table. The files of fastVEP serve only its own rules, as a second opinion.

**Why.** Measured on 300 changes of chromosome 21: fastVEP rounds a small frequency (3.95e-06 becomes 3.5e-06), and
looks at one place only for an insertion or a deletion: many get no `phylop`, and some get one that we do not. It does
not know `nhomalt_XY`, and it says so in its source.

**A chromosome is complete or absent.** The checksum is made from the same bytes that bcftools reads, and must be the
one in `SHA256SUMS`. Each text on the error stream of bcftools is a stop. fastVEP must hold as many records as we gave
it. The folder gets its name at the end.

**More keys than the brief.** `grpmax`, `AC_grpmax` and `AN_grpmax`, because BA1 asks for the largest ancestry group
with enough people.

**Rejected.** Regions only, as the script of fastVEP does: a region that failed would look like "absent from gnomAD".
