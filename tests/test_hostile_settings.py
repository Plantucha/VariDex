# SPDX-License-Identifier: Apache-2.0
"""Made-up settings files: each one gives right settings or a named error."""

import json
import math
from dataclasses import fields
from pathlib import Path

import pytest
from hostile import tries
from hypothesis import given
from hypothesis import strategies as st

from varidex import config

# Each made-up value holds this word, so a message that repeats a value shows itself.
MARK = "qzq"
Values = dict[str, str]

LETTERS = st.characters(codec="utf-8", exclude_categories=["Cc", "Cs"])
PATHS = st.text(LETTERS, max_size=8).map(
    lambda end: json.dumps(f"/{MARK}{end}", ensure_ascii=False)
)
ODD = st.one_of(
    st.text(max_size=8).map(lambda text: json.dumps(MARK + text)),
    st.integers().map(str),
    st.floats().map(str),
    st.sampled_from(["true", "[]", "{}", "2027-01-01", "-0.0", "1e999", "[[[1]]]"]),
)
TOOLS = [field.name for field in fields(config.ToolPaths)]
RIGHT = {
    "genome_file": PATHS,
    "results_folder": PATHS,
    "database_folder": PATHS,
    "memory_limit_gb": st.floats(0.5, 64).map(str),
    "workers": st.integers(1, 64).map(str),
    **{f"tools.{name}": PATHS for name in TOOLS},
}
OPTIONAL = {
    "sex_chromosomes": st.sampled_from(['"XX"', '"XY"']),
    "stemplat.program": PATHS,
    "stemplat.store": PATHS,
}


def read(text: str) -> config.Config | None:
    """Read settings. Give None for the named error, which repeats no value."""
    try:
        return config.parse(text)
    except config.ConfigError as error:
        words = str(error)
    assert MARK not in words
    return None


def check(found: config.Config) -> None:
    """Look at each value that the program uses later."""
    paths = [found.genome_file, found.results_folder, found.database_folder]
    paths += [getattr(found.tools, name) for name in TOOLS]
    for path in paths:
        assert isinstance(path, Path)
        assert path.is_absolute()
        assert "\0" not in str(path)
    assert math.isfinite(found.memory_limit_gb)
    assert found.memory_limit_gb > 0
    assert type(found.workers) is int
    assert found.workers >= 1
    assert found.sex_chromosomes in {None, "XX", "XY"}


def written(values: Values) -> str:
    """Write the values as the text of a settings file."""
    return "".join(f"{key} = {value}\n" for key, value in values.items())


@tries(300)
@given(st.text())
def test_any_text(text: str) -> None:
    """A text that is no settings file gives the named error."""
    assert read(text) is None


@tries(100)
@given(st.fixed_dictionaries(RIGHT))
def test_right_values(right: Values) -> None:
    """Each right value comes back as it stands in the file."""
    found = read(written(right))
    assert found is not None
    check(found)
    assert found.genome_file == Path(json.loads(right["genome_file"]))
    assert found.tools.java == Path(json.loads(right["tools.java"]))
    assert str(found.memory_limit_gb) == right["memory_limit_gb"]
    assert str(found.workers) == right["workers"]


@tries(300)
@given(
    st.fixed_dictionaries(RIGHT, optional=OPTIONAL),
    st.dictionaries(st.sampled_from([*RIGHT, *OPTIONAL]), ODD, max_size=2),
    st.sets(st.sampled_from(sorted(RIGHT)), max_size=1),
)
def test_odd_values(right: Values, odd: Values, absent: set[str]) -> None:
    """A wrong value never comes through into the settings."""
    values = {key: text for key, text in (right | odd).items() if key not in absent}
    found = read(written(values))
    if found is None:
        return
    assert not absent
    check(found)


@tries(100)
@given(st.binary())
def test_any_bytes(tmp_path_factory: pytest.TempPathFactory, content: bytes) -> None:
    """A file with any bytes gives the named error."""
    path = tmp_path_factory.mktemp("settings") / "config.toml"
    path.write_bytes(content)
    with pytest.raises(config.ConfigError):
        config.load(str(path))
