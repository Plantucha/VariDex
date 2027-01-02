# SPDX-License-Identifier: Apache-2.0
"""The list of the files of a finished step, and the look if they are still the same."""

import hashlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

CHUNK = 1 << 20


def checksum(path: Path) -> str:
    """Return the SHA-256 of a file. It reads the file in small parts."""
    total = hashlib.sha256()
    with path.open("rb") as file:
        while chunk := file.read(CHUNK):
            total.update(chunk)
    return total.hexdigest()


def sizes(folder: Path, but: str) -> dict[str, int | None]:
    """Return the size of each file below a folder. A link has no size.

    Args:
        folder: The folder of a step.
        but: Name of the one file of the folder that holds the list.
    """
    return {
        str(path.relative_to(folder)): (
            None if path.is_symlink() else path.stat().st_size
        )
        for path in sorted(folder.rglob("*"))
        if (path.is_symlink() or not path.is_dir()) and path != folder / but
    }


def make_list(folder: Path, but: str) -> dict[str, dict[str, int | str | None]]:
    """Return the size and the SHA-256 of each file below a folder."""
    return {
        name: {"bytes": size, "sha256": checksum(folder / name)}
        for name, size in sizes(folder, but).items()
    }


def differences(
    folder: Path, but: str, listed: Mapping[str, Mapping[str, Any]]
) -> list[str]:
    """Name each file that is absent, new or changed since the list was made."""
    found = sizes(folder, but)
    return [
        name
        for name in sorted(found.keys() | listed.keys())
        if name not in listed
        or found.get(name) is None
        or found[name] != listed[name]["bytes"]
        or checksum(folder / name) != listed[name]["sha256"]
    ]
