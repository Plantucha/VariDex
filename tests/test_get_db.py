# SPDX-License-Identifier: Apache-2.0
"""The download tool, against a small made-up source on this machine."""

import datetime as dt
import hashlib
import json
import os
import re
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from source_server import DATE, Made, MadeSource, google, serve

import fetch
import get_db
from fetch import FetchError
from varidex import setup_check, time_stamp
from varidex.contigs import CHROMOSOMES
from varidex.time_stamp import Stemplat

TEXT = bytes(range(256)) * 40
TODAY = dt.datetime.now(dt.UTC).date().isoformat()


@pytest.fixture
def made() -> Iterator[MadeSource]:
    """Give a source that runs during one test."""
    with serve() as source:
        yield source


@pytest.fixture(autouse=True)
def no_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """Do not wait between two attempts, and ask for no free room on this disk."""
    monkeypatch.setattr(fetch, "WAIT", 0)
    monkeypatch.setattr(get_db, "FREE_BYTES", 0)


def md5(text: bytes) -> str:
    """Give the MD5 that a source names."""
    return hashlib.md5(text, usedforsecurity=False).hexdigest()


def row(
    made: MadeSource,
    check: str = "none",
    version: str = "1.0",
    newest: dict[str, str] | None = None,
    path: str = "/a-{version}.txt",
) -> get_db.Source:
    """Give a source with one file."""
    return get_db.Source(
        name="made",
        databases=("gencc",),
        licence="made up",
        terms="https://example.org",
        version=version,
        newest={k: v.replace("HOST", made.address) for k, v in (newest or {}).items()},
        files=(
            {
                "address": made.address + path,
                "check": check.replace("HOST", made.address),
            },
        ),
    )


def test_get(made: MadeSource, tmp_path: Path) -> None:
    """A download has its own folder, its checksums and its facts."""
    made.files["/a-1.0.txt"] = Made(TEXT)
    made.files["/sums"] = Made(
        f"{md5(b'x')}  ./b.txt\n{md5(TEXT)}  ./a-1.0.txt".encode()
    )
    folder = get_db.get(row(made, "HOST/sums"), tmp_path)
    assert folder == tmp_path / TODAY / "made"
    assert (folder / "a-1.0.txt").read_bytes() == TEXT
    sha256 = hashlib.sha256(TEXT).hexdigest()
    assert (folder / "SHA256SUMS").read_text() == f"{sha256}  a-1.0.txt\n"
    facts = json.loads((folder / "DOWNLOAD.json").read_text())
    assert (facts["source"], facts["version"]) == ("made", "1.0")
    assert (facts["got_on"], facts["licence"]) == (TODAY, "made up")
    assert facts["files"] == [
        {
            "name": "a-1.0.txt",
            "address": f"{made.address}/a-1.0.txt",
            "bytes": len(TEXT),
            "changed_at_the_source": "2026-12-28",
            "sha256": sha256,
            "checksum_of_the_source": f"md5 {md5(TEXT)}",
            "end_shown_by": "length",
        }
    ]
    assert sorted(p.name for p in folder.iterdir()) == [
        "DOWNLOAD.json",
        "SHA256SUMS",
        "a-1.0.txt",
    ]


def test_it_tells_nothing_of_us(made: MadeSource, tmp_path: Path) -> None:
    """A question holds an address of the table, the name of the tool, and no more."""
    made.files["/a-1.0.txt"] = Made(TEXT)
    get_db.get(row(made), tmp_path)
    assert {path for _, path, _ in made.asked} == {"/a-1.0.txt"}
    for _, _, lines in made.asked:
        assert set(lines) == {"Host", "User-Agent", "Accept-Encoding", "Connection"}
        assert lines["User-Agent"] == "public-file-download/1.0"


@pytest.mark.parametrize(
    ("check", "lines", "proof"),
    [
        ("google", {"x-goog-hash": google(TEXT)}, f"md5 {md5(TEXT)}"),
        ("google", {"x-goog-hash": google(b"other")}, "wrong checksum"),
        ("google", {"x-goog-hash": "crc32c=AAAAAA=="}, "gives no checksum"),
        ("google", {"Content-MD5": md5(TEXT)}, "gives no checksum"),
        ("content-md5", {"Content-MD5": md5(TEXT)}, f"md5 {md5(TEXT)}"),
        ("content-md5", {"Content-MD5": md5(b"other")}, "wrong checksum"),
        ("content-md5", {}, "gives no checksum"),
        ("HOST/right", {}, f"md5 {md5(TEXT)}"),
        ("HOST/star", {}, f"md5 {md5(TEXT)}"),
        ("HOST/wrong", {}, "wrong checksum"),
        ("HOST/other", {}, "gives no checksum"),
        ("HOST/absent", {}, "no answer"),
        ("HOST/sum", {}, "sum 20480 10"),
        ("HOST/wrong-sum", {}, "wrong checksum"),
        ("none", {}, "none"),
    ],
)
def test_checksum(
    made: MadeSource, tmp_path: Path, check: str, lines: dict[str, str], proof: str
) -> None:
    """A wrong checksum stops, and so does one that the source should give."""
    name = "a-1.0.txt"
    made.files[f"/{name}"] = Made(TEXT, lines)
    for path, text in {
        "/right": f"{md5(TEXT)}  /some/place/{name}",
        "/star": f"{md5(TEXT)} *{name}",
        "/wrong": f"{md5(b'other')}  {name}",
        "/other": f"{md5(TEXT)}  more-{name}",
        "/sum": f"20480 10 {name}",
        "/wrong-sum": f"20481 10 {name}",
    }.items():
        made.files[path] = Made(text.encode())
    source = row(made, check)
    if re.match("md5|sum|none", proof):
        folder = get_db.get(source, tmp_path)
        facts = json.loads((folder / "DOWNLOAD.json").read_text())
        assert facts["files"][0]["checksum_of_the_source"] == proof
        return
    with pytest.raises(FetchError, match=proof):
        get_db.get(source, tmp_path)
    assert not (tmp_path / TODAY).exists()
    assert not list(tmp_path.rglob(name))


def test_name_with_a_sign(made: MadeSource, tmp_path: Path) -> None:
    """`%40` in an address is one letter in the file and in the list."""
    name = "a" + chr(64) + "all.gz"
    for path in ("/a%40all.gz", f"/{name}"):
        made.files[path] = Made(TEXT)
    made.files["/sums"] = Made(f"{md5(TEXT)}  {name}".encode())
    only = {"address": f"{made.address}/a%40all.gz", "check": f"{made.address}/sums"}
    source = get_db.Source(**{**vars(row(made)), "files": (only,)})
    assert (get_db.get(source, tmp_path) / name).read_bytes() == TEXT


def test_file_in_chunks(
    made: MadeSource, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The facts say how a source with no length showed the end of a file."""
    made.files["/a-1.0.txt"] = Made(TEXT, cut=[40], chunked=True)
    monkeypatch.setattr("fetch.WAIT", 0)
    folder = get_db.get(row(made, "none"), tmp_path)
    assert (folder / "a-1.0.txt").read_bytes() == TEXT
    facts = json.loads((folder / "DOWNLOAD.json").read_text())
    assert facts["files"][0]["end_shown_by"] == "chunks"


def test_wrong_file_comes_again(made: MadeSource, tmp_path: Path) -> None:
    """After a wrong checksum the next start gets the file again, and cleans up."""
    made.files["/a-1.0.txt"] = Made(b"broken")
    made.files["/sums"] = Made(f"{md5(TEXT)}  a-1.0.txt".encode())
    with pytest.raises(FetchError, match="wrong checksum"):
        get_db.get(row(made, "HOST/sums"), tmp_path)
    made.files["/a-1.0.txt"] = Made(TEXT)
    folder = get_db.get(row(made, "HOST/sums"), tmp_path)
    assert (folder / "a-1.0.txt").read_bytes() == TEXT
    assert not list(tmp_path.rglob("*.wrong"))


def test_second_start(made: MadeSource, tmp_path: Path) -> None:
    """The next run proves a finished file again, and does not load it again."""
    source = get_db.Source(
        **{
            **vars(row(made)),
            "files": tuple(
                {"address": f"{made.address}/{name}", "check": "google"}
                for name in ("a", "b")
            ),
        }
    )
    made.files["/a"] = Made(TEXT, {"x-goog-hash": google(TEXT)})
    made.files["/b"] = Made(TEXT, {"x-goog-hash": google(b"other")})
    with pytest.raises(FetchError, match="wrong checksum"):
        get_db.get(source, tmp_path)
    made.files["/b"] = made.files["/a"]
    get_db.get(source, tmp_path)
    assert (made.paths().count("/a"), made.paths().count("/b")) == (1, 2)

    shutil.rmtree(tmp_path / TODAY)
    half = tmp_path / get_db.UNFINISHED / "made-1.0"
    half.mkdir()
    (half / "a").write_bytes(b"x" * len(TEXT))
    with pytest.raises(FetchError, match="wrong checksum"):
        get_db.get(source, tmp_path)

    (half / "a").write_bytes(b"another length")
    folder = get_db.get(source, tmp_path)
    assert (folder / "a").read_bytes() == TEXT


def test_no_older_one_changes(
    made: MadeSource, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same version comes once. Another one never takes the place of the first."""
    made.files["/a-1.0.txt"] = Made(TEXT)
    made.files["/a-2.0.txt"] = Made(b"new")
    first = get_db.get(row(made), tmp_path)
    count = len(made.asked)
    assert get_db.get(row(made), tmp_path) == first
    assert len(made.asked) == count
    with pytest.raises(FetchError, match="today already"):
        get_db.get(row(made, version="2.0"), tmp_path)
    monkeypatch.setattr(get_db, "_today", lambda: "2099-01-01")
    second = get_db.get(row(made, version="2.0"), tmp_path)
    assert second == tmp_path / "2099-01-01" / "made"
    assert (first / "a-1.0.txt").read_bytes() == TEXT


def test_absent_folder(made: MadeSource, tmp_path: Path) -> None:
    """A network disk that is not there does not become a new folder."""
    with pytest.raises(FetchError, match="not there"):
        get_db.get(row(made), tmp_path / "disk")
    assert not (tmp_path / "disk").exists()
    assert not made.asked


def test_full_disk(
    made: MadeSource, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Too little room stops before the first byte."""
    made.files["/a-1.0.txt"] = Made(TEXT)
    monkeypatch.setattr(get_db, "FREE_BYTES", 1 << 60)
    with pytest.raises(FetchError, match="the files need 10,240 bytes"):
        get_db.get(row(made), tmp_path)
    assert made.paths() == []


PAGE = {"page": "HOST/list", "pattern": r'href="v([\d.]+)/"'}


def test_newest(made: MadeSource) -> None:
    """4.10 is newer than 4.9, and a version without our file does not count."""
    made.files["/list"] = Made(b'href="v4.9/" href="v4.10/" href="v4.11/" href="v3/"')
    source = row(made, newest=PAGE)
    for version in ("4.9", "4.10"):
        made.files[f"/a-{version}.txt"] = Made(TEXT)
    assert get_db.newest(source) == "4.10"
    assert made.paths() == ["/list"]
    made.files["/a-4.11.txt"] = Made(code=500)
    with pytest.raises(FetchError, match="no answer"):
        get_db.newest(source)
    made.files["/list"] = Made(b"a new page")
    with pytest.raises(FetchError, match="names no version"):
        get_db.newest(source)


def test_newest_by_day(made: MadeSource, tmp_path: Path) -> None:
    """ClinVar writes its day without lines. Our version has them."""
    made.files["/list"] = Made(b"clinvar_20261221 clinvar_20261228")
    made.files["/a-20261228.txt"] = Made(TEXT)
    where = {"page": "HOST/list", "pattern": r"clinvar_(\d{8})"}
    source = row(made, version="newest", newest=where)
    assert get_db.newest(source) == "2026-12-28"
    folder = get_db.get(source, tmp_path)
    assert (folder / "a-20261228.txt").exists()
    assert json.loads((folder / "DOWNLOAD.json").read_text())["version"] == "2026-12-28"


@pytest.mark.parametrize(
    ("where", "date", "version"),
    [
        ({"date_of": "HOST/f"}, DATE, "2026-12-28"),
        ({"date_of": "HOST/f", "form": "%Y"}, DATE, "2026"),
        ({"date_of": "HOST/f"}, "", TODAY),
        ({"date_of": "HOST/f"}, "no date", TODAY),
        ({}, DATE, "1.0"),
    ],
)
def test_newest_by_date(
    made: MadeSource, where: dict[str, str], date: str, version: str
) -> None:
    """The date of a file is its version. A file with no date is made today."""
    made.files["/f"] = Made(TEXT, {"Last-Modified": date})
    assert get_db.newest(row(made, newest=where)) == version
    assert made.paths() == []


def build(folder: Path, name: str, days: int = 0) -> None:
    """Make the folder of a database that we built some days ago."""
    (folder / name).mkdir(parents=True)
    facts = folder / name / "SOURCE.json"
    facts.write_text("{}")
    then = dt.datetime.now(dt.UTC) - dt.timedelta(days=days)
    os.utime(facts, (then.timestamp(), then.timestamp()))


def test_ages(made: MadeSource, tmp_path: Path) -> None:
    """The newest of our databases counts, and the source says what is newer."""
    made.files["/list"] = Made(b'href="v4.9/" href="v4.10/"')
    made.files["/a-4.10.txt"] = made.files["/a-4.9.txt"] = Made(TEXT)
    source = row(made, newest=PAGE)

    def age() -> tuple[str, int | None, str, str]:
        (one,) = get_db.ages(source, tmp_path)
        assert one.database == "gencc"
        return one.version, one.days, one.newest, one.state

    assert age() == ("", None, "4.10", "absent")
    build(tmp_path, "gencc-4.9", days=40)
    assert age() == ("4.9", 40, "4.10", "old")
    build(tmp_path, "gencc-4.10", days=3)
    assert age() == ("4.10", 3, "4.10", "current")
    (tmp_path / "gencc-4.11").mkdir()
    assert age() == ("4.10", 3, "4.10", "current")
    made.files["/list"] = Made(code=404)
    assert age() == ("4.10", 3, "", "cannot tell")
    assert made.paths() == ["/list"] * 5


def test_day_of_our_download(made: MadeSource, tmp_path: Path) -> None:
    """A version that is a day has its own age, and may be later than the source."""
    made.files["/f"] = Made(TEXT)
    source = row(made, newest={"date_of": "HOST/f"})
    build(tmp_path, "gencc-2026-12-27")
    (old,) = get_db.ages(source, tmp_path)
    days = dt.date.fromisoformat(TODAY) - dt.date(2026, 12, 27)
    assert (old.state, old.days) == ("old", days.days)
    build(tmp_path, "gencc-2026-12-30")
    (later,) = get_db.ages(source, tmp_path)
    assert (later.version, later.state) == ("2026-12-30", "current")


def table(made: MadeSource, folder: Path) -> Path:
    """Write a table with two sources."""
    path = folder / "table.toml"
    path.write_text(
        "".join(
            f'[{name}]\ndatabases = ["{name}"]\nlicence = "x"\nterms = "y"\n'
            f'version = "1"\n[[{name}.files]]\naddress = "{made.address}/{name}"\n'
            'check = "none"\n'
            for name in ("gencc", "revel")
        )
    )
    return path


def test_command(
    made: MadeSource, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The command gets what it names, and a fault stops it with a reason."""
    rows, out = table(made, tmp_path), tmp_path / "out"
    made.files["/gencc"] = Made(TEXT)
    words = ["--out", str(out), "gencc", "revel"]
    assert get_db.main(words, rows) == 2
    out.mkdir()
    assert get_db.main(words, rows) == 2
    said = capsys.readouterr()
    assert "gencc: ready in" in said.out
    assert "revel: STOPPED" in said.err
    made.files["/revel"] = Made(TEXT)
    assert get_db.main(words, rows) == 0


def test_command_with_a_stamp(
    made: MadeSource,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A download has two records. The last one names the two files of checksums."""
    calls: list[list[str]] = []

    def call(tool: Stemplat, verb: str, *words: str) -> str:
        assert tool == Stemplat(Path("s.py"), Path("store"))
        calls.append([verb, *words])
        return str(len(calls))

    monkeypatch.setattr(time_stamp, "_call", call)
    rows, out = table(made, tmp_path), tmp_path / "out"
    made.files["/gencc"] = Made(TEXT)
    out.mkdir()
    words = ["--out", str(out), "--stemplat", "s.py", "--stamps", "store"]
    assert get_db.main([*words, "gencc", "revel"], rows) == 2
    day = next(out.glob("*/gencc")).relative_to(out)
    names = [f"{day}/DOWNLOAD.json", f"{day}/SHA256SUMS"]
    none = "the run has no named input"
    assert calls == [
        ["start", "--label", "varidex-download-gencc", "--no-files", none],
        ["end", "--start", "1", "--root", str(out), "--", *names],
        ["start", "--label", "varidex-download-revel", "--no-files", none],
        ["end", "--start", "3", "--no-files", "the download stopped"],
    ]
    assert "gencc: time stamp: records 1 and 2\n" in capsys.readouterr().out
    assert get_db.main(["--out", str(out), "gencc"], rows) == 0
    assert "gencc: no time stamp: Stemplat is off\n" in capsys.readouterr().out
    assert len(calls) == 4


def test_command_check(
    made: MadeSource, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--check` downloads nothing, and its exit code says what it found."""
    rows, folder = table(made, tmp_path), tmp_path / "db"
    words = ["--check", "--databases", str(folder)]
    build(folder, "gencc-1")
    assert get_db.main(words, rows) == 1
    assert capsys.readouterr().out.splitlines() == [
        "current: gencc 1, 0 days since our build, newest at the source: 1",
        "absent: revel -, -, newest at the source: 1",
    ]
    assert get_db.main([*words, "gencc"], rows) == 0
    assert made.asked == []


@pytest.mark.parametrize(
    "words",
    [
        [],
        ["gencc"],
        ["--out", "x"],
        ["--out", "x", "other"],
        ["--out", "x", "--stemplat", "s.py", "gencc"],
        ["--out", "x", "--stamps", "store", "gencc"],
        ["--check"],
        ["--check", "--databases", "x", "--out", "y"],
    ],
)
def test_wrong_words(made: MadeSource, tmp_path: Path, words: list[str]) -> None:
    """A half command asks no source."""
    with pytest.raises(SystemExit):
        get_db.main(words, table(made, tmp_path))
    assert made.asked == []


def test_real_table() -> None:
    """Each database has one row, and each address is a whole public file."""
    sources = get_db.load()
    named = [name for source in sources.values() for name in source.databases]
    assert sorted(named) == sorted(setup_check.DATABASES)
    for source in sources.values():
        assert source.licence
        assert source.terms.startswith("https://")
        assert source.version != get_db.NEWEST or source.newest
        found = list(get_db.files(source, "1.0"))
        assert len({file.name for file in found}) == len(found)
        for file in found:
            assert "{" not in file.address + file.check
            assert fetch.check_address(file.address)
            assert file.check in {"google", "content-md5", "none"} or file.check[
                :8
            ] == ("https://")
        for database in source.databases:
            pinned = setup_check.DATABASES[database]
            assert pinned is None or pinned == source.version
    exomes = list(get_db.files(sources["gnomad-exomes"], "4.1"))
    assert len(exomes) == 2 * len(CHROMOSOMES)
