# SPDX-License-Identifier: Apache-2.0
"""A small driver for the installed Chrome. It needs no package and opens no port.

Chrome reads its orders from one pipe and answers through another one. Each message is
one JSON text with a zero byte behind it.
"""

import json
import os
import select
import subprocess
import time
from collections.abc import Mapping
from pathlib import Path
from types import TracebackType
from typing import Any, Self

Message = dict[str, Any]
SECONDS = 20.0
# Chrome takes its orders from the file numbers 3 and 4 only. The shell moves them.
START = 'in=$1; out=$2; shift 2; exec "$@" 3<&"$in" 4>&"$out"'
FLAGS = (
    "--headless=new",
    "--remote-debugging-pipe",
    "--disable-background-networking",
    "--disable-component-update",
    "--disable-dev-shm-usage",
    "--disable-extensions",
    "--disable-gpu",
    "--disable-sync",
    "--no-default-browser-check",
    "--no-first-run",
)


class Browser:
    """One Chrome with one open page. It notes each address that the page asks for."""

    def __init__(self, program: Path, profile: Path) -> None:
        """Start the program with an empty profile."""
        reads, self._orders = os.pipe()
        self._answers, writes = os.pipe()
        command = [str(program), *FLAGS, f"--user-data-dir={profile}"]
        self._process = subprocess.Popen(
            ["/bin/bash", "-c", START, "chrome", str(reads), str(writes), *command],
            pass_fds=(reads, writes),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        os.close(reads)
        os.close(writes)
        self._number, self._rest, self._session = 0, b"", ""
        self.events: list[Message] = []
        made = self.do("Target.createTarget", url="about:blank")
        joined = self.do(
            "Target.attachToTarget", targetId=made["targetId"], flatten=True
        )
        self._session = joined["sessionId"]
        for part in ("Page", "Network", "Runtime"):
            self.do(f"{part}.enable")

    def __enter__(self) -> Self:
        """Give the browser."""
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        """Stop this browser, and no other one."""
        os.close(self._orders)
        os.close(self._answers)
        self._process.terminate()
        self._process.wait(timeout=SECONDS)

    def _read(self, end: float) -> Message:
        """Read one message, or fail when the time is over."""
        while b"\0" not in self._rest:
            left = end - time.monotonic()
            ready, _, _ = select.select([self._answers], [], [], max(left, 0))
            part = os.read(self._answers, 1 << 20) if ready else b""
            assert part, "the browser gives no answer"
            self._rest += part
        text, _, self._rest = self._rest.partition(b"\0")
        message: Message = json.loads(text)
        return message

    def do(self, method: str, **values: object) -> Message:
        """Send one order and give its result."""
        self._number += 1
        order: Message = {"id": self._number, "method": method, "params": values}
        if self._session:
            order["sessionId"] = self._session
        os.write(self._orders, json.dumps(order).encode() + b"\0")
        end = time.monotonic() + SECONDS
        while (message := self._read(end)).get("id") != self._number:
            self.events.append(message)
        assert "error" not in message, (method, message["error"])
        result: Message = message["result"]
        return result

    def value(self, script: str) -> Any:  # noqa: ANN401 - a page can give each kind
        """Run a script in the page and give its value."""
        got = self.do(
            "Runtime.evaluate",
            expression=script,
            returnByValue=True,
            awaitPromise=True,
        )
        assert "exceptionDetails" not in got, (script, got["exceptionDetails"])
        return got["result"].get("value")

    def wait(self, script: str) -> None:
        """Wait until a script gives a true value."""
        end = time.monotonic() + SECONDS
        while not self.value(script):
            assert time.monotonic() < end, f"not reached: {script}"
            time.sleep(0.02)

    def go(self, address: str) -> None:
        """Open an address in a page that remembers nothing."""
        self.do("Page.navigate", url="about:blank")
        self.wait("location.href === 'about:blank'")
        self.events.clear()
        self.do("Page.navigate", url=address)
        self.wait("location.href !== 'about:blank' && !!document.querySelector('h1')")

    def click(self, place: str) -> None:
        """Press the first element that a selector names."""
        self.value(f"document.querySelector({json.dumps(place)}).click()")

    def look(self, width: int, color: str, media: str = "screen") -> None:
        """Set the width of the window, and the media that the page sees."""
        self.do(
            "Emulation.setDeviceMetricsOverride",
            width=width,
            height=900,
            deviceScaleFactor=1,
            mobile=False,
        )
        scheme = {"name": "prefers-color-scheme", "value": color}
        self.do("Emulation.setEmulatedMedia", media=media, features=[scheme])

    def asked(self) -> list[str]:
        """Give each address that the page asked for since the last start."""
        return [
            str(event["params"]["request"]["url"])
            for event in self.events
            if event.get("method") == "Network.requestWillBeSent"
        ]


def faults(events: list[Message]) -> list[Mapping[str, object]]:
    """Give the errors of the script of the page."""
    return [
        event["params"]
        for event in events
        if event.get("method") == "Runtime.exceptionThrown"
    ]
