# SPDX-License-Identifier: Apache-2.0
"""The checksum of the files of this program that can change a result."""

import hashlib
from pathlib import Path

PACKAGE = Path(__file__).parent
KINDS = (".py", ".toml")
# These show a result or start a step. No file of a step comes from them, and a test
# looks that no other file of the program imports one of them.
SHOWS = ("page", "__main__.py", "cli.py", "explain.py")


def files(package: Path = PACKAGE) -> list[Path]:
    """Return each file that can change a result. A new file counts by itself."""
    return [
        path
        for path in sorted(package.rglob("*"))
        if path.suffix in KINDS and path.relative_to(package).parts[0] not in SHOWS
    ]


def checksum(package: Path = PACKAGE) -> str:
    """Return one SHA-256 over the name and the content of these files."""
    total = hashlib.sha256()
    for path in files(package):
        content = hashlib.sha256(path.read_bytes()).hexdigest()
        total.update(f"{content} {path.relative_to(package)}\n".encode())
    return total.hexdigest()
