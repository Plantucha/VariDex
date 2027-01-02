# SPDX-License-Identifier: Apache-2.0
"""The config file: each key, each wrong form, and the place of the file."""

from pathlib import Path

import pytest

from varidex import config

EXAMPLE = (Path(__file__).resolve().parents[1] / "config.example.toml").read_text(
    encoding="utf-8"
)


def test_example_is_correct() -> None:
    """The example file holds each key and no other."""
    found = config.parse(EXAMPLE)
    assert found.workers == 4
    assert found.memory_limit_gb == 8.0
    assert found.genome_file == Path("/data/made-up/genome.vcf.gz")
    assert found.tools.bgzip == Path("/opt/made-up/bin/bgzip")
    assert found.stemplat is None


@pytest.mark.parametrize(
    ("old", "new", "word"),
    [
        ("workers = 4", "workers = 4\ncolour = 1", "unknown key colour"),
        ("[tools]", "[tools]\nawk = '/a'", "unknown key tools.awk"),
        ("workers = 4", "", "absent key workers"),
        ("bgzip = ", "# ", "absent key tools.bgzip"),
        ("workers = 4", "workers = 0", "workers must"),
        ("workers = 4", "workers = true", "workers must"),
        ("workers = 4", "workers = 1.5", "workers must"),
        ("gb = 8.0", "gb = '8'", "memory_limit_gb must"),
        ("gb = 8.0", "gb = true", "memory_limit_gb must"),
        ("gb = 8.0", "gb = 0", "memory_limit_gb must"),
        ("gb = 8.0", "gb = nan", "memory_limit_gb must"),
        ("gb = 8.0", "gb = inf", "memory_limit_gb must"),
        ("gb = 8.0", "gb = 1000000", "memory_limit_gb must"),
        ("gb = 8.0", f"gb = {'9' * 400}", "memory_limit_gb must"),
        ('"/data/made-up/genome', '"data/made-up/genome', "genome_file must"),
        ('"/opt/made-up/bin/java"', "5", "java must"),
        ('"/data/made-up/genome', r'"/data/made-up/\u0000genome', "genome_file holds"),
        ("workers = 4", "workers = ", "not correct TOML"),
        ("workers = 4", f"workers = {'9' * 5000}", "not correct TOML"),
        ("workers = 4", f"workers = {'[' * 3000}", "not correct TOML"),
        # The oldest Python 3.13 reads such a deep name, and then the key is unknown.
        ("workers = 4", f"{'a.' * 3000}a = 4", "not correct TOML|unknown key a$"),
        ("workers = 4", "workers = 4\nsex_chromosomes = 'X'", "sex_chromosomes must"),
        (
            "workers = 4",
            "workers = 4\nsex_chromosomes = 'XXXX'",
            "sex_chromosomes must",
        ),
        (
            "workers = 4",
            "workers = 4\nsex_chromosomes = 'XXXY'",
            "sex_chromosomes must",
        ),
    ],
)
def test_wrong_file(old: str, new: str, word: str) -> None:
    """Each wrong form is an error that names the key and not the value."""
    assert old in EXAMPLE
    with pytest.raises(config.ConfigError, match=word) as caught:
        config.parse(EXAMPLE.replace(old, new, 1))
    assert "made-up" not in str(caught.value)


def test_tools_must_be_a_table() -> None:
    """A single value for the tools is an error."""
    text = EXAMPLE.split("[tools]")[0] + "tools = 1\n"
    with pytest.raises(config.ConfigError, match="tools must"):
        config.parse(text)


STAMPS = '[stemplat]\nprogram = "/opt/made-up/stemplat.py"\n'


def test_stemplat() -> None:
    """The table of the time stamps is optional, and it is whole or an error."""
    both = STAMPS + 'store = "/data/made-up/stamps"\n'
    found = config.parse(f"{EXAMPLE}\n{both}").stemplat
    assert found
    assert found.program == Path("/opt/made-up/stemplat.py")
    assert found.store == Path("/data/made-up/stamps")
    for wrong, word in (
        (STAMPS, r"absent key stemplat\.store"),
        (both + "send = true\n", r"unknown key stemplat\.send"),
        (STAMPS + "store = 'stamps'\n", "store must"),
    ):
        with pytest.raises(config.ConfigError, match=word):
            config.parse(f"{EXAMPLE}\n{wrong}")
    with pytest.raises(config.ConfigError, match="stemplat must be a table"):
        config.parse(f"stemplat = 1\n{EXAMPLE}")


def test_load(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The option wins over the variable, and without both there is an error."""
    monkeypatch.delenv(config.CONFIG_VARIABLE, raising=False)
    with pytest.raises(config.ConfigError, match="no config file"):
        config.load(None)
    path = tmp_path / "config.toml"
    with pytest.raises(config.ConfigError, match="not readable"):
        config.load(str(path))
    path.write_text(EXAMPLE, encoding="utf-8")
    monkeypatch.setenv(config.CONFIG_VARIABLE, str(path))
    assert config.load(None).workers == 4
    with pytest.raises(config.ConfigError, match="not readable"):
        config.load(str(tmp_path / "other.toml"))


def test_file_in_a_git_tree(tmp_path: Path) -> None:
    """It refuses a file in a repository, also through a link and in a worktree."""
    tree = tmp_path / "tree"
    (tree / "deep").mkdir(parents=True)
    (tree / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
    path = tree / "deep" / "config.toml"
    path.write_text(EXAMPLE, encoding="utf-8")
    link = tmp_path / "link.toml"
    link.symlink_to(path)
    for name in (path, link):
        with pytest.raises(config.ConfigError, match="outside each git"):
            config.load(str(name))
