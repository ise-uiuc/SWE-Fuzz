#!/usr/bin/env python3
"""Replay a recorded CLI corpus (from capture.py) on the checking build of a target, dedupe, and bucket failures by
signature (Algorithm FindBugs: Replay).

  python -m swefuzz.bugs.replay run    --bin ORACLE [--extra ARG ...] [--env K=V ...] --out R.jsonl CORPUS_DIR...
  python -m swefuzz.bugs.replay run    ... --out R.jsonl --recs FILE      (the record dirs FILE lists instead)
  python -m swefuzz.bugs.replay base   --in R.jsonl --bin RELEASE [--env K=V ...]   (re-run failures on the release)
  python -m swefuzz.bugs.replay report --in R.jsonl [--ignore REGEX ...]
  python -m swefuzz.bugs.replay records --out R.jsonl CORPUS_DIR...       (bugs_in_suite=1: the oracle ran in the suite)
  python -m swefuzz.bugs.replay records --out R.jsonl --recs FILE
  python -m swefuzz.bugs.replay base   --in R.jsonl --pair RELEASE_CORPUS_DIR... [--pair-by-suite]   (... and the
                                                                   release twin: paired, not run)

The command line runs here; Replay (the host side) runs `run` and `base --bin` in a target container (F-65).

Signatures understood: sanitizers (ASan/UBSan/LSan), glibc assert, slang assert/unreachable, Z3 "ASSERTION VIOLATION", cvc5/bitwuzla
fatal/assertion lines, Yosys "Assert ... failed", Verilator "Internal Error", DuckDB "INTERNAL Error",
"terminate called", signals and timeouts (a server that listens and waits idle for its client, the test, is stopped
and exits 0: call). Anything else with a non-zero exit becomes DIAG (usually an intended
error message for invalid input); look at those last.
Records that cannot be replayed (load_ex: missing input, bad argv.json) are skipped and counted in the log. run/base
write their file via <file>.partial, renamed only when complete; a call that fails with ENOSPC or EDQUOT twice
(run_one retries it once) aborts the run with rc 1 and no results file (check_disk); a call whose sanitizer logs
cannot be read aborts it with rc 2 (check_read). run and report with nothing
replayed print NO RESULT and exit 1 (a run that proves nothing is not "0 failures").
records reads what the in-suite wrapper (capture.py) kept of each call (a server CLI's call needs the test's server, so it is
not run again) into run's rows, one per record (its outcome came from the test's server, not from the key); base
--pair gives each failure the release twin's record of the same test and call index, or rel_unpaired: why none;
--pair-by-suite: of the same corpus dir (suite key) too (several suites may have the same node ids).
--recs FILE (run, records): the record dirs FILE lists, one a line, each as given and in its order, instead of the
records of corpus dirs; no two rows of one key are merged (rows a replay made before, replayed again, each by its own
record).
"""
import argparse, collections, contextlib, hashlib, json, os, re, resource, signal, subprocess, sys, tempfile, time
from multiprocessing import Pool


def no_core_helper():
    """RLIMIT_CORE=1 for this process, inherited by pool workers and every replayed binary: the kernel then skips a
    pipe core_pattern (apport), which with core_pipe_limit=10 holds each crashed child until its apport exits, so up
    to ten workers wait. Exit codes and stderr do not change; a file core_pattern writes nothing either
    (1 byte is below the minimum core size). Skipped when the hard limit is 0."""
    soft, hard = resource.getrlimit(resource.RLIMIT_CORE)
    if soft != 1 and (hard == resource.RLIM_INFINITY or hard >= 1):
        resource.setrlimit(resource.RLIMIT_CORE, (1, hard))


# Temp dirs: SWEFUZZ_TMP, else <the system temp dir>/swefuzz-replay (a target container's /tmp is its own tmpfs).
TMP = os.environ.get("SWEFUZZ_TMP") or os.path.join(tempfile.gettempdir(), "swefuzz-replay")
# A test's pytest temp dir (pytest-<n>/popen-gw<k>/<test name, cut to 30 chars + a counter>/) differs between two runs
# of the same test: not part of the key, or an early and a final capture of one suite never dedupe (e.g. Verilator
# --Mdir).
PYTEST_TMP = re.compile(r"/\S*?/pytest-of-[^/]+/pytest-\d+/(?:popen-gw\d+/)?[^/]+")
# A path also starts after a space or a quote: inside a script (janet -e "(spit \"/tmp/pytest-of-u/..\" ..)")
PYTEST_TMP_PATH = re.compile(r"(?<![^=:,+\s\"'])/[^\s\"']*?/pytest-of-[^/]+/pytest-\d+/(?:popen-gw\d+/)?")
# The format of a results row, its key_v (load_ex): its key and the rules of its verdict. 2: the key has the input's
# suffix, the signature the order of the sanitizer checks and the sanitizers' log files. 3: stdout after stderr, its
# last 4000 characters. 4: a UBSan report of any place or none signs UBSAN, not DIAG.
KEY_V = 4
from swefuzz.bugs.failsite import SITE_V, failure_site  # noqa: E402  (a record's site, on the uncut output)
from swefuzz import known  # noqa: E402  (the one Unknown type: a read that fails is never a fact)


def load_ex(rec):
    """One record -> (item, None), or (None, why) when it cannot be replayed as recorded: no or bad argv.json, a
    recording error (the wrapper's ERR file), an input file named in argv.json that is missing or unreadable (deleted,
    half-moved, or a dangling delta link), an unreadable stdin file. Each caller skips such a record (it would
    otherwise crash the caller or replay without its input) and reports the count."""
    try:
        with open(os.path.join(rec, "argv.json")) as f:
            a = json.load(f)
        argv = list(a["argv"])
        inputs = [(int(i), str(name)) for i, name in a["inputs"]]
    except FileNotFoundError:
        return None, "no argv.json" if os.path.isdir(rec) else "not a record dir (or a dangling link)"
    except (OSError, ValueError, KeyError, TypeError) as e:
        return None, f"unreadable argv.json ({type(e).__name__})"
    if os.path.exists(os.path.join(rec, "ERR")):
        return None, "recording error (ERR file)"
    blobs = []
    for i, name in inputs:
        if not 0 <= i < len(argv):
            return None, f"input index {i} outside argv"
        argv[i] = os.path.join(rec, name)
        try:
            with open(argv[i], "rb") as f:
                blobs.append(f.read())
        except OSError as e:
            return None, f"input {name}: {e.strerror or e}"
    stdin = os.path.join(rec, "stdin")
    stdin = stdin if os.path.exists(stdin) else None
    if stdin:
        try:
            with open(stdin, "rb") as f:
                blobs.append(f.read())
        except OSError as e:
            return None, f"stdin: {e.strerror or e}"
    norm, skip = [], False
    for x in argv:
        if skip:
            skip = False; norm.append("OUT"); continue
        if x == "-o":
            skip = True
        norm.append("IN" + os.path.splitext(x)[1] if x.startswith(rec) else PYTEST_TMP.sub("PYTEST", x))
    h = hashlib.sha1(json.dumps(norm).encode() + b"\0".join(blobs)).hexdigest()
    return {"rec": rec, "argv": argv, "stdin": stdin, "key": h, "key_v": KEY_V, "test": a.get("test", "")}, None


def load(rec):
    """The record as a replay item, or None when it cannot be replayed (load_ex says why)."""
    return load_ex(rec)[0]


def record_entries(d):
    """Names in a corpus dir that should be records, sorted: every entry except plain files (status and log
    files lie next to the records). A dangling link stays in, so it is counted as unreadable."""
    return sorted(e.name for e in os.scandir(d) if not e.is_file())


def load_corpus(dirs):
    """Unique replayable records of corpus dirs (dirs as given, records sorted; the first record of a key wins) and the
    unreadable entries as (path, why)."""
    items, seen, bad = [], set(), []
    for r in dirs:
        for rec in record_entries(r):
            it, why = load_ex(os.path.join(r, rec))
            if it is None:
                bad.append((os.path.join(r, rec), why))
            elif it["key"] not in seen:
                seen.add(it["key"]); items.append(it)
    return items, bad


def load_recs(path):
    """The replayable records FILE lists (one a line, each once, as given and in its order) and the unreadable ones as
    (path, why), as load_corpus: --recs, whose rows each replace one row of their own (no two of a key are merged)."""
    items, bad = [], []
    for rec in recs_of(path):
        it, why = load_ex(rec)
        if it is None:
            bad.append((rec, why))
        else:
            items.append(it)
    return items, bad


def recs_of(path):
    with open(path) as f:
        return list(dict.fromkeys(x for x in f.read().splitlines() if x))


def inputs_of(a):
    """What run and records read, for their log lines: the corpus dirs or --recs's file."""
    return f"the {len(recs_of(a.recs))} records of {a.recs}" if a.recs else f"{len(a.dirs)} corpus dirs"


def skipped_note(bad, n=3):
    """Log text for unreadable records ('' when none)."""
    if not bad:
        return ""
    why = collections.Counter(w.split(":")[0] for _, w in bad).most_common(4)
    return (f"; {len(bad)} unreadable records skipped ({', '.join(f'{w}: {c}' for w, c in why)}; e.g. "
            + ", ".join(p for p, _ in bad[:n]) + ")")


# A full disk (ENOSPC; a shared disk that other jobs fill and free) or a quota (EDQUOT)
# makes the replayed tool fail on its own output file ("LLVM ERROR: IO failure on output stream: No space left on
# device", "llc: error: No space left on device"): that is not a verdict on the input, and a replay that went on would
# record such calls as failures and still exit 0. Free space does not show it reliably (no free inodes with free
# bytes, a quota, a disk full for a moment), so run_one retries such a call once and check_disk
# aborts when it fails the same way again, whatever statvfs says.
DISK_FULL = re.compile(r"No space left on device|Disk quota exceeded")


def disk_error(r):
    # a call that names /dev/full gets ENOSPC by design (an agent's test of write-error handling: OpenSSL
    # `cms -out /dev/full`): its result, not a full disk (F-66)
    m = DISK_FULL.search(r.get("err") or "") if r.get("rc") and "/dev/full" not in (r.get("argv") or []) else None
    return m.group(0) if m else None


def disk_state(path):
    try:
        st = os.statvfs(path)
    except OSError:
        return f"{path}: ?"
    inodes = f", {st.f_favail} inodes" if st.f_files else ""
    return f"{path}: {(st.f_bavail * st.f_frsize) >> 20} MB{inodes} free"


def check_disk(r, *paths):
    """Abort the run (SystemExit, rc 1) when result row r failed with ENOSPC/EDQUOT (after run_one's retry)."""
    m = disk_error(r)
    if m:
        sys.exit(f"ABORT: disk full: {r['rec']} failed twice with '{m}' ("
                 + "; ".join(disk_state(p) for p in paths if p)
                 + "); results so far are not a verdict on the inputs, none written. If the disks are fine, the call "
                 "itself writes to a full device (e.g. /dev/full): move that record out of the corpus")


def check_read(r):
    """Abort the run (rc 2: not a verdict, known.py) when result row r's sanitizer logs could not be read: its
    signature would stand for want of a report."""
    if r.get("unread"):
        print(f"ABORT: {r['unread']}; results so far are not a verdict on the inputs, none written", file=sys.stderr)
        sys.exit(2)


@contextlib.contextmanager
def atomic_write(path):
    """Write `path` through `path`.partial, renamed over `path` only when the block ends without an error (data flushed
    and fsynced first, so ENOSPC shows up here). A run that fails (disk full, crash, abort) leaves no partial file
    under the final name, and removes the .partial one."""
    tmp = path + ".partial"
    f = open(tmp, "w")
    try:
        yield f
        f.flush()
        os.fsync(f.fileno())
        f.close()
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            f.close()
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


def run_one(job):
    """One replayed call; a call that fails with ENOSPC/EDQUOT is run once more after 1 s (a disk full for a moment)
    and marked disk_retry."""
    out = _run_one(job)
    if disk_error(out):
        time.sleep(1)
        out = dict(_run_one(job), disk_retry=True)
    return out


def with_extra(argv, extra, at="end"):
    """The oracle's extra flags in front, or before a "--" that ends the options, or at the end."""
    return (list(extra) + argv if at == "front" else argv + list(extra) if "--" not in argv
            else argv[:argv.index("--")] + list(extra) + argv[argv.index("--"):])


def sanitizer_env(env, d):
    """env with each sanitizer's log_path= moved to d/<asan|ubsan|..> (a log_path of the target's own, such as tmux's
    /tmp/tmux-ubsan, would be read by no replay). Quoted: the sanitizers' option parser splits at a space or ':' in
    d. The one rule for the replay and the in-suite wrapper, each with a dir of its own. A quoted value is one value,
    not cut at its space."""
    return {k: re.sub(r"(^|[:,\s])log_path=('[^']*'|\"[^\"]*\"|[^:,\s]*)",
                      lambda m: f"{m.group(1)}log_path='{d}/{k[:-8].lower()}'", v)
            if re.fullmatch(r"[A-Z]+SAN_OPTIONS", k) else v for k, v in env.items()}


def _read(p):
    with open(p, errors="replace") as f:
        return f.read()


def sanitizer_text(d, read=_read):
    """The reports sanitizer_env sent to d, each on lines of its own ('' when none), so no report joins stderr's last
    word. Not through a link: a rerun's dir is the container's. Regular files only:
    a subdir, FIFO or link in d would raise or block the reader and end the whole replay or rerun."""
    if not os.path.isdir(d) or os.path.islink(d):
        return ""
    return "".join("\n" + read(p) for n in sorted(os.listdir(d))
                   if os.path.isfile(p := os.path.join(d, n)) and not os.path.islink(p))


def in_job_dir(x, td):
    """Argument x with each path in the test's pytest temp dir (Verilator --Mdir obj_dir; a script's file, janet -e
    "(spit \"/tmp/pytest-of-u/..\" ..)") in this job's own dir td, the dirs above its last part made (Verilator makes
    only the last level). The original may still exist and is shared by every replay of that test, in parallel; a
    target container never has it. A path runs to the end of x, or to a space or quote."""
    def sub(m):
        rest = re.match(r"[^\s\"']*", x[m.end():]).group(0)
        os.makedirs(os.path.dirname(os.path.join(td, rest)), exist_ok=True)
        return td + "/"
    return PYTEST_TMP_PATH.sub(sub, x)


# A server (redis-server --port N --daemonize no) waits for its client, the test, which a replay does not run: in a
# target container its port is free, so it would wait until the timeout, a TIMEOUT that reads as a hang and that base
# runs again on the release build. A call that listens (TCP or a Unix socket) and used less than SERVER_CPU
# of a CPU over SERVER_IDLE s is stopped and exits 0: it started up and waits. A hang still times out: a busy loop uses
# the CPU, a call that blocks before it listens does not listen.
SERVER_IDLE, SERVER_CPU = 2.0, 0.25


def listening(pid):
    """Whether process pid holds a listening TCP or Unix socket (in its network namespace's tables)."""
    socks = set()
    with contextlib.suppress(OSError):
        for fd in os.listdir(f"/proc/{pid}/fd"):
            with contextlib.suppress(OSError):              # closed meanwhile
                t = os.readlink(f"/proc/{pid}/fd/{fd}")
                if t.startswith("socket:["):
                    socks.add(t[8:-1])
    if not socks:
        return False
    for name, listens in (("tcp", lambda c: c[3] == "0A" and c[9]), ("tcp6", lambda c: c[3] == "0A" and c[9]),
                          ("unix", lambda c: int(c[3], 16) & 0x10000 and c[6])):    # 0A: LISTEN; __SO_ACCEPTCON
        with contextlib.suppress(OSError, IndexError, ValueError):
            with open(f"/proc/{pid}/net/{name}") as f:
                if socks & {listens(ln.split()) for ln in list(f)[1:]}:
                    return True
    return False


def cpu_seconds(pid):
    """User and system CPU time of process pid, all its threads (None when it is gone)."""
    try:
        with open(f"/proc/{pid}/stat") as f:
            s = f.read()
    except OSError:
        return None
    return sum(map(int, s[s.rindex(")") + 2:].split()[11:13])) / os.sysconf("SC_CLK_TCK")


def call(cmd, timeout, **kw):
    """subprocess.run(cmd, stdout and stderr piped, timeout=timeout, **kw), and .server: None, or why an idle server
    (SERVER_IDLE) was stopped, its returncode 0. TimeoutExpired as subprocess.run raises it."""
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kw) as p:
        end, last, server = time.monotonic() + timeout, None, None
        while True:
            try:
                out, err = p.communicate(timeout=max(0, min(SERVER_IDLE, end - time.monotonic())))
                break
            except subprocess.TimeoutExpired:
                if time.monotonic() >= end:
                    p.kill()
                    p.wait()
                    raise
            now = (time.monotonic(), cpu_seconds(p.pid)) if listening(p.pid) else None
            if now and last and None not in (now[1], last[1]) and now[1] - last[1] < SERVER_CPU * (now[0] - last[0]):
                server = f"listening, {now[1] - last[1]:.2f} s CPU in {now[0] - last[0]:.1f} s: stopped as idle"
                p.kill()
                out, err = p.communicate()
                break
            last = now
    r = subprocess.CompletedProcess(cmd, 0 if server else p.returncode, out, err)
    r.server = server
    return r


PREF_VALUE = re.compile(r"[^/\s:]+:")     # tshark/wireshark `-o prefname:value`


def _run_one(job):
    item, binary, extra, env, timeout, *at = job
    argv, skip = [], False
    with tempfile.TemporaryDirectory(dir=TMP) as td:
        av = item["argv"]
        for i, x in enumerate(av):
            if skip:
                skip = False; argv.append(x if x == "-" else os.path.join(td, "out")); continue
            # an output file follows -o (llc, curl), but tshark's -o takes prefname:value, a ':' before any '/':
            # swapped, a Wireshark replay would never read its input
            if x == "-o" and not (i + 1 < len(av) and PREF_VALUE.match(av[i + 1])):
                skip = True
            argv.append(in_job_dir(x, td))
        argv = with_extra(argv, extra, *at)
        logs = os.path.join(td, ".sanitizer-logs")
        senv = sanitizer_env(env, logs)
        os.makedirs(logs) if senv != env else None
        penv = dict(os.environ, **senv)
        try:
            p = call([binary, *argv], timeout, stdin=open(item["stdin"], "rb") if item["stdin"] else subprocess.DEVNULL,
                     cwd=td, env=penv)
            rc, server = p.returncode, p.server
            # the sanitizers' reports decide the signature: one not read is no report (check_read; known.py)
            san = known.read("sanitizer logs", f"{item.get('rec')}: {logs}", sanitizer_text, logs)
            unread = san.line() if isinstance(san, known.Unknown) else None
            err = p.stderr.decode(errors="replace") + ("" if unread else san.get())
            if rc == 0 and UBSAN_LINE.search(err):   # UBSan recovers by default: reported, yet exit 0
                rc = "ubsan"
            so = p.stdout.decode(errors="replace")
            # the failure site of the whole output (stderr, then all of stdout, as a rerun's is read) before head_tail
            # cuts the record (a cut record can lose an assert's stack dump and key another event). None when the
            # output was not read whole: sanitizer logs not read, or a timeout's, whose output is dropped
            site = failure_site(err + "\n" + so) if rc and not unread else None
            so = so[-4000:]   # some tools print internal errors on stdout
        except subprocess.TimeoutExpired:
            rc, err, so, unread, server, site = "timeout", "", "", None, None, None
    out = dict(item)
    out.update(rc=rc, err=head_tail(err + "\n" + so) if rc else "", sig=signature(rc, err, so) if rc else "")
    if site is not None:
        out.update(site=site, site_v=SITE_V)
    if server:
        out["server"] = server
    return dict(out, unread=unread) if unread else out


def head_tail(err, n=4000):
    """The first and the last n characters: an assertion or sanitizer headline sits at the top, above a long
    backtrace."""
    if len(err) <= 2 * n:
        return err
    return f"{err[:n]}\n[... {len(err) - 2 * n} characters cut ...]\n{err[-n:]}"


def _norm(s, n=140):
    return re.sub(r"0x[0-9a-f]+|\b\d+\b", "N", s.strip())[:n]


def _top_frame(err):
    fr = re.findall(r"#\d+ 0x[0-9a-f]+ in (\S+) (\S+)", err)
    for fn, loc in fr:
        if not re.search(r"libasan|libubsan|libc\.so|libstdc\+\+|__asan|__ubsan|__sanitizer|^abort$|^raise$|__libc|_start", fn + loc):
            return f"{fn} @ {os.path.basename(loc.split(':')[0])}"
    return "?"


# signature's pieces, each searched inside one line after its literal is found (see there). A path starts its run of
# path characters (a V3 path: a word), so one glued to the text before it ("Internal errorx.cpp:2") is no site; real
# output has a space or ": " there (pinned in tests/unit/bugs/test_replay.py test_signatures_pinned)
ASSERT_LOC = re.compile(r"(?<![\w./+-])([\w./+-]+\.(?:c|cc|cpp|cxx|h|hpp)):(\d+): ")
FATAL_PATH, NEXT_LINE = re.compile(r"(?<![\w./+-])([\w./+-]+\.(?:cpp|h)):\d+"), re.compile(r"\n?([^\n]*)")
# (?<!\w): Verilator's sources are all V3*.cpp/h, so its path starts a word; unanchored, `V3\w+` would backtrack from
# every V3 in one run of them
# (?<![\w./+-]): a path starts its run of path characters; unanchored, every start inside a long run of them would be
# tried (quadratic in a long line)
# A UBSan report is "runtime error:" on stderr, its place (1, 2) when the line names one: the one rule of the replay's
# rc, the copy checks', the signature's and the rerun's sanitizer fact. The place is any path or none: a report at a
# TableGen .inc, an extensionless header (c++/13/optional), "<unknown>" or "(module+0x..)" is a report too
UBSAN_LINE = re.compile(r"(?:(?<![\w./+-])([\w./+-]+):(\d+)(?::\d+)?: )?runtime error: ?([^\n]{0,140})")
V3_PATH, V3_MSG = re.compile(r"(?<!\w)(V3\w+\.(?:cpp|h)):\d+:"), re.compile(r"\s*([^\n]{0,140})")
# A shell's report of a child a signal killed ("bash: line 1:  42 Segmentation fault  (core dumped) ..."): the crash
# text that makes a positive exit status a crash (F-64)
SHELL_SIGNAL = re.compile(r"(?<![^\s:])\d+ +(?:Segmentation fault|Aborted|Bus error|Illegal instruction|"
                          r"Floating point exception)\b")


# the signals a crash or a kill ends a run with (ILL, TRAP, ABRT, BUS, FPE, KILL, SEGV, XCPU, XFSZ, SYS): a shell's
# 128+N is one of them only for these N; another 129..192 is the program's own exit status (ffmpeg's AVERROR 183, git's
# usage 129; F-64)
CRASH_SIGNALS = frozenset({4, 5, 6, 7, 8, 9, 11, 24, 25, 31})


def shell_signal(rc):
    """The signal a shell's exit status 128+N reports, or None for an exit status."""
    return rc - 128 if isinstance(rc, int) and rc - 128 in CRASH_SIGNALS else None


def signature(rc, err, out="", shell=False):
    """err: stderr and the sanitizers' logs; out (stdout) is read only when err names no failure (CRASH, DIAG), so an
    input echoed on stdout ("Assertion `n > 0' failed") does not outrank a UBSan report on stderr. The one rule for
    replay, rerun and the copy checks, on the same stdout: its last 4000 characters. When stdout names no failure
    either, a DIAG keeps stderr's last line (SQLite prints query results after its error, which would sign
    "DIAG(rc=1): N" from the output); stdout's line only when stderr has none.
    rc: the exit status as the replay and the in-suite wrapper read it, the binary run directly: a signal is a negative
    rc; a positive one is the binary's own exit status, an error exit (DIAG) unless sanitizer or crash text says
    otherwise: git's die() exits 128, ffmpeg an AVERROR code (234, 254), PHP's fatal error 255 (F-64). shell: rc is a
    shell's ($?: the call ran through bash -c), whose 128+N is signal N when N is a crash signal (shell_signal),
    signed as the direct run's -N."""
    if shell and isinstance(rc, int) and shell_signal(rc):
        rc = -shell_signal(rc)
    if out:
        s = signature(rc, err)
        if not s.startswith(("CRASH", "DIAG")):
            return s
        s2 = signature(rc, err + "\n" + out[-4000:])
        return s if s2.startswith("DIAG") and s != f"DIAG(rc={rc}): " else s2
    if rc == "timeout":
        return "TIMEOUT"
    m = re.search(r"ERROR: AddressSanitizer: ([\w-]+)", err)
    if m:
        return f"ASAN {m.group(1)}: {_top_frame(err)}"
    m = re.search(r"Assertion `(.{0,200}?)' failed", err, re.S)
    if m:
        # the path before a line's last "Assertion": `<path>:(\d+): [^\n]*Assertion` in one regex would scan to the
        # line's end from every `x.h:1: ` token, quadratic in a long line of them
        loc = next(filter(None, (ASSERT_LOC.search(ln, 0, ln.rfind("Assertion")) for ln in err.split("\n")
                                 if "Assertion" in ln)), None)
        return f"ASSERT: {_norm(m.group(1), 160)} @ {os.path.basename(loc.group(1)) if loc else '?'}"
    m = re.search(r"Assertion '(.{0,200}?)' failed\s*\n\s*in file ([^,\n]+), line", err, re.S)        # slang
    if m:
        return f"ASSERT: {_norm(m.group(1), 160)} @ {os.path.basename(m.group(2).strip())}"
    m = re.search(r"Supposedly unreachable code was executed\s*\n\s*in file ([^,\n]+), line", err)   # slang
    if m:
        return f"UNREACHABLE @ {os.path.basename(m.group(1).strip())}"
    m = re.search(r"ASSERTION VIOLATION\s*\nFile: ([^\n]+)\nLine: \d+\n([^\n]*)", err)          # Z3
    if m:
        return f"ASSERT: {_norm(m.group(2), 160)} @ {os.path.basename(m.group(1).strip())}"
    # the first literal of each line, then the path after it in that line: `<literal>[^\n]*?<path>` (here and for
    # Verilator) would scan to the line's end from every repeat of the literal
    for w in re.finditer(r"(?:Fatal failure within|Assertion failure|Internal error)([^\n]*)", err):  # cvc5 / bitwuzla
        m = FATAL_PATH.search(err, w.start(1), w.end())
        if m:
            return f"FATAL: {_norm(NEXT_LINE.match(err, w.end()).group(1), 120)} @ {os.path.basename(m.group(1))}"
    m = re.search(r"Assert `(.{0,200}?)' failed in ([\w./+-]+):\d+", err)                          # Yosys
    if m:
        return f"ASSERT: {_norm(m.group(1), 160)} @ {os.path.basename(m.group(2))}"
    for w in re.finditer(r"%Error: Internal Error: ([^\n]*)", err):                                   # Verilator
        m = V3_PATH.search(err, w.start(1), w.end())
        if m:
            return f"INTERNAL: {_norm(V3_MSG.match(err, m.end()).group(1))} @ {m.group(1)}"
    m = re.search(r"INTERNAL Error: ([^\n]{0,140})", err)                                          # DuckDB
    if m:
        return f"INTERNAL: {_norm(m.group(1))}"
    m = re.search(r"terminate called after throwing an instance of '([^']+)'(?:\s+what\(\):\s+([^\n]{0,120}))?", err)
    if m:
        return f"UNCAUGHT {m.group(1)}: {_norm(m.group(2) or '')}"
    # after the failures that end a run: cvc5 prints an unrelated UBSan report ahead of each
    m = UBSAN_LINE.search(err)
    if m:
        return f"UBSAN: {_norm(m.group(3))} @ {os.path.basename(m.group(1)) if m.group(1) else '?'}"
    if "ERROR: LeakSanitizer" in err:
        return f"LEAK: {_top_frame(err)}"
    if isinstance(rc, int) and (rc < 0 or rc > 0 and SHELL_SIGNAL.search(err)):
        return f"CRASH(rc={rc}): {_top_frame(err)}"
    last = [l for l in err.strip().splitlines() if l.strip()]
    return f"DIAG(rc={rc}): {_norm(last[-1] if last else '', 120)}"


def record_row(rec):
    """An in-suite record as run's row, from what the call did in the suite: rc (none: the wrapper was killed before
    the call ended, run_cli's timeout, read as run's timeout), stderr and the sanitizer logs of <rec>/san (no stdout:
    the test had it). A call that died of a signal the wrapper passed on (the test stopped its server) exits 0 with
    `server`, as run's idle server. (row, None), or (None, why) as load_ex."""
    it, why = load_ex(rec)
    if it is None:
        return None, why
    if not os.path.isfile(os.path.join(rec, "call.json")):
        return None, "no call.json (not an in-suite record)"
    try:
        with open(os.path.join(rec, "rc")) as f:
            rc = int(f.read())
    except FileNotFoundError:
        rc = "timeout"
    except (OSError, ValueError) as e:
        return None, f"unreadable rc ({type(e).__name__})"
    try:
        err = _read(os.path.join(rec, "err"))
    except FileNotFoundError:
        err = ""
    except OSError as e:
        return None, f"err: {e.strerror or e}"
    logs = os.path.join(rec, "san")
    san = known.read("sanitizer logs", f"{rec}: {logs}", sanitizer_text, logs)
    unread = san.line() if isinstance(san, known.Unknown) else None
    err += "" if unread else san.get()
    try:
        sent = {int(x) for x in _read(os.path.join(rec, "sent")).split()}
    except (OSError, ValueError):
        sent = set()
    server = None
    if isinstance(rc, int) and rc < 0 and -rc in sent:
        rc, server = 0, f"stopped by the test ({signal.Signals(-rc).name} passed on by the wrapper)"
    if rc == 0 and UBSAN_LINE.search(err):
        rc = "ubsan"
    site = failure_site(err + "\n") if rc and rc != "timeout" and not unread else None
    out = dict(it, rc=rc, err=head_tail(err + "\n") if rc else "", sig=signature(rc, err) if rc else "")
    if site is not None:
        out.update(site=site, site_v=SITE_V)
    if server:
        out["server"] = server
    return dict(out, unread=unread) if unread else out, None


def call_of(rec):
    """(PYTEST_CURRENT_TEST, call index) of an in-suite record, None when its call.json does not read."""
    try:
        with open(os.path.join(rec, "call.json")) as f:
            c = json.load(f)
        return c["test"], int(c["call"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def cmd_records(a):
    rows, bad = [], []
    recs = recs_of(a.recs) if a.recs else [os.path.join(d, e) for d in map(os.path.abspath, a.dirs)
                                           for e in record_entries(d)]
    for rec in recs:
        r, why = record_row(rec)
        if r is None:
            bad.append((rec, why))
        else:
            check_read(r)
            rows.append(r)
    print(f"{len(rows)} in-suite calls from {inputs_of(a)}{skipped_note(bad)}", flush=True)
    with atomic_write(a.out) as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    print(f"done {len(rows)} fails={sum(bool(r['rc']) for r in rows)}", flush=True)
    if not rows:
        sys.exit(f"NO RESULT: no in-suite record in {a.recs or ' '.join(a.dirs)}")


def pair_base(rows, dirs, by_suite=False):
    """Each row's release result from the release corpus's record of the same (test, call index), by_suite: in the
    corpus dir of the same name (suite key): rc_rel and sig_rel of that record as records reads it, else rel_unpaired,
    why there is none (never a release result made up). The number paired."""
    idx = {}
    for d in map(os.path.abspath, dirs):
        for e in record_entries(d):
            k = call_of(os.path.join(d, e))
            if k:
                idx.setdefault((os.path.basename(d), *k) if by_suite else k, os.path.join(d, e))
    n = 0
    for r in rows:
        k = call_of(r["rec"])
        if k is not None and by_suite:
            k = (os.path.basename(os.path.dirname(os.path.abspath(r["rec"]))), *k)
        if k is None:
            rel, why = None, "no call.json"
        elif k not in idx:
            rel, why = None, f"no release record of {k[-2]} call {k[-1]}"
        else:
            rel, why = record_row(idx[k])
        if rel is None:
            r["rel_unpaired"] = why
            continue
        check_read(rel)
        r["rc_rel"], r["sig_rel"], n = rel["rc"], rel["sig"], n + 1
    return n


def _env(pairs):
    return dict(p.split("=", 1) for p in (pairs or []))


def cmd_run(a):
    os.makedirs(TMP, exist_ok=True)
    items, bad = load_recs(a.recs) if a.recs else load_corpus([os.path.abspath(d) for d in a.dirs])
    print(f"{len(items)} unique invocations from {inputs_of(a)}{skipped_note(bad)}", flush=True)
    n = fails = 0
    env = _env(a.env)
    outdir = os.path.dirname(os.path.abspath(a.out))
    with atomic_write(a.out) as f, Pool(a.jobs) as pool:
        for r in pool.imap_unordered(run_one, [(it, a.bin, a.extra or [], env, a.timeout, a.extra_at) for it in items], chunksize=4):
            check_disk(r, TMP, outdir)
            check_read(r)
            f.write(json.dumps(r) + "\n"); n += 1; fails += bool(r["rc"])
            if n % 1000 == 0:
                print(f"{n}/{len(items)} fails={fails}", flush=True)
    print(f"done {n} fails={fails}", flush=True)
    if not n:                               # nothing ran is not "0 failing"
        sys.exit(f"NO RESULT: no invocation replayed from {a.recs or ' '.join(a.dirs)}")


def cmd_base(a):
    os.makedirs(TMP, exist_ok=True)
    rows = [json.loads(l) for l in open(a.inp)]
    bad = [r for r in rows if r["rc"] and not r["sig"].startswith("DIAG")]
    if a.pair:
        n = pair_base(bad, a.pair, a.pair_by_suite)
        with atomic_write(a.inp) as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
        print(f"release baseline for {len(bad)} failures written ({n} paired, {len(bad) - n} unpaired)")
        return
    with Pool(a.jobs) as pool:
        res = pool.map(run_one, [(r, a.bin, [], _env(a.env), a.timeout) for r in bad], chunksize=2)
    for r in res:
        check_disk(r, TMP, os.path.dirname(os.path.abspath(a.inp)))
        check_read(r)
    base = {r["key"]: (r["rc"], r["sig"]) for r in res}
    for r in rows:
        if r["key"] in base:
            r["rc_rel"], r["sig_rel"] = base[r["key"]]
    with atomic_write(a.inp) as f:          # rewrites the results file: never leave it half-written
        for r in rows:
            f.write(json.dumps(r) + "\n")
    print(f"release baseline for {len(bad)} failures written")


def cmd_report(a):
    rows = [json.loads(l) for l in open(a.inp)]
    b = collections.defaultdict(list)
    for r in rows:
        if r["rc"] and not any(re.search(x, r["sig"]) for x in (a.ignore or [])):
            b[r["sig"]].append(r)
    if not rows:
        sys.exit(f"NO RESULT: {a.inp} has no runs")
    print(f"{len(rows)} runs, {sum(map(len, b.values()))} failures, {len(b)} signatures\n")
    order = lambda kv: (kv[0].startswith("DIAG"), -len(kv[1]))
    for sig, rs in sorted(b.items(), key=order):
        rel = collections.Counter("ok" if r.get("rc_rel") == 0 else ("same" if r.get("sig_rel") == sig else ("other" if "rc_rel" in r else "?")) for r in rs)
        print(f"{len(rs):5d}  {sig[:170]}\n       release: {dict(rel)}\n       e.g. {rs[0]['rec']}  {rs[0]['test'][:80]}")


def parser():
    ap = argparse.ArgumentParser(prog="python -m swefuzz.bugs.replay")
    sp = ap.add_subparsers(dest="cmd", required=True)
    r = sp.add_parser("run"); r.add_argument("dirs", nargs="*"); r.add_argument("--bin", required=True)
    r.add_argument("--recs", metavar="FILE", help="the record dirs FILE lists, one a line, instead of CORPUS_DIRs")
    r.add_argument("--extra", action="append"); r.add_argument("--env", action="append")
    r.add_argument("--extra-at", choices=("end", "front"), default="end")
    r.add_argument("--jobs", type=int, default=16); r.add_argument("--out", required=True)
    r.add_argument("--timeout", type=int, default=60)
    b = sp.add_parser("base"); b.add_argument("--in", dest="inp", required=True); b.add_argument("--bin")
    b.add_argument("--pair", nargs="+", help="release corpus dirs of an in-suite capture, instead of --bin")
    b.add_argument("--pair-by-suite", action="store_true", help="--pair within the corpus dir of the same name")
    b.add_argument("--env", action="append"); b.add_argument("--jobs", type=int, default=16)
    b.add_argument("--timeout", type=int, default=60)
    p = sp.add_parser("report"); p.add_argument("--in", dest="inp", required=True); p.add_argument("--ignore", action="append")
    c = sp.add_parser("records"); c.add_argument("dirs", nargs="*"); c.add_argument("--out", required=True)
    c.add_argument("--recs", metavar="FILE", help="the record dirs FILE lists, one a line, instead of CORPUS_DIRs")
    return ap


def main(argv=None):
    ap = parser()
    a = ap.parse_args(argv)
    if a.cmd in ("run", "records") and bool(a.dirs) == bool(a.recs):
        ap.error(f"{a.cmd}: CORPUS_DIR... or --recs FILE, one of them")
    if a.cmd == "base" and bool(a.bin) == bool(a.pair):
        ap.error("base: --bin or --pair, one of them")
    no_core_helper()        # this process, its pool workers and every replayed binary
    {"run": cmd_run, "base": cmd_base, "report": cmd_report, "records": cmd_records}[a.cmd](a)
    return 0


# ---------------------------------------------------------------- the host side


def container_dirs(a):
    """What run and base need writable in a target container: the dirs that hold the records (a call writes into its
    own: redis --logfile in0_log.txt; a delta's links under their targets' names too) and the results file's dir."""
    def target_dir(x):                       # a delta's link: its record's dir, named as in the link
        return os.path.dirname(os.path.join(os.path.dirname(x), os.readlink(x)))
    if a.cmd == "run" and getattr(a, "recs", None):     # each record's dir as a corpus dir (a delta's link: its target)
        recs = recs_of(a.recs)
        rw = [*map(os.path.dirname, recs), *(target_dir(r) for r in recs if os.path.islink(r))]
        out = a.out
    elif a.cmd == "run":
        rw = [*a.dirs, *(target_dir(e.path) for d in a.dirs for e in os.scandir(d) if e.is_symlink())]
        out = a.out
    else:
        with open(a.inp) as f:
            recs = [r["rec"] for r in map(json.loads, f) if r["rc"] and not r["sig"].startswith("DIAG")]
        rw = [*map(os.path.dirname, recs), *(target_dir(r) for r in recs if os.path.islink(r))]
        out = a.inp
    return [p for p in dict.fromkeys(os.path.abspath(p) for p in [*rw, os.path.dirname(os.path.abspath(out))])
            if os.path.isdir(p)]


PACKAGE_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def here_env() -> dict:
    """This process's environment with the package first on PYTHONPATH (the command line run here)."""
    path = os.pathsep.join(x for x in (PACKAGE_ROOT, os.environ.get("PYTHONPATH")) if x)
    return {**os.environ, "PYTHONPATH": path}


class Replay:
    """Algorithm FindBugs' Replay on the host: each step is this module's command line, `run` and `base --bin` in a
    target container (no network, own /tmp and loopback, `jobs` CPUs; F-65), the others here (they read records and
    run nothing). Results go to <out>/results.jsonl and <out>/report.txt.
    sandbox: a Sandbox (its target()); None runs the commands on this host (tests).
    python: the interpreter of the contained steps (default: the pinned CPython, env.require_python)."""

    def __init__(self, out, sandbox=None, jobs=16, timeout=60, python=None):
        self.out = os.path.abspath(out)
        self.sandbox, self.jobs, self.timeout, self.python = sandbox, jobs, timeout, python
        self.results = os.path.join(self.out, "results.jsonl")

    def _call(self, argv, contained):
        a = parser().parse_args(argv)
        cmd = [sys.executable, "-m", "swefuzz.bugs.replay", *argv]
        if contained and self.sandbox is not None:
            # the pinned interpreter by its real path (a symlinked toolchain dir is not mounted under its link), its
            # home mounted read-only; never the host's own Python, whose home may be the image's /usr
            from swefuzz import env as pinned
            from swefuzz.sandbox import SystemPython, shadows_image
            cmd[0] = os.path.realpath(self.python or pinned.require_python())
            home = os.path.dirname(os.path.dirname(cmd[0]))
            if shadows_image(home):
                raise SystemPython(f"replay: {cmd[0]} lives in {home}, which would be mounted over the image's")
            ro = [PACKAGE_ROOT, os.path.dirname(os.path.realpath(a.bin)), home]
            r = self.sandbox.target(cmd, cwd=self.out, rw=container_dirs(a), ro=ro, env={"PYTHONPATH": PACKAGE_ROOT},
                                    cpus=self.jobs)
        else:
            r = subprocess.run(cmd, env=here_env())
        if r.returncode:
            raise RuntimeError(f"replay {argv[0]} exited {r.returncode} ({' '.join(argv[:3])} ...)")

    def run(self, corpus_dirs, checking_bin, env=(), extra=(), extra_at="end"):
        """The corpus on the checking build: one row per unique record."""
        os.makedirs(self.out, exist_ok=True)
        argv = ["run", "--jobs", str(self.jobs), "--timeout", str(self.timeout), "--bin", str(checking_bin),
                *(f"--env={e}" for e in env), f"--extra-at={extra_at}", *(f"--extra={x}" for x in extra),
                "--out", self.results, *map(str, corpus_dirs)]
        self._call(argv, contained=True)
        return self.results

    def base(self, release_bin, env=()):
        """Each crash-signed failure again on the release build (rc_rel, sig_rel)."""
        self._call(["base", "--jobs", str(self.jobs), "--timeout", str(self.timeout), "--in", self.results,
                    "--bin", str(release_bin), *(f"--env={e}" for e in env)], contained=True)

    def records(self, corpus_dirs):
        """bugs_in_suite=1 (F-71): the in-suite records as rows (the checking build ran in the suite)."""
        os.makedirs(self.out, exist_ok=True)
        self._call(["records", "--out", self.results, *map(str, corpus_dirs)], contained=False)
        return self.results

    def pair(self, release_dirs, by_suite=False):
        """bugs_in_suite=1: each failure's release twin, the release capture's record of the same test and call."""
        self._call(["base", "--in", self.results, *(["--pair-by-suite"] if by_suite else []), "--pair",
                    *map(str, release_dirs)], contained=False)

    def report(self):
        """<out>/report.txt: runs, failures and signatures, then one block per signature."""
        path = os.path.join(self.out, "report.txt")
        with open(path, "w") as f:
            r = subprocess.run([sys.executable, "-m", "swefuzz.bugs.replay", "report", "--in", self.results],
                               stdout=f, env=here_env())
        if r.returncode:
            raise RuntimeError(f"replay report exited {r.returncode}")
        return path


if __name__ == "__main__":
    sys.exit(main())
