# SPDX-License-Identifier: Apache-2.0
"""`varidex check-setup` and the stubs, with made-up tools and databases."""

import json
import os
import subprocess
import sys
from collections.abc import Callable
from importlib import metadata
from pathlib import Path

import pytest

import database_folder
from varidex import __version__, cli, setup_check

LINES = {
    "bcftools": "bcftools 1.25",
    "bgzip": "bgzip (htslib) 1.25",
    "tabix": "tabix (htslib) 1.25.1",
    "fastvep": "fastvep 0.6.2",
    "java": 'openjdk version "25.0.1" 2026-10-20',
}
PROOF = {
    "input_file": "made-up.txt",
    "checksum": "a1",
    "command": "made up",
    "tool_version": "1",
    "rows": 5,
}


def make_tool(folder: Path, name: str, line: str) -> None:
    """Write a program that prints one line. Java also answers for PharmCAT."""
    text = f"#!/bin/sh\n[ \"$1\" = -jar ] && echo 3.5.1 && exit\necho '{line}'\n"
    path = folder / name
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


@pytest.fixture
def setup(tmp_path: Path) -> Path:
    """Return a folder with a complete setup."""
    for name, line in LINES.items():
        make_tool(tmp_path, name, line)
    (tmp_path / "pharmcat.jar").write_bytes(b"made up")
    for source, version in setup_check.DATABASES.items():
        folder = tmp_path / "db" / f"{source}-{version or '2027-01-01'}"
        folder.mkdir(parents=True)
        (folder / "SOURCE.json").write_text(json.dumps(PROOF), encoding="utf-8")
        (folder / "table.parquet").write_bytes(b"made up")
        database_folder.write_list(folder)
    lines = [f'{name} = "{tmp_path}/{name}"' for name in LINES]
    text = (
        f'genome_file = "{tmp_path}/none"\nresults_folder = "{tmp_path}"\n'
        f'database_folder = "{tmp_path}/db"\nmemory_limit_gb = 8\nworkers = 1\n'
        f'[tools]\npharmcat = "{tmp_path}/pharmcat.jar"\n' + "\n".join(lines)
    )
    (tmp_path / "config.toml").write_text(text, encoding="utf-8")
    return tmp_path


def look(setup: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, dict[str, str]]:
    """Run the command and return the exit code and the line of each name."""
    code = cli.main(["--config", str(setup / "config.toml"), "check-setup"])
    lines = capsys.readouterr().out.splitlines()
    return code, {line.split()[1]: line for line in lines[:-1]}


def test_complete_setup(setup: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Each tool and each database has one line, and the exit code is 0."""
    code, lines = look(setup, capsys)
    assert code == 0
    tools = {"python", "duckdb", "pharmcat", *LINES}
    assert set(lines) == tools | set(setup_check.DATABASES)
    assert all(" ready " in line for line in lines.values())


@pytest.mark.parametrize("name", ["pharmcat.jar", *LINES])
def test_absent_tool(
    setup: Path, name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """The command names one absent tool, and the exit code is 1."""
    (setup / name).unlink()
    code, lines = look(setup, capsys)
    assert code == 1
    assert " absent " in lines[name.removesuffix(".jar")]


@pytest.mark.parametrize(
    ("name", "line"),
    [
        ("bcftools", "bcftools 1.2"),
        ("bgzip", "bgzip (htslib) 1.250"),
        ("tabix", "tabix"),
        ("fastvep", "fastvep 0.6.1"),
        ("java", 'openjdk version "11.0.2"'),
        ("java", "something else"),
    ],
)
def test_wrong_version(
    setup: Path, name: str, line: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Another version, or none, is a wrong version."""
    make_tool(setup, name, line)
    code, lines = look(setup, capsys)
    assert code == 1
    assert " wrong version " in lines[name]


@pytest.mark.parametrize("text", ["#!/bin/sh\nexit 3\n", "no program", "#!/bin/sh\n"])
def test_tool_that_does_not_run(
    setup: Path, text: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """A file that does not run is absent."""
    (setup / "bgzip").write_text(text, encoding="utf-8")
    code, lines = look(setup, capsys)
    assert code == 1
    assert "does not run" in lines["bgzip"]


def test_python_package(
    setup: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """DuckDB with another version, or none, is not ready."""
    monkeypatch.setattr(metadata, "version", lambda _name: "1.9")
    code, lines = look(setup, capsys)
    assert (code, "wrong version" in lines["duckdb"]) == (1, True)

    def absent(name: str) -> str:
        raise metadata.PackageNotFoundError(name)

    monkeypatch.setattr(metadata, "version", absent)
    assert " absent " in look(setup, capsys)[1]["duckdb"]


@pytest.mark.parametrize("source", list(setup_check.DATABASES))
def test_absent_database(
    setup: Path, source: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """The command looks at each database: without its folder it is absent."""
    version = setup_check.DATABASES[source] or "2027-01-01"
    folder = setup / "db" / f"{source}-{version}"
    folder.rename(setup / "gone")
    code, lines = look(setup, capsys)
    assert code == 1
    assert " absent " in lines[source]
    assert sum(" ready " in line for line in lines.values()) == len(lines) - 1


def test_wrong_database(setup: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Another version is wrong, and two dated versions are an open choice."""
    folder = setup / "db"
    (folder / "gnomad-exomes-4.1").rename(folder / "gnomad-exomes-4.0")
    dated = next(name for name, want in setup_check.DATABASES.items() if want is None)
    (folder / f"{dated}-2027-02-02").mkdir()
    code, lines = look(setup, capsys)
    assert code == 1
    assert "found 4.0, needs 4.1" in lines["gnomad-exomes"]
    assert "needs exactly one" in lines[dated]


@pytest.mark.parametrize(
    ("text", "word"),
    [
        (None, "no SOURCE.json"),
        ("{", "not readable"),
        ("[1]", "not readable"),
        (json.dumps({"rows": 5}), "has no"),
        (json.dumps({**PROOF, "rows": 0}), "no rows"),
        (json.dumps({**PROOF, "rows": True}), "no rows"),
    ],
)
def test_database_without_proof(
    setup: Path, text: str | None, word: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """A database that does not say how it was built, or that is empty, is absent."""
    path = setup / "db" / "gnomad-exomes-4.1" / "SOURCE.json"
    if text is None:
        path.unlink()
    else:
        path.write_text(text, encoding="utf-8")
    code, lines = look(setup, capsys)
    assert code == 1
    assert " absent " in lines["gnomad-exomes"]
    assert word in lines["gnomad-exomes"]


def test_no_database_folder(setup: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Without the folder each database is absent."""
    (setup / "db").rename(setup / "gone")
    code, lines = look(setup, capsys)
    assert code == 1
    assert all(" absent " in lines[name] for name in setup_check.DATABASES)


@pytest.mark.parametrize("step", list(cli.STEPS))
def test_stub(step: str) -> None:
    """A step that is not built says so and ends with exit code 2."""
    done = subprocess.run(
        [sys.executable, "-m", "varidex", step],
        env={**os.environ, "PYTHONPATH": str(Path(cli.__file__).parents[1])},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 2
    assert done.stderr == f"varidex {step}: not built yet\n"


def test_command_without_config(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without a config the command says what is absent."""
    monkeypatch.delenv("VARIDEX_CONFIG", raising=False)
    assert cli.main(["check-setup"]) == 1
    assert "no config file" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        cli.main([])


def _longer(folder: Path) -> None:
    (folder / "table.parquet").write_bytes(b"made up, and longer")


def _lost(folder: Path) -> None:
    (folder / "table.parquet").unlink()


def _new(folder: Path) -> None:
    (folder / "other.parquet").write_bytes(b"")


def _link(folder: Path) -> None:
    (folder / "other.parquet").symlink_to(folder / "table.parquet")


def _no_list(folder: Path) -> None:
    (folder / setup_check.FILES).unlink()


@pytest.mark.parametrize(
    ("fault", "says"),
    [
        (_longer, "absent, new or changed: table.parquet"),
        (_lost, "absent, new or changed: table.parquet"),
        (_new, "absent, new or changed: other.parquet"),
        (_link, "absent, new or changed: other.parquet"),
        (_no_list, "no FILES.json. Write it with tools/database_folder.py"),
    ],
)
@pytest.mark.parametrize("read", [False, True])
def test_wrong_files(
    setup: Path, fault: Callable[[Path], None], says: str, *, read: bool
) -> None:
    """A database whose files differ from its list is not ready."""
    fault(setup / "db" / "gnomad-exomes-4.1")
    state = setup_check.check_database(setup / "db", "gnomad-exomes", "4.1", read=read)
    assert (state.word, state.detail) == (setup_check.WRONG_FILES, f"4.1: {says}")


@pytest.mark.parametrize(
    "text", ["{", "[1]", '{"a": 1}', '{"a": {}}', '{"a": [1]}', "\udcff"]
)
def test_list_not_readable(setup: Path, text: str) -> None:
    """A list that is no list of files is a fault, not a crash."""
    path = setup / "db" / "gnomad-exomes-4.1" / setup_check.FILES
    path.write_bytes(text.encode("utf-8", "surrogateescape"))
    state = setup_check.check_database(setup / "db", "gnomad-exomes", "4.1")
    assert state.detail == "4.1: FILES.json is not readable"


def test_a_line_names_three_files(setup: Path) -> None:
    """Three names stand in the line. With a fourth file it says that there are more."""
    folder = setup / "db" / "gnomad-exomes-4.1"
    for name in "abc":
        (folder / name).write_bytes(b"")
    state = setup_check.check_database(setup / "db", "gnomad-exomes", "4.1")
    assert state.detail == "4.1: absent, new or changed: a, b, c"
    (folder / "d").write_bytes(b"")
    state = setup_check.check_database(setup / "db", "gnomad-exomes", "4.1")
    assert state.detail == "4.1: absent, new or changed: a, b, c, and more"


def test_same_size_needs_the_full_check(
    setup: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Other content of the same size shows only with `--read-files`."""
    (setup / "db" / "gnomad-exomes-4.1" / "table.parquet").write_bytes(b"made UP")
    assert look(setup, capsys)[0] == 0
    words = ["--config", str(setup / "config.toml"), "check-setup", "--read-files"]
    assert cli.main(words) == 1
    line = next(x for x in capsys.readouterr().out.splitlines() if "wrong files" in x)
    assert line.endswith("4.1: absent, new or changed: table.parquet")


def test_write_the_first_list(setup: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The tool writes a list one time. It makes no list again and lists no link."""
    folder = setup / "db" / "gnomad-exomes-4.1"
    place = folder / setup_check.FILES
    first = place.read_text("utf-8")
    assert database_folder.main([str(folder)]) == 1
    assert "FILES.json is there already" in capsys.readouterr().err
    place.unlink()
    assert database_folder.main([str(setup / "gone"), str(folder)]) == 1
    told = capsys.readouterr()
    assert told.err == "gone: no SOURCE.json\n"
    assert told.out == "gnomad-exomes-4.1: has its list now\n"
    assert place.read_text("utf-8") == first
    assert set(json.loads(first)) == {"SOURCE.json", "table.parquet"}
    place.unlink()
    assert database_folder.main([str(folder)]) == 0
    place.unlink()
    _link(folder)
    assert database_folder.main([str(folder)]) == 1
    assert "a link is no file of a database: other.parquet" in capsys.readouterr().err
    assert not place.exists()


@pytest.mark.parametrize("words", [["explain", "chr1-1-A-G"], ["page"]])
def test_name_of_the_run(words: list[str]) -> None:
    """Without `--run` a command reads the usual folder."""
    assert cli._parser().parse_args(words).run == "genome"


@pytest.mark.parametrize(
    ("word", "says"), [("--version", __version__), ("--help", "usage: varidex ")]
)
def test_name_and_version(
    word: str, says: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """The program tells its name and its version."""
    with pytest.raises(SystemExit) as caught:
        cli.main([word])
    assert caught.value.code == 0
    assert capsys.readouterr().out.startswith(says)
