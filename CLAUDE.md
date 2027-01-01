# VariDex: rules for every change

Read this file, `docs/PLAN.md` and the brief of your stage in `docs/briefs/` before the first edit.
If two texts disagree, this file is correct. If a brief is wrong, say so and wait for the repair.

## Privacy (no exception, also not for a test)
1. A genome is private. Put no data of a real person into the repository, an issue, a commit or a pull request.
   Put none into a public log or an outside service. Such data is a genotype, a variant list, a gene finding or a sample name.
2. Tests and CI use the made-up person only. A local test can also use the public reference samples (GIAB).
3. A step opens only the one genome file that the local config names. Its output on the screen is counts and timings.
4. Never look up a single position or a list of positions online. A query shows the change of a person.
   You can read whole public files, or a fixed public region list that does not depend on a person.
5. The program opens no connection to another machine. Downloads are separate scripts that a person starts.
6. Real results live in a folder with mode 700 outside the repository. Files there have mode 600.
7. Do not weaken the genome guard (`tools/genome_guard.py`) to make a commit pass.

## Scientific rules
1. A value that nobody measured is `null` with a reason. It is never 0, an empty text or a default.
2. "Not found in the database" and "the database was not read here" are two different answers.
3. Each rule answers `met`, `not_met` or `cannot_tell`, with the reason and the evidence used.
4. "ClinVar says" and "VariDex says" are two columns. One never fills the other.
5. Each value carries its source name and version.
6. Write a limit down before the test that it judges. Nobody moves a limit after a result.
7. Write no diagnosis, no "healthy" and no "all clear". A serious finding is "worth confirming in a
   clinical lab". No finding is no proof of absence.

## Code rules
- Use Python 3.13, PEP 8, Black with 88 columns, type hints everywhere and Google docstrings.
- A code file has 500 lines at most, a test file has 1,000, and a Markdown file has 200.
- Always write "development" in full in names and text.
- Never change an input file or a database file. Write a new file, and then rename it.
- Remove no feature in silence. The changelog names each removal and its reason.
- The tests reach each line and each branch, and CI measures it. A line that no test can reach needs a
  mark with its reason, and the check holds the number of such lines.
- Every test of a rule or a gate has a planted fault that turns it red.

## Work rules
- A second reader reads each stage before the next stage starts.
- Work on a branch and open a pull request. Merge only with `tools/land.py`, which needs green checks on the exact head.
- Stage files by explicit path. Use no blanket add and no force push.
- One run uses 8 GB of memory at most.
- Write each decision to `docs/decisions/NNNN-title.md` with 20 lines at most: what, why, and the rejected options.
