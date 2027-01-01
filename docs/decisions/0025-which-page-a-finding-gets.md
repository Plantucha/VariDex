# 0025: One module gives each finding its page and hides what needs the notice

**Decision:** `varidex.page.results` reads the finished run once, at the start of the page. Each page asks this module.

**The findings** are the changes that our rules call harmful, and the ones that ClinVar calls harmful with enough stars
(`clinvar.stars`). Our own class does not hide a finding of ClinVar.

**The page of a finding** comes from the copies in the file and from each known inheritance of the gene. Only a recessive
gene with a change on one copy gives Carrier status. An unknown number of copies gives Serious inherited risks.

**The hidden results.** The pages hide a change when the rule of decision 0020 asks for the notice, and when one of these is
true:

- Our rules or a record of ClinVar call it harmful, with any number of stars.
- ClinVar names it a risk.

They hide a change in two genes in both. The pages read only the view `visible`, so no page can forget this.

**The Evidence word** has one function, `grades.grade`. A conflict between two records of one change gives
`conflicting`, also when one of them has many stars.

**The list of the genes that laboratories report first** stands in `reported-first.toml` with its source.

**Tests:** `tests/test_page_results.py`.
