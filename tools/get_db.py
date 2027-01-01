# SPDX-License-Identifier: Apache-2.0
"""Get the public files that the databases come from. A person starts this tool.

    get_db.py --out DIR SOURCE [SOURCE ...]
    get_db.py --check --databases DIR

It gets whole public files only, and it asks for no single place and no single change.
It knows nothing of a genome: it reads the table `public-files.toml` and no config. Each
download goes to its own folder `DIR/<day>/<source>/`, and no older one changes.
"""

import argparse
import datetime
import json
import re
import shutil
import sys
import tomllib
import urllib.parse
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import fetch
from fetch import FetchError
from varidex import setup_check
from varidex.contigs import CHROMOSOMES
from varidex.time_stamp import Stamp, Stemplat

TABLE = Path(__file__).with_name("public-files.toml")
NEWEST = "newest"
GOOGLE, CONTENT_MD5, NO_CHECK = "google", "content-md5", "none"
FACTS, SUMS = "DOWNLOAD.json", "SHA256SUMS"
UNFINISHED = ".unfinished"
FREE_BYTES = 10 << 30
CURRENT, OLD, ABSENT, UNKNOWN = "current", "old", "absent", "cannot tell"
EXIT_CODES = {CURRENT: 0, OLD: 1, ABSENT: 1, UNKNOWN: 2}


@dataclass(frozen=True)
class File:
    """One public file: its address, the check of the source, and our name."""

    address: str
    check: str
    name: str


@dataclass(frozen=True)
class Source:
    """One row of the table. The file `public-files.toml` explains each part."""

    name: str
    databases: tuple[str, ...]
    licence: str
    terms: str
    version: str
    newest: dict[str, str]
    files: tuple[dict[str, str], ...]


def load(table: Path = TABLE) -> dict[str, Source]:
    """Read the table of the sources."""
    rows = tomllib.loads(table.read_text(encoding="utf-8"))
    return {
        name: Source(
            name=name,
            databases=tuple(row["databases"]),
            licence=row["licence"],
            terms=row["terms"],
            version=row["version"],
            newest=row.get("newest", {}),
            files=tuple(row["files"]),
        )
        for name, row in rows.items()
    }


def _order(version: str) -> tuple[int, ...]:
    """Give the numbers of a version, so that 4.10 comes after 4.9."""
    return tuple(int(number) for number in re.findall(r"\d+", version))


def _is_day(version: str) -> bool:
    return re.fullmatch(r"\d{4}-\d{2}-\d{2}", version) is not None


def _today() -> str:
    return datetime.datetime.now(datetime.UTC).date().isoformat()


def newest(source: Source) -> str:
    """Ask the source for its newest version. This gets no file.

    Raises:
        FetchError: The source does not say it.
    """
    where = source.newest
    if not where:
        return source.version
    if "date_of" in where:
        # A source with no date makes its file at each question.
        date = fetch.head(where["date_of"]).date or _today()
        form = where.get("form", "%Y-%m-%d")
        return datetime.date.fromisoformat(date).strftime(form)
    found: set[str] = set(re.findall(where["pattern"], fetch.page(where["page"])))
    # A version can have only some of the files: gnomAD 4.1.2 has no exomes.
    for version in sorted(found, key=_order, reverse=True):
        if re.fullmatch(r"\d{8}", version):
            version = f"{version[:4]}-{version[4:6]}-{version[6:]}"
        if fetch.is_there(next(files(source, version)).address):
            return version
    raise FetchError(f"{source.name}: the page names no version: {where['page']}")


def files(source: Source, version: str) -> Iterator[File]:
    """Give each file of a version. A row with `{chrom}` is a file for each one."""
    # ClinVar writes the day of its version without lines.
    if _is_day(version):
        version = version.replace("-", "")
    for row in source.files:
        address = row["address"].replace("{version}", version)
        check = row["check"].replace("{version}", version)
        for chrom in CHROMOSOMES if "{chrom}" in address else ("",):
            one = address.replace("{chrom}", chrom)
            yield File(one, check, row.get("name") or _last(one))


def _last(address: str) -> str:
    """Give the file name of an address. A sign such as `%40` is one letter there."""
    return urllib.parse.unquote(address).rpartition("/")[2]


def _listed(text: str, name: str) -> str | None:
    """Find a file in a list of checksums. A list can name a path before the name."""
    for line in text.splitlines():
        checksum, _, named = line.strip().rpartition(" ")
        if named.lstrip("*").rpartition("/")[2] == name and checksum:
            return " ".join(checksum.split())
    return None


def prove(file: File, path: Path, head: fetch.Head) -> tuple[str, str]:
    """Hold a file against the checksum of its source.

    Returns:
        Our SHA-256, and the checksum of the source or "none".

    Raises:
        FetchError: The checksum is wrong, or it is absent where the source gives one.
    """
    ours = fetch.sums(path)
    if file.check == NO_CHECK:
        return ours.sha256, NO_CHECK
    if file.check in (GOOGLE, CONTENT_MD5):
        wanted = head.google if file.check == GOOGLE else head.content_md5
    else:
        wanted = _listed(fetch.page(file.check), _last(file.address))
    if wanted is None:
        raise FetchError(f"the source gives no checksum for {file.address}")
    is_md5 = re.fullmatch(r"[0-9a-f]{32}", wanted)
    if wanted != (ours.md5 if is_md5 else fetch.unix_sum(path)):
        raise FetchError(f"wrong checksum: {file.address}")
    return ours.sha256, f"{'md5' if is_md5 else 'sum'} {wanted}"


def _have(out: Path, source: str, version: str) -> Path | None:
    """Find a finished download of a version."""
    for facts in sorted(out.glob(f"*/{source}/{FACTS}")):
        if json.loads(facts.read_text(encoding="utf-8"))["version"] == version:
            return facts.parent
    return None


def _room(wanted: Sequence[File], folder: Path) -> None:
    """Stop before the first byte when the disk has too little room."""
    sizes = [
        fetch.head(file.address).size or 0
        for file in wanted
        if not (folder / file.name).exists()
    ]
    free = shutil.disk_usage(folder).free
    if sum(sizes) + FREE_BYTES > free:
        raise FetchError(
            f"the files need {sum(sizes):,} bytes, and the disk has {free:,} free"
        )


def get(source: Source, out: Path) -> Path:
    """Get one version of a source, and prove each file.

    Args:
        source: A row of the table.
        out: The folder of all downloads. It must be there: an absent network disk must
            not become a new folder.

    Returns:
        The finished folder. It can be an older one with the same version.

    Raises:
        FetchError: A file is not whole, or its checksum is wrong or absent.
    """
    if not out.is_dir():
        raise FetchError("the folder for the downloads is not there")
    version = newest(source) if source.version == NEWEST else source.version
    if older := _have(out, source.name, version):
        return older
    target = out / _today() / source.name
    if target.exists():
        raise FetchError(f"{target.name} has a download of today already")
    folder = out / UNFINISHED / f"{source.name}-{version}"
    folder.mkdir(parents=True, exist_ok=True)
    wanted = list(files(source, version))
    _room(wanted, folder)
    rows = []
    for file in wanted:
        path = folder / file.name
        # A file of a run that stopped counts only with the length of today and after
        # the same proof.
        head = fetch.head(file.address)
        if not path.exists() or path.stat().st_size != head.size:
            head = fetch.file(file.address, path)
        try:
            sha256, proof = prove(file, path, head)
        except FetchError:
            path.replace(path.with_name(f"{path.name}.wrong"))
            raise
        rows.append(
            {
                "name": file.name,
                "address": file.address,
                "bytes": path.stat().st_size,
                "changed_at_the_source": head.date,
                "sha256": sha256,
                "checksum_of_the_source": proof,
                "end_shown_by": head.end,
            }
        )
        print(f"{source.name}: {file.name}, checksum of the source: {proof}")
    facts: dict[str, Any] = {
        "source": source.name,
        "version": version,
        "got_on": _today(),
        "licence": source.licence,
        "terms": source.terms,
        "files": rows,
    }
    lines = [f"{row['sha256']}  {row['name']}\n" for row in rows]
    (folder / SUMS).write_text("".join(lines), encoding="utf-8")
    text = json.dumps(facts, indent=2) + "\n"
    (folder / FACTS).write_text(text, encoding="utf-8")
    for wrong in folder.glob("*.wrong"):
        wrong.unlink()
    target.parent.mkdir(exist_ok=True)
    return folder.rename(target)


@dataclass(frozen=True)
class Age:
    """One line of `--check`."""

    database: str
    version: str
    days: int | None
    newest: str
    state: str


def _day_of(folder: Path, version: str) -> datetime.date:
    """Give the day of a version. A version with no day has the one of our build."""
    if _is_day(version):
        return datetime.date.fromisoformat(version)
    seconds = (folder / "SOURCE.json").stat().st_mtime
    return datetime.datetime.fromtimestamp(seconds, datetime.UTC).date()


def ages(source: Source, databases: Path) -> Iterator[Age]:
    """Compare our databases with the newest version at the source."""
    try:
        there = newest(source)
    except FetchError as error:
        print(error, file=sys.stderr)
        there = ""
    for name in source.databases:
        found = setup_check.versions(databases, name)
        ready = [
            v for v in found if (databases / f"{name}-{v}" / "SOURCE.json").exists()
        ]
        if not ready:
            yield Age(name, "", None, there, ABSENT)
            continue
        ours = max(ready, key=_order)
        today = datetime.date.fromisoformat(_today())
        days = (today - _day_of(databases / f"{name}-{ours}", ours)).days
        # Our day can be later than the one of the source: the day of the download.
        state = CURRENT if _order(ours) >= _order(there) else OLD
        yield Age(name, ours, days, there, state if there else UNKNOWN)


def main(argv: Sequence[str] | None = None, table: Path = TABLE) -> int:
    """Get the named sources, or show the age of each database."""
    sources = load(table)
    parser = argparse.ArgumentParser(description="Get whole public files.")
    parser.add_argument("--check", action="store_true", help="download nothing")
    parser.add_argument("--databases", type=Path, help="the folder of our databases")
    parser.add_argument("--out", type=Path, help="the folder of all downloads")
    parser.add_argument("--stemplat", type=Path, help="the optional time stamp tool")
    parser.add_argument("--stamps", type=Path, help="the store of the time stamps")
    parser.add_argument("source", nargs="*", help=f"one of: {', '.join(sources)}")
    options = parser.parse_args(argv)
    if wrong := sorted(set(options.source) - set(sources)):
        parser.error(f"no such source: {', '.join(wrong)}")
    if bool(options.stemplat) != bool(options.stamps):
        parser.error("--stemplat and --stamps go together")
    if options.check:
        if not options.databases or options.out:
            parser.error("--check needs --databases and no --out")
        code = 0
        for name in options.source or sources:
            for age in ages(sources[name], options.databases):
                # The age of a version with no day is the one of our build.
                word = "old" if _is_day(age.version) else "since our build"
                days = "" if age.days is None else f"{age.days} days {word}"
                print(
                    f"{age.state}: {age.database} {age.version or '-'}, {days or '-'},"
                    f" newest at the source: {age.newest or 'not known'}"
                )
                code = max(code, EXIT_CODES[age.state])
        return code
    if not options.out or not options.source:
        parser.error("a download needs --out and the name of each source")
    tool = Stemplat(options.stemplat, options.stamps) if options.stemplat else None
    for name in options.source:
        stamp = Stamp(tool, f"varidex-download-{name}", options.out, [])
        made: list[Path] = []
        try:
            folder = get(sources[name], options.out)
            # These two hold the checksum of each file, which `get` proved.
            made = [folder / SUMS, folder / FACTS]
            print(f"{name}: ready in {folder}")
        except (FetchError, OSError) as error:
            print(f"{name}: STOPPED: {error}", file=sys.stderr)
        print(f"{name}: {stamp.end(options.out, made, 'the download stopped')}")
        if not made:
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
