# 0026: The page counts the unread gene regions in the background

**Decision:** the first view that needs the count starts it, in a thread with its own DuckDB connection. Until it ends,
the view has a ring in its place. The browser asks for the part again, and the server answers after a second at most.

**What counts.** The coding parts of the main transcripts of each protein-coding gene. A base is not read well when a
block of another state than `read_pass` covers it. It is the same for a row of `changes` with no PASS, no genotype or no reads.
A block or a row that gives no depth counts as not read, because nothing shows that the machine read it.
A base counts one time for its chromosome, and one time for each gene that it belongs to.

**Y stands apart.** A person without Y has no reads there. The total leaves Y out. The two ends of Y that are equal to X
count on X only.

**A file with changes only** names no place that it read. Then the page says so, and gives no number.

**The likely reason** is a kind of hard region of GIAB that covers at least half of the gap. This half is a choice of
this project. Without such a region the page says "too few or unclear reads".

**Hidden results.** While the pages hide a result, no list names its gene. A fixed sentence says so each time, so it
does not tell whether that gene has a gap.

**Measured** with 77 million made-up blocks: 5 seconds and below 0.5 GB. For the 434 genes of chromosome 22, a count base
by base gave the same numbers.

**Tests:** `tests/test_page_gaps.py`.
