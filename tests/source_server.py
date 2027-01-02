# SPDX-License-Identifier: Apache-2.0
"""A small made-up source of public files, on this machine only."""

import hashlib
import threading
from base64 import b64encode
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DATE = "Mon, 28 Dec 2026 10:00:00 GMT"


@dataclass
class Made:
    """One file of the server, and how the server behaves for it.

    Attributes:
        text: The whole file.
        lines: More lines before the file.
        cut: For each download in order: stop after this number of bytes.
        code: An answer that is no file, such as 404.
        tag: The mark of the file. An empty one is absent.
        ranges: Whether the server can send a part.
        chunked: The server sends chunks, and names no length.
        nameless: The server names no length, and it sends no chunks.
        shift: A fault: the part starts this number of bytes too late.
    """

    text: bytes = b""
    lines: dict[str, str] = field(default_factory=dict)
    cut: list[int] = field(default_factory=list)
    code: int = 200
    tag: str = '"one"'
    ranges: bool = True
    shift: int = 0
    chunked: bool = False
    nameless: bool = False


@dataclass
class MadeSource:
    """The server: its address, its files and each question that came."""

    address: str
    files: dict[str, Made] = field(default_factory=dict)
    asked: list[tuple[str, str, dict[str, str]]] = field(default_factory=list)

    def paths(self, method: str = "GET") -> list[str]:
        """Give the paths that came with one method."""
        return [path for kind, path, _ in self.asked if kind == method]


def google(text: bytes) -> str:
    """Write the checksum as the store of Google does."""
    md5 = hashlib.md5(text, usedforsecurity=False).digest()
    return f"crc32c=AAAAAA==, md5={b64encode(md5).decode()}"


@contextmanager
def serve() -> Iterator[MadeSource]:
    """Start the server on a free port, and stop it at the end."""

    class Answer(BaseHTTPRequestHandler):
        def do_HEAD(self) -> None:
            self._answer(body=False)

        def do_GET(self) -> None:
            self._answer(body=True)

        def _answer(self, *, body: bool) -> None:
            source.asked.append((self.command, self.path, dict(self.headers)))
            made = source.files.get(self.path, Made(code=404))
            start, code = 0, made.code
            part = self.headers.get("Range")
            if part and made.ranges and self.headers.get("If-Range") == made.tag:
                start, code = int(part[6:-1]) + made.shift, 206
                if start >= len(made.text):
                    code = 416
            self.send_response(code)
            rest = made.text[start:] if code in (200, 206) else b""
            if made.chunked:
                self.send_header("Transfer-Encoding", "chunked")
                rest = b"%x\r\n%s\r\n0\r\n\r\n" % (len(rest), rest)
            elif not made.nameless:
                self.send_header("Content-Length", str(len(rest)))
            if code == 206:
                end = f"{len(made.text) - 1}/{len(made.text)}"
                self.send_header("Content-Range", f"bytes {start}-{end}")
            if made.tag:
                self.send_header("ETag", made.tag)
            for name, line in ({"Last-Modified": DATE} | made.lines).items():
                if line:
                    self.send_header(name, line)
            self.end_headers()
            if body:
                stop = made.cut.pop(0) if made.cut else len(rest)
                self.wfile.write(rest[:stop])

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            """Write nothing."""

    server = ThreadingHTTPServer(("127.0.0.1", 0), Answer)
    source = MadeSource(f"http://127.0.0.1:{server.server_port}")
    thread = threading.Thread(target=server.serve_forever, args=(0.01,))
    thread.start()
    try:
        yield source
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
