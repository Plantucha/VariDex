# SPDX-License-Identifier: Apache-2.0
"""A run with no network is red for each try to leave the computer."""

import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

import offline

DEV = "Inter-|   Receive\n face |bytes\n"
RUN = ("tools/made_up.py", "run")


class System:
    """A made-up system. It counts what each program does."""

    def __init__(self, net: Path) -> None:
        """Start with one link and no try."""
        self.net = net
        self.counts = {"v4": 0, "v6": 0, "udp": 0, "udp6": 0}
        # What a program adds to the counts, and its exit code.
        self.does: dict[str, tuple[dict[str, int], int]] = {
            offline.NO_ADDRESS: ({"v4": 1}, 7),
            offline.NO_NAME: ({"udp": 8}, 6),
            RUN[0]: ({}, 0),
        }
        self.write()
        (net / "dev").write_text(DEV + "    lo:  0  0\n", encoding="utf-8")

    def write(self) -> None:
        """Write the counts as the system does."""
        (self.net / "snmp").write_text(
            "Ip: Forwarding OutNoRoutes\nIp: 1 {v4}\n"
            "Udp: InDatagrams OutDatagrams\nUdp: 0 {udp}\n".format(**self.counts),
            encoding="utf-8",
        )
        (self.net / "snmp6").write_text(
            "Ip6OutNoRoutes \t{v6}\nUdp6OutDatagrams \t{udp6}\n".format(**self.counts),
            encoding="utf-8",
        )

    def __call__(
        self, command: list[str], **_more: object
    ) -> subprocess.CompletedProcess[Any]:
        """Run a program that is not there."""
        name = command[1] if command[0] == sys.executable else command[-1]
        adds, code = self.does[name]
        for key, value in adds.items():
            self.counts[key] += value
        self.write()
        return subprocess.CompletedProcess(command, code)


@pytest.fixture
def system(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> System:
    """Return a system in which each program does what the test says."""
    made = System(tmp_path)
    monkeypatch.setattr(subprocess, "run", made)
    return made


def test_run_that_stays_local(system: System) -> None:
    """The tries of the tool itself are no fault of the run."""
    assert offline.run_inside(system.net, (RUN, RUN)) == []


@pytest.mark.parametrize(
    ("adds", "code", "fault"),
    [
        ({"v4": 2}, 0, "2 tries to reach another computer"),
        ({"v6": 1}, 0, "1 tries to reach another computer"),
        ({"udp": 1}, 0, "1 tries to look up a name"),
        ({"udp6": 3}, 0, "3 tries to look up a name"),
        ({}, 1, "exit code 1"),
    ],
)
def test_each_fault(
    system: System, adds: dict[str, int], code: int, fault: str
) -> None:
    """A try is red also when the program ends well."""
    system.does[RUN[0]] = (adds, code)
    red = offline.run_inside(system.net, (RUN,))
    assert red == [f"tools/made_up.py run: {fault}"]


def test_second_network(system: System) -> None:
    """With a second link the run proves nothing."""
    with (system.net / "dev").open("a", encoding="utf-8") as file:
        file.write("  eth0:  0  0\n")
    with pytest.raises(offline.CannotLookError, match="2 network links"):
        offline.run_inside(system.net, (RUN,))


@pytest.mark.parametrize("probe", [offline.NO_ADDRESS, offline.NO_NAME])
def test_count_that_does_not_work(system: System, probe: str) -> None:
    """A count that misses the try of the tool would miss each other one."""
    system.does[probe] = ({}, 7)
    with pytest.raises(offline.CannotLookError, match="the count does not see"):
        offline.run_inside(system.net, (RUN,))


def test_exit_codes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The code is 0, 1 or 2, and the output names each fault."""
    monkeypatch.setattr(offline, "run_inside", list)
    assert offline.main(["inside"]) == 0
    monkeypatch.setattr(offline, "run_inside", lambda: ["one fault"])
    assert offline.main(["inside"]) == 1
    assert "RED one fault" in capsys.readouterr().out

    def refuse() -> list[str]:
        raise offline.CannotLookError("made up")

    monkeypatch.setattr(offline, "run_inside", refuse)
    assert offline.main(["inside"]) == 2
    assert "COULD NOT LOOK: made up" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("found", "first"), [("/usr/bin/bwrap", "bwrap"), (None, "sudo")]
)
def test_start(monkeypatch: pytest.MonkeyPatch, found: str | None, first: str) -> None:
    """The tool starts itself again in the new place, and gives its exit code."""
    started: list[list[str]] = []

    def start(command: list[str], **_more: object) -> subprocess.CompletedProcess[str]:
        started.append(command)
        return subprocess.CompletedProcess(command, 5)

    monkeypatch.setattr("shutil.which", lambda _name: found)
    monkeypatch.setattr(subprocess, "run", start)
    assert offline.main(["run"]) == 5
    assert started[0][0] == first
    assert started[0][-3:] == [
        sys.executable,
        str(Path(offline.__file__).resolve()),
        "inside",
    ]
