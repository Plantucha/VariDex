# 0011: The points and the class

**The rules file holds each number** with its page and a quote, another source, or the word `choice` with the reason.
The code names no limit and no sign. `tools/guideline_check.py` finds each quote on its page.

**The second rule must agree.** The guideline asks for two criteria and calls the second one "corroborating" (page 8).
So PVS1 with BP4 has 7 points and stays uncertain: BP4 speaks against PVS1.

**BA1 stands alone.** It gives benign also beside a harmful rule, and the verdict names that rule. **BS1 stands alone**
only with a source that says "dominant, high penetrance", and with no harmful rule.

**Strong against strong is uncertain,** also when the sum gives a class. **A gene with no proven link** has `no_class`.

**A harmful record of ClinVar with two stars** makes BA1 uncertain. Each other class stays. `against_clinvar` marks both.

**PM1 leaves the sum, not PM5 or PP2,** when both rest on one source. `evidence` names only the source of the claim,
never a helper table such as the transcripts. A rule that can leave does so before it removes another one.

**PM2 leaves the sum** when no other harmful rule is met, the rest is (likely) benign and PM2 makes it uncertain.
