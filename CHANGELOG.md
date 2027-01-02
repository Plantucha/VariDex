# Changelog

Each pull request adds its line here. A line below "Removed" names each feature that goes away.

## Not released

### Added
- This changelog.
- A new check changes each changed function in small places, and a test must find each one. A weekly run takes the judge and the reader.
- New tests hold the questions about other transcripts and about other records of ClinVar.
- A check looks for known faults in each package of the lock files. Another one reviews each new package.
- A complete run has no network in one check. Each try to reach another computer is red, also a hidden one.
- `SECURITY.md` tells how to report a fault. Dependabot opens a pull request for new versions.
- Each rule group of Ruff is on. `pyproject.toml` gives the reason for each rule that stays off.
- The linter Biome reads the JavaScript, the CSS and the HTML of the page. `biome.jsonc` holds its settings.
- New checks look for faults in the workflow files, for misspelled words and for unused code. One more looks for the license line.
- A test plants a fault for each gate in a copy of the repository. The new check `gates` is red for a gate with no such test.
- The check `gates` also refuses a step of CI that stops nothing, such as one with `continue-on-error`.
- The writing rules also read each comment, docstring, error text and help text.
- They read each new commit and the text of a pull request too.
- A new commit has a line `Fleet-Session:`. The text of a pull request has it too, and it starts with `Rule 0:`.
- A test holds the number of lines that turn a rule off for one place.
- A second reader accepts one exact commit with `tools/reader_accept.py`. A timer can merge it with `tools/walk.py`.
- The tests reach each line and each branch of the program and its tools. Before, the limit was 90 %.
- The About page tells which record gives the class and the stars of the Evidence badge.
- `tools/build_package.py` builds the package. Each person gets the same bytes from the same commit.
- CI runs the tests on the oldest Python too, and a nightly run uses the newest one.
- The tests run in a new order each time and print its seed. Made-up odd input tries the reader, the judge and the settings.
- The check `tests` runs two processes side by side, because one needed almost ten minutes on GitHub.
- Tests in the browser read the keyboard, the contrast, the labels and the print view of each page.
- A test shows that no finding stands in an address, a title, a log or the storage of the browser.

### Fixed
- A database is ready only while the names and sizes of its files are as its new `FILES.json` lists them.
- `check-setup --read-files` also compares the SHA-256 of each file. Older databases need `tools/database_folder.py` one time.
- A step counts as done only while each of its files is as `step.json` lists it. The next step, the page and `explain` look too.
- A new version of the program does each step again. Start a run of an older version again, because the page refuses it.
- The tests of `tools/get_db.py` no longer need 10 GB of free room on the disk.
- The mutation check also tests a function whose last lines went away. Before, it did not see that function.
- The mutation check can test a program again when a test asks git for its last commit.
- The mutation check gives each thread a small stack. With many cores the tests filled its memory limit, also without a fault.
- A printed page has no buttons. The name of each change stays there as plain text.
- The tables of the About page name their rows for a screen reader. The title lines leave out no level.
- Ctrl+C ends the page without an error, also when it comes together with the address.
- The pages say that the program leaves out large changes. Before, they said that the file holds none.
- Two pages are right now for a count of chromosome Y only. Before, they said that the file does not name the places it read.
- Two runs of the checks for one commit no longer stop each other. A stopped check held a green pull request.
- A memory limit of a million gigabytes or more gives a clear message. A number of 400 digits stopped the program before.
- The server takes the path of a page file from a fixed table, and not from the address.
- Black has version 26.12.0. Version 26.5.1 has a known fault in its GitHub Action, which VariDex does not use.
- The gnomAD tool closes its pipe when bcftools stops early.
- The page of one change says when our rules read the ClinVar entry of the change itself. The text denied it before.
- The text about hidden results no longer says that we know a disease. It gives the same reasons for each hidden result.
- A block of the genome file that gives no depth counts as not read. Before, it counted as read without a mark. The page "Not checked" also counts a named change with no reads.
- `varidex explain` says when the file does not tell if the reader is sure of a row.
- A change that loses or writes a stop gets its kind from the length of the protein. Before, PM4 and PVS1 could give points for a protein that keeps its length.
- BP7 gives no point when letters come or go inside an exon.
- A settings file with a NUL character, a very long number or very deep lists gives a clear message. It stopped the program before.
- A genome file with an odd name or length of a contig no longer stops the program with unclear words.
- PP2 and BP1 give no point when a change replaces more than one amino acid.

### Removed
- Nothing.

## 2027-01-01

The first public version.
