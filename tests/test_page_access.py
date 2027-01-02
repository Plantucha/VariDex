# SPDX-License-Identifier: Apache-2.0
"""The page for each person: the keyboard, the contrast, the labels and the paper."""

from collections.abc import Iterator
from itertools import pairwise
from typing import Any

import pytest
from browser import Browser
from test_page_browser import DONE, FILLED, STEPS, TEXTS, serving

from varidex import config
from varidex.page import book as page_book
from varidex.page import server, views
from varidex.run_folder import RunFolder

# WCAG 2.2, level AA: 1.4.3 for text, 1.4.11 for the mark of the keyboard.
TEXT, LARGE, MARK = 4.5, 3.0, 3.0
# Each text that a person can see, with its color and the color behind it.
COLORS = """(() => {
  const read = (text) => {
    const [r, g, b, a = 1] = text.match(/[\\d.]+/g).map(Number);
    return [r, g, b, a];
  };
  const over = (top, low) =>
    [0, 1, 2].map((n) => top[n] * top[3] + low[n] * (1 - top[3]));
  const light = (color) => {
    const [r, g, b] = color.map((n) => n / 255)
      .map((n) => n <= 0.04045 ? n / 12.92 : ((n + 0.055) / 1.055) ** 2.4);
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  globalThis.ratio = (one, two) => {
    const [low, high] = [light(one), light(two)].sort((a, b) => a - b);
    return (high + 0.05) / (low + 0.05);
  };
  globalThis.behind = (place) => {
    const above = [];
    for (let one = place; one; one = one.parentElement) {
      above.push(read(getComputedStyle(one).backgroundColor));
    }
    return above.reverse().reduce((low, top) => over(top, low), [255, 255, 255]);
  };
  // A place with an opacity makes each color in it pale.
  globalThis.front = (text, place, own = 1) => {
    const color = read(text);
    color[3] *= own;
    for (let one = place; one; one = one.parentElement) {
      color[3] *= getComputedStyle(one).opacity;
    }
    return over(color, behind(place));
  };
})()"""
# The stylesheet can write a text too, such as the labels of a table on a narrow page.
CONTRAST = f"""(() => {{
  const found = [], texts = [], walk = document.createTreeWalker(document.body, 5);
  while (walk.nextNode()) {{
    const one = walk.currentNode;
    if (one.nodeType === 3) {{
      texts.push([one.parentElement, getComputedStyle(one.parentElement), one.data]);
      continue;
    }}
    for (const part of ['::before', '::after']) {{
      const style = getComputedStyle(one, part);
      if (style.display === 'none' || !style.content.startsWith('"')) continue;
      texts.push([one, style, style.content.slice(1, -1)]);
    }}
  }}
  for (const [place, style, data] of texts) {{
    const text = data.trim();
    if (!text || !place.checkVisibility({{ visibilityProperty: true }})) continue;
    if (place.closest(':disabled')) continue;
    const size = parseFloat(style.fontSize), bold = style.fontWeight >= 700;
    const need = size >= 24 || (bold && size >= 18.66) ? {LARGE} : {TEXT};
    const got = ratio(front(style.color, place, +style.opacity), behind(place));
    found.push([got >= need, got.toFixed(2), place.className, text.slice(0, 30)]);
  }}
  return found;
}})()"""
# The elements that a person can use, and the one that the keyboard holds now.
USE = "a[href], button, input, select, textarea, summary, [tabindex='0']"
USABLE = f"""[...document.querySelectorAll("{USE}")]
    .filter((one) => !one.disabled && one.checkVisibility())"""
HELD = f"""(() => {{
  const one = document.activeElement, all = {USABLE}, style = getComputedStyle(one);
  const back = one.parentElement;
  const color = ratio(front(style.outlineColor, back), behind(back));
  const seen = style.outlineStyle !== 'none' && parseFloat(style.outlineWidth) >= 1;
  return [all.indexOf(one), seen, color, one.outerHTML.slice(0, 80)];
}})()"""
NAMED = {"button", "link", "textbox", "combobox", "checkbox", "searchbox", "radio"}
ON_PAPER = """(() => [...document.querySelectorAll('nav, .foot, button')]
    .filter((one) => one.checkVisibility() && !one.closest('td'))
    .map((one) => one.outerHTML.slice(0, 80)))()"""
NAMES = """[...document.querySelectorAll('td button')].map((one) =>
    [one.checkVisibility(), getComputedStyle(one).textDecorationLine])"""


@pytest.fixture(scope="module")
def page(whole_rig: config.Config, done: RunFolder) -> Iterator[server.PageServer]:
    """Serve the whole page of the made-up person."""
    book = page_book.load(whole_rig, done.folder.name, TEXTS)
    shell = views.shell(done.folder.name, TEXTS)
    with serving(server.PageServer(views.Views(book), shell, TEXTS)) as made:
        yield made


def walk(page: server.PageServer, chrome: Browser) -> Iterator[str]:
    """Open each view, one after the other."""
    chrome.go(page.address)
    chrome.wait(FILLED)
    chrome.value(COLORS)
    for step in STEPS:
        chrome.click(step)
        chrome.wait(FILLED)
        yield step


def press(chrome: Browser, key: str, code: int, text: str = "") -> None:
    """Press one key, as a person does."""
    facts = {"key": key, "code": key, "windowsVirtualKeyCode": code}
    chrome.do("Input.dispatchKeyEvent", type="keyDown", text=text, **facts)
    chrome.do("Input.dispatchKeyEvent", type="keyUp", **facts)


@pytest.mark.parametrize(
    ("media", "width"), [("screen", 400), ("screen", 1280), ("print", 700)]
)
@pytest.mark.parametrize("color", ["light", "dark"])
def test_contrast(
    page: server.PageServer, chrome: Browser, color: str, media: str, width: int
) -> None:
    """A person with weak sight can read each text, on the screen and on paper."""
    chrome.look(width, color, media)
    for step in walk(page, chrome):
        found = chrome.value(CONTRAST)
        assert len(found) > 3, step
        assert not [one for one in found if not one[0]], step


@pytest.mark.parametrize("width", [400, 1280])
def test_keyboard(page: server.PageServer, chrome: Browser, width: int) -> None:
    """The key Tab goes to each part in its order, with a mark that one can see."""
    chrome.look(width, "light")
    for step in walk(page, chrome):
        chrome.value("document.activeElement.blur(), getSelection().empty()")
        number = chrome.value(f"{USABLE}.length")
        chrome.value(f"{USABLE}[0].focus()")
        press(chrome, "Shift", 16)
        places = [chrome.value(HELD)]
        for _ in range(number - 1):
            press(chrome, "Tab", 9)
            places.append(chrome.value(HELD))
        assert [one[0] for one in places] == list(range(number)), (step, places)
        assert not [one for one in places if not one[1] or one[2] < MARK], step


def test_labels(page: server.PageServer, chrome: Browser) -> None:
    """A program that reads the page aloud has a name for each part."""
    chrome.look(1280, "light")
    chrome.do("Accessibility.enable")
    for step in walk(page, chrome):
        tree: list[dict[str, Any]] = chrome.do("Accessibility.getFullAXTree")["nodes"]
        parts = [
            (one["role"]["value"], one.get("name", {}).get("value", "").strip())
            for one in tree
            if not one["ignored"] and one["role"]["value"] in NAMED
        ]
        assert parts, step
        assert all(name for _, name in parts), (step, parts)
        levels = chrome.value(
            "[...document.querySelectorAll('h1,h2,h3,h4,h5,h6')]"
            ".map((one) => +one.tagName[1])"
        )
        assert levels[0] == 1, step
        assert all(low <= high + 1 for high, low in pairwise(levels)), (step, levels)
        names = chrome.value("[...document.querySelectorAll('[id]')].map((x) => x.id)")
        assert len(names) == len(set(names)), (step, names)
        bare = "[...document.querySelectorAll('table:not(:has(th))')]"
        assert chrome.value(f"{bare}.length") == 0, step
    chrome.do("Accessibility.disable")


def test_paper(page: server.PageServer, chrome: Browser) -> None:
    """Each view prints without its buttons, and each line fits the paper."""
    chrome.look(700, "dark", "print")
    for step in walk(page, chrome):
        assert chrome.value("document.documentElement.scrollWidth") <= 700, step
        assert chrome.value(ON_PAPER) == [], step
        assert chrome.value("document.querySelector('#view').innerText.trim()"), step


def test_a_view_by_the_keyboard(page: server.PageServer, chrome: Browser) -> None:
    """Enter opens a view, and the keyboard then stands at its first line."""
    chrome.look(1280, "light")
    chrome.go(page.address)
    chrome.wait(FILLED)
    chrome.value("document.querySelector('#menu [data-view=about]').focus()")
    press(chrome, "Enter", 13, "\r")
    chrome.wait(f"{DONE} && document.activeElement.tagName === 'H1'")
    title = TEXTS("shell.tab", view=TEXTS("menu.about"))
    assert chrome.value("document.title") == title


def test_names_on_paper(page: server.PageServer, chrome: Browser) -> None:
    """In the table of all changes, the name of each change is plain text on paper."""
    chrome.look(700, "light", "print")
    chrome.go(page.address)
    chrome.wait(FILLED)
    chrome.click("#menu [data-view=all]")
    chrome.wait(FILLED)
    names = chrome.value(NAMES)
    assert len(names) > 3
    assert all(one == [True, "none"] for one in names)
