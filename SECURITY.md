<!-- SPDX-License-Identifier: Apache-2.0 -->
# Security

VariDex reads one genome on one computer. It sends nothing to another computer, and its page listens on `127.0.0.1` only.

## Tell us of a fault

Use the button "Report a vulnerability" on the page "Security" of this repository. Only the owner of the repository
sees this report.

- Say what a person can do with the fault, and give the steps that show it.
- Use the made-up person of `tools/make_person.py` for the steps.
- **Never send a genome file, a part of one, a result or a screen picture of a result.** This also holds for your own.
- Do not open a public issue for a fault that can show private data.

One person looks after VariDex in free time, so we promise no time for an answer.

## Which version gets a repair

Only the newest state of the branch `main` gets a repair. There is no other version yet.

## What counts as a fault here

- VariDex opens a connection to another computer, or another person on the computer can read a result.
- A finding stands in an address, in the title of a page or in a log.
- A genome file that somebody made for this purpose runs a command, or writes outside the results folder.
- The genome guard lets data of a person into a commit.

A wrong class of a change is a fault too, but not a secret one. Open an issue for it, with made-up data only.

## What the checks do

| Check | What it looks for |
|---|---|
| `dependency-review` | a new package with a known fault in a pull request |
| `advisories` | a known fault in each package of the lock files and in each action |
| `offline` | a try to leave the computer during a complete run and in the page server |
| CodeQL | faults in our own code |
