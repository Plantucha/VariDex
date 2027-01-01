# 0023: The loss of an intron with both its sites gets no answer

**Decision:** `varidex.rules.transcript` gives `not_clear` with the reason `both_sites_of_one_intron`. PVS1 then says
`cannot_tell`. The reason is for a deletion or a replacement that hits both sites of one intron. It comes after the two
reasons of decision 0021.

**Before:** the model read such a change as the loss of one site. It then left out an exon that the change does not touch.
Without the intron, the two exons stand side by side, and the protein can stay complete.

**How many:** the test against the expert panels has no such change with letters of one exon or none. The public ClinVar
file of 2026-12-28 has 50 pairs with a MANE Select transcript, and 41 of them had the wrong answer.

**Not chosen:** the joint of the two exons. Nobody knows if the cell reads the joint as one exon. It needs its own text of
the guideline and its own test.

**Test:** `tests/test_transcript_wide.py`, on both strands, for the first, the inner and the last intron.
