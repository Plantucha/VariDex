# 0010: The join of the annotation

**fastVEP writes VCF**, not the JSON of the brief: for chromosome 19 it has 0.6 GB, not 23.4 GB, with the same facts.

**We count each score two times**, in our tables and in the answer of fastVEP. A difference stops the run. For
`phylop` and repeats only single letters count, because fastVEP looks at one place of a longer change. Six other
databases have no second count (`ONE_COUNT`). One of them with no hit in the whole genome stops the run.

**The main transcript.** MANE Select, MANE Plus Clinical, canonical, longest coding, any other. `main_reason` names the
rule. 64 of 19,363 MANE Select transcripts are not in the gene file, such as SHANK3 and POLR2A. There the next applies.

**Absent is not "rare".** `absent_and_read` needs an allele number of at least half of the maximum, and
`not_read_reason` says why it is not so. Each absent score has a reason of its own.

**Checks from outside.** `rig_check.py` compares with ClinVar names and `bcftools csq`: 7 of 277,678 letters differ.
**Stars of ClinVar.** Seven of nine rows agree with `clinvar-gks` of ClinGen, six also with VarFish. No second source, 0
stars: `no_classification_for_the_single_variant`, `no_classifications_from_unflagged_records`.

**Open for stage 3.** A deletion at the edge of an exon can stand at two places. We keep the left one, ClinVar the
right one (`c.1086+1del` is a frameshift here). The rules must look at both.
