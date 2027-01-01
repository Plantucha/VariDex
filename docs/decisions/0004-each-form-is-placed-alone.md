# 0004: each changed form is placed alone, and no genotype takes part

**What.** The brief names `bcftools norm -m -any`. The reader splits a row itself and gives `bcftools norm` each
form as a row of its own, with the number of its source row in the ID and without a genotype. State, copies and
zygosity come from the genotype of the file. `zygosity_reason` says why a carried form has no zygosity.

**Why.** The split of bcftools rewrites the genotype of a row with two forms. It cannot change what it does not get.
`rig_check.py` runs plain `bcftools norm -m -any` beside it on two public samples: places and copies must be equal.

**Rejected.** To split with bcftools and repair the genotype after it: the way back to the form is then a guess.
