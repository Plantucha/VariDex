# SPDX-License-Identifier: Apache-2.0
"""What each view gets: the finished run, its tables and the texts."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from varidex import databases
from varidex.config import Config
from varidex.page import results, unread
from varidex.page.results import Results
from varidex.page.texts import Texts
from varidex.page.unread import Unread
from varidex.run_folder import RunFolder, StepError

STEPS = ("read", "annotate", "rules")


@dataclass(frozen=True)
class Run:
    """A finished run.

    Attributes:
        name: Name of the run folder.
        folder: The folder.
        depends_on: What each step depended on, from its `step.json`. The entry `page`
            names the databases that only the page reads.
    """

    name: str
    folder: Path
    depends_on: Mapping[str, Mapping[str, Any]]

    def versions(self, kind: str) -> dict[str, str]:
        """Give the versions of the tools or the databases of all steps."""
        found: dict[str, str] = {}
        for facts in self.depends_on.values():
            found |= facts.get(kind, {})
        return dict(sorted(found.items()))

    @property
    def rules(self) -> str:
        """The name of the rules, without the check sum of their file."""
        return str(self.depends_on["rules"]["rules_version"]).rsplit(", ", 1)[0]


@dataclass(frozen=True)
class Book:
    """The run, what it says, and the texts of the page."""

    run: Run
    results: Results
    texts: Texts
    unread: Unread

    @property
    def clinvar_day(self) -> str:
        """The day of the ClinVar file."""
        return self.run.versions("databases")["clinvar"].split(" ")[0]


def open_run(results: Path, name: str, texts: Texts) -> Run:
    """Open a run and refuse one that is not finished.

    Raises:
        StepError: A step of the run is not done, another program made it, or its
            files changed. The page would then show too little, or an old answer.
    """
    run = RunFolder(results, name)
    try:
        facts = {step: run.finished(step)["depends_on"] for step in STEPS}
    except StepError as error:
        raise StepError(texts("server.not_ready", reason=str(error))) from None
    return Run(name, run.folder, facts)


def load(config: Config, name: str, texts: Texts) -> Book:
    """Open a finished run with the databases that only the page reads.

    Raises:
        StepError: A step of the run is not done, or it used another rules file or
            another version of a database. The page would then explain the answers
            with the wrong limits or facts.
        DatabaseError: A database of the page is absent.
    """
    run = open_run(config.results_folder, name, texts)
    found = databases.find(config, (*results.DATABASES, *unread.DATABASES))
    used = run.versions("databases")
    for source, version in found.versions.items():
        if used.get(source, version) != version:
            raise StepError(texts("server.other_database", name=source))
    facts = {**run.depends_on, "page": {"databases": found.versions}}
    run = replace(run, depends_on=facts)
    made = Results(run.folder, found.folders)
    now = f"{made.rulebook.version}, {made.rulebook.checksum}"
    if run.depends_on["rules"]["rules_version"] != now:
        raise StepError(texts("server.other_rules"))
    count = Unread(run.folder, found.folders, made.rulebook)
    return Book(run, made, texts, count)
