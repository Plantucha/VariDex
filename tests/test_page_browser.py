# SPDX-License-Identifier: Apache-2.0
"""The page in a real browser: the fit on a screen, the key, and late answers."""

import base64
import threading
from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from browser import Browser, faults

from varidex import config
from varidex.page import book as page_book
from varidex.page import server, texts, views
from varidex.run_folder import RunFolder

TEXTS = texts.load()
# Each step presses one button. The last one hides the results again.
STEPS = [f"#menu [data-view={name}]" for name in views.MENU] + [
    "#menu [data-view=start]",
    "#view [data-view=one]",
    "#menu [data-view=serious]",
    "#view .sw",
    "#view [data-hidden=show]",
    "#menu [data-view=serious]",
    "#view .sw",
]
WIDTHS = (400, 1280, 1920)
DONE = "!!document.body && !document.body.classList.contains('waits')"
PRINTS = "document.querySelector('#print-button')?.disabled === false"
FILLED = f"{DONE} && !document.querySelector('[data-later]')"
# A word that is wider than its place, and two buttons that touch each other.
WIDER = """[...document.querySelectorAll('.b, td, .card, h1, .btn')]
    .filter((one) => one.scrollWidth > one.clientWidth + 1).length"""
TOUCH = """(() => {
  const all = [...document.querySelectorAll('button, .btn')]
    .map((one) => one.getBoundingClientRect()).filter((one) => one.width);
  return all.some((a, x) => all.slice(x + 1).some((b) =>
    a.left <= b.right && b.left <= a.right && a.top <= b.bottom && b.top <= a.bottom));
})()"""


@contextmanager
def serving(made: server.PageServer) -> Iterator[server.PageServer]:
    """Run a server while a test looks at its page."""
    thread = threading.Thread(target=made.serve_forever, args=(0.01,))
    thread.start()
    try:
        yield made
    finally:
        made.shutdown()
        thread.join()
        made.server_close()


@pytest.fixture(scope="module")
def page(whole_rig: config.Config, done: RunFolder) -> Iterator[server.PageServer]:
    """Serve the whole page of the made-up person."""
    book = page_book.load(whole_rig, done.folder.name, TEXTS)
    shell = views.shell(done.folder.name, TEXTS)
    with serving(server.PageServer(views.Views(book), shell, TEXTS)) as made:
        yield made


class Slow:
    """Made-up views. The view `slow` and each part wait until the test lets them go."""

    def __init__(self) -> None:
        """Keep each question."""
        self.go, self.end = threading.Event(), threading.Event()
        self.asked: list[server.State] = []

    def __call__(self, state: server.State) -> dict[str, object]:
        """Give a view with its name as the title."""
        name = state.get("view")
        self.asked.append(state)
        if name == "broken":
            raise server.UnknownViewError
        if name in ("slow", "part"):
            assert self.go.wait(20)
        if "last" in (name, state.get("part")):
            assert self.end.wait(20)
        if name == "part":
            if state.get("part") == "bad":
                raise server.UnknownViewError
            return {"main": "<p id='late'>late</p>"}
        menu = "".join(
            f"<button data-view='{one}'>{one}</button>"
            for one in ("slow", "last", "quick", "broken", "parts", "bad", "sheet")
        )
        later = {"parts": "one", "bad": "bad", "sheet": "last"}.get(str(name))
        part = f"<p data-later='{later}'>ring</p>" if later else ""
        form = (
            "<form data-ask='quick'><input name='gene' value='MADEUP1'>"
            "<input name='empty'><button id='ask'>x</button></form>"
            "<button id='save' data-view='quick' data-save='csv'>save</button>"
            "<button id='show' data-view='quick' data-hidden='show'>show</button>"
            "<button id='print-button' disabled>print</button>"
        )
        return {"title": name, "menu": menu, "main": f"<h1>{name}</h1>{part}{form}"}


@pytest.fixture
def slow(
    done: RunFolder, whole_rig: config.Config, chrome: Browser
) -> Iterator[tuple[Slow, server.PageServer]]:
    """Open a page whose answers the test holds back."""
    answer = Slow()
    shell = views.shell(done.folder.name, TEXTS)
    chrome.look(1280, "light")
    with serving(server.PageServer(answer, shell, TEXTS)) as made:
        chrome.go(made.address)
        chrome.wait(DONE)
        answer.asked.clear()
        yield answer, made
        answer.go.set()
        answer.end.set()


def finished(browser: Browser) -> int:
    """Count the answers that came back whole."""
    browser.value("new Promise((done) => setTimeout(done, 20))")
    ends = ("Network.loadingFinished", "Network.loadingFailed")
    return sum(event.get("method") in ends for event in browser.events)


def until(browser: Browser, number: int) -> None:
    """Wait for one more answer than before, and give the page time to use it."""
    for _ in range(500):
        if finished(browser) > number:
            finished(browser)
            return
    pytest.fail("the late answer did not come")


@pytest.mark.parametrize("color", ["light", "dark"])
@pytest.mark.parametrize("width", WIDTHS)
def test_each_view_fits(
    page: server.PageServer, chrome: Browser, width: int, color: str
) -> None:
    """Each view fits its screen, and none asks another computer."""
    chrome.look(width, color)
    chrome.go(page.address)
    chrome.wait(FILLED)
    titles = set()
    for step in STEPS:
        chrome.click(step)
        chrome.wait(FILLED)
        here = (step, width, color)
        titles.add(chrome.value("document.title"))
        assert chrome.value("document.documentElement.scrollWidth") <= width, here
        assert not chrome.value(WIDER), here
        assert not chrome.value(TOUCH), here
        assert chrome.value("document.querySelectorAll('h1').length") == 1, here
        text = chrome.value("document.querySelector('#view').textContent")
        assert TEXTS("shell.fault") not in text, here
    assert len(titles) == len(views.VIEWS)
    home = page.address.split("#", maxsplit=1)[0]
    asked = chrome.asked()
    assert len(asked) > len(STEPS)
    assert not [one for one in asked if not one.startswith(home)]
    assert not faults(chrome.events)


def test_colors(page: server.PageServer, chrome: Browser) -> None:
    """The page follows the color of the computer, and paper is white."""
    style = "getComputedStyle(document.body)"
    found = {}
    for name, look in {
        "light": ("light", "screen"),
        "dark": ("dark", "screen"),
        "paper": ("dark", "print"),
    }.items():
        chrome.look(1280, *look)
        chrome.go(page.address)
        found[name] = chrome.value(f"[{style}.backgroundColor, {style}.color]")
    assert found["light"][0] != found["dark"][0]
    assert found["paper"] == ["rgb(255, 255, 255)", found["light"][1]]


@pytest.mark.parametrize(("width", "kind"), [(400, "block"), (1280, "table-row")])
def test_table_on_a_phone(
    page: server.PageServer, chrome: Browser, width: int, kind: str
) -> None:
    """On a phone each cell of a line has its own row, with its heading before it."""
    chrome.look(width, "light")
    chrome.go(page.address)
    chrome.wait(FILLED)
    chrome.click("#menu [data-view=unread]")
    chrome.wait(f"{FILLED} && !!document.querySelector('.stack')")
    line = "[...document.querySelectorAll('.stack tr:last-child')].at(-1)"
    assert chrome.value(f"getComputedStyle({line}).display") == kind
    heading = f"getComputedStyle({line}.cells[0], '::before').content"
    assert chrome.value(heading) == (
        f'"{TEXTS("unread.kinds.what")}"' if kind == "block" else "none"
    )


def test_printed_sheet(page: server.PageServer, chrome: Browser) -> None:
    """The sheet for the doctor has the findings only, on two pages at most."""
    chrome.look(1280, "dark")
    chrome.go(page.address)
    chrome.wait(FILLED)
    chrome.click("#menu [data-view=doctor]")
    chrome.wait(f"{FILLED} && !!document.querySelector('.pick input')")
    chrome.value("document.querySelectorAll('.pick input').forEach((x) => x.click())")
    chrome.click("form .btn")
    chrome.wait(f"!!document.querySelector('.sheet') && {PRINTS}")
    sheet = chrome.value("document.querySelector('#view').innerText")
    share = TEXTS("unread.line.doctor", share="|").split("|")
    assert all(text in sheet for text in share)
    assert TEXTS("doctor.waits") not in sheet
    assert not chrome.value("!!document.querySelector('#view [role=progressbar]')")
    chrome.look(700, "dark", "print")
    for place in ("nav", ".foot", "#print-button"):
        shown = f"document.querySelector('{place}')?.getClientRects().length"
        assert not chrome.value(shown), place
    printed = chrome.do("Page.printToPDF", preferCSSPageSize=True)["data"]
    text = base64.b64decode(printed)
    assert 1 <= text.count(b"/Type /Page\n") <= 2


def test_print_before_the_count_ends(
    whole_rig: config.Config,
    done: RunFolder,
    chrome: Browser,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The browser can print at any time. Only paper says that the share is absent."""
    book = page_book.load(whole_rig, done.folder.name, TEXTS)
    goes, count = threading.Event(), book.unread.count
    monkeypatch.setattr(book.unread, "count", lambda: goes.wait(60) and count())
    absent, ring = TEXTS("doctor.not_complete"), TEXTS("unread.waits")
    text = "document.querySelector('.sheet').innerText"
    shell = views.shell(done.folder.name, TEXTS)
    with serving(server.PageServer(views.Views(book), shell, TEXTS)) as made:
        try:
            chrome.look(1280, "light")
            chrome.go(made.address)
            chrome.wait(DONE)
            chrome.click("#menu [data-view=doctor]")
            chrome.wait("!!document.querySelector('.pick input')")
            chrome.click(".pick input")
            chrome.click("form .btn")
            chrome.wait("!!document.querySelector('.sheet')")
            said = {}
            for media in ("screen", "print"):
                chrome.look(700, "light", media)
                shown = chrome.value(text)
                said[media] = (absent in shown, ring in shown)
            assert said == {"screen": (False, True), "print": (True, False)}
            assert not chrome.value(PRINTS)
        finally:
            goes.set()
        chrome.wait(PRINTS)
        shown = chrome.value(text)
        assert absent not in shown
        assert TEXTS("unread.line.doctor", share="|").split("|")[0] in shown


def test_key_leaves_the_address(page: server.PageServer, chrome: Browser) -> None:
    """The address holds no key and no view, and a fresh load still gets an answer."""
    chrome.look(1280, "light")
    chrome.go(page.address)
    chrome.wait(FILLED)
    home = page.address.split("#", maxsplit=1)[0]
    assert chrome.value("location.href") == home
    chrome.click("#menu [data-view=serious]")
    chrome.wait(f"{FILLED} && document.title !== ''")
    assert chrome.value("location.href") == home
    addresses = [
        one["url"] for one in chrome.do("Page.getNavigationHistory")["entries"]
    ]
    assert addresses[-1] == home
    assert not [one for one in addresses if page.key in one]
    assert not [one for one in chrome.asked() if page.key in one.split("#")[0]]
    chrome.do("Page.reload")
    chrome.wait(f"{FILLED} && !!document.querySelector('h1')")


def test_wrong_key(page: server.PageServer, chrome: Browser) -> None:
    """A page without the right key says what to do, and shows no result."""
    chrome.look(1280, "light")
    chrome.do("Page.navigate", url="about:blank")
    chrome.do("Page.navigate", url=page.address.replace(page.key, "wrong"))
    chrome.wait("!!document.querySelector('#view .note')")
    assert chrome.value("document.querySelector('#view').textContent") == (
        chrome.value("document.body.dataset.closed")
    )


def test_late_answer(slow: tuple[Slow, server.PageServer], chrome: Browser) -> None:
    """An answer that comes after a later question changes nothing."""
    answer, _ = slow
    chrome.click("[data-view=slow]")
    chrome.click("[data-view=quick]")
    chrome.wait("document.title === 'quick'")
    before = finished(chrome)
    answer.go.set()
    until(chrome, before)
    assert chrome.value("document.title") == "quick"
    assert chrome.value("document.querySelector('h1').textContent") == "quick"
    assert chrome.value(DONE)


def test_two_late_answers(
    slow: tuple[Slow, server.PageServer], chrome: Browser
) -> None:
    """The page waits for the last question, also when an older answer comes."""
    answer, _ = slow
    first = chrome.value("document.title")
    chrome.click("[data-view=slow]")
    chrome.click("[data-view=last]")
    before = finished(chrome)
    answer.go.set()
    until(chrome, before)
    assert chrome.value("document.title") == first
    assert not chrome.value(DONE)
    answer.end.set()
    chrome.wait(f"document.title === 'last' && {DONE}")


def test_part_with_a_fault(
    slow: tuple[Slow, server.PageServer], chrome: Browser
) -> None:
    """A part that fails has a sentence in its place, and the view stays."""
    answer, _ = slow
    answer.go.set()
    chrome.click("[data-view=bad]")
    words = "document.body.dataset.fault"
    place = "document.querySelector('#view .note')?.textContent"
    chrome.wait(f"document.title === 'bad' && {place} === {words}")
    assert not chrome.value("!!document.querySelector('[data-later]')")
    assert chrome.value(PRINTS)
    chrome.value("new Promise((done) => setTimeout(done, 50))")
    assert [one.get("view") for one in answer.asked] == ["bad", "part"]


def test_late_part(slow: tuple[Slow, server.PageServer], chrome: Browser) -> None:
    """A part fills its place, and it enters no other view when it comes late."""
    answer, _ = slow
    chrome.click("[data-view=parts]")
    chrome.wait(f"document.title === 'parts' && {DONE}")
    assert not chrome.value(PRINTS)
    chrome.click("[data-view=quick]")
    chrome.wait("document.title === 'quick'")
    before = finished(chrome)
    answer.go.set()
    until(chrome, before)
    assert not chrome.value("!!document.querySelector('#late')")
    assert not faults(chrome.events)
    chrome.click("[data-view=parts]")
    chrome.wait("!!document.querySelector('#late')")
    chrome.wait(PRINTS)
    assert not chrome.value("!!document.querySelector('[data-later]')")


def test_button_waits_for_its_own_part(
    slow: tuple[Slow, server.PageServer], chrome: Browser
) -> None:
    """A late part of an older view does not let a person print a sheet with a ring."""
    answer, _ = slow
    for name in ("parts", "sheet"):
        chrome.click(f"[data-view={name}]")
        chrome.wait(f"document.title === '{name}' && {DONE}")
    before = finished(chrome)
    answer.go.set()
    until(chrome, before)
    assert not chrome.value(PRINTS)
    answer.end.set()
    chrome.wait(PRINTS)


def test_broken_view(slow: tuple[Slow, server.PageServer], chrome: Browser) -> None:
    """A fault has a sentence, and the next view works."""
    chrome.click("[data-view=broken]")
    chrome.wait("!!document.querySelector('#view .note')")
    chrome.click("[data-view=quick]")
    chrome.wait("document.title === 'quick'")


def test_form(slow: tuple[Slow, server.PageServer], chrome: Browser) -> None:
    """A form goes into the body of a question, without its empty fields."""
    answer, _ = slow
    chrome.value(
        "document.addEventListener('securitypolicyviolation',"
        " () => { window.sent = true; })"
    )
    chrome.click("#ask")
    chrome.wait("document.title === 'quick'")
    assert not chrome.value("window.sent")
    assert answer.asked == [{"view": "quick", "gene": "MADEUP1"}]
    assert "MADEUP1" not in "".join(chrome.asked())


@pytest.mark.parametrize(("name", "word"), [("save", "csv"), ("hidden", "show")])
def test_step_back_does_it_once(
    slow: tuple[Slow, server.PageServer], chrome: Browser, name: str, word: str
) -> None:
    """A step back shows the view again. It saves nothing and opens no result."""
    answer, _ = slow
    chrome.click(f"[data-{name}]")
    chrome.wait(f"document.title === 'quick' && {DONE}")
    assert answer.asked == [{"view": "quick", name: word}]
    chrome.click("[data-view=parts]")
    chrome.wait("document.title === 'parts'")
    answer.asked.clear()
    chrome.value("history.back()")
    chrome.wait("document.title === 'quick'")
    assert {"view": "quick"} in answer.asked
    assert not [one for one in answer.asked if name in one]


def test_print_button(slow: tuple[Slow, server.PageServer], chrome: Browser) -> None:
    """The button opens the print window of the browser, when the sheet is whole."""
    answer, _ = slow
    answer.go.set()
    chrome.click("[data-view=parts]")
    chrome.wait(PRINTS)
    chrome.value("window.print = () => { window.printed = true; }")
    chrome.click("#print-button")
    assert chrome.value("window.printed")


def test_menu_on_a_phone(page: server.PageServer, chrome: Browser) -> None:
    """The menu opens with its button, and a choice closes it."""
    shown = "document.querySelector('#menu').getClientRects().length > 0"
    chrome.look(400, "light")
    chrome.go(page.address)
    chrome.wait(FILLED)
    assert not chrome.value(shown)
    chrome.click("#menu-button")
    assert chrome.value(shown)
    button = "document.querySelector('#menu-button').getAttribute('aria-expanded')"
    assert chrome.value(button) == "true"
    assert not chrome.value(TOUCH)
    chrome.click("#menu [data-view=about]")
    assert not chrome.value(shown)
    assert chrome.value(button) == "false"
