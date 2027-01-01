# SPDX-License-Identifier: Apache-2.0
"""One download, against a source that stops, changes and sends us elsewhere."""

import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from source_server import Made, MadeSource, serve

import fetch
from fetch import FetchError

TEXT = bytes(range(256)) * 40
ROOT = Path(__file__).parents[1]


@pytest.fixture
def made() -> Iterator[MadeSource]:
    """Give a source that runs during one test."""
    with serve() as source:
        yield source


def get(made: MadeSource, folder: Path) -> tuple[bytes, list[float]]:
    """Get the file `/f`. The result holds each wait too."""
    waits: list[float] = []
    fetch.file(f"{made.address}/f", folder / "f", waits.append)
    assert [path.name for path in folder.iterdir()] == ["f"]
    return (folder / "f").read_bytes(), waits


def parts(made: MadeSource) -> list[str | None]:
    """Give the part that each question asked for."""
    return [lines.get("Range") for _, _, lines in made.asked]


def test_it_goes_on(made: MadeSource, tmp_path: Path) -> None:
    """A source that stops gives the rest at the next attempt."""
    made.files["/f"] = Made(TEXT, cut=[100, 200])
    assert get(made, tmp_path) == (TEXT, [10, 20])
    assert parts(made) == [None, "bytes=100-", "bytes=300-"]


@pytest.mark.parametrize("tag", ['"two"', 'W/"one"'])
def test_changed_file(made: MadeSource, tmp_path: Path, tag: str) -> None:
    """Two parts of different files never become one file."""
    made.files["/f"] = Made(b"x" * 500, cut=[100])
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(fetch, "ATTEMPTS", 1)
        with pytest.raises(
            FetchError, match="100 bytes came, and the source names 500"
        ):
            get(made, tmp_path)
    made.files["/f"] = Made(TEXT, tag=tag)
    assert get(made, tmp_path)[0] == TEXT
    assert parts(made) == [None, "bytes=100-"]


def test_no_parts(made: MadeSource, tmp_path: Path) -> None:
    """A source that cannot send a part sends the whole file again."""
    made.files["/f"] = Made(TEXT, cut=[100], ranges=False)
    assert get(made, tmp_path)[0] == TEXT


@pytest.mark.parametrize("tag", ["", 'W/"one"'])
def test_no_mark(made: MadeSource, tmp_path: Path, tag: str) -> None:
    """With no strong mark nobody knows that the rest fits: start again."""
    made.files["/f"] = Made(TEXT, {"Last-Modified": ""}, cut=[100], tag=tag)
    assert get(made, tmp_path)[0] == TEXT
    assert parts(made) == [None, None]


def test_too_long_part(made: MadeSource, tmp_path: Path) -> None:
    """A part that is longer than the file goes away."""
    made.files["/f"] = Made(TEXT)
    (tmp_path / "f.part").write_bytes(TEXT + b"more")
    (tmp_path / "f.part.mark").write_text('"one"')
    assert get(made, tmp_path)[0] == TEXT
    assert parts(made) == [f"bytes={len(TEXT) + 4}-", None]


def test_chunks(made: MadeSource, tmp_path: Path) -> None:
    """A file in chunks shows its own end. One that stops before it comes again."""
    made.files["/f"] = Made(TEXT, cut=[100, 2000], chunked=True)
    assert get(made, tmp_path) == (TEXT, [10, 20])
    assert fetch.head(f"{made.address}/f").end == "chunks"


@pytest.mark.parametrize("cut", [[], [40]])
def test_no_end(made: MadeSource, tmp_path: Path, cut: list[int]) -> None:
    """With no length and no chunks a cut file looks whole, so the tool refuses it."""
    made.files["/f"] = Made(TEXT, cut=cut, nameless=True)
    with pytest.raises(FetchError, match="does not show the end"):
        get(made, tmp_path)
    assert not list(tmp_path.iterdir())
    with pytest.raises(FetchError, match="not whole"):
        fetch.page(f"{made.address}/f")


@pytest.mark.parametrize("chunked", [True, False])
def test_cut_page(made: MadeSource, chunked: bool) -> None:
    """A page that stops early never gives a list of versions."""
    made.files["/f"] = Made(TEXT, cut=[40], chunked=chunked)
    with pytest.raises(FetchError, match=r"not whole|no answer"):
        fetch.page(f"{made.address}/f")


def test_another_part(made: MadeSource, tmp_path: Path) -> None:
    """A part from another place stops, and the next start begins again."""
    made.files["/f"] = Made(TEXT, cut=[100], shift=1)
    with pytest.raises(FetchError, match="another part"):
        get(made, tmp_path)
    made.files["/f"].shift = 0
    assert get(made, tmp_path)[0] == TEXT


@pytest.mark.parametrize(("code", "asked"), [(404, 1), (403, 1), (503, 5)])
def test_no_file(made: MadeSource, tmp_path: Path, code: int, asked: int) -> None:
    """A clear no stops at once. A source with a problem gets more attempts."""
    made.files["/f"] = Made(code=code)
    with pytest.raises(FetchError, match=str(code)):
        fetch.file(f"{made.address}/f", tmp_path / "f", lambda _: None)
    assert len(made.asked) == asked
    assert not (tmp_path / "f").exists()


def test_no_server(tmp_path: Path) -> None:
    """Each question to a source that is not there ends with a reason."""
    with serve() as gone:
        address = f"{gone.address}/f"
    for question in (fetch.head, fetch.is_there, fetch.page):
        with pytest.raises(FetchError, match="no answer"):
            question(address)
    with pytest.raises(FetchError, match="not whole"):
        fetch.file(address, tmp_path / "f", lambda _: None)


def test_large_page(made: MadeSource, monkeypatch: pytest.MonkeyPatch) -> None:
    """A list of checksums is small. A large page is a wrong address."""
    monkeypatch.setattr(fetch, "SMALL_PAGE", 10)
    made.files["/f"] = Made(b"x" * 10)
    assert fetch.page(f"{made.address}/f") == "x" * 10
    made.files["/f"] = Made(b"x" * 11)
    with pytest.raises(FetchError, match="no small page"):
        fetch.page(f"{made.address}/f")


@pytest.mark.parametrize(
    "address",
    ["http://made.invalid/f", "ftp://made.invalid/f", "file:///etc/hosts", "f"],
)
def test_address(address: str) -> None:
    """Only `https` goes out."""
    with pytest.raises(FetchError, match="not https"):
        fetch.head(address)


@pytest.mark.parametrize("kind", ["http", "ftp"])
def test_sent_away(made: MadeSource, kind: str) -> None:
    """Only `https` goes out, also when a source sends us to another address."""
    made.files["/f"] = Made(code=302, lines={"Location": f"{kind}://made.invalid/f"})
    with pytest.raises(FetchError, match="not https"):
        fetch.head(f"{made.address}/f")


def test_other_address(made: MadeSource) -> None:
    """A source can send us to another good address."""
    made.files["/f"] = Made(code=302, lines={"Location": f"{made.address}/g"})
    made.files["/g"] = Made(b"here")
    assert fetch.page(f"{made.address}/f") == "here"


def test_the_program_has_no_connection() -> None:
    """Only `fetch.py` can open one, and only `get_db.py` uses it."""
    opens = re.compile(r"urllib\.request|http\.client|import (socket|ssl|fetch)\b")
    found = {
        str(path.relative_to(ROOT))
        for folder in ("src", "tools")
        for path in (ROOT / folder).rglob("*.py")
        if opens.search(path.read_text(encoding="utf-8"))
    }
    assert found == {"tools/fetch.py", "tools/get_db.py"}


def test_more_than_the_source_names(
    made: MadeSource, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A part with too many bytes goes away, and the next attempt starts again."""
    made.files["/f"] = Made(TEXT)
    real, found = fetch._some_more, []

    def more(address: str, part: Path) -> fetch.Head:
        found.append(part.exists())
        head = real(address, part)
        if len(found) == 1:
            part.write_bytes(TEXT + b"more")
        return head

    monkeypatch.setattr(fetch, "_some_more", more)
    assert get(made, tmp_path) == (TEXT, [10])
    assert found == [False, False]
