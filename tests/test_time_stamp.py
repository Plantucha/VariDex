# SPDX-License-Identifier: Apache-2.0
"""The call of the optional time stamp tool: off, absent, good and broken."""

import json
import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from varidex import cli, config, time_stamp
from varidex.time_stamp import Stamp, Stemplat

# A small program in the place of Stemplat. It writes down its words and its files.
FAKE = """#!{python}
import json, pathlib, sys
words = sys.argv[1:]
store = pathlib.Path(words[words.index("--store") + 1])
if "--root" in words:
    root = pathlib.Path(words[words.index("--root") + 1])
    for name in words[words.index("--") + 1:]:
        (root / name).read_bytes()
log = store / "log"
with log.open("a") as out:
    out.write(json.dumps(words) + "\\n")
number = len(log.read_text().splitlines())
{fault}
print("files: 1, root: /a/folder")
print(f"record: {{number}}")
"""
Maker = Callable[[str], Stemplat]


@pytest.fixture
def fake(tmp_path: Path) -> Maker:
    """Return a maker of the small program, with one line of a fault."""

    def make(fault: str = "") -> Stemplat:
        store = tmp_path / "stamps"
        store.mkdir()
        program = tmp_path / "stemplat.py"
        program.write_text(FAKE.format(python=sys.executable, fault=fault), "utf-8")
        program.chmod(0o700)
        return Stemplat(program, store)

    return make


def log(tool: Stemplat) -> list[list[str]]:
    """Return the words of each call."""
    text = (tool.store / "log").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def test_off(tmp_path: Path) -> None:
    """With no tool there is one line, and no call."""
    stamp = Stamp(None, "made-up", tmp_path, [])
    assert stamp.end(tmp_path, [], "-") == "no time stamp: Stemplat is off"


def test_two_records(fake: Maker, tmp_path: Path) -> None:
    """The last record names the first one, and names the files below the root."""
    tool, root = fake(""), tmp_path / "root"
    root.mkdir()
    files = [root / "b", root / "-a"]
    for file in files:
        file.write_text("made up", encoding="utf-8")
    line = Stamp(tool, "made-up", root, []).end(root, files, "-")
    assert line == "time stamp: records 1 and 2"
    store, reason = ["--store", str(tool.store)], "the run has no named input"
    assert log(tool) == [
        ["start", *store, "--label", "made-up", "--no-files", reason],
        ["end", *store, "--start", "1", "--root", str(root), "--", "-a", "b"],
    ]


def test_absent_tool(tmp_path: Path) -> None:
    """A tool that is not there gives one line with the reason."""
    stamp = Stamp(Stemplat(tmp_path / "no", tmp_path), "made-up", tmp_path, [])
    line = stamp.end(tmp_path, [], "-")
    assert line == "no time stamp: Stemplat is not on this computer"


def test_file_that_is_no_program(tmp_path: Path) -> None:
    """A file with no program in it does not stop the run."""
    program = tmp_path / "stemplat.py"
    program.write_bytes(b"\0")
    program.chmod(0o700)
    stamp = Stamp(Stemplat(program, tmp_path), "made-up", tmp_path, [])
    assert "Stemplat did not start" in stamp.end(tmp_path, [], "-")


@pytest.mark.parametrize(
    ("fault", "line"),
    [
        (
            "sys.exit('REFUSED: made up')",
            "no time stamp: Stemplat ended with 1: REFUSED: made up",
        ),
        (
            r"sys.stderr.buffer.write(b'made up \xff\n'); sys.exit(1)",
            "no time stamp: Stemplat ended with 1: made up \N{REPLACEMENT CHARACTER}",
        ),
        ("sys.exit(2)", "no time stamp: Stemplat ended with 2: no reason"),
        ("sys.exit(0)", "no time stamp: Stemplat ended with 0: no reason"),
        ("print('record: x'); sys.exit()", "no time stamp: Stemplat ended with 0"),
        (
            "if number == 2: sys.exit('FAIL: made up')",
            "time stamp: record 1 has no end: Stemplat ended with 1: FAIL: made up",
        ),
        (
            "print('record: 1'); sys.exit(2)",
            "no time stamp: Stemplat ended with 2: no reason",
        ),
    ],
)
def test_fault(fault: str, line: str, fake: Maker, tmp_path: Path) -> None:
    """A fault of the tool is a line for the screen, and never a stop."""
    stamp = Stamp(fake(fault), "made-up", tmp_path, [])
    assert stamp.end(tmp_path, [], "-").startswith(line)


def test_tool_that_hangs(
    fake: Maker, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The program stops a tool that does not end."""
    monkeypatch.setattr(time_stamp, "LIMIT_S", 0.2)
    stamp = Stamp(fake("import time; time.sleep(60)"), "made-up", tmp_path, [])
    line = stamp.end(tmp_path, [], "-")
    assert line == "no time stamp: Stemplat did not end in time"


def write_config(folder: Path, rig: config.Config, tool: Stemplat | None) -> str:
    """Write the config of the made-up person, with a results folder of its own."""
    results = folder / "results"
    results.mkdir(mode=0o700)
    settings = replace(rig, results_folder=results)
    lines = [
        f"{key} = {json.dumps(str(getattr(settings, key)))}"
        for key in ("genome_file", "results_folder", "database_folder")
    ]
    lines += [f"memory_limit_gb = {rig.memory_limit_gb}", f"workers = {rig.workers}"]
    lines += ["[tools]"]
    lines += [f"{k} = {json.dumps(str(v))}" for k, v in vars(rig.tools).items()]
    if tool:
        lines += ["[stemplat]"]
        lines += [f"{k} = {json.dumps(str(v))}" for k, v in vars(tool).items()]
    path = folder / "varidex.toml"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


def test_step(
    rig: config.Config,
    fake: Maker,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A step has two records. None names the genome file or allows the network."""
    tool = fake("")
    path = write_config(tmp_path, rig, tool)
    assert cli.main(["--config", path, "read", "--run", "a"]) == 0
    assert "read: time stamp: records 1 and 2\n" in capsys.readouterr().out
    first, last = log(tool)
    assert first[:5] == ["start", "--store", str(tool.store), "--label", "varidex-read"]
    databases = {str(p.name) for p in rig.database_folder.iterdir()}
    assert {n.split("/")[0] for n in first[first.index("--") + 1 :]} <= databases
    names = last[last.index("--") + 1 :]
    made = tmp_path / "results" / "a"
    assert names == sorted(
        str(p.relative_to(made)) for p in (made / "read").rglob("*") if p.is_file()
    )
    assert "read/step.json" in names
    words = {word for call in (first, last) for word in call}
    assert not words & {"--send", "--block", "--names"}
    assert not [word for word in words if rig.genome_file.name in word]


def test_step_that_stops(
    rig: config.Config,
    fake: Maker,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A step that stops has a last record with the reason and no file."""
    tool = fake("")
    path = write_config(tmp_path, rig, tool)
    assert cli.main(["--config", path, "rules", "--run", "a"]) == 1
    assert log(tool)[1][-2:] == ["--no-files", "the step stopped"]
    assert "rules: time stamp: records 1 and 2\n" in capsys.readouterr().out


def test_step_with_no_stamp(
    rig: config.Config, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """With no table in the config, the run works and says so in one line."""
    path = write_config(tmp_path, rig, None)
    assert cli.main(["--config", path, "read", "--run", "a"]) == 0
    said = capsys.readouterr().out.splitlines()
    assert [line for line in said if "stamp" in line] == [
        "read: no time stamp: Stemplat is off"
    ]


@pytest.mark.parametrize(
    ("code", "end"),
    [(0, ["--", "read/step.json"]), (1, ["--no-files", "the step stopped"])],
)
def test_older_files(
    code: int,
    end: list[str],
    rig: config.Config,
    fake: Maker,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A record names no file of another step, and none of an older result."""
    tool = fake("")
    path = write_config(tmp_path, rig, tool)
    for step in ("read", "annotate"):
        folder = tmp_path / "results" / "a" / step
        folder.mkdir(parents=True)
        (folder / "step.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(cli, "_work", lambda *_: code)
    assert cli.main(["--config", path, "read", "--run", "a"]) == code
    assert log(tool)[1][-2:] == end
