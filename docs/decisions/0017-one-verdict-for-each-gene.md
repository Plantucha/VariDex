# 0017: One verdict for each change and gene

**Which changes get a class:** a change inside the main transcript of a gene whose link with a disease is moderate,
strong or definitive. A change in two such genes has two verdicts. Each other change has one verdict `no_class` and no
rows in `criteria`: `outside_each_gene`, `gene_without_a_proven_disease_link`, `outside_the_main_transcript`, or
`mitochondrion_has_its_own_rules`.

**Main transcript:** MANE Select and MANE Plus Clinical. In both, the stronger effect counts, and MANE Select when they
are equal: an exon that only Plus Clinical has is no intron (`DST`). The canonical one
counts only for a gene with no MANE Select (own choice).

**Counts from ClinVar** leave the tested change out first. Two stars, and our own model decides the kind of each record.
Null, missense and all: `Pathogenic` only. Before the next start, and in the lost exon: "likely" too. A null change
counts when its RNA decays. Amino acid 1 does not count before the next start, because PS1 reads its records.
- **PhyloP of several letters:** BP7 and BP1 read the highest value, PM4 the mean. One letter with no value gives none.
- **X chromosome:** `ac_xy` counts people only outside the shared ends. Inside them it counts 0 people with one copy.

**The verdict shows** the genotype, each proven disease, our REVEL and the largest one, the class of fastVEP, and the
note "special rules exist" for a gene with a record in the Evidence Repository. No class comes from ClinVar or fastVEP.
**A record that our model reads as `not_clear`** supports no rule (1,309 of 105,938, ClinVar 2026-12-28).
