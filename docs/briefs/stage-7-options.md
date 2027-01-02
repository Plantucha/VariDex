# Stage 7: options after the first version

Nothing here starts alone. Each option that somebody picks becomes its own brief, with its limits before the code.

| # | Option | Gives | Costs and risks |
|---|---|---|---|
| A | ClinGen gene rules | better verdicts for genes with their own rules | one rules file per gene; start with the genes of the ACMG SF list |
| B | Two changes in one codon | the right protein when two changes touch | small; the reads are needed for proof |
| C | Large deletions and duplications | changes that the small-change file cannot hold | own point system; the file has few facts on quality |
| D | Chip files (GRCh37) | old chip exports in the same page | lift over; strand faults; no data between the chip positions |
| E | Mitochondrial DNA | its own rules and mixed copies | own guideline; mixed copies need the reads |
| F | Non-coding DNA | frequency for the other 98 % of the genome | gnomAD genomes are 563 GB to read; few rules exist |
| G | New calling from the raw reads | a second opinion on each change; phasing; CYP2D6 with its own tool | days of computing; see below |
| H | New ClinVar each month | tells the person when a verdict changed | a scheduled whole-file download and a "what changed" page |
| I | Search in guideline and gene texts | questions in plain words, answers with the source | public texts only; never a genotype in the index |
| K | Results of laboratory tests (PS3, BS3) | two rules that today always say `cannot_tell` | public collections exist; read the licence and the limits for each gene first |
| L | One page for each gene | the findings of the gene, its stretches with no data and its diseases on one page; today they are on different pages | a new view; no new data and no new rule |
| M | One file for other programs | the findings as JSON, with each rule, its points, the sources and the versions; today only a table of changes goes into a CSV file | the file holds private results, so it stays in the private results folder |
| J | Public version | others can use the program | licence check of each source, privacy check of the history |

**Recommended order:** H, A, K, B, then G.

## Notes for G
- DeepVariant on a GPU needs an NVIDIA card. It also runs on the CPU.
- Test first on the public sample HG002 at the same read depth, and compare with its benchmark. Only then decide
  whether new calling beats the calls in the file.
- CYP2D6 needs the aligned reads and its own caller. Check the licence first.
- The alignment needs at least as much space as the reads. Results stay outside each git folder.

## Notes for I
- The index has a collection of its own, apart from each other text on the computer.
- An answer shows the sentence of the source. A language model never decides a class.

## Notes for C
- Three kinds of deletion get no points now, and PVS1 says "cannot tell" (decisions 0021 and 0023). One goes over an end
  of the transcript. One touches two exons or more. One hits both sites of one intron.
- Points for them need a text of the guideline, a test and a second reading.

## Notes for K
- A prediction is not a laboratory test. AlphaMissense and other scores belong to PP3, never to PS3 or BS3.

## Notes for J
- SpliceAI scores and REVEL have limits on commercial use. A public version ships no database, only build scripts.
- The guard runs over the full history again, and a second person reads the list of all files.
