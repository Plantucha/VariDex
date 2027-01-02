# SPDX-License-Identifier: Apache-2.0
"""The command `varidex`."""

import argparse
import contextlib
import sys

from varidex import __version__, annotate, config, explain, judge, reader, setup_check
from varidex.databases import DatabaseError
from varidex.page import book as page_book
from varidex.page import server, views
from varidex.page import texts as page_texts
from varidex.run_folder import RunFolder, RunFolderError, StepError
from varidex.time_stamp import Stamp

NOT_BUILT = 2
LAST_PORT = 65_535
# The steps that work, and what each one proved when it ends.
DONE = {
    "read": (reader.read_genome, "each input row has its place"),
    "annotate": (annotate.annotate_genome, "each change has its answers"),
    "rules": (judge.judge_genome, "each rule answered for each change"),
}
STEPS = {
    "run": "do each step that is not finished",
}


def _port(word: str) -> int:
    """Read the number of a port, or refuse it with a reason."""
    if not (word.isascii() and word.isdigit() and int(word) <= LAST_PORT):
        raise argparse.ArgumentTypeError(f"a port is a number from 0 to {LAST_PORT}")
    return int(word)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="varidex",
        description="Reads one whole genome on this computer. It gives no diagnosis.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--config", help="local configuration file")
    commands = parser.add_subparsers(dest="command", required=True)
    read = commands.add_parser("read", help="turn the genome file into tables")
    read.add_argument("--run", default="genome", help="name of the run folder")
    annotated = commands.add_parser(
        "annotate", help="add gene, effect, frequency and reports"
    )
    annotated.add_argument("--run", default="genome", help="name of the run folder")
    rules = commands.add_parser("rules", help="answer each rule of the guideline")
    rules.add_argument("--run", default="genome", help="name of the run folder")
    explained = commands.add_parser("explain", help="show each rule for one change")
    explained.add_argument("change", help="the change, as chr1-12345-A-G")
    explained.add_argument("--run", default="genome", help="name of the run folder")
    page = commands.add_parser("page", help="show a finished run on a local page")
    page.add_argument("--run", default="genome", help="name of the run folder")
    page.add_argument("--port", type=_port, default=0, help="port; 0 takes a free one")
    for name, text in STEPS.items():
        commands.add_parser(name, help=f"{text} (not built yet)")
    setup = commands.add_parser("check-setup", help="look at each tool and database")
    words = "compare the SHA-256 of each database file too; this takes some minutes"
    setup.add_argument("--read-files", action="store_true", help=words)
    return parser


def _do(command: str, settings: config.Config, run: str) -> int:
    """Do one step between the two records of a time stamp.

    The first record names the databases, and the last one names the files of the step.
    No record names the genome file: `step.json` of `read` holds its checksum.
    """
    databases = settings.database_folder
    facts = list(databases.glob("*/SOURCE.json"))
    stamp = Stamp(settings.stemplat, f"varidex-{command}", databases, facts)
    code = _work(command, settings, run)
    folder = settings.results_folder / run
    made = [] if code else [p for p in (folder / command).rglob("*") if p.is_file()]
    print(f"{command}: {stamp.end(folder, made, 'the step stopped')}")
    return code


def _work(command: str, settings: config.Config, run: str) -> int:
    """Do the work of a step. It prints the place of the file and no count."""
    work, proof = DONE[command]
    try:
        new = work(settings, RunFolder(settings.results_folder, run))
    except (StepError, DatabaseError, RunFolderError) as error:
        print(f"{command}: {error}", file=sys.stderr)
        if isinstance(error, StepError) and error.numbers:
            print(
                f"the numbers are in {command}.faults.json of the run", file=sys.stderr
            )
        return 1
    except OSError as error:
        print(f"{command}: a file is not readable ({error.strerror})", file=sys.stderr)
        return 1
    word = proof if new else "nothing changed"
    print(f"{command}: done, {word}; the counts are in step.json of the run")
    return 0


def _explain(settings: config.Config, run: str, change: str) -> int:
    """Show one change on the screen."""
    try:
        print(explain.explain(RunFolder(settings.results_folder, run), change))
    except (StepError, RunFolderError) as error:
        print(f"explain: {error}", file=sys.stderr)
        return 1
    return 0


def _page(settings: config.Config, run: str, port: int) -> int:
    """Show a finished run until the person stops the program."""
    texts = page_texts.load()
    try:
        book = page_book.load(settings, run, texts)
        shell = views.shell(run, texts)
    except (StepError, RunFolderError, DatabaseError) as error:
        print(error, file=sys.stderr)
        return 1
    except OSError as error:
        print(f"page: cannot read a file ({error.strerror})", file=sys.stderr)
        return 1
    try:
        local = server.PageServer(views.Views(book), shell, texts, port)
    except OSError as error:
        print(f"page: the port is not free ({error.strerror})", file=sys.stderr)
        return 1
    # Ctrl+C can come as soon as the person sees the address.
    with local, contextlib.suppress(KeyboardInterrupt):
        print(texts("server.open"), local.address, sep="\n", flush=True)
        local.serve_forever()
    return 0


def main(argv: list[str] | None = None) -> int:
    """Run the command.

    Args:
        argv: Words after the command name. None takes them from the command line.

    Returns:
        0 for success, 1 for a setup that is not ready, 2 for a step that is not built.
    """
    options = _parser().parse_args(argv)
    if options.command in STEPS:
        print(f"varidex {options.command}: not built yet", file=sys.stderr)
        return NOT_BUILT
    try:
        settings = config.load(options.config)
    except config.ConfigError as error:
        print(f"config: {error}", file=sys.stderr)
        return 1
    if options.command in DONE:
        return _do(options.command, settings, options.run)
    if options.command == "explain":
        return _explain(settings, options.run, options.change)
    if options.command == "page":
        return _page(settings, options.run, options.port)
    states = setup_check.check(settings, read=options.read_files)
    print(setup_check.report(states))
    return 0 if all(state.ready for state in states) else 1
