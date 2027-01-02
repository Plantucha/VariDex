# SPDX-License-Identifier: Apache-2.0
"""The view About: how each word is made, how well it did, where the facts come from."""

from collections.abc import Callable

from varidex import quality
from varidex.page import cards, html
from varidex.page.book import Book, Run
from varidex.page.html import Html, tag
from varidex.page.server import State
from varidex.page.texts import Texts

# The words of each badge, in the order of the page.
WORDS = {
    "evidence": ("strong", "moderate", "weak", "conflicting", "unknown"),
    "file": ("clear", "doubtful", "poor", "unknown"),
}


def _words(kind: str, badge: Callable[[str, Texts], Html], texts: Texts) -> Html:
    """Explain each word of one badge."""
    lines = (
        tag(
            "tr",
            tag("th", badge(word, texts), scope="row"),
            tag("td", texts(f"about.words.{kind}.{word}")),
        )
        for word in WORDS[kind]
    )
    return html.join([tag("h3", texts(f"about.{kind}")), tag("table", *lines)])


def _sources(run: Run, texts: Texts) -> list[list[str]]:
    """Name each database of the run. One without a text shows its own name."""
    rows, unknown = [], texts("about.no_terms")
    for name, version in run.versions("databases").items():
        known = f"source.{name}"
        title, terms = texts.row(known) if texts.has(known) else (name, unknown)
        rows.append([title, version.split(" ")[0], terms])
    return rows


def _orphadata(run: Run, texts: Texts) -> list[Html]:
    """Name the maker of the ages and our changes. The licence asks for both."""
    version = run.versions("databases").get("orphanet")
    if version is None:
        return []
    line = texts("about.orphadata", version=version.split(" ")[0])
    return [tag("p", line, cls="small soft after")]


def view(book: Book, _state: State) -> Html:
    """Say how each word is made, how well it did, and where the facts come from."""
    run, texts = book.run, book.texts
    limits = quality.load().limits
    programs = [[name, version] for name, version in run.versions("tools").items()]
    return html.join(
        [
            cards.head("about", texts),
            tag("h2", texts("about.badges")),
            tag(
                "div",
                tag(
                    "div",
                    tag("p", texts("about.shown"), cls="small soft"),
                    _words("evidence", html.evidence, texts),
                    cls="card",
                ),
                tag(
                    "div",
                    _words("file", html.file, texts),
                    tag(
                        "p",
                        texts(
                            "about.limits",
                            depth=f"{limits['depth']:g}",
                            gq=f"{limits['gq']:g}",
                        ),
                        cls="small soft",
                    ),
                    cls="card",
                ),
                cls="two",
            ),
            tag("h2", texts("about.test")),
            tag("p", texts("about.test_lead"), cls="soft"),
            html.table(
                [texts("about.question"), texts("about.result")],
                texts.rows("about.numbers.rows"),
            ),
            tag("p", texts("about.test_end"), cls="after"),
            tag("h2", texts("about.sources")),
            html.table(
                [texts(f"about.{key}") for key in ("source", "version", "licence")],
                _sources(run, texts),
            ),
            *_orphadata(run, texts),
            tag("h2", texts("about.program")),
            html.table(
                [texts("about.part"), texts("about.version")],
                [
                    *programs,
                    [texts("about.rules"), run.depends_on["rules"]["rules_version"]],
                    [texts("about.quality"), quality.load().version],
                ],
            ),
        ]
    )
