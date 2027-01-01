# 0016: Other harmful changes at one amino acid

**The tested change never counts for itself.** PS1 and PM5 drop a record with the same letters, and each record number
that ClinVar has for the tested change.

**Which records count:** two stars, each class is `Pathogenic` or `Likely_pathogenic`, and our own model says that the
record changes one amino acid. A record with both words is the lower level: laboratories do not agree on it.
So is each "likely" one for PM5, because ClinVar does not tell us the number of cases. A record whose SpliceAI is above
0.2 does not count: its harm can come from the cut of the RNA. The evidence shows an absent SpliceAI.

**The tested change:** with a SpliceAI above 0.2, PS1 and PM5 are `not_met`. For PM5 this is our own choice:
page 13 does not ask for it. For a lost start, only a substitution counts on both sides (page 10).

**PM5** needs a REVEL as high as that of the other change. With no score, or in `PKD1` and `DSG2`, it is `cannot_tell`.

**PM1** is always `cannot_tell` for another amino acid or another length: no source of ours lists the hot spots.

**Not built:** PS1 for the letters beside a splice site (page 10, Walker 2023), and PM5 for a change of length over a
known place (page 13). Our list holds harmful records only, so `not_checked` names the harmless ones.
