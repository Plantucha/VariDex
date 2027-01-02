# 0002: the genome guard reads rows and names no content

**What.** The guard reads what git holds and not the files on the disk: the index, a commit, or the whole
history with each commit text, author and committer. A finding names the rule and the path, never the text that
it found. Exit code 1 means refused, 2 means that it could not look. Three hooks use it: `pre-commit`,
`commit-msg` and `pre-push`. The last one stops a commit that was made with `--no-verify`.

The path of the private list comes from `VARIDEX_PRIVATE_TERMS`, or else from the git setting
`varidex.privateTerms`. A path that is set and not readable stops the guard. Without a path, as in CI, it says
that the list was not checked.

**Why.** A file can change between `git add` and the commit. A CI log leaves the computer, so a guard that prints
what it found would publish it. The history counts because a removed file is still in the repository.

**Rows.** The rules count in the whole text and not by line, so one line with a complete table counts in full.

**Limits.** 20 rows or fewer in one file pass, so a table that is split over many files passes too. An encoded
table passes, for example base64. A person who wants to go around the guard can do so. It stops mistakes.

**Paths and numbers.** A path below `srv`, `mnt` or `media` names a folder of one computer. A number of a private board
helps no reader. The guard refuses both, in files and in commit texts.

**Files for content outside of git (added 2027-01-02).** A file of Git LFS holds only the address of its content, and
the content goes out with a push. The guard refuses such a file under each name, and a `filter` in `.gitattributes`.

**Rejected.** A folder for made-up data, or a mark that turns rules off: one line of text would open the gate.
