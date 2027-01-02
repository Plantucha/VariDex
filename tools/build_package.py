# SPDX-License-Identifier: Apache-2.0
"""Build the package, so that each person gets the same bytes from the same commit.

`python tools/build_package.py DIR` writes the package into a folder and prints its
SHA-256. The check `python tools/checks.py package` builds it two times. The second
build has another folder, another time zone, other rights and another order of files.
"""

import argparse
import hashlib
import os
import subprocess
import sys
import tempfile
import zipfile
from collections.abc import Iterator, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# The package holds these files, and no other file changes it.
PARTS = ("pyproject.toml", "LICENSE", "NOTICE", "src")
BUILD = "import sys; from setuptools import build_meta as b; b.build_wheel(sys.argv[1])"
# The package keeps the rights of each file, so a build gives the files fixed rights.
RIGHTS, MASK = 0o644, 0o022
# What the second build does in another way.
FIRST = {"TZ": "UTC", "PYTHONHASHSEED": "1", "LC_ALL": "C"}
SECOND = {"TZ": "Asia/Tokyo", "PYTHONHASHSEED": "2", "LC_ALL": "C.UTF-8"}
MASKS = (0o022, 0o077)


class PackageError(Exception):
    """The package did not build, or two builds are not the same."""


def _run(
    command: Sequence[str], folder: Path, env: dict[str, str] | None = None
) -> str:
    done = subprocess.run(
        command,
        cwd=folder,
        env=env,
        umask=MASK,
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        raise PackageError(f"{command[0]} ended with {done.returncode}: {done.stderr}")
    return done.stdout


def _copy(root: Path, folder: Path, names: Sequence[str]) -> None:
    """Copy the files with fixed rights."""
    for name in names:
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((root / name).read_bytes())
        target.chmod(RIGHTS)


def build(
    root: Path, out: Path, other: dict[str, str], *, backwards: bool = False
) -> Path:
    """Build the package from the files that git knows.

    Args:
        root: The repository.
        out: The folder for the package. It must be there.
        other: The environment that this build changes.
        backwards: Write the files in the other order.

    Returns:
        The path of the package.

    Raises:
        PackageError: The build ended with an error, or it made no single file.
    """
    listed = _run(["git", "ls-files", "-z", "--", *PARTS], root).split("\0")
    names = sorted({name for name in listed if name}, reverse=backwards)
    # Each file in the package has the time of the commit, and not of the build.
    time = _run(["git", "log", "-1", "--format=%ct"], root).strip()
    with tempfile.TemporaryDirectory(dir=out) as made:
        copy, result = Path(made) / "copy", Path(made) / "result"
        copy.mkdir()
        result.mkdir()
        _copy(root, copy, names)
        env = {**os.environ, **other, "SOURCE_DATE_EPOCH": time}
        _run([sys.executable, "-c", BUILD, str(result)], copy, env)
        wheels = list(result.iterdir())
        if len(wheels) != 1:
            raise PackageError(f"the build made {len(wheels)} files and not one")
        return wheels[0].replace(out / wheels[0].name)


def differences(first: Path, second: Path) -> Iterator[str]:
    """Name each file of the two packages that is not the same."""
    with zipfile.ZipFile(first) as one, zipfile.ZipFile(second) as two:
        facts = [
            {
                info.filename: (info.date_time, info.external_attr, read.read(info))
                for info in read.infolist()
            }
            for read in (one, two)
        ]
    for name in sorted(facts[0].keys() | facts[1].keys()):
        if facts[0].get(name) != facts[1].get(name):
            yield name


def compare(root: Path) -> str:
    """Build the package two times, and compare each byte.

    Returns:
        The SHA-256 of the package.

    Raises:
        PackageError: The two packages are not the same.
    """
    with tempfile.TemporaryDirectory() as folder:
        made: list[Path] = []
        for other, mask in zip((FIRST, SECOND), MASKS, strict=True):
            out = Path(folder) / f"build-{len(made)}"
            out.mkdir()
            before = os.umask(mask)
            try:
                made.append(build(root, out, other, backwards=bool(made)))
            finally:
                os.umask(before)
        texts = [path.read_bytes() for path in made]
        if made[0].name != made[1].name or texts[0] != texts[1]:
            names = ", ".join(differences(*made)) or "the order or the name"
            raise PackageError(f"two builds are not the same: {names}")
        return hashlib.sha256(texts[0]).hexdigest()


def main(argv: Sequence[str] | None = None) -> int:
    """Build the package into a folder."""
    parser = argparse.ArgumentParser(description="Build the package.")
    parser.add_argument("out", type=Path, metavar="DIR")
    out = parser.parse_args(argv).out.resolve()
    if not out.is_dir():
        print(f"error: the folder {out} is not there", file=sys.stderr)
        return 2
    try:
        path = build(ROOT, out, {})
    except PackageError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
