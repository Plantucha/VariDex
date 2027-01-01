# 0027 A real browser in the tests

**Date:** 2027-01-01

**Decision:** The tests open the page in the installed Chrome. `tests/browser.py` sends it orders through two pipes.
`VARIDEX_CHROME` names the program. Its absence is an error and not a skip.

**Why:** A test without a browser did not see a real fault. The button that saves a table had the same mark as a part
that comes later. So the page replaced the button by an error message.

**What the tests look at:** each view at three widths, light and dark. They also look at the printed sheet, the key in
the address and the answers that come late. They count each address that the page asks for.

**Rejected:** A package that drives a browser. It adds a large dependency for about ten orders. A port for the orders is
no choice either, because another account on the computer can reach it.
