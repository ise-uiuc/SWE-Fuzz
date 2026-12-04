"""The failure site of a run's output and its root key: the "same root cause" rule of the bug stage. It uses nothing
but re, so that the replay keys a record on the whole output before head_tail cuts it (a cut record can lose an
assert's stack dump and key another event). The replay, pretriage and mining import these names from here.
"""
import re
from pathlib import Path

# The version of failure_site and root_key: a site or key stored with another (a replay record's "site_v") was made by
# another rule and is not this one's. Raise it with any change of either function or of the patterns below.
SITE_V = 1      # GCC's ICE (kind "ice") fills a site only where no other pattern finds one and changes no other key,
                # so it shares version 1; a leak (kind "leak") likewise, after every other event, and with no root key

UBSAN = re.compile(r"^(\S+?):(\d+):\d+: runtime error: (.*)")
# the validator rejecting a pass's output (Binaryen under BINARYEN_PASS_DEBUG); not "Fatal: error validating input"
INVALID_OUTPUT = re.compile(r"Fatal: Last pass \((\S+)\) broke validation")
VALIDATOR_ERROR = re.compile(r"\[wasm-validator error in [^\]]*\] (.*?)(?:, on)?\s*$")
FRAME = re.compile(r"^\s*#\d+ 0x[0-9a-f]+ in (.+?) (/\S+?):(\d+)(?::\d+)?$")
SKIP_FN = re.compile(r"handle_unreachable|__sanitizer|__asan|__ubsan|__assert|abort|raise|__libc")
# failure_site's pieces, each searched inside one line after its literal is found (see there)
ASSERT_PATH, ASSERT_AT = re.compile(r"(?<!\S)(\S+?):(\d+): "), re.compile(r": Assertion [`']")
WITHIN, WITHIN_AT = (re.compile(r"(?:Fatal failure|Internal error|Assertion failure) within "),
                     re.compile(r" at (\S+?):(\d+)\s*$"))
# GCC: an internal compiler error exits 4, no signal, a caught segfault included (without this pattern an ICE reads as
# an error exit, no crash). 'in FN, at FILE:LINE' is a gcc_assert/gcc_unreachable; else
# the first frame of its backtrace ('0x.. fn(args)' then '\tFILE:LINE') past the reporting functions
GCC_ICE = ": internal compiler error: "
GCC_IN = re.compile(r"in (.+?), at (\S+?):(\d+)\s*$")
GCC_FRAME, GCC_AT = re.compile(r"0x[0-9a-f]+ (.+)$"), re.compile(r"\s+(\S+?):(\d+)\s*$")
GCC_SKIP = re.compile(r"(internal_error|fancy_abort|crash_signal|error_at|diagnostic|default_diagnostic)\b")
# a leak reported as the run exits: LeakSanitizer's, or SQLite's debug build's own count (shell.c's "Memory leaked: N
# bytes", otherwise read as an error exit)
LEAK = re.compile(r"ERROR: (LeakSanitizer: detected memory leaks)|^(Memory leaked: \d+ bytes)\s*$")


def short_fn(sig: str) -> str:
    """The function and its class: 'void wasm::(anonymous namespace)::Foo::bar(int) const' -> 'Foo::bar' (not ''),
    'X::y()::{lambda(int)#1}::operator()(int)' -> 'X::y', 'decltype(auto) llvm::cast<A>(B*)' -> 'llvm::cast',
    'visitCall' -> 'visitCall'."""
    s = re.sub(r"\bdecltype\s*\((?:[^()]|\([^()]*\))*\)", "", sig.replace("(anonymous namespace)::", ""))
    while re.search(r"<[^<>]*>", s):
        s = re.sub(r"<[^<>]*>", "", s)
    s = re.sub(r"\(.*$", "", re.sub(r"::\{lambda.*$", "", s).strip())
    return "::".join((s.split() or [""])[-1].split("::")[-2:])


def first_frame(lines: list[str], i: int) -> dict:
    """The first project frame at or after lines[i]: {"fn", "path", "line"}, or {}."""
    for ln in lines[i:i + 40]:
        m = FRAME.match(ln)
        if m and not SKIP_FN.search(m.group(1)) and not m.group(2).startswith("/usr/") and "sanitizer" not in m.group(2):
            return {"fn": short_fn(m.group(1)), "path": m.group(2), "line": int(m.group(3))}
    return {}


def gcc_frame(lines: list[str], i: int) -> dict:
    """The first frame of a GCC backtrace from line i that is not its reporting machinery (GCC_SKIP); {} for none."""
    for j in range(i, min(len(lines) - 1, i + 40)):
        m, at = GCC_FRAME.match(lines[j]), GCC_AT.match(lines[j + 1])
        if m and at and not GCC_SKIP.match(m.group(1)):
            return {"fn": short_fn(m.group(1)), "path": at.group(1), "line": int(at.group(2))}
    return {}


def failure_site(text: str) -> dict:
    """The run's failure -> {"kind", "msg", and "fn", "path", "line" when the output names them}; {} for none. The
    first event that ends the run wins (ASan, assert, unreachable, a Fatal/Check failure, the machine verifier, the
    validator, an uncaught exception, LLVM ERROR); a UBSan report only when none does: cvc5's oracle prints an
    unrelated UBSan report before every proof failure; a leak (LEAK) only when neither does."""
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        m = re.search(r"ERROR: AddressSanitizer: (\S+)", ln)
        if m:
            return {"kind": "asan", "msg": m.group(1), **first_frame(lines, i + 1)}
        k = ln.find(GCC_ICE)
        if k >= 0:
            msg = ln[k + len(GCC_ICE):].strip()
            during = next((x.strip() for x in reversed(lines[max(0, i - 3):i]) if x.startswith("during ")), "")
            m = GCC_IN.match(msg)
            where = ({"fn": short_fn(m.group(1)), "path": m.group(2), "line": int(m.group(3))} if m
                     else gcc_frame(lines, i + 1))
            if where.get("fn", "").startswith("verify"):    # a checker (verify_gimple, verify_ssa): every cause has
                err = next((x.split(": error: ", 1)[1].strip() for x in reversed(lines[max(0, i - 40):i])  # its frame,
                            if ": error: " in x), "")                                  # the error line tells them apart
                msg, where = msg + (f": {err}" if err else ""), {}
            return {"kind": "ice", "msg": msg + (f" ({during})" if during else ""), **where}
        # the path starts a token: unanchored, `\S+?` tries every start inside a long run of non-space characters
        # (quadratic), and a clip of each line would lose reports past its end. The literals first, then the path
        # before the last of them: `(?<!\S)(\S+?):(\d+): (.*?): Assertion [`'](.*)' failed` in one regex would scan to
        # the line's end from every `x.h:1: ` token, again quadratic
        k = ln.rfind("' failed")
        a = max(ln.rfind(": Assertion `", 0, k), ln.rfind(": Assertion '", 0, k)) if k >= 0 else -1
        m = ASSERT_PATH.search(ln, 0, a) if a >= 0 else None
        if m:
            f = ASSERT_AT.search(ln, m.end(), k)
            return {"kind": "assert", "path": m.group(1), "line": int(m.group(2)),
                    "fn": short_fn(ln[m.end():f.start()]), "msg": ln[f.end():k]}
        m = re.search(r"UNREACHABLE executed at (\S+?):(\d+)!", ln)
        if m:
            msg = ln[:m.start()].strip() or (lines[i - 1] if i else "")
            msg = re.sub(r"^\[PassRunner\].*?\.\.\.( [\d.e-]+ seconds\.)?\s*", "", msg.strip())
            fr = first_frame(lines, i + 1)
            return {"kind": "unreachable", "path": m.group(1), "line": int(m.group(2)), "msg": msg,
                    **({"fn": fr["fn"]} if fr else {})}
        # `... within (.+?) at (\S+?):(\d+)\s*$` and `Bad machine code: (.*?) \*\*\*` in one regex each would scan to
        # the line's end from every repeat of their literal: the literal, then the rest after it
        w = WITHIN.search(ln)
        m = w and WITHIN_AT.search(ln, w.end() + 1)
        if m:                                                                 # cvc5: the check on the lines after it
            msg = next((x.strip() for x in lines[i + 1:i + 6] if x.strip() and x.strip() != "Check failure"), "")
            return {"kind": "fatal", "fn": short_fn(ln[w.end():m.start()]), "path": m.group(1), "line": int(m.group(2)),
                    "msg": msg}
        m = re.search(r"\*\*\* Bad machine code: ", ln)
        e = ln.find(" ***", m.end()) if m else -1
        if e >= 0:
            return {"kind": "verifier", "msg": f"Bad machine code: {ln[m.end():e]}"}
        m = INVALID_OUTPUT.search(ln)
        if m:                     # the validator's first error is the failure; the banner names only the pass
            err = next((v[1] for v in map(VALIDATOR_ERROR.match, lines[:i]) if v), "")
            return {"kind": "invalid output", "msg": f"Last pass ({m.group(1)}) broke validation" + (f": {err}" if err else "")}
        m = re.search(r"terminate called after throwing an instance of '(.*)'", ln)
        if m:
            return {"kind": "uncaught", "msg": m.group(1)}
        m = re.match(r"\s*(?:Fatal|LLVM ERROR): (.*)", ln)
        if m:
            return {"kind": "fatal", "msg": m.group(1).strip()}
    for ln in lines:
        m = UBSAN.match(ln)
        if m and not m.group(1).startswith("/usr/"):
            return {"kind": "ubsan", "path": m.group(1), "line": int(m.group(2)), "msg": m.group(3)}
    for ln in lines:                       # a leak: only when no other event ends the run
        m = LEAK.search(ln)
        if m:
            return {"kind": "leak", "msg": m.group(1) or m.group(2)}
    return {}


def root_key(site: dict) -> str:
    """The failing function (short_fn) and the base name of its file (ASan prints Binaryen's as 'visitCall' alone,
    every pass has one), else the failure's kind and message with addresses, numbers and quotes cut, and its file's
    base name when it has one (UBSan); "" for no site. No line or directory: a moved line or another checkout gives
    one bug no second key. A number inside a name stays (memory64, i32 != i64). A leak:
    "" (its report names where the memory was taken, at best)."""
    if site.get("fn"):
        return f"fn:{site['fn']} @ {Path(site.get('path') or '?').name}"
    if site.get("kind") == "leak":         # names no place the memory is lost: rank's group of its own
        return ""
    msg = " ".join(re.sub(r"0x[0-9a-f]+|\b\d+\b|['\"`]", " ", (site.get("msg") or "").lower()).split())
    return f"msg:{site['kind']}: {msg}" + (f" @ {Path(site['path']).name}" if site.get("path") else "") if msg else ""


def group_key(cid: str, site: dict) -> str:
    """rank's group of an item: the root key of its lead run's site, else (a failure read that names no site) a group
    of its own."""
    return root_key(site) or f"cid:{cid}"
