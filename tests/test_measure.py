# SPDX-License-Identifier: Apache-2.0
"""The list of processes, also when one of them ends during the look."""

from pathlib import Path

import pytest

import measure


def _process(place: Path, pid: int, parent: int, name: str = "made up") -> None:
    """Write the state of a process as Linux gives it."""
    (place / str(pid)).mkdir()
    (place / str(pid) / "stat").write_text(f"{pid} ({name}) S {parent} 1", "utf-8")


def test_family(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A process that ended has a folder but no state, and the others still count."""
    monkeypatch.setattr(measure, "PROC", tmp_path)
    _process(tmp_path, 10, 1)
    _process(tmp_path, 11, 10, "a (strange) 7 name")
    _process(tmp_path, 12, 11)
    _process(tmp_path, 13, 1)
    (tmp_path / "14").mkdir()
    (tmp_path / "version").touch()
    assert sorted(measure.family(10)) == [10, 11, 12]


def test_private_bytes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the private memory counts. A process that ended has none."""
    monkeypatch.setattr(measure, "PROC", tmp_path)
    for pid in (10, 11):
        (tmp_path / str(pid)).mkdir()
    table = "head\nPss: 90 kB\nPss_Anon: 7 kB\n"
    (tmp_path / "10" / "smaps_rollup").write_text(table, "ascii")
    (tmp_path / "11" / "smaps_rollup").write_text("head\n", "ascii")
    assert measure.private_bytes(10) == 7 * 1024
    assert measure.private_bytes(11) == 0
    assert measure.private_bytes(12) == 0
