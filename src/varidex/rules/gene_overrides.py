# SPDX-License-Identifier: Apache-2.0
"""The facts of single genes: one file for each gene, and the list of special rules.

A file `genes/<GENE>.toml` names its source and gives the facts that no public table of
ours has. No gene has such a file yet. Without one, BS1 and BS2 say `cannot_tell`.
"""

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, fields
from pathlib import Path

from varidex.rules.disease import GeneLimits
from varidex.rules.rulebook import RulesError

GENES_FOLDER = Path(__file__).parent / "genes"
SPECIAL_FILE = Path(__file__).parent / "special-rules.toml"


@dataclass(frozen=True)
class Overrides:
    """What we know about single genes.

    Attributes:
        limits: The facts of each gene that has a file.
        special: Genes that have rules of their own, which we do not have.
    """

    limits: Mapping[str, GeneLimits]
    special: frozenset[str]


def _limits(path: Path) -> GeneLimits:
    """Read the file of one gene."""
    found = tomllib.loads(path.read_text("utf-8"))
    if unknown := set(found) - {field.name for field in fields(GeneLimits)}:
        raise RulesError(f"{path.name}: unknown {sorted(unknown)}")
    if not found.get("source"):
        raise RulesError(f"{path.name}: the facts need a source")
    return GeneLimits(**found)


def load(folder: Path = GENES_FOLDER, special: Path = SPECIAL_FILE) -> Overrides:
    """Read the file of each gene and the list of genes with special rules.

    Raises:
        RulesError: A file names no source, or a fact that no rule reads.
    """
    genes = tomllib.loads(special.read_text("utf-8"))["genes"]
    files = sorted(folder.glob("*.toml"))
    return Overrides({path.stem: _limits(path) for path in files}, frozenset(genes))


def files(folder: Path = GENES_FOLDER, special: Path = SPECIAL_FILE) -> list[Path]:
    """Give each file that a verdict can depend on."""
    return [special, *sorted(folder.glob("*.toml"))]
