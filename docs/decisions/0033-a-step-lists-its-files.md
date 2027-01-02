# 0033 A step lists its files and names its program

**Date:** 2027-01-02

**Decision:** `step.json` holds the name, the size and the SHA-256 of each file of its step. It also holds one
checksum of the program. A step counts as done only when both still agree.

**What was wrong:** A finished step counted as done when its `step.json` existed. A lost or changed file gave no
message. The version number of the program stood still, so new code did not start an old step again.

**Who looks:**
- A step looks at its own files. When they changed, it runs again.
- The next step, the page and the command `explain` look at the steps that they read. They refuse a changed step, and
  they name the files.
- The step `rules` takes its chromosomes from the list of `annotate`, and not from the folders that it finds.

**The checksum of the program:** `src/varidex/program.py` reads each Python file and each TOML file of the package. It
leaves out the page, the command line and `explain`, because no file of a step comes from them. A new file counts by
itself. A test looks that no counted file imports one of those that do not count.

**An older run:** It has no list and no checksum, so it counts as not done. Start each step again.

**Limits:**
- The page looks one time, when it starts. A file that changes later is not seen.
- The list finds a fault and no attack. Who can change a file can change the list too.
- A comment in a counted file also starts each step again. That costs time, and it hides no old answer.

**Rejected:**
- Only the size of each file. It does not see a change that keeps the size.
- A version number that a person raises. A person can forget it.
- A page that shows an old run with a warning. The reader of the page can miss it.
