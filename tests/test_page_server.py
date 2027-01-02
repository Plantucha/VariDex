# SPDX-License-Identifier: Apache-2.0
"""The local server: who can ask, what it sends, and what it never says."""

import json
import threading
from collections.abc import Callable, Iterator, Mapping
from http.client import HTTPConnection, HTTPResponse  # noqa: TID251 - asks itself only

import pytest

from varidex.page import server
from varidex.page.texts import Texts

TEXTS = Texts({"server": {"fault": "stopped with {kind}"}})
SECRET = "made-up result"  # noqa: S105 - a word that no message can hold
Ask = Callable[..., tuple[HTTPResponse, bytes]]


def answer(state: server.State) -> Mapping[str, object]:
    """Give the state back, or fail in the two ways that a view can fail."""
    if state.get("view") == "none":
        raise server.UnknownViewError
    if state.get("view") == "broken":
        raise ValueError(SECRET)
    return {"got": state}


@pytest.fixture
def local() -> Iterator[server.PageServer]:
    """Run the server of a made-up page."""
    with server.PageServer(answer, "<p>shell</p>", TEXTS) as made:
        thread = threading.Thread(target=made.serve_forever, args=(0.01,))
        thread.start()
        yield made
        made.shutdown()
        thread.join()


@pytest.fixture
def ask(local: server.PageServer) -> Iterator[Ask]:
    """Return a function that sends one request."""
    opened = []

    def send(
        method: str, path: str, body: str | None = None, **heads: str
    ) -> tuple[HTTPResponse, bytes]:
        link = HTTPConnection(server.HOME, local.server_port, timeout=10)
        opened.append(link)
        named = {name.replace("_", "-"): value for name, value in heads.items()}
        link.request(method, path, body, named)
        got = link.getresponse()
        return got, got.read()

    yield send
    for link in opened:
        link.close()


def test_address(local: server.PageServer) -> None:
    """The server listens on this computer only, and the key is no part of a path."""
    assert local.server_address[0] == "127.0.0.1"
    assert local.address == f"http://127.0.0.1:{local.server_port}/#{local.key}"
    assert len(local.key) >= 43


@pytest.mark.parametrize(
    ("path", "kind", "word"),
    [
        ("/", "text/html", b"<p>shell</p>"),
        ("/style.css", "text/css", b"@media print"),
        ("/page.js", "text/javascript", b"addEventListener("),
    ],
)
def test_fixed_files(ask: Ask, path: str, kind: str, word: bytes) -> None:
    """Three files need no key. Each answer forbids a store and an outside part."""
    got, body = ask("GET", path)
    assert (got.status, got.headers["Content-Type"]) == (200, f"{kind}; charset=utf-8")
    assert word in body
    assert got.headers["Cache-Control"] == "no-store"
    assert got.headers["Content-Security-Policy"].startswith("default-src 'none';")
    assert got.headers["Referrer-Policy"] == "no-referrer"


@pytest.mark.parametrize("path", ["/page.js/", "/../server.py", "/view", "/x?gene=A"])
def test_no_other_file(ask: Ask, path: str) -> None:
    """No path reaches another file."""
    got, body = ask("GET", path)
    assert (got.status, body) == (404, b"")


def test_view(ask: Ask, local: server.PageServer) -> None:
    """The right key and the right form give an answer."""
    got, body = ask("POST", "/view", '{"view": "a"}', X_VariDex_Key=local.key)
    assert got.status == 200
    assert json.loads(body) == {"got": {"view": "a"}}


@pytest.mark.parametrize(
    "heads",
    [
        {"Host": "example.org"},
        {"Host": "example.org:PORT"},
        {"Origin": "http://example.org"},
        {"Origin": "null"},
        {"X_VariDex_Key": ""},
        {"X_VariDex_Key": "KEY."},
        {"X_VariDex_Key": "\u00e9"},
    ],
)
def test_refused(ask: Ask, local: server.PageServer, heads: dict[str, str]) -> None:
    """Another host, another web page and a wrong key get no result."""
    values = {"X_VariDex_Key": "KEY"} | heads
    for name, value in values.items():
        text = value.replace("KEY", local.key)
        values[name] = text.replace("PORT", str(local.server_port))
    got, body = ask("POST", "/view", "{}", **values)
    assert (got.status, body) == (403, b"")
    if "X_VariDex_Key" not in heads:
        assert ask("GET", "/", **heads)[0].status == 403


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/view", "[]"),
        ("/view", "{"),
        ("/view", "{}" + " " * (server.LARGEST_QUESTION - 1)),
        ("/other", "{}"),
    ],
)
def test_wrong_question(
    ask: Ask, local: server.PageServer, path: str, body: str
) -> None:
    """The server refuses a question with another form or another path."""
    got, text = ask("POST", path, body, X_VariDex_Key=local.key)
    assert (got.status, text) == (400, b"")


@pytest.mark.parametrize("size", ["-1", "x", "\u00b2"])
def test_wrong_size(ask: Ask, local: server.PageServer, size: str) -> None:
    """The server refuses a size that is no number before it reads."""
    heads = {"X_VariDex_Key": local.key, "Content_Length": size}
    assert ask("POST", "/view", None, **heads)[0].status == 400


def test_largest_question(ask: Ask, local: server.PageServer) -> None:
    """The limit itself is no fault."""
    body = "{}" + " " * (server.LARGEST_QUESTION - 2)
    assert ask("POST", "/view", body, X_VariDex_Key=local.key)[0].status == 200


def test_unknown_view(ask: Ask, local: server.PageServer) -> None:
    """A view that does not exist is not found."""
    got, _ = ask("POST", "/view", '{"view": "none"}', X_VariDex_Key=local.key)
    assert got.status == 404


def test_fault_keeps_the_result(
    ask: Ask, local: server.PageServer, capsys: pytest.CaptureFixture[str]
) -> None:
    """A fault names its kind. Its text can hold a result, so nobody shows it."""
    got, body = ask("POST", "/view", '{"view": "broken"}', X_VariDex_Key=local.key)
    assert (got.status, body) == (500, b"")
    # The next answer shows that the server still works and wrote no log.
    assert ask("GET", "/")[0].status == 200
    local.shutdown()
    shown = capsys.readouterr()
    assert shown.out == ""
    assert shown.err == "stopped with ValueError\n"
