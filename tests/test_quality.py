# SPDX-License-Identifier: Apache-2.0
"""The limits of badge 2 come from the file, and no default stands in."""

from pathlib import Path

import pytest

from varidex import quality


def test_limits() -> None:
    """The file holds the limits of the plan."""
    found = quality.load()
    assert found.limits == {
        "depth": 10,
        "gq": 20,
        "het_low": 0.25,
        "het_high": 0.75,
        "hom_share": 0.85,
    }


@pytest.mark.parametrize("name", ["depth", "gq", "het_share", "hom_share", "version"])
def test_absent_limit(tmp_path: Path, name: str) -> None:
    """A limit that is not there is an error."""
    lines = quality.QUALITY_FILE.read_text().splitlines()
    path = tmp_path / "quality.toml"
    path.write_text("\n".join(line for line in lines if not line.startswith(name)))
    with pytest.raises(KeyError, match=name):
        quality.load(path)
