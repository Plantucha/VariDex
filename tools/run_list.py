# SPDX-License-Identifier: Apache-2.0
"""Write the file list of a step again, after a test changed its tables on purpose.

The program never does this. It refuses a step whose files changed.
"""

import json
from pathlib import Path

from varidex import step_files
from varidex.run_folder import STEP_FILE


def write_list(step: Path) -> None:
    """Put the files that the folder of a step has now into its `step.json`."""
    place = step / STEP_FILE
    facts = json.loads(place.read_text("utf-8"))
    facts["files"] = step_files.make_list(step, STEP_FILE)
    place.write_text(json.dumps(facts, indent=2, sort_keys=True) + "\n", "utf-8")
