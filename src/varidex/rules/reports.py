# SPDX-License-Identifier: Apache-2.0
"""Read the class of a ClinVar record, word by word."""

import re

# Whole words between `|` and `/`. A search in the text would also find the conflicts.
CLASSES = (
    "Pathogenic",
    "Likely_pathogenic",
    "Pathogenic,_low_penetrance",
    "Likely_pathogenic,_low_penetrance",
)
AGAINST = (
    "Conflicting_classifications_of_pathogenicity",
    "Benign",
    "Likely_benign",
    "Uncertain_significance",
)


def harmful_classes(significance: str | None) -> frozenset[str]:
    """Give the harmful classes of a record. A record that disagrees gives none."""
    words = set(re.split(r"[|/]", significance or ""))
    return frozenset() if words & set(AGAINST) else frozenset(words & set(CLASSES))
