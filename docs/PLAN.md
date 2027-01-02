# Plan

Scope: one person's whole genome, GRCh38, on one computer.

## Flow
`1 read -> 2 annotate -> 3 filter and rules -> 4 page`, then `6 medicines`, `7 options`. No stage has the number 5.

Each step writes Parquet files per chromosome into a run folder. A step is done when its `step.json` exists
and each file is still as that file lists it.
When a check of counts stops a step, the screen names the check, and `<step>.faults.json` of the run has the numbers.
A run that stops goes on from the last finished step. A changed input, tool or rules file makes it run again.

## Decisions
| Topic | Decision | Reason |
|---|---|---|
| Language | Python 3.13 and DuckDB | small code, fast tables, low memory |
| Annotation | fastVEP 0.6.2 (Apache-2.0, Rust) | made for speed on a CPU, public sources |
| Genome | GRCh38 only | chip files (GRCh37) come later, lifted over |
| Rules | ACGS 2024 v1.2, own engine, versioned file | it gives points and levels for each rule; ClinGen gene rules win for their gene |
| fastVEP's own class | second opinion, never our answer | a difference is a finding to read |
| Frequencies | gnomAD v4.1 exomes, complete files | see below |
| PP5 and BP6 | not used | deleted in ACGS 2024 |
| Output | a page on the same computer | no result leaves the computer |
| Badges | two: strength of evidence; how well the file shows the change | these are two different questions |

**Why exomes and not the joint gnomAD set.** The joint set needs at least 419 GB for the gene regions
(computed from its index files). The complete exome files are 198 GB. Only the exome and the genome files
carry `spliceai_ds_max` and `phylop`. Frequencies for non-coding DNA belong to stage 7.

## Stages
| # | Brief | Ends when |
|---|---|---|
| 0 | `briefs/stage-0-foundation.md` | guard, CI and the made-up person work |
| 1 | `briefs/stage-1-reader.md` | each input row has its place |
| 2 | `briefs/stage-2-annotation.md` | each change has a row and each source answers |
| 3 | `briefs/stage-3-rules.md` | rule tests and the expert-panel test pass |
| 4 | `briefs/stage-4-page.md` | the page shows the made-up person correctly |
| 6 | `briefs/stage-6-medicines.md` | PharmCAT's public test cases agree |
| 7 | `briefs/stage-7-options.md` | an option has its own brief |

No pass, no next stage. The second reader writes ACCEPT or FIX with the commit hash.
