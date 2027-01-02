# SPDX-License-Identifier: Apache-2.0
"""The guard reads what git holds: index, commit, history and commit text."""

import re
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest
from conftest import Git
from test_guard_rules import POINTER

import genome_guard
import guard_rules

ROOT = Path(__file__).resolve().parents[1]
NOTES = "notes\n\nFleet-Session: Made-Up"
TABLE = "".join(f"rs{n}\t1\t{n}\tAG\n" for n in range(1000, 1030))


def guard(*args: str) -> int:
    """Run the guard in this process."""
    return genome_guard.main(list(args))


def plant_vcf(folder: Path, person: Path) -> str:
    """Plant the genome file of the made-up person."""
    shutil.copy(person / "genome.vcf.gz", folder / "plant.vcf.gz")
    return "plant.vcf.gz"


def plant_zip(folder: Path, person: Path) -> str:
    """Plant a zip under a clean name."""
    with zipfile.ZipFile(folder / "plant.txt", "w") as file:
        file.write(person / "genes.gff3", "genes.gff3")
    return "plant.txt"


def plant_table(folder: Path, _person: Path) -> str:
    """Plant a made-up genotype table."""
    (folder / "table.txt").write_text(TABLE, encoding="utf-8")
    return "table.txt"


def plant_pointer(folder: Path, _person: Path) -> str:
    """Plant a made-up file of Git LFS under a clean name."""
    (folder / "notes.txt").write_text(POINTER, encoding="utf-8")
    return "notes.txt"


def plant_filter(folder: Path, _person: Path) -> str:
    """Plant the line that turns Git LFS on."""
    (folder / ".gitattributes").write_text("*.txt filter=lfs\n", encoding="utf-8")
    return ".gitattributes"


PLANTS = [plant_vcf, plant_zip, plant_table, plant_pointer, plant_filter]


@pytest.fixture
def tooled(repo: Path, git: Git) -> Path:
    """Return a repository that holds the real tools."""
    shutil.copytree(
        ROOT / "tools", repo / "tools", ignore=shutil.ignore_patterns("__pycache__")
    )
    git("add", "tools")
    assert git("commit", "-q", "-m", "tools").returncode == 0
    return repo


@pytest.fixture
def hooked(tooled: Path) -> Path:
    """Return a repository that uses the real hooks."""
    subprocess.run([str(tooled / "tools" / "install_hooks.sh")], check=True)
    return tooled


def run_ci_guard(folder: Path) -> list[tuple[int, str]]:
    """Run each guard command of the workflow file, as it stands there."""
    workflow = ROOT / ".github" / "workflows" / "checks.yml"
    lines = workflow.read_text(encoding="utf-8").splitlines()
    commands = [
        line.partition("run: ")[2] for line in lines if "run: python3 tools/gen" in line
    ]
    assert [command.split()[2] for command in commands] == ["tree", "history"]
    found = []
    for command in commands:
        done = subprocess.run(
            ["bash", "-e", "-c", command],
            cwd=folder,
            capture_output=True,
            text=True,
            check=False,
        )
        found.append((done.returncode, done.stdout))
    return found


def test_workflow_for_a_stranger() -> None:
    """A pull request from a fork gets each check, and no right to write."""
    text = (ROOT / ".github" / "workflows" / "checks.yml").read_text(encoding="utf-8")
    lines = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
    first = lines.index("on:")
    assert lines[first + 1 : first + 3] == ["  push:", "  pull_request:"]
    assert lines[first + 4 : first + 6] == ["permissions:", "  contents: read"]
    words = "\n".join(lines)
    assert "pull_request_target" not in words
    assert "secrets" not in words
    assert words.count("permissions:") == 1
    assert "ref: ${{ github.event.pull_request.head.sha || github.sha }}" in words


@pytest.mark.parametrize("plant", PLANTS)
def test_hook_refuses_the_plant(
    hooked: Path, git: Git, person: Path, plant: object
) -> None:
    """A real `git commit` stops, also when the file on disk is clean again."""
    assert callable(plant)
    name = plant(hooked, person)
    assert git("add", "--force", name).returncode == 0
    (hooked / name).write_text("clean now\n", encoding="utf-8")
    done = git("commit", "-m", "plant")
    assert done.returncode != 0
    assert "REFUSED" in done.stdout + done.stderr
    assert git("rev-list", "--count", "HEAD").stdout.strip() == "2"


@pytest.mark.parametrize("plant", PLANTS)
def test_commit_and_history_refuse_the_plant(
    repo: Path,
    git: Git,
    person: Path,
    plant: object,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The guard refuses the commit. Without the file, it still refuses the history."""
    assert callable(plant)
    assert (guard("tree"), guard("history")) == (0, 0)
    name = plant(repo, person)
    git("add", "--force", name)
    git("commit", "-q", "-m", "plant")
    assert (guard("index"), guard("tree"), guard("history")) == (1, 1, 1)
    git("rm", "-q", name)
    git("commit", "-q", "-m", "remove")
    assert (guard("index"), guard("tree"), guard("history")) == (0, 0, 1)
    assert "AG" not in capsys.readouterr().out.replace("TAG", "")


@pytest.mark.parametrize("plant", PLANTS)
def test_ci_commands_refuse_the_plant(
    tooled: Path, git: Git, person: Path, plant: object
) -> None:
    """The commands of CI pass a clean commit and refuse the same commit with a plant.

    No planted file leaves the computer, so this stands in for a red run of CI.
    """
    assert callable(plant)
    for code, text in run_ci_guard(tooled):
        assert code == 0
        count = re.search(r"clean, (\d+) files", text)
        assert count
        assert int(count.group(1)) > 5
    name = plant(tooled, person)
    git("add", "--force", name)
    git("commit", "-q", "-m", "plant")
    for code, text in run_ci_guard(tooled):
        assert code == 1
        assert "REFUSED" in text
        assert name in text


def test_ci_commands_fail_when_there_is_no_file(tooled: Path, git: Git) -> None:
    """A commit without files is no pass."""
    git("rm", "-q", "-r", "--cached", ".")
    git("commit", "-q", "-m", "empty")
    (code, text), _history = run_ci_guard(tooled)
    assert code == 2
    assert "no file to read" in text


def test_hook_lets_a_clean_commit_pass(hooked: Path, git: Git) -> None:
    """The hooks do not stop usual work."""
    (hooked / "notes.md").write_text("made up\n", encoding="utf-8")
    git("add", "notes.md")
    assert git("commit", "-q", "-m", NOTES).returncode == 0


def test_hook_refuses_a_commit_text(hooked: Path, git: Git) -> None:
    """The guard refuses a genotype table in the message too."""
    done = git("commit", "--allow-empty", "-m", TABLE)
    assert done.returncode != 0


def test_push_refuses_a_commit_that_went_around_the_hook(
    hooked: Path, git: Git, person: Path, tmp_path: Path
) -> None:
    """`--no-verify` does not bring a plant to the other side."""
    other = tmp_path / "other.git"
    git("init", "-q", "--bare", str(other))
    git("remote", "add", "origin", str(other))
    assert git("push", "-q", "origin", "main").returncode == 0
    git("add", "--force", plant_vcf(hooked, person))
    git("commit", "-q", "--no-verify", "-m", "plant")
    assert git("push", "-q", "origin", "HEAD:refs/heads/plant").returncode != 0
    assert git("ls-remote", "origin", "plant").stdout == ""


def test_plant_on_a_merged_branch(repo: Path, git: Git, person: Path) -> None:
    """History means each parent of a merge."""
    git("switch", "-q", "-c", "side")
    name = plant_zip(repo, person)
    git("add", name)
    git("commit", "-q", "-m", "plant")
    git("rm", "-q", name)
    git("commit", "-q", "-m", "remove")
    git("switch", "-q", "main")
    git("merge", "-q", "--no-ff", "-m", "merge", "side")
    assert (guard("tree"), guard("history")) == (0, 1)


def test_file_that_a_later_commit_repairs(repo: Path, git: Git) -> None:
    """The bad version of a file stays in the history under the same name."""
    for text in ("made up\n", TABLE, "made up again\n"):
        (repo / "notes.txt").write_text(text, encoding="utf-8")
        git("add", "notes.txt")
        git("commit", "-q", "-m", NOTES)
    assert (guard("tree"), guard("history")) == (0, 1)


def test_file_that_only_a_merge_commit_holds(repo: Path, git: Git) -> None:
    """A plant that no parent of the merge holds is found after its removal."""
    git("switch", "-q", "-c", "side")
    git("commit", "-q", "--allow-empty", "-m", "side")
    git("switch", "-q", "main")
    git("merge", "-q", "--no-ff", "--no-commit", "side")
    name = plant_table(repo, repo)
    git("add", name)
    git("commit", "-q", "-m", "merge")
    assert len(git("rev-list", "--parents", "-1", "HEAD").stdout.split()) == 3
    git("rm", "-q", name)
    git("commit", "-q", "-m", "remove")
    assert (guard("tree"), guard("history")) == (0, 1)


def test_private_term_in_a_commit_text(
    repo: Path, git: Git, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The guard refuses a term in a message before the commit and in the history."""
    terms = tmp_path / "terms.txt"
    terms.write_text("Jane Public\n", encoding="utf-8")
    monkeypatch.setenv(genome_guard.TERMS_VARIABLE, str(terms))
    message = tmp_path / "message"
    message.write_text("notes of jane public\n", encoding="utf-8")
    assert guard("message", str(message)) == 1
    assert guard("history") == 0
    git("commit", "-q", "--allow-empty", "-F", str(message))
    assert (guard("tree"), guard("history")) == (0, 1)


def test_push_refuses_the_text_of_a_tag(hooked: Path, git: Git, tmp_path: Path) -> None:
    """An annotated tag has a text of its own, and the push hook reads it."""
    other = tmp_path / "other.git"
    git("init", "-q", "--bare", str(other))
    git("remote", "add", "origin", str(other))
    git("tag", "-a", "good", "-m", "made up")
    assert git("push", "-q", "origin", "good").returncode == 0
    git("tag", "-a", "bad", "-m", TABLE)
    assert git("push", "-q", "origin", "bad").returncode != 0
    assert "tags/bad" not in git("ls-remote", "origin").stdout


def test_author_address(repo: Path, git: Git, monkeypatch: pytest.MonkeyPatch) -> None:
    """The guard refuses a private address of an author."""
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "someone@" + "example.org")
    git("commit", "-q", "--allow-empty", "-m", "second")
    assert guard("history") == 1


def test_large_file_and_submodule(
    repo: Path, git: Git, capsys: pytest.CaptureFixture[str]
) -> None:
    """The guard refuses a large file by its size, and it refuses a submodule."""
    (repo / "big.txt").write_bytes(b"a" * (guard_rules.MAX_BYTES + 1))
    git("add", "big.txt")
    head = git("rev-parse", "HEAD").stdout.strip()
    git("update-index", "--add", "--cacheinfo", f"160000,{head},module")
    assert guard("index") == 1
    out = capsys.readouterr().out
    assert "size: above" in out
    assert "submodule" in out


def test_private_list(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The guard uses the list when it is there. An absent list with a name stops it."""
    assert guard("tree") == 0
    assert "NOT CHECKED" in capsys.readouterr().out
    terms = repo.parent / "terms.txt"
    monkeypatch.setenv(genome_guard.TERMS_VARIABLE, str(terms))
    assert guard("tree") == 2
    terms.write_text("# nothing\n", encoding="utf-8")
    assert guard("tree") == 2
    terms.write_text("Made Up\n", encoding="utf-8")
    assert guard("tree") == 1
    out = capsys.readouterr().out
    assert "term number 1" in out
    assert "Made Up" not in out


def test_private_list_from_the_git_setting(
    hooked: Path, git: Git, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real commit uses the path in the clone, and the variable wins over it."""
    terms = tmp_path / "terms.txt"
    git("config", genome_guard.TERMS_SETTING, str(terms))

    def commit(text: str) -> subprocess.CompletedProcess[str]:
        (hooked / "notes.md").write_text(text, encoding="utf-8")
        git("add", "notes.md")
        return git("commit", "-m", NOTES)

    done = commit("first\n")
    assert done.returncode != 0
    assert "names no readable file" in done.stdout + done.stderr
    assert str(terms) not in done.stdout + done.stderr
    terms.write_text("Jane Public\n", encoding="utf-8")
    assert commit("first\n").returncode == 0
    done = commit("jane-public\n")
    assert done.returncode != 0
    assert "term number 1" in done.stdout + done.stderr
    assert "jane" not in (done.stdout + done.stderr).lower()
    other = tmp_path / "other.txt"
    other.write_text("Someone Else\n", encoding="utf-8")
    monkeypatch.setenv(genome_guard.TERMS_VARIABLE, str(other))
    assert commit("jane-public\n").returncode == 0


def test_git_setting_that_is_empty_or_broken(repo: Path, git: Git) -> None:
    """An empty setting and a broken git config are no pass."""
    git("config", genome_guard.TERMS_SETTING, "")
    assert guard("tree") == 2
    with (repo / ".git" / "config").open("a", encoding="utf-8") as file:
        file.write("[broken\n")
    with pytest.raises(genome_guard.CannotLookError, match="not readable"):
        genome_guard.terms_place()


def test_guard_that_cannot_look(
    repo: Path, git: Git, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A shallow clone, an empty index and a folder without git are no pass."""
    git("commit", "-q", "--allow-empty", "-m", "second")
    shallow = tmp_path / "shallow"
    git("clone", "-q", "--depth", "1", f"file://{repo}", str(shallow))
    monkeypatch.chdir(shallow)
    assert guard("history") == 2
    monkeypatch.chdir(repo)
    git("rm", "-q", "--cached", "README.md")
    assert guard("index") == 2
    monkeypatch.chdir(tmp_path)
    assert guard("tree") == 2
    with pytest.raises(SystemExit):
        guard("message")


def test_message_file(tmp_path: Path) -> None:
    """The text of a commit is read from its file."""
    path = tmp_path / "message"
    path.write_text("clean\n", encoding="utf-8")
    assert guard("message", str(path)) == 0


def test_this_repository_is_clean(clean_git: None) -> None:
    """Each file of this repository passes, also one that is not yet committed."""
    names = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split("\0")
    paths = [name for name in names if name and (ROOT / name).is_file()]
    assert len(paths) > 20
    for name in paths:
        assert guard_rules.check_file(name, (ROOT / name).read_bytes(), []) == []


def test_nothing_to_read(repo: Path) -> None:
    """No file version gives no content, and the guard does not ask git."""
    assert genome_guard.read_blobs([]) == {}


def test_only_a_large_file(repo: Path, git: Git) -> None:
    """A large version is cut just above the limit, also when it is the only one."""
    (repo / "big.txt").write_bytes(b"a" * (guard_rules.MAX_BYTES + 9))
    name = git("hash-object", "-w", "big.txt").stdout.strip()
    content = genome_guard.read_blobs([name])
    assert {key: len(text) for key, text in content.items()} == {
        name: guard_rules.MAX_BYTES + 1
    }


def test_version_that_is_absent(repo: Path) -> None:
    """A version that git cannot give stops the guard. It is not a clean file."""
    with pytest.raises(genome_guard.CannotLookError, match="is absent"):
        genome_guard.read_blobs(["1" * 40])


def test_history_reads_the_text_of_a_tag(
    repo: Path, git: Git, capsys: pytest.CaptureFixture[str]
) -> None:
    """A bad text of an annotated tag is red, and the tag has its number."""
    git("tag", "-a", "good", "-m", "made up")
    assert guard("history", "good") == 0
    git("tag", "-a", "bad", "-m", TABLE)
    capsys.readouterr()
    assert guard("history", "good", "bad") == 1
    out = capsys.readouterr().out
    assert "annotated tag 2" in out
    assert "annotated tag 1" not in out
