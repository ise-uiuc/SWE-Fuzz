# Common instructions for triage agents (any target)

<!-- Template: swefuzz/bugs/pretriage.py writes queue/batch-NN.md from this file, replacing
{{CONTEXT}}, {{CLUSTERS}}, {{OUTDIR}} and {{ORACLE}}. swefuzz/bugs/triage.py (Triage.batches) then fills {{PROJECT}},
{{RELEASE}}, {{ORACLE_RUN}}, {{SOURCE}} and {{COMMIT}} from the checking build and the target conf. Used by hand, fill them in
yourself. -->

Context: LLM-generated test suites for {{PROJECT}} were recorded as CLI invocations and replayed on a checking build
of the same commit ({{COMMIT}}): assertions, verifiers and sanitizers on, as the target conf sets them. {{CONTEXT}}
The pretriage context line above may describe the run in LLVM terms (llc, `-verify-machineinstrs`, 23.1.2); for this
target read it as "the checking build" and "the release build" below. Likewise each queue dir's `cmd.txt` is written
in llc form; the exact recorded call is in `meta.json` (`reps[].rec` is the record dir with `argv.json`, the input
files and `stdin`; `reps[].opts` are the arguments).

Pretriage already did the deterministic part: clusters below are failures with the same signature (sanitizer report
and top frame, assertion text and file, internal-error text, uncaught exception, signal, timeout), after removing
signatures already known (the known-signatures file, if one was given, target column = this target). Non-zero exits without a
crash signature are `unsure: diag` (usually an intended error message for invalid input) and come last. The release
column is the plain build's verdict per record (`ok_rel` = runs fine, `same_rel` = same failure, `fail_rel` = another
failure). Treat the pretriage verdicts as hints and check them.

Tools:
- Checking build, as replayed: {{ORACLE_RUN}} (`<args>`: the item's own arguments; plain path: {{ORACLE}}). Other tools of the same build sit next to it.
- Release build (checks off, what users run): {{RELEASE}}.
- Source at the replayed commit: {{SOURCE}} (no git history).
- Use at most 8 parallel processes, and give every run a timeout
  (a hang is a finding: note the time).

For each cluster in your batch:
1. Read its queue dir (meta.json lists the representatives and record dirs); check whether the cluster holds more than
   one root cause (look at the variants and a few more records with the same signature). One cluster may be MIXED:
   then say which sub-cause your verdict is about, and keep the others apart in notes.md.
2. Input validity, by the project's own rules. This decides whether it is a bug:
   - Use the project's own validator, parser or checker when there is one (a lint/check mode of the CLI, a schema,
     the language reference, the project's tests of the same feature). An input the project documents as invalid or
     unsupported is INVALID INPUT unless the program crashes, corrupts memory or silently gives a wrong result on it:
     a clean error message on bad input is the intended behaviour.
   - Read the documented contract of every option and input format involved (man page, `--help`, docs/ in the
     source). Inputs that only a test harness can build (internal APIs, debug-only modes the docs call unsupported)
     are not user-reachable.
   - REAL BUG only for a failure a rerun shows: a crash or signal, an assertion or internal check (a debug build's
     own leak or consistency check too), a sanitizer report, a hang, or a wrong result you show ("wrong_result":
     true, with wrong_output.txt).
   - An error exit or error message alone, on any input (a valid input refused, a spurious error too), is NOT A BUG,
     or INVALID INPUT when the input breaks the documented contract.
3. Options: classify every option as (a) default or documented user options, (b) hidden, debug-only, internal or
   experimental options (undocumented flags, developer modes, environment knobs). Drop them one by one and record
   which are needed. A failure that needs a class (b) option is NEEDS HIDDEN OPTION ONLY.
4. Reduce: use the project's own reducer when it has one (for example a `*-reduce` tool next to the checking build,
   or one the docs name); otherwise reduce by hand (delta-debug lines, tokens, nesting), checking after each step that
   the same signature still appears on the checking build with the same options. Keep the reproducer minimal and
   readable, and check that the reduced input is still valid by step 2 (reduction often makes inputs invalid).
5. Release vs checking build: run the reduced input on the release build. Record what a user sees there: the same
   crash, a different crash, a hang, a wrong result (say how you know: the documented semantics, another mode of
   the same tool, an independent check), a clean error, or nothing. An assertion only the checking build reports,
   with correct release output or a clean error there, is assertion-only (say both behaviours); a sanitizer report
   counts on its own.
6. Root cause: read the source at {{SOURCE}} and form a hypothesis: file:line, the function, and the invariant that
   breaks. Say "looks like" unless you confirmed it (a debugger, a print, a minimal patch that makes it go away).
7. Write results to {{OUTDIR}}/: the reduced input, cmd.txt (one exact command per line, absolute path of the binary,
   relative input paths; `#` lines are comments), out-checking.txt and out-release.txt (real output, trimmed),
   notes.md (validity verdict and the rule it rests on, options needed, reduction, release vs checking behaviour,
   root-cause hypothesis with file:line, whether the result is wrong and how you know). If a pretriage verdict was
   wrong (a known match that is a different bug, a cluster that merges several causes), say so in notes.md.
   Do NOT comment, file, or post anything anywhere.

Clusters in this batch:

{{CLUSTERS}}

Final reply: a table with one row per cluster:

| id | signature | verdict | input kind | options needed | reduced size | release behaviour | confidence |
|---|---|---|---|---|---|---|---|

verdict is one of REAL BUG / INVALID INPUT / NOT A BUG / NEEDS HIDDEN OPTION ONLY / UNSURE. Then one line per REAL
BUG on the likely cause (file:line).
