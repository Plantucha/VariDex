# 0018: The test against the expert panels

**Set:** each record of ClinVar with three stars. Its word before the first `|` is the word of the panel. A record with
another word, such as "drug response" alone, leaves the set. `tools/panel_check.py` writes the changes as a genome file
and runs the normal steps on it.

**The own record** of a change leaves each count, PS1 and PM5 in every run. For this test the step `rules` also hides it
from the guard of BA1 (`blind`). If not, a frequent change that a panel calls harmful would become "uncertain", and the
test would not show it. No command has this switch, and a blind run has another fingerprint.

**Proof before the result:** one record of each gene leaves the table of ClinVar and the table of `annotate`. The step
runs again without the switch. Each answer and each class of these changes must be equal to the blind run. Stops and
frameshifts have a run of their own, because they ask other rules than the other changes.

**Limits, set on 2027-01-01 before the first run**
- 5,000 changes, or more, that have a class from us and that the panel calls harmful or harmless.
- Opposite verdicts: 0.1 % of them at most. The report counts the ones that the guard of BA1 hides from a person.
- A floor against "uncertain" for all. It counts a stop or a frameshift with decay, where PVS1 is very strong
  and the panel says harmful. 50 % get (likely) pathogenic, with and without BRCA1 and BRCA2. Below 200 in a
  group, "cannot tell".
