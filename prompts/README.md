# Prompts

`swefuzz` fills each template's `{{placeholders}}` and changes nothing else.

| file | used by | paper |
|---|---|---|
| `round.txt` | each coverage round (`swefuzz/prompts.py`) | Figure 2 |
| `targeted.txt` | each targeted session (`swefuzz/prompts.py`) | Figure 4 |
| `mine.md` | the bug stage's Recover step: one job per session transcript (`swefuzz/bugs/mining.py`) | Section 3.4 |
| `triage-batch.md`, `triage-job.md` | the bug stage's triage: one job per batch of failure groups (`swefuzz/bugs/pretriage.py`, `swefuzz/bugs/triage.py`) | Section 3.4 |

In the round and targeted prompts, "the human test suite" is the developer tests. In the triage templates, a
"cluster" (in the reports also a "family") is a group of failing runs with the same message and failure site, and the
examples use LLVM (`llc`, `-verify-machineinstrs`).
