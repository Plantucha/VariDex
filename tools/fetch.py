# SPDX-License-Identifier: Apache-2.0
"""Get one whole public file from its source. Only `get_db.py` uses this module.

It is the only module of the repository that opens a connection to another machine. The
program itself (`src/varidex`) has none, and it does not import this module.
"""

import base64
import hashlib
import re
import time
import urllib.error
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, replace
from email.message import Message
from email.utils import parsedate_to_datetime

# The one exception to the rule of `pyproject.toml`: a download that a person starts.
from http.client import HTTPException  # noqa: TID251
from pathlib import Path
from typing import IO, Any, cast
from urllib.request import (  # noqa: TID251
    HTTPRedirectHandler,
    Request,
    build_opener,
)
from urllib.response import addinfourl

# A general name: no source needs to know who asks.
AGENT = "public-file-download/1.0"
CHUNK = 1 << 20
SECONDS = 60
ATTEMPTS = 5
WAIT = 10
SMALL_PAGE = 4 << 20
HERE = "127.0.0.1"
PART_OF_FILE, ABSENT, WRONG_PART = 206, 404, 416
SERVER_FAULT = 500  # the lowest number of a fault of the server
# How a source shows that a file is whole. With neither, a cut file looks whole.
LENGTH, CHUNKS = "length", "chunks"
CHUNKED = "chunked"
NO_ANSWER = (OSError, HTTPException)


class FetchError(Exception):
    """A source gave no answer, or another one than the table says."""


@dataclass(frozen=True)
class Head:
    """What a source says of a file before the file itself.

    Attributes:
        size: Number of bytes, when the source gives it.
        date: The day of the last change as `YYYY-MM-DD`, when the source gives it.
        google: The MD5 of the line `x-goog-hash`.
        content_md5: The MD5 of the line `Content-MD5`.
        mark: The text that changes when the file changes.
        end: How the source shows the end of the file, or null.
    """

    size: int | None
    date: str | None
    google: str | None
    content_md5: str | None
    mark: str | None
    end: str | None


def check_address(address: str) -> str:
    """Refuse an address that is not `https`. A test server on this machine is fine."""
    parts = urllib.parse.urlsplit(address)
    if parts.scheme == "https" or (parts.scheme, parts.hostname) == ("http", HERE):
        return address
    raise FetchError(f"the address is not https: {address}")


class _Follow(HTTPRedirectHandler):
    """Follow a source to another address only when that address is fine too."""

    def redirect_request(
        self,
        req: Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: Any,  # noqa: ANN401  (its type is in a module of connections)
        newurl: str,
    ) -> Request | None:
        """Check the new address first."""
        check_address(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = build_opener(_Follow)
_OPENER.addheaders = []


def _ask(address: str, method: str, more: dict[str, str] | None = None) -> addinfourl:
    """Send one question. It holds the address, our name and nothing else."""
    lines = {"User-Agent": AGENT, "Accept-Encoding": "identity", **(more or {})}
    question = Request(  # noqa: S310  (see `check_address`)
        check_address(address), headers=lines, method=method
    )
    return cast(addinfourl, _OPENER.open(question, timeout=SECONDS))


def _head(lines: Message) -> Head:
    """Read the lines before the file."""
    size = lines.get("Content-Length")
    try:
        date = parsedate_to_datetime(lines["Last-Modified"]).date().isoformat()
    except (TypeError, ValueError):
        date = None
    # Python stops with an error when the last one of the chunks is absent.
    in_chunks = (lines.get("Transfer-Encoding") or "").lower() == CHUNKED
    google = None
    for line in lines.get_all("x-goog-hash", []):
        found = re.search(r"md5=([A-Za-z0-9+/]{22}==)", line)
        google = base64.b64decode(found[1]).hex() if found else google
    plain = (lines.get("Content-MD5") or "").lower()
    tag = lines.get("ETag") or ""
    return Head(
        size=int(size) if size and size.isdigit() else None,
        date=date,
        google=google,
        content_md5=plain if re.fullmatch(r"[0-9a-f]{32}", plain) else None,
        # Only a strong mark says that two parts come from the same file.
        mark=tag if tag.startswith('"') else lines.get("Last-Modified"),
        end=LENGTH if size and size.isdigit() else CHUNKS if in_chunks else None,
    )


def head(address: str) -> Head:
    """Ask for the facts of a file and not for the file.

    Raises:
        FetchError: The source gives no answer.
    """
    try:
        with _ask(address, "HEAD") as answer:
            return _head(answer.headers)
    except NO_ANSWER as error:
        raise FetchError(f"no answer from {address}: {error}") from error


def is_there(address: str) -> bool:
    """Say whether the source has a file. No answer at all is not a no.

    Raises:
        FetchError: The source gives no clear answer.
    """
    try:
        _ask(address, "HEAD").close()
    except urllib.error.HTTPError as error:
        error.close()
        if error.code == ABSENT:
            return False
        raise FetchError(f"no answer from {address}: {error}") from error
    except NO_ANSWER as error:
        raise FetchError(f"no answer from {address}: {error}") from error
    return True


def page(address: str) -> str:
    """Read a small page, such as a list of versions or of checksums.

    Raises:
        FetchError: There is no answer, or the page is not small.
    """
    try:
        with _ask(address, "GET") as answer:
            found = _head(answer.headers)
            text = answer.read(SMALL_PAGE + 1)
    except NO_ANSWER as error:
        raise FetchError(f"no answer from {address}: {error}") from error
    if len(text) > SMALL_PAGE:
        raise FetchError(f"this is no small page: {address}")
    if found.end is None or found.size not in (None, len(text)):
        raise FetchError(f"the page is not whole: {address}")
    return text.decode("utf-8", "replace")


def file(
    address: str, target: Path, sleep: Callable[[float], None] = time.sleep
) -> Head:
    """Get a whole file. A second start goes on where the first one stopped.

    Args:
        address: The address of the table.
        target: The new file. It appears only when each byte is there.
        sleep: Waits between two attempts.

    Raises:
        FetchError: The source did not give the whole file.
    """
    part = target.with_name(f"{target.name}.part")
    reason = ""
    for attempt in range(ATTEMPTS):
        if attempt:
            sleep(WAIT * attempt)
        try:
            found = _some_more(address, part)
        except urllib.error.HTTPError as error:
            error.close()
            reason = str(error)
            if error.code == WRONG_PART:
                part.unlink(missing_ok=True)
            elif error.code < SERVER_FAULT:
                break
            continue
        except NO_ANSWER as error:
            reason = str(error) or type(error).__name__
            continue
        size = part.stat().st_size
        if found.size is None or size == found.size:
            part.rename(target)
            _mark(part).unlink(missing_ok=True)
            return found
        reason = f"{size} bytes came, and the source names {found.size}"
        if size > found.size:
            part.unlink()
    raise FetchError(f"the file is not whole: {address}: {reason}")


def _mark(part: Path) -> Path:
    """Name the small file that holds the mark of a part."""
    return part.with_name(f"{part.name}.mark")


def _some_more(address: str, part: Path) -> Head:
    """Add what comes now to the part. The result names the size of the whole file."""
    mark, have = _mark(part), 0
    more = {}
    if part.exists() and mark.exists():
        have = part.stat().st_size
    if have:
        # The source sends the rest only when its file is still the same one.
        more = {"Range": f"bytes={have}-", "If-Range": mark.read_text("utf-8")}
    with _ask(address, "GET", more) as answer:
        found = _head(answer.headers)
        if found.end is None:
            raise FetchError(f"the source does not show the end of the file: {address}")
        goes_on = answer.status == PART_OF_FILE
        if goes_on:
            place = answer.headers.get("Content-Range", "")
            if not place.startswith(f"bytes {have}-"):
                part.unlink()
                raise FetchError(f"the source sent another part: {address}")
        else:
            mark.unlink(missing_ok=True)
            have = 0
        with part.open("ab" if goes_on else "wb") as new:
            if found.mark and not goes_on:
                mark.write_text(found.mark, encoding="utf-8")
            while chunk := answer.read(CHUNK):
                new.write(chunk)
    whole = None if found.size is None else have + found.size
    return replace(found, size=whole)


@dataclass(frozen=True)
class Sums:
    """The checksums of a file on this machine."""

    sha256: str
    md5: str


def sums(path: Path) -> Sums:
    """Read a file once and give both checksums."""
    sha256, md5 = hashlib.sha256(), hashlib.md5(usedforsecurity=False)
    with path.open("rb") as text:
        while chunk := text.read(CHUNK):
            sha256.update(chunk)
            md5.update(chunk)
    return Sums(sha256.hexdigest(), md5.hexdigest())


def unix_sum(path: Path) -> str:
    """Give the old checksum of the command `sum`, which Ensembl uses."""
    total = 0
    with path.open("rb") as text:
        while chunk := text.read(CHUNK):
            for byte in chunk:
                total = ((total >> 1) + ((total & 1) << 15) + byte) & 0xFFFF
    return f"{total:05d} {-(-path.stat().st_size // 1024)}"
