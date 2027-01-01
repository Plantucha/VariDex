# Public sources and their terms

VariDex ships no database. A person gets each file from its source, with `tools/get_db.py` or by hand, and must agree
with the terms of that source. The list is a help and no legal advice. Read the page of the source before each use.

**Two sources limit commercial use: REVEL, and the SpliceAI scores inside the gnomAD files.**

## Data
| Source | Version | Terms | Page |
|---|---|---|---|
| ClinVar | newest | no restriction by NCBI; a submitter can have rights | `https://www.ncbi.nlm.nih.gov/home/about/policies/` |
| GRCh38 reference without alternate contigs | GCA_000001405.15 | no restriction by NCBI | the same page |
| MANE | 1.5 | no restriction by NCBI | the same page |
| Ensembl genes | 116 | no restriction by Ensembl | `https://www.ensembl.org/info/about/legal/disclaimer.html` |
| gnomAD exomes, allele numbers, gene constraint | 4.1, 4.1, 4.1.1 | CC0 1.0 | `https://gnomad.broadinstitute.org/policies` |
| SpliceAI scores in gnomAD | 4.1 | **CC BY-NC 4.0, no commercial use** | the same page |
| REVEL | 1.3 | **no commercial use** by its site; ODbL by its Zenodo record | `https://sites.google.com/site/revelgenomics/` |
| AlphaMissense | 2023 | CC BY 4.0 | `https://github.com/google-deepmind/alphamissense` |
| ClinGen validity and expert panels | newest | CC0 1.0; name ClinGen and the date of access | `https://clinicalgenome.org/docs/terms-of-use/` |
| GenCC | newest | CC0 1.0; name GenCC and its sources | `https://thegencc.org/terms.html` |
| UCSC RepeatMasker table | newest | free for each use, by the page of UCSC | `https://genome.ucsc.edu/license/` |
| GIAB stratifications | 3.6 | open licence of NIST | `https://www.nist.gov/open/license` |
| Orphadata | newest | CC BY 4.0; name Orphadata Science, INSERM and the version; say what changed | `https://www.orphadata.com/legal-notice/` |

`tools/public-files.toml` holds the same terms beside each address.

## Text
| Source | Use | Terms |
|---|---|---|
| ACGS Best Practice Guidelines 2024, version 1.2 | the rules; the rules file quotes ten words or fewer from a place | copyright of its authors; the text is not here |

## Programs that VariDex starts
| Program | Version | Licence |
|---|---|---|
| fastVEP | 0.6.2 | Apache-2.0 |
| bcftools, htslib | 1.25 | MIT; a build with the GNU Scientific Library is GPL-3.0-or-later |
| DuckDB | 2.0.1 | MIT |
| Stemplat (optional, off by default) | newest | Apache-2.0 |
| PharmCAT (not built in yet) | 3.5.1 | MPL-2.0 |
