# 0034 A database lists its files

**Date:** 2027-01-02

**Decision:** Each database folder holds `FILES.json` with the name, the size and the SHA-256 of each file. Each use of a
database compares the names and the sizes. The command `check-setup --read-files` also compares each SHA-256.

**What was wrong:** A database counted as ready when its `SOURCE.json` was good. That file says how the database was
built. It does not say if a table is still there.

**Who writes the list:** The tool that builds the database writes it as its last step. A database of an older program
gets its list one time with `tools/database_folder.py`. That tool does not replace a list.

**Who reads the list:** A step records the SHA-256 of `FILES.json` as the version of a database. When a file of the
database gets new content and a new list, each step that uses it starts again.

**Limits:**
- Other content of the same size shows only with `--read-files`. Do that check after a copy or a fault of the disk.
- The first list of an older database describes the files of that day. It cannot find an older fault.
- The list finds a fault and no attack. Who can change a file can change the list too.
- A link is no file of a database. The tool refuses to list it.

**Rejected:**
- Each SHA-256 before each step. The files are large, and a run has many steps.
- The list in `SOURCE.json`. Each database has that file already, and it must not change.
