# SPDX-License-Identifier: Apache-2.0
"""The local server of the page. It listens on 127.0.0.1 and writes nothing.

Another account or another open web page on this computer can reach the port too. So
each request for a result needs a key. It is new in each run and stands behind the `#`
of the first address, which a browser never sends. The page then takes it away.
"""

import json
import secrets
import sys
from collections.abc import Callable, Mapping
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import cast

from varidex.page.texts import Texts

HOME = "127.0.0.1"
STATIC = Path(__file__).parent / "static"
# The address only selects an entry. Each path here is a fixed one.
FILES = {
    "/style.css": (STATIC / "style.css", "text/css"),
    "/page.js": (STATIC / "page.js", "text/javascript"),
}
LARGEST_QUESTION = 1 << 16
POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self';"
    " base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
HEADERS = {
    "Content-Security-Policy": POLICY,
    "Cache-Control": "no-store",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}
State = Mapping[str, object]
Answer = Callable[[State], Mapping[str, object]]


class UnknownViewError(Exception):
    """The browser asked for a view that the page does not have."""


class PageServer(ThreadingHTTPServer):
    """The server of one run."""

    daemon_threads = True

    def __init__(self, answer: Answer, shell: str, texts: Texts, port: int = 0) -> None:
        """Open the port.

        Args:
            answer: Gives the parts of a view for the state of the page.
            shell: The first page. It holds no result.
            texts: The texts of the page.
            port: Number of the port. 0 takes a free one.
        """
        super().__init__((HOME, port), Handler)
        self.answer = answer
        self.shell = shell.encode("utf-8")
        self.texts = texts
        self.key = secrets.token_urlsafe(32)
        self.hosts = {f"{name}:{self.server_port}" for name in (HOME, "localhost")}

    @property
    def address(self) -> str:
        """The address for the person, with the key of this run."""
        return f"http://{HOME}:{self.server_port}/#{self.key}"

    # The module http.server gives this method its name and its arguments.
    def handle_error(
        self,
        request: object,  # noqa: ARG002
        client_address: object,  # noqa: ARG002
    ) -> None:
        """Name only the kind of an error, because its text can hold a result."""
        kind = type(sys.exception()).__name__
        sys.stderr.write(self.texts("server.fault", kind=kind) + "\n")


class Handler(BaseHTTPRequestHandler):
    """One request."""

    protocol_version = "HTTP/1.1"
    timeout = 30

    @property
    def page(self) -> PageServer:
        """The server with the key and the answers."""
        return cast(PageServer, self.server)

    # The module http.server gives this method the name of its argument.
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        """Write no log."""

    def version_string(self) -> str:
        """Name no version."""
        return "VariDex"

    def _send(self, status: HTTPStatus, body: bytes = b"", kind: str = "") -> None:
        self.send_response(status)
        for name, value in HEADERS.items():
            self.send_header(name, value)
        if kind:
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
        if status >= HTTPStatus.BAD_REQUEST:
            # Nobody read the rest of this request, so the next one cannot follow it.
            self.close_connection = True
            self.send_header("Connection", "close")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _is_local(self) -> bool:
        """Refuse the name of another host, and a question of another web page."""
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin")
        return host in self.page.hosts and origin in (None, f"http://{host}")

    def do_GET(self) -> None:
        """Send the first page or one of its two fixed files."""
        if not self._is_local():
            self._send(HTTPStatus.FORBIDDEN)
        elif self.path == "/":
            self._send(HTTPStatus.OK, self.page.shell, "text/html")
        elif found := FILES.get(self.path):
            path, kind = found
            self._send(HTTPStatus.OK, path.read_bytes(), kind)
        else:
            self._send(HTTPStatus.NOT_FOUND)

    def _question(self) -> State | None:
        """Read the state of the page from the body of the request."""
        size = self.headers.get("Content-Length", "")
        if not (size.isascii() and size.isdigit()) or int(size) > LARGEST_QUESTION:
            return None
        try:
            state = json.loads(self.rfile.read(int(size)))
        except ValueError:
            return None
        return state if isinstance(state, dict) else None

    def do_POST(self) -> None:
        """Answer one question of the page."""
        key = self.headers.get("X-VariDex-Key", "")
        right = secrets.compare_digest(key.encode(), self.page.key.encode())
        if not (self._is_local() and right):
            self._send(HTTPStatus.FORBIDDEN)
            return
        state = self._question() if self.path == "/view" else None
        if state is None:
            self._send(HTTPStatus.BAD_REQUEST)
            return
        try:
            body = json.dumps(self.page.answer(state)).encode("utf-8")
        except UnknownViewError:
            self._send(HTTPStatus.NOT_FOUND)
        except Exception:
            self._send(HTTPStatus.INTERNAL_SERVER_ERROR)
            raise
        else:
            self._send(HTTPStatus.OK, body, "application/json")
