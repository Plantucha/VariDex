# 0020: The notice before a disease of adult life

**Rule:** a gene gives the notice if one of its proven diseases begins in adult life, or if nobody gives its age. The
function is `varidex.rules.age_notice.notice`. The page and the check of the lists both ask it. It reads no class.

**Ages** come from Orphadata (`en_product9_ages.xml`), by the number of the disease that GenCC gives for a Mondo number.
"Adult", "Elderly" and "All ages" each give the notice, and so does a word that we do not know.

**A related disease** of the same gene lends its age only if it has each inheritance of ours. The page then says "age of
a related disease". A semidominant disease needs a lender with both ways.

**Count, files of 2027-01-01:** 2,455 of 4,796 genes with a proven disease give the notice. Of the 2,341 that open,
1,576 use the age of a related disease.

**The lists** stand in `tools/age-lists.toml`, and `tools/age_check.py` reads them with the public files. A person starts
it after each new release, because CI does not have these files. CI tests it with made-up files.

**What the lists prove:** the last run with a new list has not passed. It had 22 of 23 judged genes right. SDHAF2
opened, and its source came after the run. The rule did not move. PDYN and CST3 have no proven disease.
