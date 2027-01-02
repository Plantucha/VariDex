# 0014: The rules that read a score

**REVEL judges another amino acid, SpliceAI each kind of change.** One high score is enough for PP3, and two give no
second point. BP4 for another amino acid needs a low REVEL. SpliceAI from 0.1 stops BP4.

**An absent score** gives `cannot_tell`. REVEL can answer with no SpliceAI, and `not_checked` then names the splicing.
BP4 does not hold so in the three letters beside an intron: SpliceAI gives 0.1 or more
to 14 to 67 % of them. Our SpliceAI comes from gnomAD only. **PKD1 and DSG2:** REVEL gives `cannot_tell` (pages 14 and 16). Page 14 also names genes that
gain a function. We have no list of them.

**No score judges another length.** An in-frame change or a lost stop gets PP3 only from a high SpliceAI, else
`cannot_tell`. PVS1 judges a stop, a frameshift, a lost start and a splice site, so PP3 and BP4 are `not_met` there.

**BP7** needs BP4 and both distances: 7 letters after the exon before, and 21 before the next exon. A deletion that
can stand at several places needs this at each place. Two different effects give `cannot_tell`.

**PP2 and BP1 need our own numbers,** set before any run on panel changes. PP2: three harmful changes of amino acids
with two stars, and more than 10 % of all. BP1: ten harmful changes, and nine of ten cut the protein. No gene can have
both. PP2 reads the constraint of the whole gene: we have no table for parts of a gene, and the page must say so.
BP1 takes the PhyloP of one place for "non-conserved region", and its two other uses on page 16 are not built.

**PP2 and BP1 count changes of one amino acid** in a gene. So a change of more than one amino acid gets `not_met`.

**The count behind both rules also holds records with two new amino acids.** With ClinVar of 2026-12-28, 22 genes have
such a harmful record. Without these records, no gene gets another answer.
