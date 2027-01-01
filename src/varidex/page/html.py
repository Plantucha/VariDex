# SPDX-License-Identifier: Apache-2.0
"""Small parts of the page. Each text that is not already a part loses its signs."""

import html
from collections.abc import Iterable, Sequence

from varidex.page.texts import Texts

# The full bars of the Evidence badge.
BARS = {"strong": 3, "moderate": 2, "weak": 1}
# These elements hold nothing, so they have no end.
NO_END = {"input"}
DASHED = {"stroke": "currentColor", "stroke_dasharray": "2.5 2", "fill": "none"}


class Html(str):
    """A finished part. Only `tag` and `join` make one."""

    __slots__ = ()


def join(parts: Iterable[str]) -> Html:
    """Put parts together and escape each one that is only a text."""
    return Html(
        "".join(part if isinstance(part, Html) else html.escape(part) for part in parts)
    )


def tag(name: str, /, *inside: str, **attributes: object) -> Html:
    """Make one element.

    Args:
        name: Name of the element.
        inside: Texts and finished parts.
        attributes: `cls` is the class, and `_` in a name becomes `-`. None leaves the
            attribute out.
    """
    shown = "".join(
        f' {"class" if key == "cls" else key.replace("_", "-")}'
        f'="{html.escape(str(value))}"'
        for key, value in attributes.items()
        if value is not None
    )
    if name in NO_END:
        return Html(f"<{name}{shown}>")
    return Html(f"<{name}{shown}>{join(inside)}</{name}>")


def go(text: str, view: str, **state: object) -> Html:
    """Make a link to another view. Its target stands in no address."""
    data = {f"data_{key}": value for key, value in state.items()}
    return tag("button", text, type="button", cls="go", data_view=view, **data)


def table(head: Sequence[str], rows: Iterable[Sequence[str]], cls: str = "") -> Html:
    """Make a table. On a phone each cell shows the head of its column."""
    lines = [tag("tr", *(tag("th", name, scope="col") for name in head))]
    lines += [
        tag(
            "tr",
            *(
                tag("td", cell, data_l=name)
                for name, cell in zip(head, row, strict=True)
            ),
        )
        for row in rows
    ]
    return tag("div", tag("table", *lines, cls=cls or None), cls="box scroll")


def _badge(kind: str, word: str, drawing: Sequence[str], texts: Texts) -> Html:
    return tag(
        "span",
        tag("svg", *drawing, viewBox="0 0 16 16", aria_hidden="true"),
        tag("span", tag("em", texts(f"badge.{kind}")), " ", texts(f"badge.{word}")),
        cls=f"b {kind}-{word}",
    )


def evidence(word: str, texts: Texts) -> Html:
    """Draw the Evidence badge. No other function makes one."""
    if word in BARS:
        drawing = [
            tag(
                "rect",
                x=1 + at * 5,
                y=10 - at * 4,
                width=4,
                height=5 + at * 4,
                rx=1,
                fill="currentColor" if at < BARS[word] else "none",
                stroke="currentColor",
            )
            for at in range(3)
        ]
    elif word == "conflicting":
        drawing = [tag("path", d="M1 13h14L8 9zM1 3h14L8 7z", fill="currentColor")]
    else:
        drawing = [tag("rect", x=2, y=2, width=12, height=12, rx=2, **DASHED)]
    return _badge("evidence", word, drawing, texts)


def file(word: str, texts: Texts) -> Html:
    """Draw the File badge. No other function makes one."""
    ring = {"cx": 8, "cy": 8, "r": 6.3, "stroke_width": 1.4}
    full = {"fill": "none", "stroke": "currentColor"}
    parts = {
        "doubtful": "M8 1.7a6.3 6.3 0 0 1 0 12.6z",
        "poor": "M8 8V1.7A6.3 6.3 0 0 1 14.3 8z",
    }
    if word == "clear":
        drawing = [tag("circle", cx=8, cy=8, r=7, fill="currentColor")]
    elif word in parts:
        drawing = [
            tag("circle", **ring, **full),
            tag("path", d=parts[word], fill="currentColor"),
        ]
    else:
        drawing = [tag("circle", **ring, **DASHED)]
    return _badge("file", word, drawing, texts)
