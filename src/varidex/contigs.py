# SPDX-License-Identifier: Apache-2.0
"""The chromosomes, and the two places where X and Y are the same."""

AUTOSOMES = tuple(f"chr{number}" for number in range(1, 23))
CHROMOSOMES = (*AUTOSOMES, "chrX", "chrY")
MITOCHONDRION = "chrM"

# The pseudoautosomal regions of GRCh38: first and last position, both included.
PAR = {
    "chrX": ((10_001, 2_781_479), (155_701_383, 156_030_895)),
    "chrY": ((10_001, 2_781_479), (56_887_903, 57_217_415)),
}


def par_sql() -> str:
    """Return the SQL that says if `pos` on `chrom` is in such a region."""
    parts = [
        f"(chrom = '{chrom}' AND pos BETWEEN {first} AND {last})"
        for chrom, places in PAR.items()
        for first, last in places
    ]
    return f"({' OR '.join(parts)})"
