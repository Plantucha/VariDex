# 0024: The page is a local server that makes its HTML in Python

**Decision:** `varidex page` listens on `127.0.0.1` only. Python makes each part of a page, and `page.js` only puts it in
its place. No framework, and nothing from outside.

**A key for each start.** Another program of this computer, or a page of another site, can call a local port. So each
answer with data needs a key. The key is new at each start and stands behind `#` in the printed address. A browser
sends no such part to a server. The script then clears the address.

**The state is no address.** A gene or a filter goes in the body of the request. The address is always `/`, and the
history of the browser holds only a number.

**Strict rules for the browser.** The content policy allows no style and no script inside the HTML, and no connection to
another place. The server writes no log, and an error names only its kind.

**Each text stands in one of the files `*texts.toml` of the page,** and the check `words` reads each of them. A test refuses a text in the code.

**Not chosen:** a file for each page. It puts results in a file that a person can send by mistake.

**Tests:** `tests/test_page_server.py` and `tests/test_page.py`.
