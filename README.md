# SWE-Fuzz: Coding Agents Are Autonomous Software Fuzzers

The artifact of the paper above: SWE-Fuzz with its prompts, the final suites, and the tables behind each result with
the scripts that reprint them ([what each result needs](#what-each-result-needs)).

SWE-Fuzz gives an off-the-shelf coding agent (Codex CLI, Claude Code, Kimi Code, Grok Build) only a coverage goal and
coverage feedback, and leaves the fuzzing to it. The goal is to cover as many branches of one module of a C/C++
program as possible through the program's command-line tool; the agent writes pytest tests that run the tool. The
paper's main agent is Sol (gpt-6.1-sol) in Codex CLI.

1. **Coverage rounds.** Fresh sessions, each with the suite so far and two feedback tools, until the gains level off.
2. **Targeted sessions.** One session per group of the branches the rounds still miss.
3. **Bug finding.** The final suites and the runs recovered from the session transcripts (failing runs and value
   sweeps) are replayed on checking builds with assertions and sanitizers, then triaged.

**Start here.** [Check the paper's tables](#check-the-papers-tables) from the shipped data (5 minutes, no Docker or
credentials) · [run one coverage round](#run-one-coverage-round) (about 40 minutes and $6) ·
[fuzz your own program](#fuzz-your-own-program).

Badges sought: [STATUS.md](STATUS.md).
License: Apache-2.0 for code and data ([LICENSE](LICENSE)).

## Contents

| path | what |
|---|---|
| [`swefuzz/`](swefuzz) | the package and its CLI `swefuzz`: rounds, targeted sessions, bug finding, scoring, agents |
| [`targets/`](targets) | one conf per module of the paper (12), whole programs and their module partitions |
| [`prompts/`](prompts) | the round and targeted prompts (paper Figures 2 and 4) and the bug-stage job prompts |
| [`agents/`](agents) | `install.sh`: the pinned agent command-line tools that live outside the image |
| [`native/`](native) | `cli_gcov.c`: separates the coverage of developer tests that run through the command line |
| [`docker/`](docker) | the pinned image (Ubuntu 22.04, GCC 11.4.0 with its gcov) and its lock file |
| [`scripts/`](scripts) | `reproduce_*.sh`: the paper's tables from `data/`; `code_lines.py`: Table 7's program sizes |
| [`data/`](data) | coverage sets, Sol's final suites, the 339 previously unknown bugs and our 126 reports ([MANIFEST](data/MANIFEST.md)) |
| [`docs/`](docs) | [paper-map](docs/paper-map.md) (paper to code), [FIXES](docs/FIXES.md) (the rules the scores depend on) |
| [`tests/`](tests) | unit tests with fixtures (no Docker, network or model) |

## Check the paper's tables

Needs Python 3.10 or later and git; no Docker, no build, no model call.

```bash
git clone https://github.com/ise-uiuc/SWE-Fuzz && cd SWE-Fuzz
scripts/reproduce_rq1.sh   # RQ1: Table 2, Figure 5; the traditional fuzzers of Table 4 and Figure 7
scripts/reproduce_rq3.sh   # RQ3: Table 5's coverage column (all eight agents)
scripts/reproduce_rq4.sh   # RQ4: Table 6, whole programs (about 20 seconds)
scripts/reproduce_rq5.sh   # RQ5: Table 7, the bugs and our reports
```

Each prints the paper's table cells, for example `| All 12 | 64.8 | 58.2 | 53.3 | 52.9 | 74.2 | 76.3 | 85.5 |` for
Table 2, and these numbers of the text: `reproduce_rq1.sh` the baselines through the command line only, Figure 7's
five runs of AFL++ and the specialized fuzzer, Figure 5's regions, the branches only SWE-Fuzz or only the baselines reach, and those that stay out of the baselines'
reach even when everything the baselines run is counted;
`reproduce_rq4.sh` Table 6's totals, the command-line-only numbers and the branches only one side reaches;
`reproduce_rq5.sh` the bug kinds, the bugs only in discarded runs and the report states. Set `PYTHON` to choose the
interpreter. The unit tests check these values: `python3.12 -m unittest discover -s tests -t .` (511 tests; 7 skip
without Docker or gcc 11).

## What each result needs

Costs are the paper's list prices. Rerun code covers SWE-Fuzz only: the baselines (AFL++, the specialized fuzzers,
the corpus replays, SQLite's in-process developer suite, the LLM-based fuzzers and Taskflow) have no rerun code here, so the rerun costs are for SWE-Fuzz's
rows.

| paper | from the shipped data | rerun: reduced; full scale |
|---|---|---|
| Table 1 (modules) | branches: `data/rq1/modules.json`; lines: the last column of `curve.tsv`; builds: `targets/*.conf` | `swefuzz setup <module>` |
| Table 2 (RQ1) | `reproduce_rq1.sh`, every cell, and the baselines through the command line only | one module, e.g. SQLite ($28); all 12 ($1,107) |
| Figure 5 (RQ1) | `reproduce_rq1.sh`, every region | |
| Table 3 (strategies) | not shipped (the per-test strategy labels) | |
| Table 4 (RQ2) | AFL++, the specialized fuzzer and SWE-Fuzz with Sol (rounds, + targeted, All 6): `reproduce_rq1.sh`; with Opus: `reproduce_rq3.sh` | one Sol run on the six: rounds $126, with targeted sessions $629 |
| Figure 7 (five runs) | AFL++ and the specialized fuzzer: `reproduce_rq1.sh` (OpenSSL's specialized fuzzer through the command line only) | as Table 4 |
| Figure 8 (rounds) | run 1: `data/rq1/<module>/curve.tsv` | `swefuzz rounds` writes `curve.tsv` |
| Table 5 (RQ3) | coverage column: `reproduce_rq3.sh`, all eight agents; the other columns (cost, tool calls, tests, feedback calls, literal inputs) are not shipped | `swefuzz rounds --agent <key>` |
| Figure 9 (no feedback) | not shipped; no option removes the feedback tools | |
| Table 6 (RQ4) | `reproduce_rq4.sh`, every coverage cell (the OSS-Fuzz corpus total pools the five programs that have one) | SQLite, three rounds ($42); all six ($905) |
| Table 7 (RQ5) | `reproduce_rq5.sh`: the bug and report counts from the two lists; domain, command and LOC from `data/bug-programs.csv`, whose code lines `scripts/code_lines.py` counts in a checkout of the listed commit; RQ5's funnel (runs replayed, failing runs, groups, triaged, real, root causes) is not shipped | `swefuzz bugs <module> --run-id <id>`, for the 12 modules' confs only (the campaign's other programs have no conf here) |

Running time (Section 5.2): on the six representative modules, the coverage rounds take 8.7 CPU hours per module on average (at most 19.6) and the
targeted sessions 19.1 more; one SQLite round with Sonnet takes about 40 minutes.

| paper | where in the shipped data |
|---|---|
| Figure 3b (ImageMagick) | `data/suites/imagemagick-coders/rounds/test_r1_rasters.py`: the builder `bmp()` (line 134) and `test_bmp_header_versions` (line 153) |
| Figure 6a (OpenSSL) | `data/suites/openssl-x509/rounds/test_r5_names.py:12`, the `dn_rev` row |
| Figure 6b (PHP) | `test_side_constants_near_maximum_exit_table`, `data/suites/php-jit/targeted/part4/test_r0.py:14621` |

What is not shipped is listed in [data/MANIFEST.md](data/MANIFEST.md#not-shipped).

## Requirements and install

[REQUIREMENTS.md](REQUIREMENTS.md) lists what a run needs; [INSTALL.md](INSTALL.md) has the commands. Every build,
session and measurement runs in one pinned image, `swefuzz-sandbox:e1`: `e1` is the name of the pinned environment
([`docker/env.lock`](docker/env.lock); a changed value is a new environment with a new name). `swefuzz setup env`
installs Claude Code (in the image) and Kimi Code. Codex CLI (Sol, Luna) is installed from an unpacked Codex CLI
0.162.1 release: set `SWEFUZZ_CODEX_SRC=<dir>` before `swefuzz setup env`, or run `agents/install.sh codex <dir>`.
Grok Build: `agents/install.sh grok` fetches the pinned release binary, or set `SWEFUZZ_GROK_SRC=<file>` (a
downloaded copy) before `swefuzz setup env`; either is checked against `docker/env.lock`.

Rough waiting times (the confs' timeouts bound the developer-test runs):

| step | about |
|---|---|
| `swefuzz setup env` (the image, the pinned CPython, the agent CLIs) | tens of minutes |
| `swefuzz setup <module>` (plain and instrumented builds) | minutes (SQLite) to hours (LLVM, GCC) |
| `swefuzz developer <module>` | at most the conf's timeout: ImageMagick 1 h; SQLite 1.5 h; curl, GCC, nginx, Wireshark 2 h; LLVM, OpenSSL, PHP 3 h; CPython, git, FFmpeg 4 h |
| `swefuzz bugs <module>` | hours: the checking build, the replays of the suites and the model jobs |
| `swefuzz setup whole <prog>` | hours: the worker builds and the whole developer suite (up to 12 h for GCC) |

## Credentials

Copy [`.env.example`](.env.example) to `.env` (mode 600) and fill in the rows you use. Containers get the values by
name only (`docker run -e NAME`), and everything a session writes is scanned and redacted afterwards. The
`subscription` and `chatgpt` backends take a sign-in to your Claude or ChatGPT plan; every other backend takes an API
key or cloud credentials.

| agent | `--backend` | variables |
|---|---|---|
| Claude Code | `subscription` | `CLAUDE_CODE_OAUTH_TOKEN` (`claude setup-token`) |
| Claude Code | `anthropic` | `ANTHROPIC_API_KEY` |
| Claude Code | `bedrock` | `AWS_REGION` with access keys, `AWS_PROFILE` or `AWS_BEARER_TOKEN_BEDROCK` |
| Claude Code | `gateway`, `zai`, `minimax` | `ANTHROPIC_BASE_URL` + `ANTHROPIC_AUTH_TOKEN`; `ZAI_API_KEY`; `MINIMAX_API_KEY` |
| Codex CLI | `chatgpt` | `CODEX_AUTH_JSON`, the path of a `codex login --device-auth` auth.json |
| Codex CLI | `openai` | `OPENAI_API_KEY` |
| Codex CLI, Kimi Code | `bedrock` | `AWS_REGION` with static access keys or `AWS_PROFILE` |
| Kimi Code | `moonshot` | `KIMI_MODEL_API_KEY`; optional `KIMI_MODEL_BASE_URL`, `KIMI_MODEL_NAME`, `KIMI_MODEL_PROVIDER_TYPE` |
| Grok Build | `gateway`, `xai` | `GATEWAY_BASE_URL` + `GATEWAY_API_KEY`; `XAI_API_KEY` |

Agents (`--agent`): `sol`, `luna`, `opus`, `sonnet`, `glm`, `minimax`, `kimi`, `grok`; model ids per backend and list
prices are in [`swefuzz/agents/registry.py`](swefuzz/agents/registry.py). Effort is high for all but Kimi (max). Then
`swefuzz doctor --agent sonnet --backend subscription` checks the host, the image and that row (one line per check).

## Run one coverage round

Claude Code with Sonnet on the SQLite query planner (6,614 branches): the build, then one round of at most 100
tool calls.

```bash
swefuzz setup sqlite-planner && swefuzz developer sqlite-planner
swefuzz rounds sqlite-planner --agent sonnet --backend subscription \
  --stop-after 1 --run-id demo
```

Through the command line, the developer tests cover exactly 2,773 of 6,614 branches (41.93%). The round writes
`results/sqlite-planner/demo/`: `run.json`, `curve.tsv` and `rounds/r01/` (prompt, transcript, summary with cost,
coverage). The run's suite lives in the module's clone at `agent_tests/<run id>/gcov/system/` (`gcov`: the coverage
measurement it is scored with; `system`: tests that start the program through its command line), the path the
prompts name: `agent_tests/demo/gcov/system/` here, `agent_tests/sol-high/gcov/system/` for the run id `sol-high`
below.

The full protocol for one module with Sol (Codex CLI installed as in [Requirements and
install](#requirements-and-install); rounds stop once two in a row gain less than 0.5 points, at most 20):

```bash
swefuzz rounds   <module> --agent sol --backend chatgpt        # run id sol-high
swefuzz targeted <module> --agent sol --backend chatgpt --from-run sol-high   # sol-high-tgt
swefuzz bugs     <module> --run-id sol-high --run-id sol-high-tgt
```

Whole programs: `swefuzz setup whole <prog>` builds the worker builds (copies of the program's instrumented build, one
per worker that runs modules in parallel) and runs the whole developer suite once; `swefuzz whole ceilings <prog>`
writes each module's developer-test ceiling (the developer tests' coverage of the module, that run filtered to the
module's files, which the module's rounds report beside their own and need before they start); then
`swefuzz whole <prog> --rounds 3 --agent sol --backend chatgpt`.

**Re-measure a shipped suite** (no model): after `swefuzz setup sqlite-planner`,

```bash
swefuzz score suite sqlite-planner --suite data/suites/sqlite-planner/rounds \
  --full --out new.metrics.json
scripts/verify_coverage.py new.coverage.json \
  --recorded data/rq1/sqlite-planner/rounds.coverage.json.gz
```

prints `taken 6,422/6,614 (equal to the record)`. Timing-dependent tests (curl) may differ in a few branches at
another worker count.

**Score the targeted suites**: the targeted sessions' suite is kept in parts, `data/suites/<module>/targeted/part<k>/`,
each on top of the rounds' suite. Score each folder together with the rounds' suite and take the union of the branches
taken; `data/rq1/<module>/targeted.taken.json.gz` lists the arms the targeted tests took (an arm is one outcome of a
conditional: the paper's branch), and the rounds' arms together with these give Table 2's "+ targeted" column.

```bash
for p in data/suites/sqlite-planner/targeted/*/; do
  d=tgt-$(basename "$p"); mkdir "$d" && cp -r data/suites/sqlite-planner/rounds/. "$p". "$d"/
  swefuzz score suite sqlite-planner --suite "$d" --full --out "$d.metrics.json"
done
```

## Fuzz your own program

1. Copy [`docs/target-template.conf`](docs/target-template.conf) to `targets/<name>.conf`: repository, commit, build
   line, the tool, the module's files and a one-sentence description of the module.
2. `swefuzz doctor` lints it; `swefuzz setup <name>` clones and builds it.
3. `swefuzz developer <name>` measures the project's own developer tests (rounds start only after it).
4. `swefuzz rounds <name> --agent <key> --backend <backend>`.

A new agent CLI is an `Adapter` in `swefuzz/agents/` with its dispatch in `swefuzz/agents/base.py`, a registry row,
its pinned version and checksum (`docker/env.lock`, `swefuzz/rounds.py`) and its backends in `swefuzz/auth.py`; a new
backend is an entry and a branch in `swefuzz/auth.py`.

## Troubleshooting

- `doctor` fails on Docker: add your user to the `docker` group or use rootless Docker (cgroup v2 is required).
- A round the provider stops (usage limits) is not counted: rerun the same command after the window resets.
- "build changed": a session wrote into the instrumented build; rebuild with `swefuzz setup <module>`.
- ChatGPT sign-in: copy a fresh `auth.json` per machine; the harness never refreshes it.
- The `zai`, `minimax` and `xai` backends are untested.

## Third-party programs and model terms

The 12 programs are fetched at build time at pinned commits (`targets/*.conf`) and not redistributed. The agent CLIs
are pinned in `docker/env.lock` and used under their vendors' terms with your own accounts; check your provider's terms
before automated use.

## Citation

```bibtex
@misc{swefuzz2026,
  title  = {{SWE-Fuzz}: Coding Agents Are Autonomous Software Fuzzers},
  author = {Nam, Doha and Yang, Yihan and Yang, Chenyuan and Zhang, Lingming and Lou, Yiling},
  year   = {2026},
  note   = {Artifact: https://github.com/ise-uiuc/SWE-Fuzz}
}
```
