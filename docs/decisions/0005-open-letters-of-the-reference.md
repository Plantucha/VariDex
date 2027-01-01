# 0005: an open letter in REF is closed with the reference

**What:** GRCh38 has 94 letters such as `R` or `Y` that stand for two or three letters. `build_db.py` writes `N` for
them and lists them in `open_letters.tsv`. The reader takes `N` in REF as "not said" and puts the letter of the
reference there. At a listed place, it accepts each letter that the public one stands for. All other differences
still stop the run. `src_ref` and `src_alt` keep the form of the file.

**Why.** The public sample HG002 v5.0q has 97 such rows, and bcftools took the file for another genome build.

**Rejected.** To only warn for a wrong REF letter: a file of another build would then pass. To leave these rows out:
the brief asks for each row.
