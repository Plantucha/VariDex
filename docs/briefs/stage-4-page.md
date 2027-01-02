# Stage 4: page

**Goal.** A local page that a person without medical training can read, with all details one click deeper.
**Input:** finished run folders. **The made-up person only.**

**Before code:** make still pictures of each page with made-up data. A person reads them first. Build
after the yes.

## Server
- `varidex page`: Python standard library and DuckDB, read-only. It listens on `127.0.0.1` only and refuses a request
  whose `Host` header is not local.
- No file, font or script from outside. A strict content policy header. No write action, no upload.
- Tables come in pages of 100 rows. The browser never loads the full genome.
- A filter goes in the request body or in the page state. It never goes in an address, which a browser history keeps.

## Pages
| Page | Content |
|---|---|
| Start | what was read, what was not; counts; the findings to look at first; the limits in plain words |
| Serious inherited risks | genes of the ACMG SF v3.3 list first, then the other genes with a strong disease link |
| Carrier status | recessive genes with one harmful copy; two changes in one gene are marked "may be on both copies, this file cannot tell" |
| One change | the judge: each rule with state, points, reason and source |
| All changes | search by gene, effect, class, badge; export of a table to the private folder; a filter "our class differs from ClinVar"; a view with one row for each gene |
| For the doctor | one or two printed sheets: the findings that a person picks, the rules, the versions and the limits |
| Not checked | genes and regions that the file did not read well, long repeats, large changes, CYP2D6 |
| About | versions, dates, rules file, licences |

Medicines get a place in the menu with "comes in stage 6".

**One change, from ClinVar:** who sent each entry, its class, its date and its review state
(`submission_summary.txt.gz`), and the papers of the entry (`var_citations.txt`). Both files have the date of the other
ClinVar files. A paper is a number as text and not a link: a click tells an outside site which gene is open.

**For the doctor** says that a clinical laboratory must confirm each finding.

## Two badges on each finding, each with a word
1. **Evidence:** how strong is the knowledge? From the class, the stars, conflicts and the gene-disease link. Words:
   `strong`, `moderate`, `weak`, `conflicting`, `unknown`.
2. **File:** how well does the file show the change? `clear`, `doubtful`, `poor`, `unknown` (stage 1).

Shape and word carry the meaning, not the color alone. The rule for each word stands on the About page. A `poor` change
never stands among the first findings without that word in the same line.

## Wording
- Two columns with the heads "ClinVar says" and "VariDex says", each with its date or version.
- Allowed: "worth confirming in a clinical lab", "this file shows", "not enough evidence", "not read here".
- Not allowed: "healthy", "normal", "all clear", "you have <disease>", "no risk", a color that means "safe".
- An empty list says what the program read and how much of it was readable. It never says only "nothing found".
- A single uncertain change in a recessive gene stays out of the findings. It stays in "All changes".
- A finding about an adult-onset risk opens after one click on a short notice, not on the start page.

## Rules from the reading of the pictures
**Which page a harmful change gets**

| The file shows | Page |
|---|---|
| one copy, and one is enough for the disease | Serious inherited risks |
| both copies, or the only copy (the X of a man) | Serious inherited risks |
| one copy, and the disease needs two | Carrier status |
| two harmful changes in one gene, each on one copy, and the disease needs two | Carrier status, and a line of its own on Start |
| a disease with an unknown number of copies, or a gene with both kinds | Serious inherited risks; the card says so |

**Until the person opens the notice for adult life:**
- The gene and the disease stand on no page, in no search result and in no saved table.
  The sheet for the doctor does not name them.
- "All changes" says with each filter that it hides one change. That line does not tell the gene.
- The count of matches leaves the hidden change out. Else a filter by one gene shows "1 match". One test does this.
- The address of a page and the title of the browser tab do not name the gene.
- `varidex.rules.age_notice.notice` decides which gene gets the notice (decision 0020). The page asks no other code.
- Start says near the top how many results the page hides. It has one switch, "Show these results too". The switch is off at
  the start of each run. Start does not name the gene.
- The notice gives the same words for each reason, so it does not tell which one is true. Its words are:
  "This result can tell of a disease of adult life, or we do not know the disease or its age. Do you want to see it?"
- Beside a finding with a borrowed age stands "age of a related disease".
- The sheet of a change with `over_the_end_of_the_transcript` says: "This change goes over the end of the gene copy. The
  program cannot judge the effect on the protein."
- The sheet of a change with `more_than_one_exon` says: "This change touches more than one coding block of the gene. The
  program cannot judge the effect on the protein."
- The sheet of a change with `both_sites_of_one_intron` says: "This change takes the gap between two coding blocks of the
  gene. The program cannot judge the effect on the protein." None of these sheets says "harmless" or "not cut".
- The sheet for SDHAF2 says that the disease comes almost only with a change from the father. It also says that one file
  does not show the parent.

**Also:** one function makes each Evidence badge. On the phone, two buttons never touch. The page shows the transcript
with its version, the number of people that gnomAD read at the place, and ClinVar changes with fewer than two stars as
a count on Start.

**Texts:** each text that the page shows stands in `src/varidex/page/texts.toml`. The texts of One change stand in
`change-texts.toml` beside it, those of For the doctor in `doctor-texts.toml`,
and those about the regions with few reads in `gap-texts.toml`. The check `words` reads each file.
The page code holds no text of its own, and a test keeps that.

## Tests
- The made-up person: each entry of `truth.json` stands on the right page with the right words and badges.
- A browser test at 400, 1280 and 1920 pixels, dark, light and print with the browser's default settings. No text is cut
  off. No request leaves the computer; the test counts them.
- Every number on a page equals the number in the table that it names.
- Plants: an absent score shown as 0; a swapped column; a hidden conflict. Each turns red.

## Ready when
- [ ] A person without medical training has read the pictures and said yes.
- [ ] Tests green, second reader ACCEPT.
- [ ] The first page is readable in 2 seconds with a full-size public sample. The other parts load behind it, with a
      progress ring.

## Do not
Add a web framework or a chart library. Put results in the page file. Write a health advice text.
