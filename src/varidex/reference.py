# SPDX-License-Identifier: Apache-2.0
"""The reference sequence, and the letters with which a genome file may name it."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

# The letters that stand for two or three letters, and which ones. The reference of the
# program has N at these places. `open_letters.tsv` beside it keeps the public letter.
OPEN_LETTERS = {
    "R": "AG",
    "Y": "CT",
    "S": "CG",
    "W": "AT",
    "K": "GT",
    "M": "AC",
    "B": "CGT",
    "D": "AGT",
    "H": "ACT",
    "V": "ACG",
}

# Row, number of the form in the row, position, REF and ALT.
Form = tuple[int, int, int, str, str]


@dataclass(frozen=True)
class Contig:
    """The place of one contig in the reference file.

    Attributes:
        length: Number of its letters.
        offset: Byte of its first letter.
        bases: Letters of one line.
        width: Bytes of one line.
        open_letters: The public letter at each place that has no single letter.
    """

    length: int
    offset: int
    bases: int
    width: int
    open_letters: dict[int, str]

    def byte(self, pos: int) -> int:
        """Return the byte of a position. Positions count from 1."""
        line, rest = divmod(pos - 1, self.bases)
        return self.offset + line * self.width + rest


def read_contigs(path: Path) -> dict[str, Contig]:
    """Read the index of a reference and the list of its open letters."""
    places: dict[str, dict[int, str]] = {}
    for line in path.with_name("open_letters.tsv").read_text("ascii").splitlines():
        chrom, pos, letter = line.split("\t")
        places.setdefault(chrom, {})[int(pos)] = letter
    rows = Path(f"{path}.fai").read_text("ascii").splitlines()
    found = {}
    for row in rows:
        name, length, offset, bases, width = row.split("\t")[:5]
        found[name] = Contig(
            int(length), int(offset), int(bases), int(width), places.get(name, {})
        )
    return found


def _fit_ref(contig: Contig, pos: int, ref: str, right: str) -> str:
    """Return REF with the letter of the reference where the two can be the same."""
    fitted = []
    for place, (said, letter) in enumerate(zip(ref, right, strict=False), pos):
        public = contig.open_letters.get(place, "")
        possible = f"N{public}{OPEN_LETTERS.get(public, '')}"
        fitted.append(letter if said.upper() in possible else said)
    return "".join(fitted) + ref[len(fitted) :]


def _fit_alt(ref: str, alt: str, fitted: str) -> str:
    """Change ALT in the same way as REF, as far as ALT repeats REF."""
    same = 0
    while same < min(len(ref), len(alt)) and ref[same] == alt[same]:
        same += 1
    return fitted[:same] + alt[same:]


def fit_forms(
    path: Path, contig: Contig, forms: Iterable[Form]
) -> Iterator[tuple[int, int, str, str]]:
    """Give forms the letters of the reference where the file leaves them open.

    `N` in REF says nothing, so it agrees with each letter. At an open letter of the
    reference, each letter that it stands for agrees. A letter that cannot be the same
    stays as it is, and `bcftools norm` refuses it.

    Args:
        path: The reference.
        contig: The contig of the forms.
        forms: The forms.

    Yields:
        Row, number, new REF and new ALT of each form in which a letter changed.
    """
    with path.open("rb") as file:
        for row, number, pos, ref, alt in forms:
            last = min(pos + len(ref) - 1, contig.length)
            file.seek(contig.byte(pos))
            text = file.read(contig.byte(last) + 1 - contig.byte(pos))
            right = text.replace(b"\n", b"").decode("ascii").upper()
            fitted = _fit_ref(contig, pos, ref, right)
            if fitted != ref:
                yield row, number, fitted, _fit_alt(ref, alt, fitted)
