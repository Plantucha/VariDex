# SPDX-License-Identifier: Apache-2.0
"""The same commit gives the same package, and the tests use each Python we support."""

import hashlib
import re
import sys
import tomllib
import zipfile
from pathlib import Path

import pytest

import build_package

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"


def test_two_builds() -> None:
    """Another folder, time zone, order and umask change no byte."""
    assert re.fullmatch("[0-9a-f]{64}", build_package.compare(ROOT))


def test_time_of_the_build(tmp_path: Path) -> None:
    """Each file in the package has the time of the commit, and not of today."""
    asked = ["git", "log", "-1", "--format=%cd", "--date=format-local:%Y %m %d %H %M"]
    day = [int(one) for one in build_package._run(asked, ROOT, {"TZ": "UTC"}).split()]
    with zipfile.ZipFile(build_package.build(ROOT, tmp_path, {})) as package:
        files = package.infolist()
    assert len(files) > 50
    assert {one.date_time[:5] for one in files} == {tuple(day)}
    assert {one.external_attr >> 16 & 0o777 for one in files} <= {0o644, 0o664}


def test_build_that_depends_on_the_zone(monkeypatch: pytest.MonkeyPatch) -> None:
    """A file that holds a fact of the computer makes two packages."""
    write = "import os; open('src/varidex/zone.py', 'w').write(os.environ['TZ'])\n"
    monkeypatch.setattr(build_package, "BUILD", write + build_package.BUILD)
    with pytest.raises(build_package.PackageError) as caught:
        build_package.compare(ROOT)
    names = str(caught.value).removeprefix("two builds are not the same: ").split(", ")
    assert names == ["varidex-0.0.1.dist-info/RECORD", "varidex/zone.py"]


def test_only_the_order_differs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two packages with the same files in another order are two packages."""
    start = "import os, sys, zipfile, pathlib; out = pathlib.Path(sys.argv[1])\n"
    turn = (
        "if os.environ['TZ'] != 'UTC':\n"
        "    path = next(out.iterdir())\n"
        "    with zipfile.ZipFile(path) as read:\n"
        "        held = [(one, read.read(one)) for one in read.infolist()]\n"
        "    with zipfile.ZipFile(path, 'w') as write:\n"
        "        for one, data in reversed(held):\n"
        "            write.writestr(one, data)\n"
    )
    monkeypatch.setattr(build_package, "BUILD", f"{start}{build_package.BUILD}\n{turn}")
    with pytest.raises(build_package.PackageError, match="the order or the name"):
        build_package.compare(ROOT)


def test_build_with_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A build that stops is red and says why."""
    monkeypatch.setattr(build_package, "BUILD", "raise SystemExit('no build')")
    assert build_package.main([str(tmp_path)]) == 1
    assert "ended with 1: no build" in capsys.readouterr().err
    assert not list(tmp_path.iterdir())


def test_build_that_makes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A build that is green and made no file is red."""
    monkeypatch.setattr(build_package, "BUILD", "")
    with pytest.raises(build_package.PackageError, match="made 0 files and not one"):
        build_package.build(ROOT, tmp_path, {})


def test_program(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The program writes the package and prints its SHA-256."""
    assert build_package.main([str(tmp_path)]) == 0
    (made,) = tmp_path.iterdir()
    sha256 = hashlib.sha256(made.read_bytes()).hexdigest()
    assert capsys.readouterr().out == f"{sha256}  {made.name}\n"
    assert build_package.main([str(tmp_path / "gone")]) == 2
    assert "is not there" in capsys.readouterr().err


def versions(workflow: str) -> list[str]:
    """Return each Python that a workflow installs."""
    text = (WORKFLOWS / workflow).read_text(encoding="utf-8")
    return re.findall(r'python-version: "(.+)"', text)


def test_oldest_and_newest_python() -> None:
    """CI uses the two ends of what `pyproject.toml` allows."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    allowed = project["project"]["requires-python"]
    found = re.fullmatch(r">=3\.(\d+),<3\.(\d+)", allowed)
    assert found
    oldest, newest = f"3.{found[1]}.0", f"3.{int(found[2]) - 1}"
    assert versions("checks.yml") == [newest]
    assert versions("python.yml") == [oldest]
    assert versions("nightly.yml") == [newest, oldest]
    assert sys.version_info[:2] in {(3, int(found[1])), (3, int(found[2]) - 1)}
