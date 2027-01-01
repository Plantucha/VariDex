# SPDX-License-Identifier: Apache-2.0
"""Write a complete answer as one text, so that a test sees each part of it."""

from varidex.rules.answer import Answer


def full(answer: Answer) -> str:
    """Give the rule, the state, the reason and the strength, then the open points.

    Each fact stands on its own line, with its source and its version.
    """
    head = f"{answer.rule} {answer.state} {answer.reason} {answer.strength or '-'}"
    if answer.not_checked:
        head += f" | {' '.join(answer.not_checked)}"
    facts = [f"{one.source} {one.version}: {one.value}" for one in answer.evidence]
    return "\n".join([head, *facts])
