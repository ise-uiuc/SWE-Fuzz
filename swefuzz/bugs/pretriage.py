#!/usr/bin/env python3
"""Pretriage (Algorithm FindBugs): everything deterministic between the replay and the triage jobs. Cluster the
failures of a replay results file, match known signatures, pick representatives, rank, and write a queue with one dir
per queued cluster and the batch files for the triage jobs. Some output texts speak of llc.

  python -m swefuzz.bugs.pretriage --results R.jsonl --workdir W --oracle BIN [--template T.md] [--target-name T]
         [--known K.tsv | --no-known] [--origins] [--queue-max N] [--seen DIR ...] [--batch-size 25] [--allow-missing]

Input: a replay results file (swefuzz.bugs.replay: one JSON per call with rec, argv, stdin, key, test, rc, err, sig,
and rc_rel/sig_rel from its base step). A signature with no detail ("CRASH(rc=-6): ?") is keyed on the replay row's
failure site too (generic_site; F-64).
Output: W/queue/ with SUMMARY.md (ranked), clusters.jsonl (every cluster, invalid and known ones too), <rank>-<slug>/
per queued cluster (repro.<ext> = original input of the first representative, cmd.txt, err.txt, meta.json) and
batch-NN.md (the template filled in). The last stdout line is
  PRETRIAGE_RESULT clusters=<queued> likely_valid=<n> intrinsic_ok=<n> unsure=<n> invalid=<n> known=<n> queue=<dir>
--queue-max 0 queues every family (F-69; the finder's default). --origins counts each cluster's failures by where they
were recorded (the test file). --seen DIR: a cluster whose key another workdir DIR has is marked "seen", kept in
clusters.jsonl, never queued.

Missing inputs stop the run (exit 1, message on stderr) instead of quietly turning a rule off: the known-signatures
file (missing, unreadable, no rows, a bad regex) unless --no-known, and the triage template. Records whose input file
is gone are counted and listed in W/missing_inputs.txt; the run stops when a cluster's representative or more than
MISSING_SHARE (1%) of a cluster's failures have no input; --allow-missing runs anyway (the count goes into the log,
SUMMARY.md and PRETRIAGE_RESULT). A call without any input file is not a missing input.
"""
import argparse, collections, hashlib, json, math, os, re, resource, shutil, sys, time

from swefuzz.bugs.failsite import root_key

PROMPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "prompts")
TRIAGE_TEMPLATE = os.path.join(PROMPTS, "triage-batch.md")
CLASS_ORDER = ["valid", "intrinsic", "unsure", "invalid", "known"]
MISSING_SHARE = 0.01        # stop when more than this share of a cluster's failures has no input file (or a rep has none)
UNSURE_ORDER = ["feature-unknown", "imm-range", "after-error", "mir-input", "feature-suspect", "pass-option",
                "clean-fatal", "timeout", "diag"]
CLASS_TITLE = {"valid": "likely valid (generic IR)", "intrinsic": "target intrinsic with its feature",
               "unsure": "unsure", "invalid": "invalid input", "known": "known"}

INTERNAL_ERROR = re.compile(r"Cannot select|Do not know how to|invalid node|machine code errors|Operand not processed|"
                            r"Use not jointly dominated|[Rr]an out of registers|Unexpected|Unknown (?:type|node|opcode)|"
                            r"Invalid (?:operand|type|node)|not (?:yet )?implemented|Impossible to|Cannot emit physreg copy|"
                            r"Cannot (?:lower|pop|push|handle)|Unsupported (?:type|node|operation)|Couldn't")


def wtext(path):
    """A text file of record strings. A replayed argv, path or stderr keeps a non-UTF-8 byte as a lone surrogate
    (U+DC80-U+DCFF): surrogateescape writes the byte back, so a cmd.txt line reruns as recorded (a plain
    write stops on such a byte with UnicodeEncodeError)."""
    return open(path, "w", errors="surrogateescape")


def no_core_dumps():
    """RLIMIT_CORE = 1 for this process, inherited by every llc / llvm-reduce / test child: with a pipe core_pattern
    (e.g. apport) a limit of 1 skips the pipe, which otherwise stalls each crash. Exit codes and stderr stay the
    same. Set once here rather than per child (preexec_fn is unsafe with the thread pools below)."""
    try:
        _soft, hard = resource.getrlimit(resource.RLIMIT_CORE)
        resource.setrlimit(resource.RLIMIT_CORE, (1, hard if hard == resource.RLIM_INFINITY or hard >= 1 else 1))
    except (ValueError, OSError):
        pass


def now_utc():
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())


def norm(s):
    """Signature normalisation: paths, record ids, hex, node ids, numbers, vector element counts."""
    s = re.sub(r"(?:/[\w.+@-]+)+/", "", s)
    s = re.sub(r"calls__[0-9a-f]+|[0-9a-f]{16,}", "REC", s)
    s = re.sub(r"<e\d+#>", "<eN#>", s)                     # Verilator node ids
    s = re.sub(r"0x[0-9a-f]+", "N", s)
    s = re.sub(r"\b(nx)?v\d+(i\d+|f\d+|bf16)\b", lambda m: f"{m.group(1) or ''}vN{m.group(2)}", s)
    s = re.sub(r"\bt\d+\b", "tN", s)
    s = re.sub(r"(?<![a-zA-Z0-9])\d+", "N", s)
    return s


def intr_family(name):
    return re.sub(r"[._]?(?:128|256|512)$", "", name)


def mi_family(opc):
    return re.sub(r"(?:Z(?:128|256)?)?(?:rri|rmi|rrk|rmk|rrkz|rmkz|rmb|rr|rm|mr|ri|mi|r|m|i)?(?:_REV|_EVEX|_NF|_ND)*$", "", opc) or opc


# ---------------------------------------------------------------- known signatures

def load_known(path, target):
    """Rows of the --known signature file for `target` (llvm or the generic --target-name) and the number of data rows for
    any target. A bad regex raises ValueError rather than skipping the row."""
    rows, total = [], 0
    hdr = None
    for line in open(path, encoding="utf-8"):
        if line.startswith("#") or not line.strip():
            continue
        cols = line.rstrip("\n").split("\t")
        if hdr is None:
            hdr = cols; continue
        r = dict(zip(hdr, cols + [""] * (len(hdr) - len(cols))))
        total += 1
        if r.get("target", "llvm") not in ("", target):
            continue
        try:
            r["_p"] = re.compile(r["pattern"]) if r["pattern"] else None
            r["_a"] = re.compile(r["argv_regex"]) if r.get("argv_regex") else None
            r["_i"] = re.compile(r["input_regex"]) if r.get("input_regex") else None
        except re.error as e:
            raise ValueError(f"bad regex in row {r.get('id')}: {e}")
        rows.append(r)
    return rows, total


def match_known(rows, text, argv_s, read_input):
    for r in rows:
        if r["_p"] and not r["_p"].search(text):
            continue
        if r["_a"] and not r["_a"].search(argv_s):
            continue
        if r["_i"] and not r["_i"].search(read_input()):
            continue
        return r
    return None


IR_COMMENT = re.compile(r'("(?:[^"\\\n]|\\.)*")|;[^\n]*')
DEFINE_RE = re.compile(r'(?m)^define\b[^\n]*?@("(?:[^"\\]|\\.)*"|[\w.$-]+)\s*\(')
FAIL_FN = re.compile(r"on function '@?\"?([^'\"]+)\"?'")


def known_scope(text, err):
    """Input text for the --known file's input_regex: the function the failing pass was running on (from the stack dump)
    plus the functions it calls, transitively, and the module-level lines except `declare`s; comments stripped (a regex
    over the whole file can match in another function and hide a different bug). Falls back to the whole file
    (comments stripped) when the function is not known or not found."""
    if not text:
        return ""
    t = IR_COMMENT.sub(lambda m: m.group(1) or "", text)
    fns = FAIL_FN.findall(err or "")
    if not fns:
        return t
    bodies, top, pos = {}, [], 0
    for m in DEFINE_RE.finditer(t):
        end = t.find("\n}", m.end())
        end = len(t) if end < 0 else end + 2
        top.append(t[pos:m.start()])
        bodies[m.group(1).strip('"')] = t[m.start():end]
        pos = end
    top.append(t[pos:])
    if fns[-1] not in bodies:
        return t
    keep, todo = set(), [fns[-1]]
    while todo:
        f = todo.pop()
        if f in keep:
            continue
        keep.add(f)
        todo += [g.strip('"') for g in re.findall(r'@("(?:[^"\\]|\\.)*"|[\w.$-]+)', bodies[f])
                 if g.strip('"') in bodies]
    mod = "".join(l for l in "".join(top).splitlines(True) if not l.startswith("declare "))
    return mod + "\n".join(bodies[f] for f in bodies if f in keep)


# ---------------------------------------------------------------- records

def input_path(r):
    if r.get("stdin"):
        return r["stdin"]
    ins = [a for a in r["argv"] if isinstance(a, str) and a.startswith(r["rec"] + "/")]
    return ins[0] if ins else None


def opts_of(r):
    out, skip = [], False
    for a in r["argv"]:
        if skip:
            skip = False; continue
        if a == "-o":
            skip = True; continue
        if a == "-" or a.startswith(r["rec"] + "/") or a.startswith("-o="):
            continue
        out.append(a)
    return out


def input_kind(path, head, argv):
    if path is None:
        return "none"
    if head[:4] == b"BC\xc0\xde" or head[:4] == b"\xde\xc0\x17\x0b":
        return "bc"
    if path.endswith(".mir") or "mir" in " ".join(argv[i + 1] for i, a in enumerate(argv[:-1]) if a == "-x") \
            or re.match(rb"\s*(---|--- \|)", head[:200]) or b"\nname:" in head[:4000] and b"\nbody:" in head:
        return "mir"
    return "ll"


class Rec:
    __slots__ = ("r", "info", "path", "size", "ihash", "kind_in", "opts", "cls", "reason", "why", "known",
                 "key", "feat", "triple", "missing")


def classify(rec):
    """-> (class, reason, why) of a failure: a timeout or a non-zero exit without a crash signature is unsure, any
    other failure likely valid."""
    sig = rec.r["sig"]
    if sig.startswith("TIMEOUT"):
        return "unsure", "timeout", "timeout"
    if sig.startswith("DIAG"):
        return "unsure", "diag", "non-zero exit without a crash signature (usually an intended error)"
    return "valid", "generic", ""


def generic_site(r):
    """Generic mode: the site part of a failure's cluster key. A signature with no detail ("CRASH(rc=-6): ?":
    the replay reads no frame of an LLVM ERROR, UNREACHABLE, av_assert, git BUG or a plain SIGSEGV) would tell
    every such abort the same, one cluster and one triage verdict for all (F-64); this takes the root key of the
    failure site the replay row carries (failsite.root_key, normalised as the signature), "" when the row has none. A
    signature with detail keeps "". A number's sign left alone by root_key goes too: `Constant:i64<-8>` and `<16>` are
    one cause (the type width stays, as root_key keeps it)."""
    s = r.get("site")
    if not (r["sig"].endswith(": ?") and isinstance(s, dict)):
        return ""
    return norm(" ".join(re.sub(r"(?<=[\s<(\[,=])-(?=[\s>)\],]|$)", " ", root_key(s)).split()))


def key_sig(d, sig_n):
    if d["kind"] == "ERROR" and d["msg"].startswith("Cannot select"):
        return "ERROR: Cannot select" + (": intrinsic" if d["intrinsic"] and "intrinsic %" in d["msg"] else "")
    if d["kind"] == "DIAG":
        s = re.sub(r"no libcall available for \w+(?: with type \w+)?", "no libcall available for OP",
                   sig_n.split(": ", 1)[-1])
        return "DIAG: " + norm(re.sub(r"'[^']*'", "'X'", s))[:100]
    return sig_n


def input_shape(path):
    """Input text with intrinsic and value names, types and constants abstracted: agents' generators write the same
    template for many intrinsics or ops, and those clusters usually share one cause."""
    try:
        t = open(path, errors="replace").read(1 << 16)
    except (OSError, TypeError):
        return None
    t = re.sub(r";[^\n]*", "", t)
    t = re.sub(r"(?m)^(?:attributes #|target |source_filename)[^\n]*\n?", "", t)
    t = re.sub(r"@llvm\.[\w.]+", "@INTR", t)
    t = re.sub(r"[@%][\w.$\"-]+", "%V", t)
    t = re.sub(r"<\s*\d+\s*x\s*([a-z]+)[\w]*\s*>", r"<N x \1>", t)
    t = re.sub(r"\b(?:i\d+|half|bfloat|float|double|fp128|x86_fp80)\b", "T", t)
    t = re.sub(r"-?\b\d+(?:\.\d+)?(?:e[+-]?\d+)?\b|0x[0-9A-Fa-f]+", "N", t)
    t = re.sub(r"\b(?:f|fp_to_|strict_)?(?:add|sub|mul|div|rem)\b", "ARITH", t)
    return re.sub(r"\s+", " ", t).strip()


def node_class(detail):
    """Failing-node classes that may merge across names when the inputs have the same shape."""
    if detail.startswith("intr:") or detail.startswith("unlowered:"):
        return "intrinsic"
    if detail.startswith("X86ISD::"):
        return "X86ISD"
    if detail.startswith("strict_"):
        return "strict"
    return detail


def detail_key(d):
    if d["intrinsic"]:
        return "intr:" + intr_family(d["intrinsic"])
    if d["kind"] == "VERIFY":
        return mi_family(d["mi"]) if d["mi"] else ""
    if d["node"]:
        return d["node"]
    if d["kind"] == "ASSERT":
        return d["func"]
    return ""


# ---------------------------------------------------------------- main

def cpu_jobs(max_jobs):
    return max(1, min(max_jobs, os.cpu_count() or 2))


def die(msg):
    sys.exit(f"pretriage: {msg}")


def slugify(s, n=48):
    s = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    return s[:n].rstrip("-") or "x"


def parse_args(argv=None):
    ap = argparse.ArgumentParser(prog="python -m swefuzz.bugs.pretriage", description=__doc__.split("\n")[0])
    ap.add_argument("--results", required=True)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--target-name", default=None, help="known-signatures target column (default generic)")
    ap.add_argument("--oracle", required=True, help="the checking build's binary (written into cmd.txt and the "
                    "batch files)")
    ap.add_argument("--known", default=None, help="known-signatures file (tab-separated: id, target, status, link, "
                    "pattern, argv_regex, input_regex, note); none: no known-signature matching")
    ap.add_argument("--no-known", action="store_true", help="no known-signature matching (the default without --known)")
    ap.add_argument("--template", default=TRIAGE_TEMPLATE)
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--no-families", action="store_true", help="one queue entry per cluster (no input-shape merge)")
    ap.add_argument("--jobs", type=int, default=0, help="the parallel jobs SUMMARY.md names (0: the host's CPUs)")
    ap.add_argument("--max-jobs", type=int, default=8)
    ap.add_argument("--queue-max", type=int, default=150, help="queue dirs for the top N clusters (0: all); the rest "
                    "are counted in SUMMARY.md and kept in clusters.jsonl")
    ap.add_argument("--batch-size", type=int, default=25, help="clusters per triage batch file (25: the triage job's "
                    "batch size, triage.BATCH_MAX)")
    ap.add_argument("--max-batches", type=int, default=0, help="cap on batch files (0 = enough for the whole queue; "
                    "ranks past a cap are listed in SUMMARY.md as without a batch)")
    ap.add_argument("--allow-missing", action="store_true", help="run even when records have no input file (see "
                    "missing_inputs.txt; their clusters are judged without those inputs)")
    ap.add_argument("--origins", action="store_true", help="each cluster's failures counted by where they were "
                    "recorded (origin: the test file, else the corpus dir), all of them, in meta.json and clusters.jsonl")
    ap.add_argument("--seen", action="append", default=[], metavar="DIR", help="another run's pretriage workdir "
                    "(repeatable, the first that has a cluster names it): its clusters are marked seen here, not queued")
    a = ap.parse_args(argv)
    a.mode = "generic"
    a.no_known = a.no_known or not a.known
    return a


def origin(r):
    """--origins: where a failure was recorded, its source in the path: the test file of a suite's call
    (a directory of test_*.py files), else a session's calls dir (a directory named *.calls), else the corpus dir (suites/<key with / for __>)."""
    t = (r.get("test") or "").split("::")[0].strip()
    if t:
        return t
    p = os.path.abspath(r["rec"])
    c = next((x for x in reversed(p.split(os.sep)[:-1]) if x.endswith(".calls")), None)
    if c:
        return f"runs/{c}"
    k = p.split("/corpus/")[1].split("/")[0] if "/corpus/" in p else os.path.basename(p).split("__")[0]
    return "suites/" + k.replace("__", "/") if "/corpus/" in p else k


def load_inputs(a):
    target = a.target_name or a.mode
    # ---- inputs: a missing one stops here (rather than switching its rule off with rc 0)
    if not os.path.isfile(a.results):
        die(f"--results {a.results} not found")
    known, known_note = [], "not used (--no-known)"
    if not a.no_known:
        ktarget = target
        try:
            known, ktotal = load_known(a.known, ktarget)
        except (OSError, UnicodeDecodeError, ValueError) as e:
            die(f"known signatures {a.known}: {e} (pass --no-known to run without them)")
        if not ktotal:
            die(f"known signatures {a.known} has no rows (pass --no-known to run without them)")
        known_note = f"`{a.known}` ({len(known)} rows for {ktarget}" + (")" if known else ", none yet for this target)")
    if not os.path.isfile(a.template):
        die(f"triage template {a.template} not found")
    return known, known_note


def scan_classify(a, W, known, log):
    # ---- 1-2: scan, parse, classify
    recs, nrun = [], 0
    with open(a.results) as f:
        for line in f:
            nrun += 1
            r = json.loads(line)
            if not r.get("rc"):
                continue
            r["err"] = r.get("err") or ""
            x = Rec()
            x.r = r
            x.info = {
                "kind": (re.match(r"[A-Z]+", r["sig"]) or [""])[0], "msg": "", "node": "", "node_types": "",
                "intrinsic": "", "pass": "", "mi": "", "func": "", "after_error": False, "grep": [], "diag": "",
                "site": generic_site(r)}
            x.path = input_path(r)
            head = b""
            text = None
            try:
                x.size = os.path.getsize(x.path) if x.path else 0
                with open(x.path, "rb") as fh:
                    blob = fh.read(4 << 20)
                head = blob[:8192]
                x.ihash = hashlib.sha1(blob).hexdigest()[:12]
                text = blob.decode(errors="replace")
            except (OSError, TypeError):
                x.size, x.ihash = 1 << 40, "missing"
            x.missing = x.ihash == "missing" and x.path is not None    # no input at all (llc --version) is not missing
            x.kind_in = input_kind(x.path, head, r["argv"])
            x.opts = opts_of(r)
            x.feat = None
            sig_n = norm(r["sig"])
            d = x.info
            mtext = f"{sig_n} | {detail_key(d)} | {d['node_types']} = {d['node']}"
            x.known = match_known(known, mtext, " ".join(r["argv"]),
                                  lambda: known_scope(text, r["err"]) if x.kind_in == "ll" else (text or ""))
            x.cls, x.reason, x.why = classify(x)
            x.triple = None
            recs.append(x)
    log(f"{nrun} runs, {len(recs)} failures parsed and classified")
    n_missing = sum(x.missing for x in recs)
    a.n_missing = n_missing
    miss_list = os.path.join(W, "missing_inputs.txt")
    if not n_missing and os.path.exists(miss_list):
        os.remove(miss_list)                     # from an earlier run in this workdir
    if n_missing:
        with wtext(miss_list) as f:
            f.write("".join(sorted({x.r["rec"] + "\n" for x in recs if x.missing})))
        log(f"inputs: {n_missing} of {len(recs)} failures have no input file (record dirs removed?), listed in "
            f"{miss_list}")
    return recs, nrun, n_missing, miss_list


def keys(recs):
    # ---- 2b: known signatures, then each failure's cluster key
    for x in recs:
        d = x.info
        if x.known and x.cls != "invalid":
            x.cls, x.reason, x.why = "known", x.known["id"], f"{x.known['status']}: {x.known['note']}"
        dk = detail_key(d)
        # the assertion site splits one message raised in several places (e.g. getCopyToParts "Unknown mismatch!")
        x.key = (key_sig(d, norm(x.r["sig"])), dk, x.cls, x.reason if x.cls != "valid" else "", d["site"])


def _suite(rec):
    """The suite a record came from: the first part of its corpus dir's name (capture.corpus_key)."""
    p = os.path.abspath(rec)
    if "/corpus/" in p:                      # corpus/<suite>__<path>/<uuid>
        return p.split("/corpus/")[1].split("/")[0].split("__")[0]
    s = os.path.basename(p).split("__")[0]
    return "calls" if s.endswith(".calls") else s


def cluster(a, recs, n_missing, miss_list, log):
    # ---- 3: cluster
    clusters = collections.defaultdict(list)
    for x in recs:
        clusters[x.key].append(x)
    sev = {"CRASH": 5, "ASAN": 5, "UBSAN": 4, "ASSERT": 4, "UNREACHABLE": 4, "INTERNAL": 4, "FATAL": 4, "UNCAUGHT": 3,
           "ERROR": 3, "VERIFY": 2, "LEAK": 2, "TIMEOUT": 2, "DIAG": 0, "FAIL": 0}
    C = []
    for key, xs in clusters.items():
        xs.sort(key=lambda x: (x.size, len(" ".join(x.opts))))
        d0 = xs[0].info
        b23 = collections.Counter()             # the release verdicts per record (replay base)
        for x in xs:
            if "rc_rel" in x.r:
                b23["ok_rel" if x.r["rc_rel"] == 0 else ("same_rel" if x.r.get("sig_rel") == x.r["sig"] else "fail_rel")] += 1
        suites = collections.Counter(_suite(x.r["rec"]) for x in xs)
        tests = collections.Counter(x.r.get("test") or "(in-session call)" for x in xs)
        optsets = collections.Counter(" ".join(x.opts) for x in xs)
        hidden, all_hidden = [], False          # option classes are llc-specific (the LLVM mode, not run here)
        c = {"key": key, "class": key[2], "reason": collections.Counter(x.reason for x in xs).most_common(1)[0][0],
             "why": xs[0].why, "kind": d0["kind"], "sig": norm(xs[0].r["sig"]), "detail": key[1],
             "variants": collections.Counter((x.info["intrinsic"] or x.info["node_types"] + " = " + x.info["node"]
                                              if x.info["node"] else x.info["mi"] or "") for x in xs).most_common(6),
             "msg": d0["msg"], "site": key[4], "pass": d0["pass"], "n": len(xs), "inputs": len({x.ihash for x in xs if not x.missing}),
             "optsets": len(optsets), "suites": dict(suites.most_common(5)), "tests": tests.most_common(4),
             "base23_tsv": dict(b23), "hidden_opts": hidden, "all_hidden": all_hidden,
             "input_kinds": dict(collections.Counter(x.kind_in for x in xs)),
             "orig_sigs": collections.Counter(x.r["sig"] for x in xs).most_common(4),
             "known": ({k: xs[0].known[k] for k in ("id", "status", "link", "note")} if xs[0].known else None),
             "feature": None, "recs": xs}
        reps, seen = [], set()
        for x in xs:
            k = " ".join(x.opts)
            if k in seen:
                continue
            seen.add(k); reps.append(x)
            if len(reps) >= a.reps:
                break
        c["reps"] = reps
        nm = sum(x.missing for x in xs)
        if nm:
            c["missing_inputs"] = nm
        # ok23-noverify scores only for non-ASSERT kinds: for an assert, 23.1.2 (no assertions) usually emits the same
        # bad MI and only its verifier catches it, i.e. the same bug
        ok23 = (b23.get("ok23", 0) + b23.get("ok_rel", 0)
                + (b23.get("ok23-noverify", 0) if d0["kind"] != "ASSERT" else 0))
        c["score"] = round(sev.get(d0["kind"], 1) * 10 + (3 if ok23 else 0) + min(math.log10(len(xs)), 3) * 2
                           + min(len(tests), 10) * 0.5 + min(c["inputs"], 10) * 0.3 - (8 if all_hidden else 0)
                           - (5 if d0["kind"] == "ERROR" and not INTERNAL_ERROR.search(d0["msg"] or "") else 0), 2)
        if getattr(a, "origins", False):
            c["origins"] = dict(collections.Counter(origin(x.r) for x in xs).most_common())
        C.append(c)

    def rank_key(c):
        ur = UNSURE_ORDER.index(c["reason"]) if c["class"] == "unsure" and c["reason"] in UNSURE_ORDER else 0
        return (CLASS_ORDER.index(c["class"]), ur, -c["score"], -c["n"])
    C.sort(key=rank_key)
    bad = [c for c in C if c.get("missing_inputs")
           and (any(x.missing for x in c["reps"]) or c["missing_inputs"] > MISSING_SHARE * c["n"])]
    if bad and not a.allow_missing:
        c = max(bad, key=lambda c: c["missing_inputs"])
        die(f"{n_missing} of {len(recs)} failures have no input file; {len(bad)} clusters have a representative or more "
            f"than {MISSING_SHARE:.0%} of their failures without one (they would be classified without their inputs), "
            f"e.g. {c['sig'][:80]!r}: {c['missing_inputs']} of {c['n']}. List: {miss_list}. Restore them from the "
            "run's call records, or run with --allow-missing anyway")
    if bad:
        log(f"--allow-missing: {len(bad)} clusters are judged with records that have no input file")
    return C


def mark_seen(a, C, log):
    """--seen (another run's workdir): each cluster whose key a seen workdir's clusters.jsonl has gets "seen":
    <record>/<the queue dir it was in, its family head's for a member>, else <record>/unqueued (one seen there keeps
    its mark; the first workdir that has the key names it). The key (normalised signature, failing node, class,
    reason, site) is one per failure text run after run; its class also reads the --known file (llvm mode: the
    input too)."""
    where = {}
    for w in map(os.path.abspath, a.seen):
        q = os.path.join(w, "queue")
        rec = os.path.basename(os.path.dirname(w) if os.path.basename(w) == "pretriage" else w)  # <run>/pretriage
        try:
            rows = [json.loads(x) for x in open(os.path.join(q, "clusters.jsonl")) if x.strip()]
        except (OSError, ValueError) as e:
            die(f"--seen {w}: clusters.jsonl not read ({e}); has that record finished pretriage?")
        for c in rows:
            qd = c.get("dir") or c.get("family_of")
            where.setdefault(tuple(c["key"]), c.get("seen") or f"{rec}/"
                             + (qd if qd and os.path.isdir(os.path.join(q, qd)) else "unqueued"))
    seen = [c for c in C if c["key"] in where]
    for c in seen:
        c["seen"] = where[c["key"]]
    if a.seen:
        log(f"--seen: {len(seen)} of {len(C)} clusters ({sum(c['n'] for c in seen)} failures) are in "
            f"{len(a.seen)} earlier record(s): not queued, kept in clusters.jsonl")


def families(a, C, log):
    # families: clusters with the same message head, class and reason whose first representatives have the same
    # input shape (input_shape) and the same failing-node class (node_class) become one queue entry; a seen cluster
    # (--seen) neither heads nor joins one
    heads, fams = [], {}
    for c in (c for c in C if c["class"] in ("valid", "intrinsic", "unsure") and not c.get("seen")):
        c["members"] = []
        shp = input_shape(c["reps"][0].path) if not a.no_families else None
        fk = (c["class"], c["reason"], c["key"][0], node_class(c["detail"]), c["site"], shp) if shp else None
        if fk in fams:
            fams[fk]["members"].append(c)
            c["family_of"] = fams[fk]
        else:
            heads.append(c)
            if fk:
                fams[fk] = c
    for h in heads:
        h["fam_n"] = h["n"] + sum(m["n"] for m in h["members"])
    cap = a.queue_max if a.queue_max > 0 else len(heads)        # 0: every family (F-69)
    queue, overflow = heads[:cap], heads[cap:]
    for c in overflow:
        c["overflow"] = True
    nfam = sum(1 + len(h["members"]) for h in heads)
    log(f"{len(C)} clusters; {nfam} not invalid/known, merged into {len(heads)} families; {len(queue)} queued"
        + (f", {len(overflow)} more past --queue-max" if overflow else ""))
    return queue


def queue_dirs(a, Q, queue):
    # ---- 4: queue dirs, the first representative's input copied in
    for i, c in enumerate(queue, 1):
        slug = slugify(" ".join(filter(None, [c["kind"], c["detail"].replace("intr:", "").replace("X86ISD::", ""),
                                               re.sub(r"^(ASSERT|ERROR|VERIFY|UNREACHABLE|DIAG|CRASH)\S*:?\s*", "",
                                                      c["msg"] or c["sig"])[:40]])))
        c["dir"] = f"{i:03d}-{slug}"
        c["rank"] = i
    for c in queue:
        qd = os.path.join(Q, c["dir"])
        os.makedirs(qd)
        x = c["reps"][0]
        ext = {"ll": ".ll", "mir": ".mir", "bc": ".bc"}.get(x.kind_in, ".in")
        if x.path and os.path.exists(x.path):
            shutil.copyfile(x.path, os.path.join(qd, "repro" + ext))
        c["repro"] = "repro" + ext


def write_outputs(a, Q, C, queue, nrun, recs, n_missing, known_note, jobs, t_start, log):
    # ---- outputs
    for c in queue:
        write_entry(Q, c, a)
    with open(os.path.join(Q, "clusters.jsonl"), "w") as f:
        for c in C:
            f.write(json.dumps(cluster_json(c)) + "\n")
    counts = collections.Counter(c["class"] for c in C)
    fails = collections.Counter()
    for c in C:
        fails[c["class"]] += c["n"]
    batches = write_batches(Q, queue, a, nrun, len(recs))
    write_summary(Q, C, queue, a, nrun, len(recs), counts, fails, batches, time.time() - t_start, known_note, jobs)
    log(f"done: {Q}/SUMMARY.md")
    qc = collections.Counter(c["class"] for c in queue)
    print(f"PRETRIAGE_RESULT clusters={len(queue)} likely_valid={qc['valid']} intrinsic_ok={qc['intrinsic']} "
          f"unsure={qc['unsure']} (queued families) all_clusters={len(C)} invalid={counts['invalid']} "
          f"known={counts['known']} queue={Q}" + (f" missing_inputs={n_missing}" if n_missing else "")
          + (f" seen={sum(1 for c in C if c.get('seen'))}" if a.seen else ""))
    return 0


def main(argv=None):
    a = parse_args(argv)
    no_core_dumps()
    t_start = time.time()
    log = lambda *x: print(f"[{time.time() - t_start:6.0f}s]", *x, flush=True)
    W = os.path.abspath(a.workdir)
    Q = os.path.join(W, "queue")
    if os.path.isdir(Q):
        shutil.rmtree(Q)
    os.makedirs(Q)
    known, known_note = load_inputs(a)
    recs, nrun, n_missing, miss_list = scan_classify(a, W, known, log)
    jobs = a.jobs or cpu_jobs(a.max_jobs)
    keys(recs)
    C = cluster(a, recs, n_missing, miss_list, log)
    mark_seen(a, C, log)
    queue = families(a, C, log)
    queue_dirs(a, Q, queue)
    return write_outputs(a, Q, C, queue, nrun, recs, n_missing, known_note, jobs, t_start, log)


def rep_json(x):
    return {"rec": x.r["rec"], "input": x.path, "size": x.size, "opts": x.opts, "test": x.r.get("test", ""),
            "rc": x.r["rc"], "sig": x.r["sig"]}


def cluster_json(c, members=True):
    out = {k: v for k, v in c.items() if k not in ("recs", "reps", "key", "members", "family_of", "probe")}
    out["key"] = list(c["key"])
    out["reps"] = [rep_json(x) for x in c["reps"]]
    if c.get("family_of"):
        out["family_of"] = c["family_of"].get("dir") or c["family_of"]["detail"]
    if members and c.get("members"):
        out["members"] = [cluster_json(m, False) for m in c["members"]]
    return out


def write_entry(Q, c, a):
    qd = os.path.join(Q, c["dir"])
    x = c["reps"][0]
    with wtext(os.path.join(qd, "err.txt")) as f:
        e = x.r["err"]
        cut = e.find("Stack dump:")
        f.write((e[:cut] if cut > 0 else e)[:6000].rstrip() + "\n")
        if cut > 0:
            f.write("\n" + "\n".join(e[cut:].splitlines()[:12]) + "\n...\n")
    q = lambda s: "'" + s.replace("'", "'\\''") + "'" if re.search(r"[^\w@%+=:,./-]", s) else s
    opts = " ".join(q(o) for o in x.opts)
    lines = [f"# run in {qd}; `ulimit -c 1` first on hosts with a pipe core_pattern (apport stalls each crash 1-10 s)",
             f"# record: {x.r['rec']}  (test: {x.r.get('test') or 'in-session call'})",
             f"# oracle (main + assertions), as replayed:",
             f"{a.oracle} {opts} {c['repro']} -o /dev/null -verify-machineinstrs"]
    red = c.get("reduced") or {}
    if red.get("file"):
        lines += ["# reduced:", f"{a.oracle} {opts} {red['file']} -o /dev/null -verify-machineinstrs"]
    lines += ["# plain 23.1.2 (BASE_LLC), with the oracle's verifier:",
              f"$BASE_LLC {opts} {c['repro']} -o /dev/null -verify-machineinstrs"]
    for i, r in enumerate(c["reps"][1:], 2):
        lines.append(f"# representative {i}: {r.path}  opts: {' '.join(q(o) for o in r.opts)}")
    with wtext(os.path.join(qd, "cmd.txt")) as f:
        f.write("\n".join(lines) + "\n")
    with open(os.path.join(qd, "meta.json"), "w") as f:
        json.dump(cluster_json(c), f, indent=1)


def fmt_b23(c):
    rep = c.get("base23_rep")
    tsv = ",".join(f"{k}:{v}" for k, v in sorted(c["base23_tsv"].items()))
    return (rep or "-") + (f" ({tsv})" if tsv else "")


def fmt_feat(c):
    return "-"          # the features and reduced columns belong to the LLVM mode (feature check, llvm-reduce)


fmt_red = fmt_feat


def fam_note(c):
    out = ""
    ms = c.get("members") or []
    if not ms:
        return out
    return out + fam_members(ms)


def fam_members(ms):
    names = [m["detail"].replace("intr:", "").replace("llvm.x86.", "") or (m["msg"] or m["sig"])[:30] for m in ms]
    return f" (+{len(ms)} similar: {', '.join(names[:4])}{', ...' if len(ms) > 4 else ''})"


def md_cell(s):
    return str(s).replace("|", "\\|").replace("\n", " ")


def write_summary(Q, C, queue, a, nrun, nfail, counts, fails, batches, secs, known_note, jobs):
    L = [f"# Pretriage: {os.path.basename(a.results)}", "",
         f"Generated {now_utc()} by `swefuzz bugs` (pretriage) in {secs / 60:.1f} min ({jobs} parallel jobs). "
         f"{nrun} replayed calls, {nfail} failures, {len({x.r['sig'] for c in C for x in c['recs']})} replay signatures "
         f"-> {len(C)} clusters, {len(queue)} queued for triage.", "",
         f"- results: `{os.path.abspath(a.results)}`", f"- oracle: `{a.oracle}`; 23.1.2: `not run`",
         f"- known signatures: {known_note}"]
    if getattr(a, "n_missing", 0):
        L.append(f"- **missing inputs: {a.n_missing} failures have no input file** (`missing_inputs.txt` in the workdir; "
                 "run with --allow-missing): their clusters were judged without those inputs; restore them "
                 "from the run's call records and rerun before trusting the classes")
    L += ["", "## Counts", "", "| class | clusters | queued families | failures |", "|---|---|---|---|"]
    qfam = collections.Counter(c["class"] for c in queue)
    for k in CLASS_ORDER:
        title = CLASS_TITLE[k] if k != "valid" else "likely valid"
        L.append(f"| {title} | {counts.get(k, 0)} | {qfam.get(k, '-') if k in ('valid', 'intrinsic', 'unsure') else '-'} "
                 f"| {fails.get(k, 0)} |")
    L += ["", "## Queue (ranked)", "",
          "Order: likely valid generic IR, then target intrinsics with their feature, then unsure (by reason). Within a "
          "class: severity (crash > assert/unreachable > internal LLVM ERROR > verifier), 23.1.2 compiles it (ok23), "
          "failures, distinct tests and inputs; clusters that need a hidden option go down. "
          + "23.1.2 column = release build verdicts per record from the replay's release records "
          "(ok_rel / same_rel / fail_rel).", "",
          f"| # | dir | class | kind | message / node | n | inputs | tests | release "
          "| options | features | reduced |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for c in queue:
        cls = c["class"] if c["reason"] in ("generic", "intrinsic-ok") else f"{c['class']}: {c['reason']}"
        msg = (c["msg"] or c["sig"])[:90]
        if c["detail"] and c["detail"] not in msg:
            msg += f" [{c['detail']}]"
        if c["site"]:
            msg += f" @{c['site']}"
        msg += fam_note(c)
        opt = "hidden: " + " ".join(c["hidden_opts"][:3]) if c["all_hidden"] else ("public" if not c["hidden_opts"] else "public (+hidden in some)")
        L.append(f"| {c['rank']} | `{c['dir']}` | {cls} | {c['kind']} | {md_cell(msg)} | {c['fam_n']} | {c['inputs']} | "
                 f"{len(c['tests'])} | {fmt_b23(c)} | {md_cell(opt)} | {md_cell(fmt_feat(c))} | {fmt_red(c)} |")
    L += ["", "n = failures in the cluster plus its similar clusters (same message head, class and reason, same input "
          "shape once intrinsic names, types and constants are abstracted); each queue dir's meta.json lists them under "
          "`members` with their own representatives."]
    if a.seen:
        sn = [c for c in C if c.get("seen")]
        L += ["", f"Seen (`--seen`, an add-on record): {len(sn)} clusters ({sum(c['n'] for c in sn)} failures) are in "
              + ", ".join(f"`{s}`" for s in a.seen) + ": not queued, in `clusters.jsonl` with `seen` and their origins"]
    over = [c for c in C if c.get("overflow")]
    if over:
        by = collections.Counter((c["class"], c["reason"]) for c in over)
        L += ["", f"Past `--queue-max {a.queue_max}`: {len(over)} more families ({sum(c['fam_n'] for c in over)} failures), "
              "no queue dirs; all in `clusters.jsonl`: " + ", ".join(f"{k[0]}/{k[1]} {v}" for k, v in by.most_common())]
    for title, cls in (("Invalid input (not queued)", "invalid"), ("Known (not queued)", "known")):
        cs = [c for c in C if c["class"] == cls]
        L += ["", f"## {title}: {len(cs)} clusters, {sum(c['n'] for c in cs)} failures", ""]
        by = collections.defaultdict(list)
        for c in cs:
            by[c["reason"]].append(c)
        L += ["| reason | clusters | failures | largest clusters (failures) |", "|---|---|---|---|"]
        for reason, group in sorted(by.items(), key=lambda kv: -sum(c["n"] for c in kv[1])):
            top = "; ".join(f"{md_cell((c['msg'] or c['sig'])[:60])} [{c['detail'][:40]}] ({c['n']})"
                            for c in sorted(group, key=lambda c: -c["n"])[:3])
            label = reason
            if cls == "known" and group[0].get("known"):
                k = group[0]["known"]
                label = f"{k['id']} ({k['status']}{', ' + k['link'] if k['link'] else ''})"
            L.append(f"| {md_cell(label)} | {len(group)} | {sum(c['n'] for c in group)} | {top} |")
    L += ["", "## Rules", "",
          "- Invalid: IR parse or verifier errors that `opt -passes=verify` of the oracle build also reports for the "
          "input with llc's triple and data layout (otherwise unsure: diag, e.g. backend inline-asm errors on valid IR), "
          "missing input files, unknown options, a target "
          "intrinsic named in the failure whose feature expression (clang builtin `Features`, or the maintained prefix "
          "map) is not enabled by -mtriple/-mcpu/-mattr and the IR's target-cpu/target-features "
          "(union over functions), and (feature-missing-indirect) inputs that call such an intrinsic when the failure "
          "is in target lowering (Cannot select, X86ISD node, intrinsic in the message).",
          "- Unsure (queued, lower): MIR inputs, intrinsics or CPUs not in the table, crashes after an earlier error, "
          "intrinsics without their feature elsewhere in the input (failure looks generic), pass-pipeline options, clean "
          "fatal errors, timeouts, diagnostics without a crash.",
          "- Known: first row of the `--known` table whose pattern / argv / input regexes all match; "
          "the input regex sees only the failing function and its callees (invalid evidence wins over a known match).",
          f"- Batches for triage subagents: {', '.join(f'`{b}`' for b in batches) or 'none'}. The session agent "
          "launches them (one subagent per batch file); this script never starts an agent."]
    nb = len(batches) * a.batch_size
    if nb < len(queue):
        L.append(f"- **Not in any batch (--max-batches {a.max_batches}): ranks {nb + 1}-{len(queue)}** "
                 f"({len(queue) - nb} queued families); triage them by hand or rerun without the cap.")
    with wtext(os.path.join(Q, "SUMMARY.md")) as f:
        f.write("\n".join(L) + "\n")


def write_batches(Q, queue, a, nrun, nfail):
    try:
        tpl = re.sub(r"<!--.*?-->\n*", "", open(a.template).read(), flags=re.S)   # the template's own notes
    except OSError:
        tpl = "{{CONTEXT}}\n\n{{CLUSTERS}}\n"
    files = []
    chunks = [queue[i:i + a.batch_size] for i in range(0, len(queue), a.batch_size)]
    if a.max_batches > 0:
        chunks = chunks[:a.max_batches]
    for bi, chunk in enumerate(chunks, 1):
        ctx = (f"Pretriage batch {bi} of {len(chunks)} ({now_utc()}). Replay results: `{os.path.abspath(a.results)}` "
               f"({nrun} calls, {nfail} failures); queue: `{Q}` (SUMMARY.md has the full ranking). Oracle: `{a.oracle}` "
               f"(LLVM main + assertions, replayed with `-verify-machineinstrs`). Each cluster below has a queue dir with "
               f"`repro.*` (original input of the smallest representative), `repro.reduced.ll` when auto-reduction "
               f"worked, `cmd.txt`, `err.txt` and `meta.json` (all representatives, record dirs, tests, 23.1.2 verdicts, "
               f"feature check, invalid/known evidence).")
        rows = ["| # | queue dir | class / reason | kind | message | node / detail | n | 23.1.2 | features | reduced |",
                "|---|---|---|---|---|---|---|---|---|---|"]
        for c in chunk:
            rows.append(f"| {c['rank']} | `{os.path.join(Q, c['dir'])}` | {c['class']} / {c['reason']} | {c['kind']} | "
                        f"{md_cell((c['msg'] or c['sig'])[:100])} | {md_cell(c['detail'] + fam_note(c))} | {c['fam_n']} | "
                        f"{fmt_b23(c)} | "
                        f"{md_cell(fmt_feat(c))} | {fmt_red(c)} |")
        body = tpl.replace("{{CONTEXT}}", ctx).replace("{{CLUSTERS}}", "\n".join(rows)) \
            .replace("{{OUTDIR}}", os.path.join(Q, "<queue dir>", "triage")).replace("{{ORACLE}}", a.oracle)
        name = f"batch-{bi:02d}.md"
        with wtext(os.path.join(Q, name)) as f:
            f.write(body)
        files.append(name)
    return files


class Pretriage:
    """Pretriage of one replay results file into workdir/queue (main's options as arguments; F-64, F-69): every
    family queued (queue_max 0) and the failures counted by origin."""

    def __init__(self, results, workdir, oracle, *, template=TRIAGE_TEMPLATE, target_name=None, known=None,
                 origins=True, queue_max=0, seen=(), batch_size=25, allow_missing=False, jobs=0):
        self.argv = ["--results", str(results), "--workdir", str(workdir), "--oracle", str(oracle),
                     "--template", str(template), "--queue-max", str(queue_max), "--batch-size", str(batch_size),
                     "--jobs", str(jobs)]
        self.argv += ["--target-name", target_name] if target_name else []
        self.argv += ["--known", str(known)] if known else ["--no-known"]
        self.argv += ["--origins"] if origins else []
        self.argv += ["--allow-missing"] if allow_missing else []
        for d in seen:
            self.argv += ["--seen", str(d)]
        self.queue = os.path.join(os.path.abspath(workdir), "queue")

    def run(self):
        """Write the queue; its path. RuntimeError with pretriage's reason when it stops (a missing input)."""
        try:
            main(self.argv)
        except SystemExit as e:
            if e.code not in (0, None):
                raise RuntimeError(str(e.code)) from None
        return self.queue


if __name__ == "__main__":
    sys.exit(main())
