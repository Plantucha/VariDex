# SPDX-License-Identifier: Apache-2.0
"""`varidex check-setup` and the stubs, with made-up tools and databases."""

import json
import os
import subprocess
import sys
from importlib import metadata
from pathlib import Path

import pytest

from varidex import cli, setup_check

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
