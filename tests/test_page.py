# SPDX-License-Identifier: Apache-2.0
"""The parts of the page, from a finished run of the made-up person."""

import ast
import json
import re
import signal
import subprocess
import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
from page_reader import Shown, only

from varidex import cli, config
from varidex.page import about, html, server, texts, views
from varidex.page import book as page_book
from varidex.page.book import Book, open_run
from varidex.page.server import UnknownViewError
from varidex.run_folder import RunFolder, StepError

CODE = Path(views.__file__).parent
TEXTS = texts.load()
# Two words with a space between them are a text for a person.
WORDS = re.compile(r"[A-Za-z]{2,} [A-Za-z]{2,}")
# An order to the tables starts with one of these words in capitals.
ORDER = re.compile(r"\s*(CREATE|INSERT INTO|SELECT|SET|WITH) ")


def code_texts(source: str) -> list[str]:
    """Find each text for a person in Python code. A docstring and a class are none."""
    tree = ast.parse(source)
    skipped = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr):
            skipped.add(id(node.value))
        if isinstance(node, ast.keyword) and node.arg in ("cls", "d", "viewBox"):
            skipped.add(id(node.value))
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in skipped
        and WORDS.search(node.value)
        and "default-src" not in node.value
        and not ORDER.match(node.value)
    ]


def test_code_holds_no_text() -> None:
    """Each text stands in `texts.toml`, and the check finds a planted one."""
    assert code_texts('tag("p", "Made up")\ntag("p", cls="small soft")') == ["Made up"]
    assert code_texts('ask("SELECT a FROM made")\ntag("p", "Select made rows")') == [
        "Select made rows"
    ]
    files = sorted(CODE.rglob("*.py"))
    assert len(files) >= 5
    assert {path.name: code_texts(path.read_text("utf-8")) for path in files} == {
        path.name: [] for path in files
    }
    script = re.sub(r"//.*", "", (CODE / "static/page.js").read_text("utf-8"))
    quoted = re.findall(r"\"([^\"\n]*)\"|'([^'\n]*)'", script)
    found = ["".join(part) for part in quoted if WORDS.search("".join(part))]
    assert found == ["use strict"]
    shell = (CODE / "static/shell.html").read_text("utf-8")
    left = re.sub(r"\{\w+\}", "", "".join(Shown(shell).parts))
    assert left.strip() == ""


def test_signs_lose_their_meaning() -> None:
    """A text from a table cannot become a part of the page."""
    made = html.tag("p", "<b>&", html.tag("i", "x"), title='"<', hidden=None)
    assert made == '<p title="&quot;&lt;">&lt;b&gt;&amp;<i>x</i></p>'


@pytest.mark.parametrize(
    ("kind", "draw"), [("evidence", html.evidence), ("file", html.file)]
)
def test_badges(kind: str, draw: Callable[[str, texts.Texts], html.Html]) -> None:
    """Each word has a shape of its own, and the word stands beside it."""
    made = {word: draw(word, TEXTS) for word in about.WORDS[kind]}
    shapes = {re.sub(r"<span>.*|class=\S+", "", badge) for badge in made.values()}
    assert len(shapes) == len(about.WORDS[kind])
    for word, badge in made.items():
        assert "".join(Shown(badge).parts) == f"{kind.capitalize()} {word}"


def test_bars_of_evidence() -> None:
    """A stronger word has more full bars."""
    full = [
        html.evidence(word, TEXTS).count('fill="currentColor"')
        for word in ("weak", "moderate", "strong")
    ]
    assert full == [1, 2, 3]


def test_about(book: Book) -> None:
    """The page names each database and each tool of the run with its version."""
    made = about.view(book, {})
    words = sum(len(one) for one in about.WORDS.values())
    assert made.count('<th scope="row">') == words
    parts = Shown(made).parts
    run = book.run
    bases = run.versions("databases")
    assert len(bases) == 16
    for name, version in bases.items():
        title, terms = TEXTS.row(f"source.{name}")
        at = parts.index(title)
        assert parts[at + 1 : at + 3] == [version.split(" ")[0], terms]
    for name, version in run.versions("tools").items():
        assert parts[parts.index(name) + 1] == version
    assert run.depends_on["rules"]["rules_version"] in parts
    assert any("10 reads, a call quality of 20" in part for part in parts)
    assert parts.index(TEXTS("about.shown")) < parts.index(
        TEXTS("about.words.evidence.strong")
    )


def test_source_without_a_text(book: Book) -> None:
    """A new database shows its own name, and nobody invents its terms."""
    rules = {**book.run.depends_on["rules"], "databases": {"made-up": "7 abc"}}
    planted = replace(book, run=replace(book.run, depends_on={"rules": rules}))
    parts = Shown(about.view(planted, {})).parts
    place = parts.index("made-up")
    assert parts[place + 1 : place + 3] == ["7", TEXTS("about.no_terms")]
    assert "Orphadata" not in " ".join(parts)


def test_orphadata(book: Book) -> None:
    """The licence asks for the maker, the version and a word about our changes."""
    version = book.run.versions("databases")["orphanet"].split(" ")[0]
    parts = Shown(about.view(book, {})).parts
    assert only(parts, f"Orphadata Science, INSERM, version {version}, licence CC BY")
    assert only(parts, "We changed the data")


def test_shares_of_the_test() -> None:
    """Each share on the About page fits its two numbers."""
    rows = [row[1] for row in TEXTS.rows("about.numbers.rows")]
    shares = [re.fullmatch(r"([\d,]+) of ([\d,]+) \((.*) %\)", row) for row in rows[1:]]
    assert len(shares) == 3
    for found in shares:
        assert found
        part, whole = (int(found[at].replace(",", "")) for at in (1, 2))
        assert f"{100 * part / whole:.1f}" == found[3]


def test_views(book: Book) -> None:
    """A view gives three parts, and the title names the view only."""
    answer = views.Views(book)
    made = answer({"view": "about"})
    assert made["title"] == TEXTS("shell.tab", view="About")
    assert 'data-view="about" aria-current="page"' in made["menu"]
    shown = Shown(made["menu"]).parts
    assert "Medicines" in shown
    for view, count in (("serious", "4"), ("carrier", "1")):
        assert shown[shown.index(TEXTS(f"menu.{view}")) + 1] == count
    json.dumps(made)
    for name in ("x", 1, None, ["about"]):
        with pytest.raises(UnknownViewError):
            answer({"view": name})
    assert "aria-current" not in views.menu("x", book)


def test_shell() -> None:
    """The first page names the run, holds no result and no open place."""
    made = views.shell("<i>", TEXTS)
    assert "Run “&lt;i&gt;”" in made
    assert not re.search(r"\{\w*\}", made)
    assert 'data-first="start"' in made


@pytest.mark.parametrize("name", ["about", "about.title.x", "absent", "about.absent"])
def test_absent_text(name: str) -> None:
    """A text that is not there is an error and never empty."""
    with pytest.raises(KeyError):
        TEXTS(name)
    assert TEXTS.has(name) == (name == "about")
    with pytest.raises(KeyError):
        TEXTS.rows(name)


def test_run_that_is_not_done(whole_rig: config.Config) -> None:
    """The page opens a finished run only."""
    with pytest.raises(StepError, match="the step `read` of this run is not done"):
        open_run(whole_rig.results_folder, "empty-run", TEXTS)


def write_config(rig: config.Config, folder: Path) -> Path:
    """Write the settings of the made-up person to a file."""
    lines = [
        f'genome_file = "{rig.genome_file}"',
        f'results_folder = "{rig.results_folder}"',
        f'database_folder = "{rig.database_folder}"',
        f"memory_limit_gb = {rig.memory_limit_gb}",
        f"workers = {rig.workers}",
        "[tools]",
        *(f'{name} = "{path}"' for name, path in vars(rig.tools).items()),
    ]
    path = folder / "config.toml"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def test_an_early_end(
    whole_rig: config.Config,
    done: RunFolder,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ctrl+C can come while the program still shows the address."""

    def stop(*_: object, **names: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "print", stop, raising=False)
    path = write_config(whole_rig, tmp_path)
    words = ["--config", str(path), "page", "--run", done.folder.name]
    try:
        code = cli.main(words)
    except KeyboardInterrupt:
        pytest.fail("the page lets Ctrl+C through")
    assert code == 0


def test_command(whole_rig: config.Config, done: RunFolder, tmp_path: Path) -> None:
    """The command shows the address, and Ctrl+C ends it without an error."""
    path = write_config(whole_rig, tmp_path)
    words = ["--config", str(path), "page", "--run", done.folder.name]
    # A job in the background ignores Ctrl+C, and a child keeps that.
    before = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        started = subprocess.Popen(
            [sys.executable, "-m", "varidex", *words],
            env={"PYTHONPATH": str(Path(cli.__file__).parents[1])},
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
    finally:
        signal.signal(signal.SIGINT, before)
    with started:
        try:
            assert started.stdout
            assert "on this computer" in started.stdout.readline()
            address = started.stdout.readline()
            started.send_signal(signal.SIGINT)
            _, fault = started.communicate(timeout=20)
        finally:
            started.kill()
    assert re.fullmatch(r"http://127\.0\.0\.1:\d+/#[\w-]{43}\n", address)
    assert (started.returncode, fault) == (0, "")


def test_command_that_cannot_start(
    whole_rig: config.Config,
    done: RunFolder,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A run that is not done and a port in use each give a reason and no address."""
    path = str(write_config(whole_rig, tmp_path))
    assert cli.main(["--config", path, "page", "--run", "empty-run"]) == 1
    assert "is not done" in capsys.readouterr().err
    words = ["--config", path, "page", "--run", done.folder.name]

    def serve(local: server.PageServer, *_: object) -> None:
        port = ["--port", str(local.server_port)]
        monkeypatch.undo()
        assert cli.main([*words, *port]) == 1
        raise KeyboardInterrupt

    monkeypatch.setattr(server.PageServer, "serve_forever", serve)
    assert cli.main(words) == 0
    shown = capsys.readouterr()
    assert "the port is not free" in shown.err
    assert shown.out.count("http://") == 1


@pytest.mark.parametrize("port", ["99999", "65536", "-1", "x", "\u00b2"])
def test_wrong_port(port: str, capsys: pytest.CaptureFixture[str]) -> None:
    """A number that is no port gives a reason before the program opens the run."""
    with pytest.raises(SystemExit):
        cli.main(["page", f"--port={port}"])
    assert "a port is a number from 0 to 65535" in capsys.readouterr().err


def test_file_that_nobody_can_read(
    whole_rig: config.Config,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A fault of a file is not a fault of the port, and no path stands in the text."""

    def fail(*_: object) -> None:
        raise PermissionError(13, "Permission denied", "/made-up/file")

    monkeypatch.setattr(page_book, "load", fail)
    path = str(write_config(whole_rig, tmp_path))
    assert cli.main(["--config", path, "page", "--run", "any"]) == 1
    fault = "page: cannot read a file (Permission denied)\n"
    assert capsys.readouterr().err == fault


def test_texts_of_a_table() -> None:
    """A table gives its names in order. A single text is no table."""
    made = texts.Texts({"a": {"z": "1", "b": "2"}})
    assert made.names("a") == ["z", "b"]
    with pytest.raises(KeyError, match=r"a\.z"):
        made.names("a.z")


def test_server_that_ends_by_itself(
    whole_rig: config.Config,
    done: RunFolder,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The command ends well when the server stops with no key of the person."""
    path = str(write_config(whole_rig, tmp_path))
    monkeypatch.setattr(server.PageServer, "serve_forever", lambda *_: None)
    words = ["--config", path, "page", "--run", done.folder.name]
    assert cli.main(words) == 0
    assert capsys.readouterr().out.count("http://") == 1
