# 0006: layout of the tables, the quality file, and bcftools in CI

**What.** A step writes `<step>/<table>/chrom=<name>/part.parquet`. The reader has a third table, `quality`: the word,
the four facts and the hard regions of each carried change. The limits are in `src/varidex/rules/quality.toml` and not
in `rules/` of the root. `tools/get_bcftools.sh` builds bcftools 1.25 from its source with a fixed SHA-256, in CI too.

**Why.** A part for each chromosome lets DuckDB read one of them alone. The limits belong to the installed package, or
the program does not find them. Their checksum is part of the version, so a new limit makes the step run again.

**Two tables for one place.** A place under a row with a named form has no row in `coverage`, also when nobody read it
there. Only `changes` says `not_read` then. So a later stage that asks about a place must ask both tables.

**Changes 0003.** Its rejection of bcftools in CI named two reasons, and a build from the fixed source removes both.
The right answers still come from the plan of the made-up person.
