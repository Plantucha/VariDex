# SPDX-License-Identifier: Apache-2.0
"""Find the databases of a step, each with its proof."""

from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path

from varidex import setup_check
from varidex.config import Config
from varidex.step_files import checksum


class DatabaseError(Exception):
    """A database is absent or has another version."""


@dataclass(frozen=True)
class Databases:
    """The folder of each database, and the text that a run depends on."""

    folders: dict[str, Path]
    versions: dict[str, str]


def find(config: Config, sources: Collection[str]) -> Databases:
    """Find each source in the database folder of the config.

    Raises:
        DatabaseError: One of them is absent or has another version.
    """
    folders, versions = {}, {}
    for source in sources:
        wanted = setup_check.DATABASES[source]
        state = setup_check.check_database(config.database_folder, source, wanted)
        if not state.ready:
            raise DatabaseError(f"database {source}: {state.word}, {state.detail}")
        version = state.detail.partition(",")[0]
        folder = config.database_folder / f"{source}-{version}"
        folders[source] = folder
        versions[source] = f"{version} {checksum(folder / setup_check.FILES)}"
    return Databases(folders, versions)
