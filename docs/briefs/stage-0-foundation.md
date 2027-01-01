# Stage 0: foundation

**Goal.** A project in which a mistake is hard: the genome cannot get in, and no change merges without checks.
**Reads:** nothing real. **Size:** small; no feature code.

## Build
1. **Package.** `pyproject.toml`, `src/varidex/`, `tests/`, `tools/`. Command `varidex` with subcommands
   `read`, `annotate`, `rules`, `page`, `run`, `check-setup`. Each prints "not built yet" and exits 2 for now.
2. **Config.** One TOML file outside the repository, path from `--config` or `VARIDEX_CONFIG`. Keys: genome file,
   results folder, database folder, tool paths, memory limit, workers. An unknown key is an error.
   `config.example.toml` has made-up paths.
3. **Run folder.** `<results>/<run-id>/<step>/chrom=<c>/part.parquet`, plus `step.json` with input checksums, tool
   and database versions, rules version, row counts, seconds, peak memory. Write to a temporary name, then rename.
   Refuse a results folder inside a git working tree, or with a mode wider than 700.
4. **Genome guard** `tools/genome_guard.py`. It runs as a pre-commit hook and in CI over every file of the commit,
   and in CI over the whole history. It refuses:
   - names: `*.vcf*`, `*.bcf`, `*.bam`, `*.cram`, `*.fastq*`, `*.fq*`, `*.parquet`, `*.duckdb`, `*.zip`, `*.tar*`,
     `*.gz`, `*.pdf`, and each file above 1 MB;
   - content: a VCF header; more than 20 lines with an rsID and a genotype; more than 20 lines of chromosome,
     position and two alleles; chip export headers;
   - home paths, e-mail addresses, and the terms of a local private list (`VARIDEX_PRIVATE_TERMS`, a path; CI
     skips this part and says so).

   Code makes the test inputs during the test. No folder and no mark in a file is an exception.
5. **Made-up person** `tools/make_person.py --seed N --out DIR`. It writes a small reference (three short contigs
   named like real ones), a gene file, a genome VCF in the same form as the real one, and small databases.
   Put in on purpose: single letters, insertions, deletions, two changed forms in one row, a deletion in a repeat
   that is not left-aligned, FAIL rows, depth below 10, quality below 20, `./.`, haploid calls on X, reference
   blocks, a gap with no data, two changes next to each other, a contig without annotation. `truth.json` lists the
   right answer for each.
6. **Merge tool** `tools/land.py <PR>`. It reads the check results of the exact head commit. It refuses when one is
   absent, pending, skipped or red. Then it merges by squash. It works with no branch rule on the side of
   GitHub, so this tool is the gate.
7. **Workers** `varidex.workers.plan()`: the smallest of free cores (cores minus load) divided by the threads of one
   job, free memory minus 6 GB divided by the need of one job, and the config limits; at least 1. One job is one
   chromosome, largest first. It prints its reason.

## CI (one job, target below 5 minutes, so that a fault shows soon)
Order: genome guard; Black; Ruff; mypy strict; file length limits; tests with branch coverage 90 %; the complete
run on the made-up person, twice, with equal output bytes.
- One workflow, one job, `permissions: contents: read`, no secret. A new push stops the old run.
- Pin actions by commit hash, Python packages by a lock file with hashes, and fastVEP by SHA-256.
- A step that examined nothing fails. Print the number of tests and of files read.

On a computer with the full databases, not in CI: `tools/rig_check.py` runs the full-size tests on public data and writes one result file
with the commit hash. `tools/land.py` asks for it when a stage changes reader, annotation or rules code.

## Ready when
- [ ] A planted VCF, a planted zip and a planted genotype table are each refused, by the hook and by CI. A test in
      CI plants them in a repository of its own and runs the real hook and the guard commands of the workflow.
- [ ] A planted fault in each other check turns CI red. List the run links.
- [ ] `land.py` refuses a check that is red, skipped or absent, one that still runs and one of an old head.
- [ ] The same seed gives the same made-up person byte for byte, and `truth.json` covers each case above.
- [ ] `varidex check-setup` names each tool and database as ready, absent or wrong version. It exits 1 if one
      is not ready.

Plants for the guard stay in the test. Nobody pushes one, also not a made-up one, and nobody uses `--no-verify`.

## Do not
Read a real genome. Copy old code. Add a web framework, a queue bot or a second workflow.
