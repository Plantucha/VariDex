# 0030 Made-up input, and the tests in a new order each time

**Date:** 2027-01-02

**Decision:** Hypothesis makes odd input for three parts of the program. `tests/hostile.py` holds the seed.

| Part | What must be true for each input |
|---|---|
| The reader | It gives a named error, or the table holds the same sequence as the file. |
| The judge | Both strands give one answer. The points of a class are the sum of its rules, in each order. |
| The settings | It gives a named error, or each value has the right form. |

**No error repeats the input.** A test looks for the made-up name and for a genotype in each error text.

**One seed for a run:** It chooses the order of the tests and the made-up input. The last lines of a run print it.
`VARIDEX_TEST_ORDER` gives the same run again. `VARIDEX_TEST_TIMES` makes more input, for a long run.
The mutation check uses the word `fixed` as its seed. It does not look for the shortest input that fails.

**An input that broke the program becomes a fixed test.** So the test run keeps no file with old failures.

**The mutation check uses one fixed seed.** Each small change of the program then gets the same tests.

**Two packages, for tests only:** Hypothesis has the license MPL-2.0, and its helper Sorted Containers has Apache-2.0.
We do not change them and do not give them on. The program itself still needs DuckDB only.

**What it does not show:** A green run tried some hundred inputs, and not each possible one.
