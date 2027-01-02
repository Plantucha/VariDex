# SPDX-License-Identifier: Apache-2.0
"""Read the one local configuration file.

An error names the key and never the value, because a path can name a person.
"""

import os
import tomllib
from collections.abc import Mapping
from dataclasses import MISSING, dataclass, fields
from pathlib import Path
from typing import Any

from varidex.places import git_tree_of
from varidex.time_stamp import Stemplat

CONFIG_VARIABLE = "VARIDEX_CONFIG"
# No computer has a million gigabytes. A number without an end is a fault of the file.
MOST_MEMORY = 1_000_000


class ConfigError(Exception):
    """The configuration is absent or wrong."""


@dataclass(frozen=True)
class ToolPaths:
    """Path of each outside program."""

    bcftools: Path
    bgzip: Path
    tabix: Path
    fastvep: Path
    java: Path
    pharmcat: Path


@dataclass(frozen=True)
class Config:
    """The settings of one computer."""

    genome_file: Path
    results_folder: Path
    database_folder: Path
    memory_limit_gb: float
    workers: int
    tools: ToolPaths
    sex_chromosomes: str | None = None
    stemplat: Stemplat | None = None


def _check_keys(found: Mapping[str, Any], known: type, where: str) -> None:
    names = {field.name for field in fields(known)}
    unknown = sorted(set(found) - names)
    needed = {field.name for field in fields(known) if field.default is MISSING}
    absent = sorted(needed - set(found))
    if unknown:
        raise ConfigError(f"unknown key {where}{', '.join(unknown)}")
    if absent:
        raise ConfigError(f"absent key {where}{', '.join(absent)}")


def _path(found: Mapping[str, Any], key: str) -> Path:
    value = found[key]
    if not isinstance(value, str) or not Path(value).is_absolute():
        raise ConfigError(f"{key} must be a complete path that starts with /")
    # TOML can hold this character, and no system accepts it in a name.
    if "\0" in value:
        raise ConfigError(f"{key} holds the character NUL")
    return Path(value)


def parse(text: str) -> Config:
    """Turn the text of a configuration file into settings.

    Args:
        text: TOML text with each key of `config.example.toml`.

    Returns:
        The checked settings.

    Raises:
        ConfigError: A key is unknown or absent, or a value has the wrong form.
    """
    try:
        found = tomllib.loads(text)
    # A number with too many digits is another ValueError, and deep lists are the last.
    except (ValueError, RecursionError) as error:
        raise ConfigError("the file is not correct TOML") from error
    _check_keys(found, Config, "")
    tools = found["tools"]
    if not isinstance(tools, dict):
        raise ConfigError("tools must be a table")
    _check_keys(tools, ToolPaths, "tools.")
    memory = found["memory_limit_gb"]
    if isinstance(memory, bool) or not isinstance(memory, int | float):
        raise ConfigError("memory_limit_gb must be a number")
    if not 0 < memory < MOST_MEMORY:
        raise ConfigError(f"memory_limit_gb must be above 0 and below {MOST_MEMORY}")
    workers = found["workers"]
    if isinstance(workers, bool) or not isinstance(workers, int) or workers < 1:
        raise ConfigError("workers must be a whole number from 1")
    sex = found.get("sex_chromosomes")
    if sex not in (None, "XX", "XY"):
        raise ConfigError("sex_chromosomes must be XX or XY")
    stamps = found.get("stemplat")
    if stamps is not None:
        if not isinstance(stamps, dict):
            raise ConfigError("stemplat must be a table")
        _check_keys(stamps, Stemplat, "stemplat.")
        stamps = Stemplat(**{key: _path(stamps, key) for key in stamps})
    return Config(
        genome_file=_path(found, "genome_file"),
        results_folder=_path(found, "results_folder"),
        database_folder=_path(found, "database_folder"),
        memory_limit_gb=float(memory),
        workers=workers,
        sex_chromosomes=sex,
        stemplat=stamps,
        tools=ToolPaths(**{key: _path(tools, key) for key in tools}),
    )


def load(option: str | None) -> Config:
    """Load the settings from the file of `--config` or of `VARIDEX_CONFIG`.

    Args:
        option: Value of `--config`. It wins over the variable.

    Returns:
        The checked settings.

    Raises:
        ConfigError: Nobody names a file, or the file is inside a git working tree,
            or it is not readable, or its content is wrong.
    """
    name = option or os.environ.get(CONFIG_VARIABLE)
    if not name:
        raise ConfigError(f"no config file: use --config or {CONFIG_VARIABLE}")
    path = Path(name)
    if git_tree_of(path):
        raise ConfigError("the file must be outside each git working tree")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise ConfigError("the file is not readable") from error
    return parse(text)
