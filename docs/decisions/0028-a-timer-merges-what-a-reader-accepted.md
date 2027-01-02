# 0028 A timer merges what a reader accepted

**Date:** 2027-01-01

**Decision:** A second reader runs `tools/reader_accept.py NUMBER COMMIT` after the read. It writes the status
`reader-accept` on that exact commit. A timer starts `tools/walk.py`, which takes the oldest pull request with this
status and green checks. Only `tools/land.py` merges, as before. Its option `--head` holds the commit that was read.

**What it never takes:** a draft, a branch of another repository, a pull request of a program, and one with the label
`do-not-merge`.

**A new commit has no status.** Only a join with `main` keeps the ACCEPT. The tool goes back through the joins to the
accepted commit. It compares what the pull request changed then with what it changes now: each file, its mode and its
hash before and after. Of `CHANGELOG.md` it compares the new and the old lines only. Any other byte needs a new read.

**Another target:** The ACCEPT names the base that the reader saw. When a person changes the target by hand, the base
is another one. So the same comparison decides, also for the same commit.

**A stack:** GitHub squashes the parent, so the child holds commits that `main` does not know. The tool finds the merge
commit with the same files. It joins that one first and keeps the files of the branch. It never forces a push.

**Limits:**
- A status proves no name. Each account with the right to write can set it.
- When two pull requests change one file, the second one needs a new read after the join. That is so for two
  separate places in the file too.
- The tool runs the code of an accepted commit, because `rig_check.py` is a part of it.
- The timer sets the limit of memory. The tool itself only refuses to start with less than 12 GB free.

**The timer** needs a clone that no person works in, with the hooks on. The program runs from another clone at `main`:

```ini
[Service]
Type=oneshot
MemoryMax=8G
MemorySwapMax=0
ExecStartPre=git -C CODE pull --quiet --ff-only
ExecStart=PYTHON CODE/tools/walk.py --clone DIR --state DIR --config FILE --public DIR --tell COMMAND
```

**Two runs for one commit:** GitHub stopped one of them, and `land.py` refuses a stopped check. Now each run ends.

**Rejected:** The merge button that waits for checks. It knows nothing of the guard, the author address or the
full-size tests.
