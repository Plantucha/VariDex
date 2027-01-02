# SPDX-License-Identifier: Apache-2.0
"""Facts about a place on the disk that the privacy rules need."""

from pathlib import Path


def git_tree_of(path: Path) -> Path | None:
    """Return the git working tree that holds the path, or None.

    For a path that does not exist yet, the folders above it decide. The function
    follows links first, so that a link out of a repository does not hide the place.
    """
    place = path.resolve()
    for folder in (place, *place.parents):
        if (folder / ".git").exists():
            return folder
    return None
