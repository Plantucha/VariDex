# 0021: A change that is too wide for the model gets no answer

**Decision:** `varidex.rules.transcript` gives `not_clear` in two cases, and PVS1 then says `cannot_tell`.
- `over_the_end_of_the_transcript`: the change takes the first or the last letter of the transcript and letters beside it.
  This is also true when it takes no coding letter, because nobody knows where the RNA then starts.
- `more_than_one_exon`: the change takes letters of two exons or more.

**Before:** the first case was `outside`, so PVS1 said "the protein is not cut". The second case gave the loss of the
first exon only. Its frame and its share of the protein were wrong, so PVS1 could give too many points or too few.

**How many:** the public ClinVar file of 2026-12-28 and the MANE Select transcripts have 809 pairs that touch two exons
or more. In 142 of them, the loss of one exon was the only answer.

**Not chosen:** the joint of the remaining exons. It needs its own text of the guideline and its own test, see option C of
the stage 7 brief.

**Test:** `tests/test_transcript_wide.py`, on both strands. The test against the expert panels ran again as a check.
