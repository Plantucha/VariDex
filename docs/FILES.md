# Tools, public files and databases

`$PUB` is your folder of public files, and `$DB` your folder of databases. Both are read-only for a run. The config names
`$DB`. `$PUB/SHA256SUMS` holds the checksum of each file. `docs/SOURCES.md` has the terms of each source.

## Tools
| Tool | Version |
|---|---|
| Python | 3.13 |
| DuckDB | 2.0.1 |
| bcftools, htslib | 1.25 |
| fastVEP | 0.6.2 |
| PharmCAT | 3.5.1 |

Stemplat is optional. It writes a time stamp for a download or a run, see `docs/decisions/0022`.

`tools/get_bcftools.sh` and `tools/get_fastvep.sh` get the two programs with a pinned checksum.
`tools/get_biome.sh` gets Biome 2.6.12, the linter of the page. Only the checks use it.

## Public files below `$PUB`
| Folder | Content |
|---|---|
| `reference/` | GRCh38 without alternate contigs, `.fna.gz`, `.fai` |
| `genes/` | Ensembl 116 GFF3, MANE v1.5 GFF |
| `clinvar/` | ClinVar VCF and `variant_summary` |
| `gnomad-exomes-4.1/`, `gnomad-exomes-4.1-an/` | complete exome files, chr1-22, X, Y; allele numbers for all sites |
| `constraint/` | gnomAD gene constraint 4.1.1 and 4.1 |
| `revel/`, `alphamissense/` | missense scores |
| `clingen/`, `gencc/` | gene-disease validity; verdicts of the ClinGen expert panels with their codes |
| `repeats/` | UCSC RepeatMasker table |
| `orphadata/` | ages at which a disease begins, and its inheritance |
| `giab/` | GIAB stratifications v3.6 and the HG002 benchmarks v5.0q and v4.2.1 |

`tools/get_db.py` gets the public files of a source. `tools/public-files.toml` has the address, the licence and the
checksum of each one. It makes `<day>/<source>/`, with a `SHA256SUMS` of its own.

## Databases that we build
`$DB/<source>-<version>/`. Each folder has `SOURCE.json`: input file, checksum, command, tool version, rows.
`FILES.json` beside it lists each file with its size and its SHA-256.
The program refuses a database with no rows, with no `SOURCE.json`, or with other files than the list names.
Tools that build them from `$PUB`: `build_db.py` (`reference-grch38`, `giab-stratifications`), `gnomad_db.py`
(`gnomad-exomes`, one chromosome at a time) and `annotation_db.py` (all other sources of stages 2 and 4).

`page_tables.py` has the three that only the page reads: `orphanet`, `gencc-orphanet`, `clinvar-submissions`.
`genes-ensembl` holds `transcripts.parquet` (names, marks) and `exons.parquet` (exons, coding part).
`clinvar_protein.py` makes `clinvar-protein` from three finished databases: ClinVar, genes and reference.

No database file goes into the repository.

## The guideline
The text of ACGS 2024 v1.2 is not ours, so it is not in the repository. Get it from the ACGS.
`tools/panel_check.py` compares our verdicts with the expert panels of ClinVar (decision 0018).
`tools/guideline_check.py <text>` looks for each quote of `src/varidex/rules/acgs-2024-v1.2.toml` on its page.

## The checks
`tools/words.py` holds the writing rules that the check `words` uses.
`tools/workflow_steps.py` reads the commands of the workflows for the check `gates`.
`tools/known-names.toml` gives a reason for each name that no code uses. `typos.toml` holds the short forms.

Vulture compares names over all files. So it does not see a function that only its own test uses, or one with a common name.
Each tool gets its settings by name, so a second settings file changes nothing. `tests/test_gates.py` proves it.
