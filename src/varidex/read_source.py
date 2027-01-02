# SPDX-License-Identifier: Apache-2.0
"""Ask bcftools for the header, the row counts and the rows of a genome file.

The text that bcftools prints on an error can name a place or a letter of the genome.
So no error here repeats it.
"""

import re
import subprocess
import tempfile
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from varidex.reference import Contig
from varidex.run_folder import StepError

MAIN_CONTIGS = tuple(f"chr{name}" for name in (*range(1, 23), "X", "Y", "M"))
SAMPLE_COLUMN = 9
CONTIG_START = "##contig=<"
# Words of bcftools that are safe to explain. Its own text is never shown.
KNOWN_FAULTS = {
    b"Reference allele mismatch": "a REF letter differs from the reference",
    b"not compressed with bgzip": "the genome file is not packed with bgzip",
    b"unsorted positions": "the genome file is not sorted",
    b"not continuous": "the rows of one contig are not together",
}


class ReadError(StepError):
    """The genome file is not one that the program can read. Names no genotype."""


@dataclass(frozen=True)
class Header:
    """What the header of a genome file says.

    Attributes:
        contigs: Length of each contig, or None when the header gives no length.
        samples: The number of samples.
    """

    contigs: Mapping[str, int | None]
    samples: int


def _explain(said: bytes) -> str:
    for words, meaning in KNOWN_FAULTS.items():
        if words in said:
            return f": {meaning}"
    return ""


def _run(command: Sequence[str | Path]) -> str:
    done = subprocess.run(list(map(str, command)), capture_output=True, check=False)
    if done.returncode != 0:
        name = f"bcftools {command[1]}"
        raise ReadError(f"{name} did not work{_explain(done.stderr)}")
    return done.stdout.decode("utf-8", "replace")


@contextmanager
def stream(*commands: Sequence[str | Path]) -> Iterator[str]:
    """Start programs, each one reading from the one before. Give the output.

    Args:
        commands: The programs in order.

    Yields:
        A path from which the output of the last program can be read once.

    Raises:
        ReadError: One of the programs did not work.
    """
    running: list[subprocess.Popen[bytes]] = []
    with tempfile.TemporaryFile() as said:
        before: IO[bytes] | int = subprocess.DEVNULL
        try:
            for command in commands:
                words = list(map(str, command))
                job = subprocess.Popen(
                    words, stdin=before, stdout=subprocess.PIPE, stderr=said
                )
                running.append(job)
                if not isinstance(before, int):
                    before.close()
                assert job.stdout is not None  # noqa: S101 - it is a pipe
                before = job.stdout
            assert not isinstance(before, int)  # noqa: S101 - one program runs
            yield f"/dev/fd/{before.fileno()}"
            before.close()
            codes = [job.wait() for job in running]
        finally:
            for job in running:
                if job.stdout is not None:
                    job.stdout.close()
                job.kill()
                job.wait()
        if any(codes):
            said.seek(0)
            raise ReadError(f"bcftools stopped{_explain(said.read())}")


def read_header(bcftools: Path, genome: Path) -> Header:
    """Read the header of the genome file."""
    contigs: dict[str, int | None] = {}
    samples = 0
    for line in _run([bcftools, "view", "-h", genome]).split("\n"):
        if line.startswith(CONTIG_START):
            pairs = line.removeprefix(CONTIG_START).rstrip(">").split(",")
            facts = dict(pair.partition("=")[::2] for pair in pairs)
            length = facts.get("length", "")
            usual = re.fullmatch("[0-9]{1,18}", length)
            contigs[facts.get("ID", "")] = int(length) if usual else None
        elif line.startswith("#CHROM"):
            samples = len(line.split("\t")[SAMPLE_COLUMN:])
    return Header(contigs, samples)


def main_name(name: str) -> str | None:
    """Return the name of a main contig in the form `chr1`, or None for another one.

    A genome file names them `chr1` or `1`, and the last one `chrM`, `MT` or `M`.
    """
    short = name.removeprefix("chr")
    full = f"chr{'M' if short == 'MT' else short}"
    return full if full in MAIN_CONTIGS else None


def check_header(header: Header, reference: Mapping[str, Contig]) -> dict[str, str]:
    """Refuse a file that is not one person on the genome build of the reference.

    The short names are usual for GRCh37 and for GRCh38. So only the lengths tell the
    build.

    Returns:
        The name in the file for each main contig of the header.

    Raises:
        ReadError: There is not exactly one sample, or a main contig has two names. Or
        it is absent from the reference, or its length is another one.
    """
    if header.samples != 1:
        raise ReadError(f"the genome file has {header.samples} samples, not one")
    names: dict[str, str] = {}
    for name in header.contigs:
        chrom = main_name(name)
        if chrom is None:
            continue
        if chrom in names:
            both = f"{names[chrom]} and {name}"
            raise ReadError(f"the header names one chromosome in two forms: {both}")
        names[chrom] = name
    if not names:
        raise ReadError("the header names no main contig, such as chr1 or 1")
    for chrom, name in names.items():
        if header.contigs[name] is None:
            raise ReadError(f"the header gives no length for {name}")
        if chrom not in reference or header.contigs[name] != reference[chrom].length:
            raise ReadError(f"another genome build: the length of {name} differs")
    return names


def check_row_names(rows: Iterable[str], names: Mapping[str, str]) -> None:
    """Refuse rows of a main contig under a name that the header does not have.

    Nothing has checked the length of such a contig, and its rows would count as rows
    on another contig.

    Args:
        rows: The names of the contigs with rows.
        names: The name of the header for each main contig.
    """
    for name in rows:
        chrom = main_name(name)
        if chrom is not None and names.get(chrom) != name:
            raise ReadError(
                f"there are rows on {name}, and the header does not name it"
            )


def make_index(bcftools: Path, genome: Path, index: Path) -> None:
    """Write an index of our own, because one beside the file can be out of date."""
    _run([bcftools, "index", "--csi", "--output", index, genome])


def with_index(genome: Path, index: Path) -> str:
    """Return the name that lets bcftools use an index in another folder."""
    return f"{genome}##idx##{index}"


def count_rows(bcftools: Path, genome: Path, index: Path) -> dict[str, int]:
    """Return the rows of each contig, in the order of the file, from the index."""
    text = _run([bcftools, "index", "--stats", with_index(genome, index)])
    # A name can hold an odd character that `splitlines` would take as the line end.
    rows = (line.split("\t") for line in text.split("\n") if line)
    return {row[0]: int(row[2]) for row in rows}


def version(bcftools: Path) -> str:
    """Return the first line of `bcftools --version`."""
    return _run([bcftools, "--version"]).partition("\n")[0]
