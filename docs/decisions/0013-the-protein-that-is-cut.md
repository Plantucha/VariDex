# 0013: The protein that is cut, or has another length

**Our own model.** `rules/transcript.py` builds the RNA with and without the change and reads where the new stop stands.
PVS1 and PM4 use it, and not the effect names of fastVEP. The full-size check compares both on public changes of ClinVar.

**A deletion at the edge of an exon** can stand at several places. The program judges each. The weakest answer counts.

**The length of the protein gives the kind** when a change inside an exon loses the stop or writes a new one. The same
letters are `synonymous`, and the same length is `missense`. A shorter protein after a lost stop is `in_frame`, as is a
longer one with a new stop inside the added letters. PM4 then asks for conservation, as page 13 says.

**A new stop that breaks the RNA down** stays `stop_gained`, also when the protein keeps its length. But the usual stop
can stand so far before the last exon that the same test calls it early too. Then a new stop at that place is no loss.

**BP7** gives no point to an insertion or a deletion in an exon, also when the protein stays the same. Page 17 permits
it for a silent change, and we found no page that permits more.

**A lost splice site** counts as an exon that is absent. We do not look for a hidden site near it. The sites of the
first and last exon, and of the exon with the start or the stop, get `cannot_tell`. So does an insertion at an edge.

**No answer for a transcript with no usual start or stop,** for example a protein with selenium: 62 of 19,229 MANE
Select transcripts.

**The loss as the cause of the disease** follows Table 1 of Abou Tayoun 2018. The full strength needs all of its
conditions. With two null changes in more than one exon, PVS1 goes down two levels. The paper permits one level when a
mouse without the gene is ill, and we have no list of mice. ClinVar does not say which verdicts used PVS1 themselves.

**PM4** reads PhyloP, as BP7 does, because page 13 asks for conservation. Any class of RepeatMasker is a repeat.
**BP3** is `cannot_tell` in a repeat: no source of ours says that a region has no function.
