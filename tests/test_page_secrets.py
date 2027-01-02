# SPDX-License-Identifier: Apache-2.0
"""No finding leaves the page: not in an address, a title, a log or the browser."""

import json
from collections.abc import Iterator

import pytest
from browser import Browser
from test_page_browser import FILLED, STEPS, TEXTS, serving

from person.genome_file import SAMPLE
from varidex import config
from varidex.page import book as page_book
from varidex.page import server, views
from varidex.run_folder import RunFolder

ALL, ASK = "#menu [data-view=all]", "#view form .btn"
# What the browser keeps of a page after the person closes it, or shows outside of it.
KEPT = """(async () => ({
  storage: { ...localStorage }, session: { ...sessionStorage },
  cookies: document.cookie,
  state: history.state, name: window.name, files: (await caches.keys()),
  databases: (await indexedDB.databases()), title: document.title,
}))()"""


@pytest.fixture(scope="module")
def page(whole_rig: config.Config, done: RunFolder) -> Iterator[server.PageServer]:
    """Serve the whole page of the made-up person."""
    book = page_book.load(whole_rig, done.folder.name, TEXTS)
    shell = views.shell(done.folder.name, TEXTS)
    with serving(server.PageServer(views.Views(book), shell, TEXTS)) as made:
        yield made


@pytest.fixture(scope="module")
def secrets(whole_rig: config.Config, done: RunFolder) -> set[str]:
    """Give each fact of the made-up person that names a finding."""
    results = page_book.load(whole_rig, done.folder.name, TEXTS).results
    found: set[str] = set()
    for one in results.findings():
        row = one.row
        names = ("change", "pos", "gene", "gene_id", "transcript", "hgvsc", "hgvsp")
        found |= {str(row[name]) for name in names if row[name]}
        found |= {link.name for link in one.gene.links}
    return found | {SAMPLE}


def numbers(chrome: Browser) -> list[int]:
    """Give the number of each change in the table of all changes."""
    chrome.click(ALL)
    chrome.wait(f"{FILLED} && !!document.querySelector('td button')")
    script = "[...document.querySelectorAll('td button')].map((one) => +one.dataset.id)"
    return [int(one) for one in chrome.value(script)]


def outside(chrome: Browser) -> str:
    """Give all that the browser keeps of the page, or sends, or shows outside of it."""
    history = chrome.do("Page.getNavigationHistory")["entries"]
    said = [
        event
        for event in chrome.events
        if event.get("method") in {"Runtime.consoleAPICalled", "Log.entryAdded"}
    ]
    return json.dumps([chrome.value(KEPT), history, chrome.asked(), said])


def inside(chrome: Browser, secrets: set[str]) -> set[str]:
    """Give the facts that the view shows now."""
    text = chrome.value("document.querySelector('#view').innerText")
    return {one for one in secrets if one in text}


def test_no_finding_leaves_the_view(
    page: server.PageServer,
    secrets: set[str],
    chrome: Browser,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each view shows its findings, and nothing outside of the view names one."""
    chrome.look(1280, "light")
    chrome.do("Log.enable")
    chrome.go(page.address)
    chrome.wait(FILLED)
    shown: set[str] = set()
    buttons = [f"#view [data-view=one][data-id='{n}']" for n in numbers(chrome)]
    for step in (*STEPS, *(x for one in buttons for x in (ALL, one)), ALL, ASK):
        if step == ASK:
            chrome.value("document.querySelector('[name=gene]').value = 'MADEUP1'")
        chrome.click(step)
        chrome.wait(FILLED)
        shown |= inside(chrome, secrets)
        kept = outside(chrome)
        assert not [one for one in secrets if one in kept], step
    chrome.do("Log.disable")
    # No view shows the sample or the number of a gene. Each other fact stood on one.
    hidden = {one for one in secrets if one == SAMPLE or one.startswith("ENSG")}
    assert len(hidden) > 1
    assert shown == secrets - hidden
    assert capfd.readouterr() == ("", "")
