You triage one batch of crash clusters found by replaying LLM-generated test inputs on a checking build. This runs
in a sandbox with no network; every input path below is read-only.

Changes to the batch instructions that follow:
- Write everything under {{OUT}}/<queue dir name>/ (one directory per cluster) instead of the triage/ directories
  named below.
- Skip the duplicate search (no network). Duplicates are checked outside after you finish. Instead, for each
  cluster write {{OUT}}/<queue dir name>/dupcheck_args.json: {"phrases": [exact error or assertion text, without
  surrounding quotes], "functions": [key function names], "labels": [likely area labels]}.
- Use at most {{JOBS}} parallel processes.
- Write {{OUT}}/verdicts.json early and rewrite it after every few items (the whole list each time; unfinished items
  as "UNSURE" with a one-line reason), so a turn limit never loses finished verdicts. Never use `pgrep -f`/`pkill -f`: they match your own process.
- At the end also write {{OUT}}/verdicts.json: a list of {"id": "<queue dir name>", "verdict": "REAL BUG" |
  "INVALID INPUT" | "NOT A BUG" | "NEEDS HIDDEN OPTION ONLY" | "UNSURE", "mixed": true|false, "options": "...",
  "reduced_lines": N, "release_affected": true|false|null, "wrong_result": true|false|null, "cause": "file:function -
  the broken invariant", "impact": "real" | "contrived", "impact_evidence": "..."}. "wrong_result": true only when
  you showed that the output is wrong (how you know is in notes.md); false when the run only crashes, asserts or
  reports; null when you could not tell. For a wrong result also write <queue dir name>/wrong_output.txt (the wrong
  stdout of cmd.txt's first line, as it printed it) and, when you know it, expected_output.txt (the right stdout of
  that line, with where that comes from in notes.md): the latest-upstream recheck compares the output, since a
  wrong result often exits 0. "release_affected": true only when the release build's own failure is harmful (a
  crash, a sanitizer report, a hang, a wrong result); a release build that runs it fine or exits with a proper
  diagnostic is false; say both builds' behaviour in notes.md.
- "NEEDS HIDDEN OPTION ONLY" also when the failure needs a debug dump or a test-only option (e.g. -debug-only,
  -print-after-all, --dump-*, an internal checker flag) that no user passes in normal, documented use.
- Impact: "impact_evidence" cites the trigger and whether a real user would write it (a real program,
  doc example or common idiom: "real"; only a contrived input reaches it: "contrived"). For "contrived" only, add
  "harm" (the real harm a user meets, e.g. a misleading error message) and "ask" (the narrow fix to ask for) when
  there is such a harm; else omit both. A contrived trigger is not reported upstream;
  harm and ask are for the person who reads it.

---

{{BATCH}}
