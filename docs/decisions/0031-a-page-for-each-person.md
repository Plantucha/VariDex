# 0031 A page for each person, and no finding outside the page

**Date:** 2027-01-02

**Decision:** The tests open each view of the made-up person in the real browser. `tests/test_page_access.py` tests
four things, and `tests/test_page_secrets.py` tests a fifth one.

**The limits** come from WCAG 2.2, level AA. No limit is our own.
- Each text has a contrast of 4.5 to 1. Large text has 3 to 1 (criterion 1.4.3).
- The mark of the keyboard has a contrast of 3 to 1 with its background (criterion 1.4.11).
- Each color scheme keeps these limits, on a narrow and a wide screen and on paper. A pale opacity counts too.

**The keyboard:** The Tab key reaches each button, link and field, in the order of the page. Each one shows its mark.

**The labels:** The browser gives the name of each button, field and table that it tells a screen reader. None is
empty. The title lines of a view leave out no level. Each table has a title cell for its columns or rows.

**The paper:** No button stands on it, because nobody can press it there. The name of a change stays, as plain text.

**No finding outside the page:** A change, a gene, a position or a disease can stand in the text of the page only. The
test looks at the address, the title, the history, the cookies and the storage of the browser. It also reads each
address that the page asks for, the log of the browser and the output of the server. The name of the sample stands in
no place at all.

**What the tests found:** The paper held buttons. The tables of the About page had no title cells. Two kinds of view
left out a level of the title lines. This change repairs all three.

**Limits:** A program cannot tell if a label is a good one. No person with a screen reader tested the page yet.

**Rejected:** The package `axe-core`. It is a large program in JavaScript, and its licence MPL-2.0 is one more to
track. The browser itself gives the same facts.
