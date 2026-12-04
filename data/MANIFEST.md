# Data

71 MB in git. The scripts in `scripts/` read it without model calls or builds
([README](../README.md#what-each-result-needs)). In the key files the developer tests' count is the field `human=`.
An *arm* in these files is what the paper calls a branch: one outcome of a conditional, `[line, index]`
in a source file (`index` numbers the outcomes on that line).

## Files

| path in `data/` | what | read by | paper |
|---|---|---|---|
| `rq1/modules.json` | the 12 modules in the paper's order: program name, branches, specialized fuzzer, the module's files in this folder | `scripts/rq1_table.py` | Tables 1, 2 |
| `rq1/<module>/developer.coverage.json.gz` | the developer tests as the conf runs them (SQLite: its command-line tests; its in-process suite is `developer.inproc`); its arms (executed + missing) are the module's arm set, which every other file of the module must have | `rq1_table.py` | Table 2 |
| `rq1/<module>/developer.cli.coverage.json.gz` | the developer tests that start the program through its command line (CPython: the whole suite) | `rq1_table.py` | RQ1 text (command line) |
| `rq1/sqlite-planner/developer.inproc.coverage.json.gz` | SQLite's in-process Tcl test suite on the same build | `rq1_table.py` | Table 2, SQLite (96.0) |
| `rq1/<module>/corpus.coverage.json.gz` | the OSS-Fuzz corpus, every input replayed through the command-line tool (GCC: none, not in OSS-Fuzz) | `rq1_table.py` | Table 2, RQ1 text |
| `rq1/<module>/corpus.harness.coverage.json.gz` | the same inputs through their own fuzz harnesses | `rq1_table.py` | Table 2 |
| `rq1/<module>/aflpp.t<k>.coverage.json.gz`, `k` = 1 (every module), 2..5 (the six modules of Table 4) | AFL++ guided by the module's files, 24 hours on one core per run, its queue replayed through the command line | `rq1_table.py` | Tables 2 and 4 (run 1), Figure 7 |
| `rq1/<module>/fuzzer.t<k>.coverage.json.gz`, `k` = 1 (every module), 2..5 (the six modules of Table 4) | the module's specialized fuzzer (`modules.json`), the same way | `rq1_table.py` | Tables 2 and 4 (run 1), Figure 7 |
| `rq1/<module>/{aflpp,fuzzer}.t1q.coverage.json.gz` | run 1's queue replayed through the command line with the same replay as runs 2-5 | `rq1_table.py` | Figure 7 |
| `rq1/<module>/fuzzer.harness.coverage.json.gz` | the specialized fuzzer's run 1 through its own harness (seven modules) | `rq1_table.py` | Tables 2 and 4 |
| `rq1/<module>/rounds.coverage.json.gz` | SWE-Fuzz with Sol (`gpt-6.1-sol`), run 1: the final coverage round | `rq1_table.py`, `reproduce_rq3.sh` | Tables 2 and 4 "Rounds", Table 5 (Sol) |
| `rq1/<module>/targeted.taken.json.gz` | every arm the tests of Sol's targeted sessions of run 1 took (arms that only failing tests took removed), cut to the module's arms | `rq1_table.py` | Tables 2 and 4 "+ targeted" |
| `rq1/<module>/curve.tsv` | Sol run 1, one row per coverage round: round, tests passed/failed/skipped, branch %, branches, line %, lines | | Figure 8 (run 1), Table 1 (lines) |
| `rq3/<agent>/<module>.coverage.json.gz` | the final coverage round of the other seven agents (Opus, Sonnet, Kimi, MiniMax, Grok, GLM, Luna) on the six representative modules, one run each | `scripts/reproduce_rq3.sh` | Table 5 coverage, Table 4 (Opus) |
| `suites/<module>/rounds/` | Sol run 1's final suite of the coverage rounds: pytest files that start the program through `run_cli` (`test_r<k>_*.py`: written in round k); `ROUND` holds the number of the last round | `swefuzz score suite <module> --suite ...` | Tables 2 and 4, bug replay |
| `suites/<module>/targeted/part<k>/` | Sol run 1's targeted sessions' suite in parts, each scored on top of the rounds' suite (parts can share files), and the sessions' notes on the branches they did not take (`unreachable.md`); `data/rq1/<module>/targeted.taken.json.gz` is the union of what they took | as above | Tables 2 and 4 "+ targeted" |
| `whole/union-r3.keys.tsv.gz` | per whole program: every arm (`A`), the union of its module suites after round 3 (`U`), the developer tests through the command line (`H`), as `swefuzz whole union --keys` writes them | `scripts/whole_table.py`, `tests/unit/whole` | Table 6 SWE-Fuzz |
| `whole/baselines.keys.tsv.gz` | per whole program, on the baseline builds: the developer tests through the command line (`H`), the whole developer suite (`W`), SQLite's in-process suite (`I`), the OSS-Fuzz corpus through the command line (`C`) and through its fuzz harnesses (`O`); for GCC the arms only one of the two builds has (`X`, `Y`) | `scripts/whole_table.py` | Table 6 baselines; RQ4 text (command line, branches only one side reaches) |
| `bugs.csv` | the 339 previously unknown bugs of the 25 programs that received our reports | `scripts/reproduce_rq5.sh` | Table 7, RQ5 text |
| `bug-reports.csv` | our 126 reports of them, each with its status and, except five private ones, its tracker link | `scripts/reproduce_rq5.sh` | Table 7, RQ5 text |
| `bug-programs.csv` | the 25 programs: name, repository, domain, command, commit, C/C++ code lines, whether it contains a module of Table 1 | `scripts/reproduce_rq5.sh`, `scripts/code_lines.py` | Table 7 |

## Formats

**Coverage JSON** (`*.coverage.json.gz`, gzip): the shape `swefuzz score` writes, cut to branch arms:
`{"meta": {...}, "files": {"<file>": {"executed_branches": [[line, arm], ...], "missing_branches": [...]}}, "totals":
{"covered_branches": n, "num_branches": n}}`. An arm is counted once even when its line is compiled into several
function instances, and gcov's exception arms are left out.
For a baseline the file is the union of the baseline's rows (one per fuzzer, harness or input set of it). Read with
`swefuzz.whole.load_files` / `arms` / `all_arms`, or plain `json` + `gzip`.

**Arm lists** (`targeted.taken.json.gz`): a JSON list of `[file, line, arm]`, sorted.

**Key files** (`whole/*.keys.tsv.gz`, gzip, tab-separated). `union-r3.keys.tsv.gz`: per program a header
`#P <prog> U=<arms of the program> union=<n> human=<n> hcli=<n or -1> modules=<n>`, then `<A|U|H> <prog> <file> <line> <arm>`
lines (`hcli=-1`: `human=` already is the command-line count and no `H` lines follow). Its `H` lines are
the developer tests through the command line on the runs' build; Table 6's baselines come from `baselines.keys.tsv.gz`.
`baselines.keys.tsv.gz`: per program `#B <prog> arms=<n> hcli=<n> whole=<n> corpus=<n or -1> harness=<n or -1>
inproc=<n or -1>` (the counts of its `H`, `W`, `C`, `O` and `I` lines), then `<H|W|I|C|O|X|Y> <prog> <file> <line>
<arm>` lines. Each baseline counts all its entries: the developer tests are `H | W | I`, the OSS-Fuzz
corpus `C | O` (OpenSSL's harness lines include the fuzzers its command-line replay does not cover) and both combined
their union, on the baseline build's arms. The baseline builds have the same arm keys as the runs' builds except on
GCC: `X` lists the 52 arms only the runs' build has, `Y` the 44 only the baseline build has (GCC has no corpus).

**`bugs.csv`**: `bug` (1..339, ordered by Table 7's programs), `program` and `repository`, `kind` (`crash or ICE`,
`wrong result`, `assertion only`, `sanitizer only`, `hang`, `undecided` where the records decide no kind), `stages`
(every place the bug appears: `RTE` and `TTE` runs of the coverage rounds and targeted sessions that the agents
discarded, `RF` and `TF` tests in their final suites; empty when the bug has no run record), `discarded_only`
(`true` when it appears only in discarded runs), `evidence` (why it counts as previously unknown: `latest, no upstream
issue` = it still failed on the latest upstream code at our check and no upstream issue described it; `our report` =
our report of it is in `bug-reports.csv`), `report` (that report's link; `private` for a report the project asked to
keep private; empty when the bug was not reported) and `status` (that report's state, as in `bug-reports.csv`; empty
when the bug was not reported). 216 of the 339 bugs appear only in runs the agents discarded.

**`bug-reports.csv`**: `program, repository, tracker, report, url, title, status, fix, bug`: one row per report (126),
`status` is the report state the paper counts (`confirmed`, `fixed`, `pending`: still open; none
rejected). `fix` names the fixing commit or pull request where the tracker did; `bug` lists the report's rows in
`bugs.csv` (space-separated). Reports a project asked to keep private have no link or title (`report`: their filing
date).

**`bug-programs.csv`**: `program, repository, domain, command, commit, code_lines, table1`; `command` names the
command-line tools SWE-Fuzz ran in that program; `code_lines` counts the git-tracked C/C++ files at `commit` outside
test directories, lines that hold code once comments are removed (`scripts/code_lines.py`; LLVM its `llvm/` directory,
GCC its `gcc/` directory), and Table 7 prints it in thousands with a k (LOC); `table1` is `yes` for the programs that contain
one of the 12 core modules.

## What each developer-test line runs

`swefuzz developer <module>` runs the conf's `upstream_cmd` on the instrumented build (`targets/<module>.conf`, whose
comments give the details and sources); `developer.coverage.json.gz` is that run. The conf's `upstream_tests` paths
are hidden from every session and scoring run.

| module | what the conf runs |
|---|---|
| LLVM SelectionDAG | `llvm-lit` over the X86 and generic code-generation tests and the X86 debug-info tests (`llvm/test/CodeGen/X86`, `CodeGen/Generic`, `DebugInfo/X86`) against the instrumented `llc`; tests that need an unbuilt tool or another target skip |
| GCC vectorizer | the `gcc.dg/vect` files and the 506 `gcc.target/i386` files that use the vectorizer (the tests of `vect.exp`, `complex.exp`, the x86 cost-model `.exp` files and `i386.exp`), each compiled twice: with `vect.exp`'s default flags, and at `-O3 -march=x86-64-v4` |
| nginx HTTP | the whole `nginx-tests` suite (`prove .` with `TEST_NGINX_BINARY`); tests for modules the build lacks skip |
| SQLite planner | the tests that drive the `sqlite3` CLI: `testrunner.tcl`'s `shell` permutation (`test/shell*.test`) through a `testfixture` built without coverage flags; `developer.inproc` is SQLite's in-process Tcl suite on the same build |
| OpenSSL X.509 | the project's harness (`make test`, `test/run_tests.pl`) on every recipe but the fuzz-corpus replays and the external suites |
| git pack | the `t/` suite through `prove` (no SVN, CVS or Perforce tests) |
| Wireshark TLS | the project's pytest suite as CI runs it, from `build/`, without capture or the GUI |
| PHP JIT | `run-tests.php` over the engine, opcache (with its JIT tests), language and `zend_test` `.phpt` suites, twice: tracing JIT, then function JIT |
| FFmpeg H.264 | FATE with the external sample suite (`make fate`); the samples must be in `work/ffmpeg-h264/fate-suite` (FFmpeg's `make fate-rsync SAMPLES=work/ffmpeg-h264/fate-suite` fetches them) |
| CPython front end | `python -m test` (regrtest) in two passes, the 46 parser and compiler modules first, then the rest; `-u all` without network, GUI, curses, audio and large-file resources |
| ImageMagick coders | the project's `make check` as CI runs it: the 25 TAP tests through `utilities/magick` and `tests/validate` |
| curl HTTP | the non-flaky suite (`make nonflaky-test`: `runtests.pl` without flaky and timing-dependent tests) against the local test servers |

The whole-program confs (`targets/whole/`, Table 6) run each project's whole developer suite the same way; GCC's
compiles every C, C++ and x86 test file of `gcc/testsuite`.

## Provenance

All files were copied from the paper's run records. Every coverage file of a module has the module's arm set.

## Not shipped

- Session trajectories, per-round coverage JSONs other than the final round, the targeted records (units, per-unit
  outcomes) and the bug stage's replay records and clusters.
- Sol's runs 2-5 (Figures 7 and 8), the LLM-based fuzzers and Taskflow (Table 4, Figure 7), the no-feedback runs
  (Figure 9), the run costs (Tables 4, 5 and 6), and Table 5's other columns (tool calls, tests, feedback calls,
  literal inputs).
- Table 3's per-test strategy labels.
- RQ5's funnel (runs replayed, failing runs, groups, triaged, real bugs, root causes).
- The OpenSSL specialized fuzzer's runs 2-5 through its harness.
- The baselines' inputs (corpora and fuzzer queues) and the per-item triage verdicts.
- The instrumented builds (rebuilt by `swefuzz setup` at the pinned commits) and the third-party test corpora.
