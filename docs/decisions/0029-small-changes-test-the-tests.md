# 0029 Small changes of the program test the tests

**Date:** 2027-01-01

**Decision:** `tools/mutation.py` changes the program in one small place and runs the tests. A test must fail. When
no test fails, the check is red. This is so for the SQL texts and for the constants too, because many rules of the
judge and of the reader are SQL.

**Two runs:**
- `changed` runs for each pull request. It takes each function, constant and SQL text that the pull request changes.
- `all` runs each week. It takes all of the judge and of the reader.

**The list:** `tests/mutation-list.toml` names each change that no test finds, with the reason. There are two good
reasons. The program does the same with the change, or the change costs only time or memory. The weekly run tests each
entry again. It is red when a test finds the change now, or when the program has no such place any more.

**It is never green without a look:**
- It first changes `quality.py` in a known way, and a test must find this change. It does the same with no change, and
  each test must pass. It does both again at the end.
- A change that it had no time to test makes it red. So does a test file that fails before a change.
- A change that makes the tests too slow counts as found, and the output counts it apart.

**Which tests run:** It first runs each test file once and keeps the lines that it reached. A change needs only the
files that reached its function. A constant needs the files that reached a function with its name.

**Why an own tool:** mutmut and cosmic-ray do not change SQL. They also bring many more packages with them. This tool
needs no new package.

**Limits:**
- It changes no TOML file. The rules have their own tests with planted faults.
- It changes no sentence, no help text and no style of the page.
- It tests one change at a time.
- The run of a pull request sees no test that became weaker while the program stayed the same. The weekly run sees it
  for the judge and for the reader.
