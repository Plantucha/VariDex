# SPDX-License-Identifier: Apache-2.0
"""Save a table of the page to the private folder of the run."""

import csv
import os
import time
from pathlib import Path

from varidex.page import changes_sql as sql
from varidex.page.filters import Filters
from varidex.page.results import Results
from varidex.run_folder import FILE_MODE, FOLDER_MODE

FOLDER = "tables"


def _new(folder: Path) -> tuple[Path, int]:
    """Make a file with a free name. Its name tells the time and no filter."""
    moment, number = time.strftime("%Y-%m-%d-%H%M%S"), 1
    while True:
        end = f"-{number}" if number > 1 else ""
        path = folder / f"changes-{moment}{end}.csv"
        try:
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
            return path, os.open(path, flags, FILE_MODE)
        except FileExistsError:
            number += 1


def save(results: Results, run: Path, filters: Filters) -> tuple[Path, int]:
    """Write each line that matches, and return the file with its number of lines.

    The questions read the view `visible`. So a hidden change stands in no saved table.

    Raises:
        OSError: The disk took no file, or not the complete file. No part stays behind.
    """
    folder = run / FOLDER
    folder.mkdir(mode=FOLDER_MODE, exist_ok=True)
    order = sql.SAVED_GENES_SQL if filters.by_gene else sql.SAVED_LINES_SQL
    path, number = _new(folder)
    try:
        with os.fdopen(number, "w", encoding="utf-8", newline="") as file:
            writer, lines = csv.writer(file), 0
            for part in results.stream(order, **filters.values()):
                writer.writerows(part)
                lines += len(part)
    except BaseException:
        path.unlink()
        raise
    return path, lines - 1
