# From the paper to the code

Which code implements each part of the paper. The code says *arm* for what the paper calls a branch: one outcome of
a conditional, `[line, index]` in a source file.

## Algorithms and sections

| paper | code |
|---|---|
| Algorithm 1, lines 1-5, Section 3.2 (coverage rounds) | [`swefuzz/rounds.py`](../swefuzz/rounds.py): `RoundRunner.run()` (loop, stop rule, cap), `Round.run()` (one session) |
| `Workspace(P, Pcov, T)` | [`swefuzz/sandbox.py`](../swefuzz/sandbox.py): `Sandbox.session()` (source read-only; the project's tests, history and other suites hidden; egress to the model host only) |
| `RoundPrompt(r)`, `TargetPrompt(u)` | [`prompts/round.txt`](../prompts/round.txt) and [`prompts/targeted.txt`](../prompts/targeted.txt), rendered by `swefuzz/prompts.py: render()` |
| `Agent(..., B)` | `swefuzz/agents/<cli>.py: Adapter.session_argv()`; the budget B in [`swefuzz/agents/budget.py`](../swefuzz/agents/budget.py) |
| `RoundTools`, `TargetTools` | [`swefuzz/feedback/`](../swefuzz/feedback): `coverage-gaps` and `input-coverage` in the rounds, `input-coverage` and `target-check` in targeted sessions (Section 4.4) |
| `Accept(T')` = Passes ∧ StartsThrough | [`swefuzz/suite/accept.py`](../swefuzz/suite/accept.py): `Acceptor.accept()` (keep prior tests, drop failing, drop tests that never start the program) |
| `Cov(T, M)` on `Pcov` | [`swefuzz/coverage/scorer.py`](../swefuzz/coverage/scorer.py): `Scorer.measure_suite()` -> `CoverageReport` |
| stop rule (R, ε, k) | [`swefuzz/protocol.py`](../swefuzz/protocol.py): `Protocol`; `swefuzz/rounds.py: StopRule` |
| Algorithm 1, lines 6-8, Section 3.3 (targeted sessions), `Partition(Missed, umin, umax)` | [`swefuzz/targeted.py`](../swefuzz/targeted.py): `Partition`, `TargetedRunner.run()` |
| Algorithm 1, line 9, `FindBugs` and `Recover`, Section 3.4 (bug finding) | [`swefuzz/bugs/finder.py`](../swefuzz/bugs/finder.py): `BugFinder.run()`, whose steps are named in the code as: `mining` = `Recover` (a model session rebuilds each failed run from a transcript; the agent's generators and value sweeps are rerun), `capture` (record each call the final suites and the recovered runs make), `replay` (run them on the checking build `Pchk`), `pretriage` (group the failing runs by message and failure site), `triage` (the model session that triages each group) |
| Section 4.4 (implementation), Figures 2 and 4 | [`prompts/`](../prompts), [`swefuzz/agents/registry.py`](../swefuzz/agents/registry.py), [`docker/`](../docker) |
| Section 5.4 (RQ4, whole programs), Table 6 | [`swefuzz/whole.py`](../swefuzz/whole.py): `WholeProgram` (`check`, `ceilings`, `run`, `measure_whole`, `union`); the partitions into modules are `targets/modules/<prog>-functional.json` |

## Parameters (Section 4.4)

| paper | value | where |
|---|---|---|
| session budget B | 100 tool calls or 2 hours; a command stops at 10 minutes; notices at 15 and 5 calls left | `Protocol` (`calls`, `round_wall`, `cmd_timeout`, `notices`) |
| stop rule | less than +0.5 points two rounds in a row, or 20 rounds | `Protocol` (`flat_pp`, `flat_rounds`, `max_rounds`) |
| targeted units | 40 (u_min) to 100 (u_max) missed branches | `Protocol` (`unit_min`, `unit_max`) |
| bundling of small items | an item (one function's missed branches) below u_min is bundled with the same file's small items, nearest lines first, at most 12 functions per unit (F-51, F-57) | `Protocol` (`unit_members` = 12, `proximity`) |
| whole programs | RQ1's coverage rounds, three counted rounds per module, no targeted sessions | `Protocol.whole()`, `WholeProgram.run(rounds=3)` |
| image | Ubuntu 22.04, GCC 11.4.0 with its gcov, Python 3.12.14 | [`docker/Dockerfile`](../docker/Dockerfile), [`docker/env.lock`](../docker/env.lock) |

## Whole programs

`swefuzz setup whole <prog>` builds the worker copies and runs the program's whole developer suite once. `swefuzz whole
ceilings <prog>` then writes each module's developer-test ceiling: that one run filtered to the module's files
(`results/whole/<prog>/modules/<id>/developer/`), which a module's rounds need before they start (F-13). A partition
file `targets/modules/<prog>-functional.json` has `built_from` (the developer-test coverage it was cut from), `rule`
(the sizing rule its modules follow), `total_arms`, and per module its `id`, `name`, `files`, `arms`, `developer_cov`
(the arms the developer tests take in it) and `slice` (the module's description in the prompt).
