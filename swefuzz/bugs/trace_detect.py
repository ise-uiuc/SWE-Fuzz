#!/usr/bin/env python3
"""Does a session transcript show a failure, and is it too small to mine (F-70)? Transcript mining (mining.Miner)
gives no job to a session with no failure trace in at most SMALL tool results: a session that is empty, aborted or
stopped by a safety filter (it skips 119 of the 12 modules' 1,191 sessions). Every session with more tool results is
mined, trace or not: its inputs may fail on the checking binary although the session never saw a failure.

    python -m swefuzz.bugs.trace_detect <session.traj.jsonl>...     # SKIP|keep <tool results> <cues> <file>, one line each

A trace is a cue below in the tool results the agent saw (stream-json, Claude Code / Codex / Kimi alike), not in its
own inputs: in a shell tool's output (not a pure view of source or test files, such as cat/sed/grep/rg of src/x.c,
and not listing lines like "12:" or "src/x.c:12:" unless they carry a STRONG cue), or for HIDDEN in any result (a
drop-fail list or xfail mark in a test file the agent printed hides a failing case).
"""
from __future__ import annotations

import json
import re
import shlex
import sys
from pathlib import Path

SMALL = 20          # tool results: a session with at most this many and no trace is not mined

CUES = {
    "assert": r"Assertion [`'\"‘][^\n]{0,400}?[`'\"’] failed|Assertion failed|assertion failed|ASSERTION FAILED|"
              r"Assertion failure|Assertion `|failed assertion|Assertion [^\n]{1,200} failed|ASSERT\([^\n]*\) failed",
    "sanitizer": r"AddressSanitizer|LeakSanitizer|UndefinedBehaviorSanitizer|MemorySanitizer|ThreadSanitizer|"
                 r"HWAddressSanitizer|SUMMARY: \w*Sanitizer|ERROR: \w*Sanitizer|==\d+==ERROR|runtime error:",
    "memory": r"heap-buffer-overflow|stack-buffer-overflow|global-buffer-overflow|\bstack[- ]overflow\b|"
              r"heap-use-after-free|use[- ]after[- ]free|double[- ]free|free\(\): invalid|attempting free on address|"
              r"SEGV on unknown address|stack-use-after-(?:return|scope)|memcpy-param-overlap|alloc-dealloc-mismatch|"
              r"corrupted (?:size|double-linked|top size)|malloc\(\): |munmap_chunk|zend_mm_heap corrupted|"
              r"Maximum recursion|RecursionError|stack exhausted|C stack overflow",
    "signal": r"Segmentation fault|SIGSEGV|SIGABRT|SIGBUS|SIGFPE|SIGILL|SIGTRAP|core dumped|\bAborted\b|Bus error|"
              r"Floating point exception|Illegal instruction|Trace/breakpoint trap|(?:killed|terminated) by signal|"
              r"Fatal Python error|Signals\.SIG|"
              r"(?i:(?:exit(?:ed)?(?: with)?(?: code| status)?|return ?code|returncode|\brc|status|exit_code)"
              r"\s*[=:]?\s*(?:-(?:4|6|7|8|11)\b|13[2-6]\b|139\b)|returncode=-\d|\brc\s*[=:]\s*-\d)",
    "internal": r"internal compiler error|LLVM ERROR|Stack dump:|PLEASE submit a bug report|Please submit a full bug "
                r"report|UNREACHABLE executed|Unreachable code reached|should not be reached|Should not reach|"
                r"Internal error|INTERNAL ERROR|internal error|panicked at|\bpanic:",
    "fatal": r"\bFatal error\b|\bfatal error\b|PHP Fatal error|\bFatal:|\bFATAL\b|terminate called|std::bad_alloc|"
             r"Unrecoverable|[Uu]ncaught exception|\bfatal:(?! not a git repository)",
    "hang": r"timed out|Timed out|TIMEOUT|TimeoutExpired|\bTimeout\b(?![=:(])|\btimeout\b(?![=\-:(.]|\s*[=:]\s*\d)|"
            r"\bKilled\b|(?:exit|status|code|\brc)\s*[=:]?\s*(?:124|137)\b|did not complete within|infinite loop",
    "traceback": r"Traceback \(most recent call last\)",
    "verifier": r"(?i:validator error|verif(?:ier|ication)[^\n]{0,20}(?:error|fail)|Broken (?:module|function)|"
                r"Bad machine code|failed verification|Invalid IR|\bverify failed|invariant (?:violat|fail))",
    "test failed": r"\bFAILED\b|\b[1-9]\d* failed\b|AssertionError|^E\s{2,}\S",
    "wrong result": r"(?i:wrong (?:result|answer|output|value|code)|mismatch|\bdiffer(?:s|ent)? (?:from|between)|"
                    r"expected[^\n]{0,80}\b(?:but )?got\b|miscompil|inconsisten|\bincorrect\b|"
                    r"should (?:be|have been|return)[^\n]{0,60}(?:but|instead)|"
                    r"unexpected(?:ly)? (?:result|output|value))",
}
CUES = {k: re.compile(v, re.M) for k, v in CUES.items()}
HIDDEN = re.compile(r"_drop_fail_cases|drop-fail|\bxfail|\bXFAIL|\bxpass|\bXPASS|\d+ xfailed|\d+ deselected")
STRONG = re.compile(r"runtime error:|Sanitizer|Assertion [`'\"‘][^\n]{0,400}?failed|internal compiler error|"
                    r"LLVM ERROR|Segmentation fault|core dumped|Stack dump:|zend_mm_heap corrupted")
EXT = (r"(?:c|cc|cpp|cxx|c\+\+|h|hh|hpp|hxx|inc|def|td|y|l|py|pyi|pyx|rs|go|java|js|mjs|ts|php|phpt|pl|pm|t|lua|"
       r"vim|tcl|rb|sh|md|rst|txt|cmake|in|ac|am|json|ya?ml|toml|html?|xml|S|s|asm|ll|mir|wast|wat|sql|tex|m4|v|sv|"
       r"vhd|vhdl|scm|el|ml|mli|hs|cs|swift|kt|orc|csd|sco|gd|g|jl|janet|pro|ini|cfg|conf|patch|diff|log)")
LISTING = re.compile(rf"^\s*(?:\d+\s*(?:[\t:→│|]|-(?!\d))|[\w./~+@-]+\.{EXT}[:-]\d+[:-]|[\w./~+@-]+\.{EXT}:\s)")
SHELLS = {"Bash", "bash", "exec_command", "shell"}          # their command may be a pure view
NOT_RUN = {"Read", "Grep", "Glob", "Write", "Edit", "MultiEdit", "apply_patch", "TodoWrite", "WebFetch", "WebSearch",
           "NotebookEdit", "LS", "read_file", "write_file", "str_replace", "view", "Task", "Agent", "KillShell", ""}
VIEWS = {"cat", "sed", "grep", "egrep", "fgrep", "rg", "head", "tail", "nl", "awk", "less", "more", "find", "ls",
         "wc", "echo", "printf", "cd", "pwd", "sort", "uniq", "cut", "tr", "file", "stat", "which", "type", "diff",
         "xxd", "od", "hexdump", "true", "tree", "du", "realpath", "dirname", "basename", "readlink", "git", "column",
         "fold", "comm", "for", "do", "done", "if", "then", "fi", "else", "while", "test", "[", ":", "export", "set",
         "input-coverage-show", "sleep", "mkdir", "cp", "rm", "mv", "touch", "chmod", "env"}
OUTPUT_ARG = re.compile(r"/tmp/|\.(?:txt|log|out|err|stderr|stdout|res|results?|jsonl)\b|/dev/std")


def text(c) -> str:
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "\n".join(text(x.get("text") if isinstance(x, dict) and "text" in x else
                              x.get("content") if isinstance(x, dict) else x) for x in c)
    if isinstance(c, dict):
        return text(c.get("text") or c.get("content") or "")
    return "" if c is None else str(c)


def command(inp) -> str:
    """A shell call's command; Codex's `/bin/bash -lc "<cmd>"` unwrapped."""
    c = (inp.get("command") or inp.get("cmd") or "") if isinstance(inp, dict) else ""
    c = " ".join(map(str, c)) if isinstance(c, list) else str(c)
    m = re.match(r"^\s*/bin/(?:ba)?sh -l?c\s+(.*)$", c, re.S)
    if m:
        try:
            c = shlex.split(m.group(1))[0]
        except (ValueError, IndexError):
            c = m.group(1)
    return c


def is_view(cmd: str) -> bool:
    """Only shows source or test files: every command a VIEWS one, no output file (/tmp, *.log, ...) nor heredoc."""
    if not cmd.strip() or OUTPUT_ARG.search(cmd) or "<<" in cmd:
        return False
    cmd = re.sub(r"input-coverage\s+show", "input-coverage-show", cmd)
    for seg in re.split(r"\n|;|&&|\|\||\||\$\(|`|\bdo\b|\bthen\b|\belse\b", cmd):
        toks = seg.strip().split()
        while toks and re.match(r"^\w+=", toks[0]):
            toks = toks[1:]
        if toks and toks[0].rsplit("/", 1)[-1] not in VIEWS and not toks[0].startswith(("-", "'", '"', ")", "}")):
            return False
    return True


def verdict(path: Path) -> dict:
    """{"results": tool results, "cues": the cues seen (None: not read, over SMALL results), "skip": no trace and at
    most SMALL results}. A JSON "tool_result" value counts one result (a quoted one inside a text is escaped)."""
    raw = Path(path).read_bytes()
    n = raw.count(b'"tool_result"')
    if n > SMALL:
        return {"results": n, "cues": None, "skip": False}
    calls, seen = {}, set()
    for line in raw.decode(errors="replace").splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        msg = e.get("message") if isinstance(e, dict) else None
        cs = msg.get("content") if isinstance(msg, dict) else None
        for c in cs if isinstance(cs, list) else []:
            if not isinstance(c, dict):
                continue
            if e.get("type") == "assistant" and c.get("type") == "tool_use":
                calls[c.get("id")] = (c.get("name") or "", command(c.get("input")))
            elif e.get("type") == "user" and c.get("type") == "tool_result":
                name, cmd = calls.get(c.get("tool_use_id"), ("", ""))
                t = text(c.get("content"))
                if HIDDEN.search(t):
                    seen.add("hidden")
                if name in NOT_RUN or (name in SHELLS and is_view(cmd)):
                    continue
                t = "\n".join(x for x in t.splitlines() if not LISTING.match(x) or STRONG.search(x))
                seen |= {k for k, rx in CUES.items() if k not in seen and rx.search(t)}
    cues = sorted(seen)
    return {"results": n, "cues": cues, "skip": not cues}


def main(argv: list[str]) -> int:
    for f in argv:
        v = verdict(Path(f))
        print(f"{'SKIP' if v['skip'] else 'keep'}\t{v['results']}\t{','.join(v['cues'] or [])}\t{f}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
