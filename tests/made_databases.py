# SPDX-License-Identifier: Apache-2.0
"""Helpers for tests that build a database from a public file with a change."""

import gzip
import hashlib
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import duckdb
import pytest

import annotation_db
import made_up_databases
from database_folder import BuildError
from person.genome import LENGTHS
from public_table import is_packed

Change = Callable[[str], str]


def rows(path: Path, question: str = "*") -> list[tuple[Any, ...]]:
    """Return the rows of a table."""
    with duckdb.connect() as connection:
        return connection.read_parquet(str(path)).select(question).fetchall()


class Builder:
    """Builds one database from a public file that a test changed."""

    def __init__(self, made: Path, folder: Path, fastvep: Path) -> None:
        """Keep the places."""
        self.public = folder / "public"
        shutil.copytree(made / "work" / "public", self.public)
        self.folder, self.fastvep = folder, fastvep
        self.sums = self.public / "SHA256SUMS"

    def change(self, name: str, change: Change) -> None:
        """Change the text of a file and give it a new checksum."""
        path = self.public / name
        packed = is_packed(path)
        old = (
            gzip.decompress(path.read_bytes()).decode() if packed else path.read_text()
        )
        new = change(old)
        assert new != old
        path.write_bytes(gzip.compress(new.encode()) if packed else new.encode())
        self._sign(name)

    def pack_revel(self) -> None:
        """Pack the REVEL file again after a change."""
        made_up_databases.pack_revel(self.public)
        self._sign("revel.zip")

    def _sign(self, name: str) -> None:
        path = self.public / name
        lines = [x for x in self.sums.read_text().splitlines() if f"/{name}" not in x]
        lines.append(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  ./{name}")
        self.sums.write_text("\n".join(lines) + "\n")

    def build(self, name: str, version: str = "", all_of_them: bool = False) -> Path:
        """Build the database. The made-up person has three chromosomes only."""
        usual, files = made_up_databases.FILES[name]
        return annotation_db.build(
            name,
            version or usual,
            [self.public / file for file in files],
            self.sums,
            self.folder,
            self.fastvep,
            self.folder,
            None if all_of_them else self.chromosomes(name),
        )

    def chromosomes(self, name: str) -> tuple[str, ...]:
        """Return the chromosomes that the made-up file of this source has."""
        return tuple(LENGTHS) if name == "gnomad-exomes-an" else ()

    def refuses(self, name: str, says: str, all_of_them: bool = False) -> None:
        """Check that the build stops with this text and leaves no folder."""
        with pytest.raises((BuildError, duckdb.Error), match=says):
            self.build(name, all_of_them=all_of_them)
        assert not list(self.folder.glob(f"{name}-*"))
