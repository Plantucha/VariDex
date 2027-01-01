# Stage 3: rules

**Goal.** Judge each carried change by ACGS 2024 v1.2, show each step, and never hide what one genome cannot tell.
**Input:** the tables of stages 1 and 2. **Output:** `criteria` (one row per change and rule) and `verdicts`.

**Read first:** the text of the ACGS 2024 guideline, version 1.2. Table 2 is the source for each rule. If this
brief and the guideline disagree, stop and ask.

## The rules file `rules/acgs-2024-v1.2.toml`
Each limit, point and version lives here, with the page of the guideline. No limit stands in the code. Each verdict
stores the version and the checksum of the file.

Points: very strong 8, strong 4, moderate 2, supporting 1. Benign strong -4, moderate -2, supporting -1.
Classes: pathogenic >= 10; likely pathogenic 6 to 9; uncertain 0 to 5; likely benign -1 to -5; benign <= -6.
A class other than "uncertain" needs two rules, except BA1 alone, and BS1 at strong for a highly penetrant dominant
disorder.

## What one genome can answer
| Group | Rules |
|---|---|
| Computed | PVS1, PS1, PM1 (limited), PM2, PM4, PM5, PP2, PP3, BA1, BS1, BS2, BP1, BP3, BP4, BP7 |
| Always `cannot_tell`, with the reason | PS2, PS3, PS4, PM3, PM6, PP1, PP4, BS3, BS4, BP2, BP5 |
| Not used | PP5, BP6 |

The page shows the second group too: "these need family data, a laboratory test or a doctor".

## Traps, one test for each
- **PVS1:** the decision tree, not a fixed 8 points. Loss of function must be a known mechanism of the gene, and the
  gene-disease link at least moderate. Nonsense-mediated decay does not act in the last exon or in the last 50 bases of
  the exon before it. Never together with PM1, PM4, PP2 or PP3.
- **PS1, PM5:** the other change must be (likely) pathogenic in ClinVar with at least 2 stars. Never count the tested
  change itself. PS1 drops to moderate when the other change is only "likely". PM5 needs a similar or greater predicted
  effect (REVEL).
- **PM1:** only from a list of hot spots with a source. No list for the gene: `cannot_tell`. Never the same evidence as
  PM5 or PP2.
- **PM2:** moderate in ACGS. It needs the inheritance of the gene. Only `absent_and_read` or a low `found` value count.
  Not for larger or complex insertions and deletions, not in repeats, not where coverage is low.
- **PP3, BP4:** one tool, supporting only. REVEL >= 0.7 or < 0.4. SpliceAI > 0.2 or < 0.1. An absent score gives
  `cannot_tell`.
- **BP7:** synonymous, or intronic at +7 or -21 and beyond, with BP4 met and PhyloP below 0.1.
- **BA1:** 5 %, on the largest ancestry group with enough people. ClinGen keeps a list of exceptions. Use it.
- **BS1, BS2:** need inheritance and a disease frequency. No such number: `cannot_tell`, never a default.
- **Frequency:** a gnomAD site that failed gnomAD's own filter supports no rule.
- **A gene with no known disease** gets no class. The verdict is "gene without a proven disease link".
- **The final class comes last,** after each rule has answered. A test counts the rules in the sum.
- **A conflict is shown.** BA1 together with a ClinVar "pathogenic" of 2 stars or more is a conflict, not "benign".
- Two strong points in opposite directions: "uncertain, conflicting evidence", with both lists.

## Layers
1. `varidex.rules.criteria`: one small pure function for each rule. Input: one record. Output: state, strength, reason,
   evidence (source, version, value).
2. `varidex.rules.combine`: points, exclusions, class.
3. `varidex.rules.gene_overrides`: ClinGen gene rules, one file for each gene, later. In this stage only the mechanism
   and a test gene. A gene that has ClinGen rules which we do not have yet carries the note "special rules exist".
4. Second opinion: fastVEP's class beside ours. A difference of two classes or more goes to a list.

## Tests
- Old faults that must never return: a genotype that no rule reads; a final class too early; BA1
  alone read as "uncertain"; a score used as a laboratory result; "no frequency" read as "rare"; a frequency taken from
  another changed form at the same position.
- Each rule: one case met, one not met, one `cannot_tell`, one at the exact limit.
- **Expert-panel test,** outside CI, public data: ClinVar changes "reviewed by expert panel". Remove the record of the
  tested change from the evidence first, and prove the removal with a plant.

  | Limit, set on 2027-01-01 before any run | Value |
  |---|---|
  | changes tested | at least 5,000 |
  | opposite verdicts (ours harmful, panel harmless, or the reverse) | at most 0.1 % |
  | each opposite verdict | read and explained by a person |

  Report also the share of "uncertain" for each class. It has no limit. It will be high, because the panels also used
  family and laboratory data.

## Ready when
- [ ] All tests green, the second reader recomputed 30 verdicts by hand from the guideline, ACCEPT.
- [ ] The expert-panel test meets the limits. If it fails: repair the fault, write down what changed, and say that the
      next run is a second look at the same set.
- [ ] `varidex explain <chrom-pos-ref-alt>` prints each rule with its reason for one change, from local data only.

## Do not
Copy a class from ClinVar or fastVEP into our verdict. Tune a limit to win a test. Write a number without its page.
