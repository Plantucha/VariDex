# VariDex

Reads one whole genome on one computer and shows what is known about its changes, with the evidence for each answer.

**This program gives no diagnosis, and it is no medical device.** A finding is worth confirming in a clinical lab.
Do not change a treatment because of it. "Uncertain" does not mean "harmless", and no finding is no
proof of absence.

**Status:** four steps work. `read` reads a genome file (GRCh38), `annotate` adds the public facts, and `rules` judges
each change by the ACGS 2024 guideline. `page` shows the results in a browser of this computer. The part about medicines
comes later.

Start with `docs/PLAN.md`.

Issues and pull requests are public. Put no genome file, no result and no finding about a person there.

This repository holds no genome data, and a check refuses it. It ships no database: `docs/SOURCES.md` lists each public
source and its terms. Two of them, REVEL and the SpliceAI scores, limit commercial use.

The licence of the code is Apache-2.0, see `LICENSE` and `NOTICE`.

## First steps in a new clone

```sh
tools/install_hooks.sh                        # the genome guard looks at each commit and push
git config varidex.privateTerms /a/place/outside/git/terms.txt   # names that must never go in, one per line
cp config.example.toml /a/place/outside/git/config.toml
PYTHONPATH=src python -m varidex --config /a/place/outside/git/config.toml check-setup
```

## Try it with a made-up person

No database of this example is real. `VARIDEX_BCFTOOLS` and `VARIDEX_FASTVEP` hold the paths of the two programs, and
`tools/get_bcftools.sh` and `tools/get_fastvep.sh` get them.

```sh
export PYTHONPATH=src DEMO=/a/place/outside/git/demo
python tools/made_up_setup.py --seed 1 --out "$DEMO" --bcftools "$VARIDEX_BCFTOOLS" --fastvep "$VARIDEX_FASTVEP"
python -m varidex --config "$DEMO/config.toml" read       # the genome file becomes tables
python -m varidex --config "$DEMO/config.toml" annotate   # each change gets the facts of each database
python -m varidex --config "$DEMO/config.toml" rules      # each rule of the guideline answers
python -m varidex --config "$DEMO/config.toml" page       # a local address shows the results in a browser
```

## Tools for the work on the code

| Command | What it does |
|---|---|
| `python tools/checks.py [name]` | the checks of CI, all or one; the tests need `VARIDEX_BCFTOOLS`, `VARIDEX_FASTVEP`, `VARIDEX_BIOME` and `VARIDEX_CHROME` |
| `python tools/genome_guard.py index` | looks for genome data before a commit; also `tree`, `history`, `message` |
| `python tools/build_package.py DIR` | builds the package; the same commit always gives the same bytes |
| `python tools/make_person.py --seed 1 --out DIR` | writes the made-up person with its right answers |
| `python tools/get_db.py --check --databases DIR` | age of each database and the newest version at its source |
| `python tools/age_check.py PUBLIC ORPHADATA` | checks which genes get the notice for adult life (`docs/decisions/0020`) |
| `python tools/get_db.py --out DIR SOURCE` | get the whole public files of a source (`docs/decisions/0019`) |
| `python tools/panel_check.py --out DIR` | our verdicts beside the expert panels of ClinVar (`docs/decisions/0018`) |
| `python tools/rig_check.py --public DIR --out DIR` | full-size tests with the complete databases, one result file for each commit |
| `python tools/land.py PR --check-only` | tells if a pull request can merge; without the option it merges |
| `python tools/mutation.py changed` | changes each changed function in small places; a test must fail (`docs/decisions/0029`) |
| `python tools/advisories.py locks` | asks GitHub for known faults of each package in a lock file or a workflow |
| `python tools/offline.py run` | does a complete run with no network; it needs `bwrap` or `sudo` |
| `python tools/message_check.py message FILE` | checks the text of a commit. CI checks each new commit and the pull request |
| `python tools/reader_accept.py PR COMMIT` | a second reader accepts one exact commit (`docs/decisions/0028`) |
| `python tools/walk.py --help` | merges what a reader accepted, for a timer |
