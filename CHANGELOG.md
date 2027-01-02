# Changelog

Each pull request adds its line here. A line below "Removed" names each feature that goes away.

## Not released

### Added
- This changelog.
- The tests reach each line and each branch of the program and its tools. Before, the limit was 90 %.
- The About page tells which record gives the class and the stars of the Evidence badge.

### Fixed
- A memory limit of a million gigabytes or more gives a clear message. A number of 400 digits stopped the program before.
- The server takes the path of a page file from a fixed table, and not from the address.
- Black has version 26.10.1. Version 26.5.1 has a known fault in its GitHub Action, which VariDex does not use.
- The gnomAD tool closes its pipe when bcftools stops early.
- The page of one change says when our rules read the ClinVar entry of the change itself. The text denied it before.
- The text about hidden results no longer says that we know a disease. It gives the same reasons for each hidden result.
- A block of the genome file that gives no depth counts as not read. Before, it counted as read without a mark. The page "Not checked" also counts a named change with no reads.
- `varidex explain` says when the file does not tell if the reader is sure of a row.

### Removed
- Nothing.

## 2027-01-01

The first public version.
