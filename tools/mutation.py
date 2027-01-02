# SPDX-License-Identifier: Apache-2.0
"""Change the program in one small place, and see if a test fails.

    mutation.py changed [--part 1/4] [--minutes 7]
    mutation.py all [--part 1/4] [--minutes 330]

`changed` takes each unit that differs from `main`. `all` takes the judge and the
reader. A change that no test finds is red, unless `tests/mutation-list.toml` names it
with a reason. An entry of this list that is no longer true is red too. First and last,
the tool tests itself. Exit code: 0 is good, 1 is red, 2 says that it could not look.
"""

from __future__ import annotations

import argparse
import ast
import os
import queue
import re
import sys
import tempfile
import time
import tomllib
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import coverage

from mutants import Mutant, Unit, mutants, read_units
from mutation_tree import LATE_CODE, CannotLookError, Tree, ask_git, copy_files

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "src/varidex"
LIST = "tests/mutation-list.toml"
KEYS = ("file", "unit", "old", "new", "reason")
# The files of `all`. The other ones get a test only when they change.
ALL = re.compile(
    rf"{SOURCE}/(?:rules/\w+|judge\w*|read\w*|reference|quality|transcripts)\.py"
)
# These test the other tools and start the long checks. They say nothing of the program.
TOOL_TESTS = {
    "test_checks",
    "test_gates",
    "test_genome_guard",
    "test_mutants",
    "test_mutation",
    "test_walk",
}
CONTROL = (f"{SOURCE}/quality.py", "tests/test_quality.py")
# A change can make a loop with no end. A late run is ten times as long as it was.
SLOWEST = 10
SHORTEST = 60.0
# A reason has this number of words or more.
WORDS = 3
# The run tells its state after this number of changes.
STEP = 50
# The limits of the two jobs on GitHub are 10 and 350 minutes.
MINUTES = {"changed": 7.0, "all": 330.0}
FOUND, LISTED, OPEN, LATE = "found", "listed", "open", "out of time"
NO_START = ("while loading conftest", "error during collection", "errors during coll")
NOTHING: frozenset[int] = frozenset()


@dataclass(frozen=True)
class KnownTest:
    """One file with tests, its time, and what it uses of the program."""

    name: str
    seconds: float
    lines: dict[str, frozenset[int]]
    names: frozenset[str] = frozenset()


def read_changes(text: str) -> dict[str, list[tuple[int, int]]]:
    """Read the changed lines of each file from a diff with no lines around them."""
    changes: dict[str, list[tuple[int, int]]] = {}
    file = ""
    for line in text.splitlines():
        if line.startswith("+++ "):
            file = line.removeprefix("+++ ").removeprefix("b/").rstrip("\t")
        elif place := re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", line):
            first, count = int(place[1]), int(place[2] or 1)
            # Where lines only went away, git names the line before. The place is empty.
            start = first if count else first + 1
            changes.setdefault(file, []).append((start, start + count - 1))
    return changes


def is_changed(unit: Unit, places: list[tuple[int, int]]) -> bool:
    """Tell if a unit holds a changed line, or a place where lines went away."""
    return any(first <= unit.last and unit.first <= last for first, last in places)


def ends(units: list[Unit], places: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Give the last line of each unit that can end where lines went away.

    Git does not tell if such a line was the last one of the unit or stood after it.
    """
    gaps = [last for first, last in places if last < first]
    before = ([unit.last for unit in units if unit.last <= gap] for gap in gaps)
    return [(max(lines), max(lines)) for lines in before if lines]


def read_sources(root: Path) -> dict[str, str]:
    """Read each file of the program."""
    return {
        str(path.relative_to(root)): path.read_text(encoding="utf-8")
        for path in sorted((root / SOURCE).rglob("*.py"))
    }


def choose(
    sources: dict[str, str], places: dict[str, list[tuple[int, int]]] | None
) -> dict[str, list[Unit]]:
    """Choose the units of this run: the changed ones, or all of the fixed files."""
    chosen = {}
    for file, text in sources.items():
        if places is None:
            found = read_units(text) if ALL.fullmatch(file) else []
        else:
            lines = places.get(file, [])
            units = read_units(text)
            lines = [*lines, *ends(units, lines)]
            found = [unit for unit in units if is_changed(unit, lines)]
        if found:
            chosen[file] = found
    return chosen


def changed_places() -> dict[str, list[tuple[int, int]]]:
    """Ask git for each line that differs from the newest shared commit of `main`."""
    base = ask_git("merge-base", "origin/main", "HEAD").strip()
    if base == ask_git("rev-parse", "HEAD").strip():
        # This is `main` itself. Its first parent is the state before the last merge.
        base = ask_git("rev-parse", "HEAD^1").strip()
    return read_changes(ask_git("diff", "--unified=0", base, "--", SOURCE))


class Chooser:
    """Choose the test files that run a unit, with the best one first."""

    def __init__(self, sources: dict[str, str], tests: list[KnownTest]) -> None:
        """Note which unit uses which name."""
        self.tests = tests
        self.users: dict[str, list[tuple[str, Unit]]] = {}
        for file, text in sources.items():
            for unit in read_units(text):
                for name in _used(unit.node):
                    self.users.setdefault(name, []).append((file, unit))
        # The file that found the last change of a unit often finds the next one.
        self.last: dict[tuple[str, str], str] = {}

    def _bodies(
        self, file: str, unit: Unit
    ) -> tuple[list[tuple[str, range]], set[str]]:
        """Return the lines that run this unit, and the constants that hold it.

        A constant runs where a name uses it.
        """
        bodies: list[tuple[str, range]] = []
        seen: set[tuple[str, str]] = set()
        constants: set[str] = set()
        waiting = [(file, unit)]
        while waiting:
            place, one = waiting.pop()
            if (place, one.name) in seen:
                continue
            seen.add((place, one.name))
            if isinstance(one.node, ast.FunctionDef | ast.AsyncFunctionDef):
                bodies.append((place, _body(one.node)))
            else:
                names = _names(one)
                constants.update(names)
                for name in names:
                    waiting += self.users.get(name, [])
        return bodies, constants

    def choose(self, mutant: Mutant, unit: Unit) -> list[KnownTest]:
        """Return the test files for one change, the quickest good ones first."""
        bodies, constants = self._bodies(mutant.file, unit)
        fit = [
            test
            for test in self.tests
            if test.names & constants
            or any(test.lines.get(file, NOTHING) & set(body) for file, body in bodies)
        ]
        stem = Path(mutant.file).stem
        last = self.last.get((mutant.file, mutant.unit))

        def order(test: KnownTest) -> tuple[bool, bool, bool, bool, float]:
            return (
                test.name != last,
                not test.names & constants,
                mutant.line not in test.lines.get(mutant.file, NOTHING),
                stem not in test.name,
                test.seconds,
            )

        return sorted(fit or self.tests, key=order)


def _body(node: ast.FunctionDef | ast.AsyncFunctionDef) -> range:
    """Return the lines of a function without its head."""
    return range(node.body[0].lineno, (node.end_lineno or node.lineno) + 1)


def _used(node: ast.AST) -> set[str]:
    """Return each name that some code uses."""
    names = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
    return names | {n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute)}


def read_tests(trees: queue.Queue[Tree], processes: int) -> list[KnownTest]:
    """Run each test file with no change, and note the lines that it runs."""

    def look(name: str) -> KnownTest:
        tree = trees.get()
        try:
            data = tree.folder / f"{Path(name).stem}.coverage"
            start = time.monotonic()
            code, text = tree.run(
                [name], 600, f"--cov={SOURCE}", "--cov-report=", data=data
            )
            seconds = time.monotonic() - start
            lines = _read_lines(data, tree.folder / "files") if code == 0 else {}
        finally:
            trees.put(tree)
        if code != 0:
            raise CannotLookError(f"{name} fails with no change:\n{text[-3000:]}")
        text = (ROOT / name).read_text(encoding="utf-8")
        return KnownTest(name, seconds, lines, frozenset(_used(ast.parse(text))))

    names = sorted(
        str(path.relative_to(ROOT))
        for path in (ROOT / "tests").glob("test_*.py")
        if path.stem not in TOOL_TESTS
    )
    with ThreadPoolExecutor(processes) as pool:
        return list(pool.map(look, names))


def _names(unit: Unit) -> set[str]:
    """Return the names that one unit sets, without the class before a name."""
    return {name.split(".")[-1] for name in unit.name.split(", ")}


def asks_program(test: KnownTest, sources: dict[str, str]) -> bool:
    """Tell if a test file runs a function, or names a constant.

    An import alone runs only the lines outside of the functions.
    """
    for file, text in sources.items():
        for unit in read_units(text):
            if not isinstance(unit.node, ast.FunctionDef | ast.AsyncFunctionDef):
                if test.names & _names(unit):
                    return True
            elif test.lines.get(file, NOTHING) & set(_body(unit.node)):
                return True
    return False


def _read_lines(data: Path, root: Path) -> dict[str, frozenset[int]]:
    """Read the lines that one test file ran."""
    found = coverage.CoverageData(str(data))
    found.read()
    return {
        str(Path(file).resolve().relative_to(root.resolve())): frozenset(
            found.lines(file) or ()
        )
        for file in found.measured_files()
    }


@dataclass
class Report:
    """The answer for each change."""

    answers: dict[Mutant, str] = field(default_factory=dict)
    units: int = 0
    not_tested: int = 0
    stale: list[str] = field(default_factory=list)

    def red(self) -> bool:
        """Tell if something is open."""
        return bool(self.stale or self.not_tested or OPEN in self.answers.values())

    def write(self) -> None:
        """Print what is no longer true in the list, and then the numbers."""
        for line in self.stale:
            print(f"STALE {line}")
        counts = Counter(self.answers.values())
        numbers = ", ".join(f"{counts[a]} {a}" for a in (FOUND, LATE, LISTED, OPEN))
        print(
            f"mutation: {len(self.answers)} changes of {self.units} units: {numbers}, "
            f"{self.not_tested} not tested"
        )


def tell(mutant: Mutant, answer: str) -> None:
    """Print a change that is open or late, as an entry of the list."""
    said = "the tests did not end" if answer == LATE else "no test finds this change"
    text = f"{answer.upper()} {mutant.file}:{mutant.line}: {said}\n"
    words = zip(KEYS, (*mutant.key, ""), strict=True)
    text += "\n".join(("[[change]]", *(f"{key} = {quote(one)}" for key, one in words)))
    print(text, flush=True)


def quote(text: str) -> str:
    """Write a text for a TOML file."""
    if "'" not in text:
        return f"'{text}'"
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def read_list(text: str) -> dict[tuple[str, ...], str]:
    """Read the changes that no test can find, each one with its reason."""
    known: dict[tuple[str, ...], str] = {}
    for entry in tomllib.loads(text).get("change", []):
        if set(entry) != set(KEYS):
            raise CannotLookError(f"{LIST}: an entry has not the five keys: {entry}")
        key = tuple(entry[name] for name in KEYS[:-1])
        if len(entry["reason"].split()) < WORDS or key in known:
            raise CannotLookError(f"{LIST}: no reason, or a second time: {key}")
        known[key] = entry["reason"]
    return known


def find_lost(
    sources: dict[str, str], known: dict[tuple[str, ...], str]
) -> Iterator[str]:
    """Yield each entry of the list that names no change of the program."""
    for file in sorted({key[0] for key in known}):
        text = sources.get(file, "")
        there = {mutant.key for mutant in mutants(file, text, read_units(text))}
        for key in known:
            if key[0] == file and key not in there:
                yield f"{LIST} names a change that is not there: {' | '.join(key)}"


def ask_tests(tree: Tree, tests: list[KnownTest]) -> tuple[str, str]:
    """Run the tests on a changed program. First the best file, then the other ones.

    Returns:
        The answer, and the name of the test file that failed.
    """
    for part in (tests[:1], tests[1:]):
        if not part:
            continue
        limit = max(SHORTEST, SLOWEST * sum(test.seconds for test in part))
        code, text = tree.run([test.name for test in part], limit, "--no-cov")
        if code == LATE_CODE:
            return LATE, ""
        if code == 1 or (code in (2, 4) and any(word in text for word in NO_START)):
            names = re.findall(r"(?m)^(?:FAILED|ERROR) (tests/\w+\.py)", text)
            return FOUND, names[0] if names else ""
        if code != 0:
            raise CannotLookError(f"the tests stopped with {code}:\n{text[-3000:]}")
    return OPEN, ""


def test_itself(tree: Tree, sources: dict[str, str]) -> None:
    """Prove that the tool sees a broken program and a good one."""
    file, test = CONTROL
    text = sources[file]
    tests = [KnownTest(test, 1.0, {})]
    broken = mutants(file, text, read_units(text))[0]
    for what, new, right in (
        ("a comment", text + "# No change.\n", OPEN),
        (f"the change {broken.new}", broken.apply(text), FOUND),
    ):
        tree.write(file, new)
        answer, _ = ask_tests(tree, tests)
        tree.write(file, text)
        if answer != right:
            raise CannotLookError(f"{what} in {file} gives {answer} and not {right}")


@dataclass
class Work:
    """The parts that each process of a run shares."""

    sources: dict[str, str]
    trees: queue.Queue[Tree]
    chooser: Chooser
    known: dict[tuple[str, ...], str]
    end: float
    look_again: bool

    def answer(self, mutant: Mutant, unit: Unit) -> str | None:
        """Return the answer for one change, or nothing after the last minute."""
        listed = mutant.key in self.known
        if listed and not self.look_again:
            return LISTED
        tree = self.trees.get()
        try:
            if time.monotonic() > self.end:
                return None
            text = self.sources[mutant.file]
            tree.write(mutant.file, mutant.apply(text))
            tests = self.chooser.choose(mutant, unit)
            answer, test = ask_tests(tree, tests)
            tree.write(mutant.file, text)
        finally:
            self.trees.put(tree)
        self.chooser.last[mutant.file, mutant.unit] = test
        if listed and answer == OPEN:
            return LISTED
        if answer != FOUND:
            tell(mutant, answer)
        return answer


def examine(options: argparse.Namespace, folder: Path) -> Report:
    """Do one run."""
    end = time.monotonic() + 60 * options.minutes
    part, parts = read_part(options.part)
    sources = read_sources(ROOT)
    known = read_list((ROOT / LIST).read_text(encoding="utf-8"))
    report = Report(stale=list(find_lost(sources, known)))
    chosen = choose(sources, changed_places() if options.what == "changed" else None)
    report.units = sum(len(found) for found in chosen.values())
    trees: queue.Queue[Tree] = queue.Queue()
    for number in range(options.processes):
        trees.put(copy_files(folder / str(number)))
    first = trees.get()
    test_itself(first, sources)
    trees.put(first)
    if options.what == "all" and not chosen:
        raise CannotLookError("no unit of the judge or the reader is there")
    jobs = [
        (mutant, unit)
        for file, found in chosen.items()
        for unit in found
        for mutant in mutants(file, sources[file], [unit])
    ]
    if not (jobs := jobs[part - 1 :: parts]):
        return report
    tests = read_tests(trees, options.processes)
    tests = [test for test in tests if asks_program(test, sources)]
    chooser = Chooser(sources, tests)
    work = Work(sources, trees, chooser, known, end, options.what == "all")
    with ThreadPoolExecutor(options.processes) as pool:
        answers = []
        for answer in pool.map(lambda job: work.answer(*job), jobs):
            answers.append(answer)
            if len(answers) % STEP == 0:
                print(f"{len(answers)} of {len(jobs)} changes", flush=True)
    for (mutant, _), answer in zip(jobs, answers, strict=True):
        if answer is None:
            report.not_tested += 1
            continue
        report.answers[mutant] = answer
        if answer in (FOUND, LATE) and mutant.key in known:
            report.stale.append(f"a test finds this now: {' | '.join(mutant.key)}")
    # A full disk makes each test fail. So the unchanged program must still pass.
    test_itself(first, sources)
    return report


def read_part(text: str) -> tuple[int, int]:
    """Read a part such as 1/4."""
    words = re.fullmatch(r"([1-9]\d*)/([1-9]\d*)", text)
    if words is None or int(words[1]) > int(words[2]):
        raise CannotLookError(f"{text} is no part: write 1/4 for the first of four")
    return int(words[1]), int(words[2])


def main(argv: list[str] | None = None) -> int:
    """Return 0 after a good run, 1 after a red one, and 2 without a look."""
    parser = argparse.ArgumentParser(description="Test the tests of the program.")
    parser.add_argument("what", choices=["changed", "all"])
    parser.add_argument(
        "--part", default=os.environ.get("MUTATION_PART", "1/1"), help="such as 1/4"
    )
    parser.add_argument("--minutes", type=float, help="the limit of the run")
    parser.add_argument("--processes", type=int, default=4)
    options = parser.parse_args(argv)
    if options.minutes is None:
        options.minutes = MINUTES[options.what]
    try:
        with tempfile.TemporaryDirectory(prefix="mutation-") as folder:
            report = examine(options, Path(folder))
    except CannotLookError as error:
        print(f"mutation: COULD NOT LOOK: {error}")
        return 2
    report.write()
    return 1 if report.red() else 0


if __name__ == "__main__":
    sys.exit(main())
