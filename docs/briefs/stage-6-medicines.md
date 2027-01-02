# Stage 6: medicines and genes

**Goal.** Show how known gene forms can change the effect of medicines, with PharmCAT 3.5.1 and the CPIC guidelines.
**Input:** a genome file of the form of stage 1, with reference blocks. **Tool:** PharmCAT (MPL-2.0), run as a separate program.

## The main trap
PharmCAT needs a row for each position that defines a gene form. A position that is absent from the VCF counts as
"not known", not as "normal". A file of this form has blocks for unchanged DNA. So:

1. Take PharmCAT's own position list (`pharmcat_positions.vcf.gz`) from the preprocessor package.
2. For each position: a carried change gives its genotype; a `read_pass` block gives "reference, two copies"; all else
   stays absent, and the page names it.
3. Never write "reference" for a position with the state `read_fail` or `not_read`.
4. Run PharmCAT's preprocessor for the left-alignment, then the matcher, the phenotyper and the reporter.
5. Read PharmCAT's JSON into `medicine_genes` and `medicine_advice`. Keep its version and the guideline version.

## CYP2D6
PharmCAT's authors do not recommend calling CYP2D6 from a VCF. The gene has copies, and other genes
look like it. This file cannot show that. The page says: "CYP2D6 was not judged. It matters for many medicines. A laboratory test can answer it."

No guess, no partial result. The same line names each gene that the file cannot decide.

## Limits of the file
- The file does not tell which changes lie on the same copy of a gene. If two answers are possible, show both.
- HLA genes: not judged from this file.
- Warfarin and other dose tables need age, weight and other medicines. Show the gene facts, compute no dose.

## Page
| Part | Content |
|---|---|
| By medicine | name, gene, what the guideline says in one plain sentence, strength of the guideline, link text |
| By gene | form found, positions read and not read, badge "file" |
| Not judged | the genes above with the reason |

The first line of the page, always visible: "Do not stop or change a medicine because of this page. Talk with the
doctor or the pharmacist first." The evidence badge comes from the CPIC level (A, B, C, D) and from nothing else.

## Tests
- PharmCAT's own public test cases, and the public reference samples with known gene forms (GeT-RM), when a public VCF
  with reference blocks exists. Write down the names of the samples. Limit, set before the run: each gene form equal to
  the published one, except for listed cases that PharmCAT itself documents.
- Made-up person: a position with no data must give "not known". Plant the fault "no row means normal". It turns red.
- A block that ends one base before the position. A change next to the position. Two possible answers.

## Ready when
- [ ] Public cases agree, second reader ACCEPT.
- [ ] One run on a public sample, checked by hand.
- [ ] The record of the run has its time and its memory. PharmCAT runs with a Java memory limit of 2 GB.

## Do not
Call CYP2D6. Name a dose. Write advice text of our own; show the sentence of the guideline with its source.
