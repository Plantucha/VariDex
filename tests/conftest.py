# SPDX-License-Identifier: Apache-2.0
"""Shared parts of the tests. All data is made by code during the test."""

import json
import os
import subprocess
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from browser import Browser
from hostile import ORDER, mixed
from made_databases import Builder
from made_genome import Genome

import made_up_databases
import made_up_setup
import make_person
from varidex import config, reader
from varidex.annotate import annotate_genome
from varidex.judge import judge_genome
from varidex.page import book as page_book
from varidex.page import texts
from varidex.page.book import Book
from varidex.run_folder import RunFolder

SEED = 7
# The data of this run goes there. A program that a test starts must not write there.
os.environ.pop("COVERAGE_FILE", None)
Git = Callable[..., subprocess.CompletedProcess[str]]


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Mix the files, and the tests of each file. No test may need another one."""

    def place(item: pytest.Item) -> tuple[str, str]:
        file, _, _ = item.nodeid.partition("::")
        return (mixed(file), mixed(item.nodeid))

    items.sort(key=place)


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    """Tell how to get the same order and the same made-up input again."""
    terminalreporter.write_line(f"order: VARIDEX_TEST_ORDER={ORDER}")


@pytest.fixture(scope="session")
def person(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Return the folder of one made-up person."""
    folder = tmp_path_factory.mktemp("made") / "person"
    make_person.write(SEED, folder)
    return folder


@pytest.fixture(scope="session")
def truth(person: Path) -> dict[str, Any]:
    """Return the right answers of the made-up person."""
    answers = json.loads((person / "truth.json").read_text(encoding="utf-8"))
    assert isinstance(answers, dict)
    return answers


@pytest.fixture
def clean_git(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hide the git settings of the computer and of a hook that starts the tests."""
    for name in list(os.environ):
        if name.startswith("GIT_") or name == "VARIDEX_PRIVATE_TERMS":
            monkeypatch.delenv(name)
    address = "1+made-up@users.noreply.github.com"
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "Made Up")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", address)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", os.devnull)


@pytest.fixture
def repo(tmp_path: Path, clean_git: None, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Return a new git repository with one clean commit, and work inside it."""
    folder = tmp_path / "repo"
    folder.mkdir()
    monkeypatch.chdir(folder)
    subprocess.run(["git", "init", "-q", "-b", "main"], check=True)
    (folder / "README.md").write_text("made up\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], check=True)
    subprocess.run(["git", "commit", "-q", "-m", "first"], check=True)
    return folder


@pytest.fixture
def git(repo: Path) -> Git:
    """Return a function that runs git in the new repository."""

    def run(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args], cwd=repo, capture_output=True, text=True, check=False
        )

    return run


@pytest.fixture(scope="session")
def fastvep() -> Path:
    """Return the pinned fastVEP. Its absence is an error and not a skip."""
    name = os.environ.get("VARIDEX_FASTVEP", "")
    assert Path(name).is_file(), "set VARIDEX_FASTVEP to the fastVEP program"
    return Path(name)


@pytest.fixture(scope="session")
def bcftools() -> Path:
    """Return the pinned bcftools. Its absence is an error and not a skip."""
    name = os.environ.get("VARIDEX_BCFTOOLS", "")
    assert Path(name).is_file(), "set VARIDEX_BCFTOOLS to the bcftools program"
    return Path(name)


@pytest.fixture(scope="session")
def chrome(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Browser]:
    """Start the installed Chrome. Its absence is an error and not a skip."""
    name = os.environ.get("VARIDEX_CHROME", "")
    assert Path(name).is_file(), "set VARIDEX_CHROME to the Chrome program"
    with Browser(Path(name), tmp_path_factory.mktemp("chrome")) as made:
        yield made


@pytest.fixture(scope="session")
def rig(tmp_path_factory: pytest.TempPathFactory, bcftools: Path) -> config.Config:
    """Return the settings of a made-up person with its databases."""
    path = made_up_setup.write(SEED, tmp_path_factory.mktemp("rig"), bcftools)
    return config.load(str(path))


@pytest.fixture
def genome(rig: config.Config, tmp_path: Path) -> Genome:
    """Return a writer for small genome files."""
    return Genome(rig, tmp_path)


@pytest.fixture(scope="session")
def made(
    person: Path,
    tmp_path_factory: pytest.TempPathFactory,
    bcftools: Path,
    fastvep: Path,
) -> Path:
    """Return a folder with the public files and the databases of the made-up person."""
    folder = tmp_path_factory.mktemp("annotation")
    for name in ("work", "db"):
        (folder / name).mkdir()
    made_up_databases.write(person, folder / "work", folder / "db", bcftools, fastvep)
    return folder


@pytest.fixture
def builder(made: Path, tmp_path: Path, fastvep: Path) -> Builder:
    """Return a builder with its own copy of the public files."""
    return Builder(made, tmp_path, fastvep)


@pytest.fixture(scope="session")
def whole_rig(
    rig: config.Config,
    made: Path,
    tmp_path_factory: pytest.TempPathFactory,
    fastvep: Path,
) -> config.Config:
    """Return the settings of a made-up person with each database."""
    folder = tmp_path_factory.mktemp("all-databases")
    for place in (*rig.database_folder.iterdir(), *(made / "db").iterdir()):
        (folder / place.name).symlink_to(place)
    return replace(
        rig, database_folder=folder, tools=replace(rig.tools, fastvep=fastvep)
    )


@pytest.fixture(scope="session")
def done(whole_rig: config.Config) -> RunFolder:
    """Do the three steps for the made-up person."""
    run = RunFolder(whole_rig.results_folder, "judged")
    assert reader.read_genome(whole_rig, run)
    assert annotate_genome(whole_rig, run)
    assert judge_genome(whole_rig, run)
    return run


@pytest.fixture
def book(whole_rig: config.Config, done: RunFolder) -> Book:
    """Open the finished run for the page. Each test has its own hidden results."""
    return page_book.load(whole_rig, done.folder.name, texts.load())
