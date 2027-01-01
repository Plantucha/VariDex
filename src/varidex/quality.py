# SPDX-License-Identifier: Apache-2.0
"""Read `rules/quality.toml`: how well the genome file shows a change."""

import hashlib
import tomllib
from dataclasses import dataclass
from pathlib import Path

QUALITY_FILE = Path(__file__).parent / "rules" / "quality.toml"


@dataclass(frozen=True)
class Quality:
    """The limits of the four facts.

    Attributes:
        version: Version of the file with its checksum, so that each change counts.
        limits: The limits, by the name that the tables use.
    """

    version: str
    limits: dict[str, float]


def load(path: Path = QUALITY_FILE) -> Quality:
    """Read the limits.

    Raises:
        KeyError: A limit is absent. No default stands in for it.
    """
    data = path.read_bytes()
    found = tomllib.loads(data.decode("utf-8"))
    limits = found["limits"]
    low, high = limits["het_share"]
    return Quality(
        version=f"quality {found['version']} {hashlib.sha256(data).hexdigest()}",
        limits={
            "depth": limits["depth"],
            "gq": limits["gq"],
            "het_low": low,
            "het_high": high,
            "hom_share": limits["hom_share"],
        },
    )
