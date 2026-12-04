Goal: recover, as standalone reproducer files, every unintended {{CLI}} failure (crash, assertion, internal error,
verifier error, hang, sanitizer report) that LLM test-generation sessions hit or could have hit while testing
{{PROJECT}}. These become bug candidates, so each reproducer must actually reproduce. You run in a sandbox with no
network; inputs are read-only; write only under {{OUT}}.

Inputs
- Session transcripts (Claude Code stream-json, one JSON event per line): {{TRAJ}}. The sessions ran in a container
  where the repository sat at another path; arguments and inputs still appear verbatim in tool calls (Write tool
  inputs, bash heredocs, python scripts that generate inputs and call the CLI), and the program's output appears in
  the tool results.
- Release binary (checks off): {{RELEASE}}. Checking binary (assertions/verifiers/sanitizers on): {{ORACLE}} (`<args>`: the call's own arguments).
- Intended rejections to skip: {{SKIP}}.

Agents hide failures, so look past the obvious markers: drivers rewritten to skip failing cases, checkers that print
only the first stderr line, `2>/dev/null`, pytest FAILED lines, background logs, seed sweeps, timeouts, and inputs
that only fail with options a sweep added. Where the transcript shows a generator or sweep, re-run it (same seed)
against the checking binary to find failures the session never saw.

For each kept failure
1. Find the exact input and arguments; rebuild generated inputs from the generator and seed.
2. Write {{OUT}}/<NN>-<slug>/: input file, cmd.txt (arguments, INPUT as the input placeholder), source.txt (session
   file, tool_use id, other sessions with the same failure).
3. Run it on both binaries; save stderr and exit code (repro_release.txt, repro_oracle.txt). If it does not
   reproduce, fix the extraction or mark it NOT REPRODUCED.
4. Check input validity with the project's own validator when there is one.
5. One reproducer per underlying failure; keep possibly related ones apart with a note.

Use at most {{JOBS}} parallel processes; give every run a timeout (a hang is a finding: note the time).
Deliverable: {{OUT}}/SUMMARY.md, one row per reproducer: id, signature (message, or top frames), input kind,
valid?, reproduces on release / oracle, options needed, sessions. Also {{OUT}}/findings.json: a list of {"id",
"signature", "kind": "crash|assert|verifier|hang|sanitizer|error", "valid": true|false|null, "release": "...",
"oracle": "...", "options": "...", "sessions": [...]}.
Write findings.json first (as []) and update it after each reproducer, so it is current when you stop; the job is
not done without it. Nobody reads questions: finish the whole task without asking.
