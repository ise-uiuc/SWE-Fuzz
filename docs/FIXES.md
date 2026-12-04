# Fixes the scores depend on

Each row is a rule the scores depend on: the risk it guards against, what the artifact does, and the tests that fail
when the rule is undone (run them with `python3.12 -m unittest <module>`), or how it is checked otherwise. Most ids `F-nn`
are cited in the code.

## A. Scoring unit and the gcov reader

| # | risk | what the artifact does | guarded by |
|---|---|---|---|
| F-01 | a line compiled into several function instances (templates, a file in two objects) lists its arms once per instance | the unit is the unique arm `[line, index]`, taken if any instance took it; incremental batches merge on that basis | `tests/unit/coverage/test_fixes.py` (template instantiated twice; two-batch merge) |
| F-02 | gcov knows C++ exception edges only on executed lines, so the denominator would move with coverage | throw arms are read from the `.gcno` and left out of numerator and denominator | `tests/unit/coverage/test_fixes.py` (throw arms), `tests/unit/coverage/test_golden.py` |
| F-03 | gcovr's text parse costs about 90-100 s per measurement | a gcov JSON reader that rebuilds gcovr 8.6's records byte for byte; counts of 2^32 and more count as taken | `tests/unit/coverage/test_golden.py` (gcc-11 toy `.gcno`/`.gcda` -> expected JSON) |
| F-04 | builds and reports made with the host's compiler and gcov differ from the pinned ones | one pinned image builds, runs and scores; a `.gcno` from GCC 12 or later, or a gcov version warning, stops the reader; build stamps checked before each measurement | `tests/unit/target/test_target.py` (build stamps), `tests/unit/doctor/test_doctor.py` |
| F-05 | omit globs that miss whole-path matches; gcov run over unrelated `.gcno` files of the build | omit globs match the whole path; data files are searched only in the scored files' object dirs | `tests/unit/suite/test_coverfix.py` (omit globs) |
| F-06 | a scoped reset that skips nested object dirs carries stale counters over | reset deletes `.gcda` recursively in the scored object dirs | `tests/unit/coverage/test_fixes.py` (nested object dir) |
| F-07 | a `.gcda` the measuring user cannot delete gives zero verdicts | such a file stops the reset | `tests/unit/coverage/test_fixes.py` |
| F-08 | concurrent feedback calls reset each other's counters | one measurement per build at a time (a lock from reset to collect, inherited by children) | `tests/integration/toy_gcc/test_measure_lock.py`, `tests/unit/coverage/test_gcda_iso.py` |
| F-09 | a suite emptied by removing an agent's `conftest.py` would measure as "0 test files" and stop the run | a `.gcno` without `.gcda` reads as all missed; an emptied round is a scored row marked `empty_suite` | `tests/unit/suite/test_conftestnote.py` |

## B. Instrumentation, builds and the developer-test line

| # | risk | what the artifact does | guarded by |
|---|---|---|---|
| F-10 | `-fprofile-filter-files` misses `./x.c`, headers, `.inc` and generated files for directory scopes | a directory or `.` scope gets no filter (every object instrumented, scored by path); a file list keeps the filter | `tests/unit/target/test_target.py` (filter flag), `tests/unit/suite/test_coverfix.py`, `tests/unit/coverage/test_gcda_whole.py` |
| F-11 | header-only `.gcno` files would count as instrumented objects | setup counts only `.gcno` files with functions of a scored file, and fails on none | `tests/unit/suite/test_coverfix.py` (instrumented-object count) |
| F-12 | a session that changes the measurement build leaves later rounds measured on another build | the build is snapshotted before and after each session; a change: the round is not counted, the suite restored, the run stops | `tests/unit/rounds/test_runner.py` (build changed), `tests/unit/targeted/test_runner.py`, `tests/unit/sandbox/test_sandbox.py` |
| F-13 | rounds without the developer-test ceiling, or with one older than a rebuild, compare against a missing or stale line | a run refuses to start without the ceiling or when it predates the build stamp | `tests/unit/target/test_target.py` (stale ceiling), `tests/unit/rounds/test_runner.py`, `tests/integration/test_seams.py` |
| F-14 | file lists through argv globs or unchecked `xargs` drop inputs silently | rule for target confs; `swefuzz doctor` lints `upstream_cmd` | `tests/unit/target/test_target.py` (conf lint) |
| F-15 | the developer-test line mixes unit-test programs with the command-line tool | an `LD_PRELOAD` shim sends the CLI processes' counters to a second tree; the CLI-only line is reported beside the whole | `tests/integration/toy_gcc/test_cli_developer.py` |
| F-16 | CPython's threaded developer-test run gives racy counters | the developer-test line is measured on a `-fprofile-update=atomic` build for CPython | `tests/unit/target/test_target.py` (atomic copy); documented in `targets/cpython-frontend.conf` |
| F-17 | a developer-test command that hits its timeout behind `; true` records a truncated line | GCC's whole-program command counts its files and exits 3 unless all ran | `tests/unit/whole/test_whole_confs.py` (GCC's command on a toy tree) |
| F-18 | developer-test commands end in `; true` behind `timeout`, so a cut run goes unseen | the measurement records whether the timeout fired and prints it | `tests/integration/toy_gcc/test_cli_developer.py` (developer-test line timeout report) |

## C. Measurement runs of a suite

| # | risk | what the artifact does | guarded by |
|---|---|---|---|
| F-19 | process limits and core dumps fail tests or void cached batches | test containers: no network, host uid, pids 65536, no core files | `tests/unit/suite/test_coverfix2.py`, `tests/unit/sandbox/test_sandbox.py` |
| F-20 | a pytest that never started or crashed would read as "0 passed" and a zero score | such a run is a broken measurement: the round is not measured and the run stops | `tests/unit/rounds/test_runner.py` (a broken measurement) |
| F-21 | re-running a large suite every round takes hours | incremental measurement: only files no valid batch holds are run; any change of files, imports, build, venv, gcov or image voids a batch | `tests/unit/suite/test_coverfix.py` (incremental cache) |
| F-22 | a flaky test can fail in the measurement after passing drop-fail | the round stops as flaky instead of being scored | `tests/unit/suite/test_coverfix2.py` |
| F-23 | suites killed at the memory cap give partial results | a kill at the cap is never used: rerun once at twice the cap, a second kill stops | `tests/unit/rounds/test_runner.py` (memory kill), `tests/unit/sandbox/test_sandbox.py` |
| F-24 | a test limiting file size cuts the shared `.gcda`; later tests fail and would be dropped | such test files run alone under their own counter tree, summed into the build; a cut profile is refused by name | `tests/unit/coverage/test_gcda_iso.py` |
| F-25 | one slow test can keep one worker busy for hours | `--dist worksteal` with the pinned xdist | `tests/unit/bugs/test_capture.py` (the pytest argv with `--dist worksteal`) |

## D. Acceptance: passes and starts through the interface

| # | risk | what the artifact does | guarded by |
|---|---|---|---|
| F-26 | static unit-test detection deletes correct tests | drop-unit trusts the log of tests seen starting the program; for C targets only tests that never started it go, and the next task lists them | `tests/unit/suite/test_coverfix.py` (drop-unit by the entry log), `tests/integration/test_seams.py` |
| F-27 | helper modules importing each other would crash drop-unit | the analysis is cached and independent of import order | `tests/unit/suite/test_coverfix.py` (import cycle) |
| F-28 | one failing case of a parametrized test would remove the whole test | failing cases go to a deselect list the plugin honours in every run | `tests/unit/suite/test_coverfix.py` (per-case drop) |
| F-29 | inherited failures, guesses and unread reports would drop or keep tests wrongly | drop-fail decides from the file's own report only; an unreadable report holds the round | `tests/unit/rounds/test_runner.py` (a held acceptance) |
| F-30 | deleting a fully failing helper file breaks the files that import it | a failing file a kept file imports stays, its tests stripped | `tests/unit/suite/test_coverfix.py` (helper file) |
| F-31 | a run where no test passed and several files failed (binary missing) would wipe the suite | such a run is held and drops nothing | `tests/unit/suite/test_coverfix.py` (held runs) |
| F-32 | an agent's `conftest.py` shadows the harness fixture | it is removed before and after sessions; the next task says so in one line | `tests/unit/suite/test_conftestnote.py` |
| F-33 | earlier tests edited by the model would be measured; a crash in keep-prior would go unseen | earlier tests are restored if deleted; changed ones are kept only as supersets, else saved under a new name | `tests/unit/suite/test_multiuser.py` |
| F-34 | tests can forge counters (`.gcda`, `GCOV_`, `LD_PRELOAD`, harness paths) | such tests are scored but flagged per round | `tests/unit/feedback/test_feedback.py` (audit) |

## E. Round protocol

| # | risk | what the artifact does | guarded by |
|---|---|---|---|
| F-35 | comparing two-decimal percentages in floating point puts an exact 0.5 rise on either side of the stop rule | compared in hundredths; a tie is never flat, also when a run is resumed | `tests/unit/rounds/test_runner.py` (StopRule table) |
| F-36 | raising the cap mid-run would change the prompt | the task states "round k of at most N" and the stop rule in every round; one run = one model, effort, budget and CLI (`run.json` refuses another) | `tests/unit/rounds/test_runner.py`, `tests/unit/rounds/test_task_golden.py`, `tests/unit/prompts/test_prompts.py`, `tests/unit/agents/test_registry.py` |
| F-37 | rounds a content filter or API error ended would count as attempts | such a round keeps its tests and score but counts toward neither cap nor stop rule; two in a row stop | `tests/unit/rounds/test_runner.py`, `tests/unit/agents/test_budget.py`, `tests/unit/agents/test_chat.py`, `tests/unit/agents/test_codex.py` |
| F-38 | a usage-limit error at the first request, or a killed round, would leave a curve point | a round counts only if the agent made a tool call and the measurement wrote a row; two unreached rounds stop | `tests/unit/rounds/test_runner.py` |
| F-39 | the scaffolds count different budgets (turns vs calls) | one budget for every scaffold: 100 tool calls, 10 minutes a command, 2 hours a round, notices at 15 and 5 left; targeted units the same | `tests/unit/agents/test_budget.py`, `tests/unit/agents/test_codex.py`, `tests/unit/targeted/test_runner.py` |
| F-40 | parallel tool calls can pass the cap | a call counts when admitted, under a lock; calls past the cap are refused | `tests/unit/agents/test_chat.py`, `tests/unit/agents/test_codex.py`, `tests/unit/agents/test_budget.py` |
| F-41 | a CLI can run tool calls a post-call hook never sees, so it would pass the cap | Grok sessions go through the strict call gate: the proxy admits each call and takes calls past the cap out of the answer | `tests/unit/agents/test_chat.py`, `tests/unit/agents/test_proxy.py` |
| F-42 | a scaffold fires its post-call hook for only some calls, so notices would be missed | notices come from the driver's own count, said once | `tests/unit/agents/test_budget.py`, `tests/unit/agents/test_codex.py` |
| F-43 | Claude Code stops commands at 2 minutes by default and the model polls background jobs | command timeouts raised to 10 minutes, background tasks off, `--max-turns` only as a safety value | `tests/unit/agents/test_registry.py` (argv golden) |
| F-44 | Kimi Code hard-codes 60/300 s command limits | the pinned install is patched to 600 s | no unit test: `agents/install.sh` checks the patched file against `KIMI_CODE_MAIN_PATCHED_SHA256` and each Kimi session checks the patched tree |
| F-45 | a project's `AGENTS.md` can tell the agent to read a policy first; with no network it then writes nothing | every session sees agent instruction files as empty | `tests/unit/sandbox/test_sandbox.py` (agent docs) |
| F-46 | agents find leftovers (counters, developer test logs) | source read-only; `.git`, developer test dirs and other suites hidden; egress to the model host only | `tests/unit/sandbox/test_sandbox.py` (mounts and masks); `docker/probe.sh` via `swefuzz doctor --probe` |
| F-47 | parallel sessions refreshing one ChatGPT sign-in revoke it; codex reserves the provider id `openai`; streams drop | expiry checked at launch, no refresh inside; provider id `openai-api`; 10 stream retries | `tests/unit/agents/test_codex.py`, `tests/unit/auth/test_resolve.py` |
| F-48 | CLI token totals are cumulative over resumes; billed and list prices differ | cost = this invocation's tokens times the list price of the exact model id; an unpriced id is an error | `tests/unit/agents/test_registry.py` |
| F-49 | a suite whose harness version is unknown cannot be tied to its code | `run.json` records the harness commit | `tests/unit/rounds/test_runner.py` (run.json), `tests/unit/agents/test_registry.py` |

## F. Targeted sessions

| # | risk | what the artifact does | guarded by |
|---|---|---|---|
| F-50 | gcov has no record for always-inlined functions, so their lines joined the previous function | spans split at a column-0 `}` followed by a definition; items over 100 arms cut into parts | `tests/unit/suite/test_split100.py` |
| F-51 | one-branch units waste a session each; a broken unit would end the pass | small items of one file bundled up to 40 arms, nearest first, at most 12; units not run are retried, three in a row stop | `tests/unit/targeted/test_partition.py` (Partition against a reference implementation), `tests/unit/targeted/test_runner.py` |
| F-52 | arms a unit's tests take elsewhere would go uncredited | every arm a unit's tests take (any file) is credited; an item left with none is `hit-incidental` without a session | `tests/unit/targeted/test_runner.py` |
| F-53 | unit ids of up to 422 characters make file names too long | long ids become a head plus a 12-hex hash | `tests/unit/feedback/test_feedback.py` (long ids), `tests/unit/targeted/test_partition.py` |
| F-54 | sessions are wanted over an explicit list of arms | `--arms FILE` | `tests/unit/suite/test_split100.py` (arm list) |
| F-55 | a usage-limit refusal of the first request would be recorded as a provider end | it stays "not run"; a provider end before the first call is `provider` | `tests/unit/targeted/test_partition.py`, `tests/unit/targeted/test_runner.py` |
| F-56 | a build copied from another tree writes its counters into that tree | a binary whose compiled-in counter path is not under this build is refused | `tests/unit/target/test_target.py` (foreign build path), `tests/unit/targeted/test_runner.py` |
| F-57 | the units the sessions get depend on the bundling values | `Protocol` holds the paper's values: u_min 40, small items of one file bundled nearest lines first (`proximity`), at most 12 functions | `tests/unit/targeted/test_partition.py` (defaults matter) |
| F-58 | a target check that measures failing tests too credits arms only failing tests take | drop-fail runs on the unit file before the verdict, so only passing tests are credited; `--credit-failing` credits the others too | `tests/unit/targeted/test_runner.py` |

## G. Whole programs

| # | risk | what the artifact does | guarded by |
|---|---|---|---|
| F-59 | module workers and the developer-test run's build can differ in objects (test programs, generated arms) | the union is intersected with U (every arm of the developer-test run); arms only a worker reports are left out and named; arms a worker lacks count as uncovered; more than 0.5% of U lacking: refused | `tests/unit/whole/test_union.py` (U intersection, worker-only arms, lost-arm refusal) |
| F-60 | rounds cut by a usage limit make the suite's round number exceed the counted round, and modules would be skipped | the R-th counted round is the one measured (provider rounds subtracted); the spend includes the provider rounds before it | `tests/unit/whole/test_whole_program.py` (counted-round refusal), `tests/unit/whole/test_union.py` (curve-row mapping) |
| F-61 | a module the stop rule ended before round R has no round-R snapshot | its latest earlier snapshot is used and named in the report | `tests/unit/whole/test_union.py` (earlier round) |
| F-62 | in GCC sessions GCC's own gcov, first on the session PATH, crashes on GCC 11 data | the feedback tools call the image's gcov by absolute path (`SWEFUZZ_GCOV`; the whole GCC conf sets it to the image's gcov-11) | `tests/unit/feedback/test_feedback.py`; `targets/whole/gcc.conf` |

## H. Bug stage (signatures and clusters must not change)

| # | risk | what the artifact does | guarded by |
|---|---|---|---|
| F-63 | symbolizing every replay is slow; crash signatures need frames | only crash records are re-run symbolized | `tests/unit/bugs/test_replay.py` |
| F-64 | signatures without detail merge unrelated failures; positive exit codes would read as crashes | split by failure site; positive exit codes are diagnostics | `tests/unit/bugs/test_replay.py`, `tests/unit/bugs/test_pretriage.py`, `tests/unit/bugs/test_pretriage_golden.py` (`tests/golden/pretriage`) |
| F-65 | capture on the host exhausts connection tracking; temp paths would point at stale dirs | capture and replay in target containers; pytest temp paths rewritten into the job's dir | `tests/unit/bugs/test_capture.py`, `tests/unit/bugs/test_replay.py` |
| F-66 | a call naming `/dev/full` would abort replay as a full disk | `ENOSPC` by design is accepted | `tests/unit/bugs/test_replay.py` |
| F-67 | large sparse inputs copied densely fill the disk | holes kept, copies capped | `tests/unit/bugs/test_capture.py` |
| F-68 | nondeterministic items give a different result per run | the first result line n times, extra runs trimmed | `tests/unit/bugs/test_replay.py` |
| F-69 | a failure family left out of the triage queue is never triaged | every family is queued (no cap on the queue) | `tests/unit/bugs/test_pretriage.py`, `tests/unit/bugs/test_pretriage_golden.py` |
| F-70 | mining jobs on sessions without any failure trace find nothing | such sessions are skipped | `tests/unit/bugs/test_mining.py` |
| F-71 | server CLIs (curl, nginx) cannot be replayed without the test's server | capture runs the checking build inside the suite and records its result, paired with the release run | `tests/unit/bugs/test_capture.py`, `tests/unit/bugs/test_finder.py`, `tests/unit/bugs/test_replay.py` |
