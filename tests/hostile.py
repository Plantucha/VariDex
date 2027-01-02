# SPDX-License-Identifier: Apache-2.0
"""The one seed of a test run: for the order of the tests and for their made-up input.

The same number gives the same run again. Without one, each run has its own.
"""

import hashlib
import os
import secrets
from collections.abc import Callable

from hypothesis import HealthCheck, seed, settings

ORDER = os.environ.get("VARIDEX_TEST_ORDER") or secrets.token_hex(4)
# A long run makes this many times more input of each kind.
TIMES = int(os.environ.get("VARIDEX_TEST_TIMES") or 1)
Test = Callable[..., None]


def mixed(name: str) -> str:
    """Return a place in the order of this run for a name."""
    return hashlib.sha256(f"{ORDER} {name}".encode()).hexdigest()


def tries(count: int) -> Callable[[Test], Test]:
    """Run a test with this number of made-up inputs, which the seed chooses.

    It keeps no file with old failures: an input that broke the program once becomes
    a fixed test. There is no time limit, because a slow computer is no fault.
    """

    def wrap(test: Test) -> Test:
        named = seed(int(mixed(test.__name__), 16))(test)
        return settings(
            max_examples=count * TIMES,
            deadline=None,
            database=None,
            suppress_health_check=[HealthCheck.too_slow],
        )(named)

    return wrap
