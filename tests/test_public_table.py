# SPDX-License-Identifier: Apache-2.0
"""The head of a public table."""

import gzip
from pathlib import Path

import pytest

import public_table
from database_folder import BuildError


@pytest.mark.parametrize("packed", [False, True])
def test_head_ends_at_a_limit(tmp_path: Path, packed: bool) -> None:
    """The first line of the table can stand on the last line that counts."""
    table = tmp_path / "table"
    for more, found in ((-1, True), (0, False)):
        text = "x\n" * (public_table.HEAD_LINES + more) + "#name\nrow\n"
        table.write_bytes(gzip.compress(text.encode()) if packed else text.encode())
        if found:
            lines = public_table.head(table, "#name")
            assert (len(lines), lines[-1]) == (public_table.HEAD_LINES, "#name")
        else:
            with pytest.raises(BuildError, match="no line that starts with '#name'"):
                public_table.head(table, "#name")
