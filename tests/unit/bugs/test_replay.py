"""swefuzz.bugs.replay: signatures, failure sites, records and the release pairing, the target
container's mounts, and the rules of _run_one (temp paths, idle servers, /dev/full). Ports of test_devfull.py,
test_hostiso2.py, the replay parts of test_suiteoracle.py, test_hostiso.py and test_rerun.py (its F-64 cases)."""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

from tests.unit.bugs import fakes
from swefuzz.bugs import replay as rg
from swefuzz.bugs.capture import make_wrapper
from swefuzz.bugs.failsite import failure_site, group_key, root_key

ROOT = Path(__file__).resolve().parents[3]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(dir=os.environ.get("TMPDIR")))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def tool(self, body, name="tool"):
        p = self.tmp / name
        p.write_text(f"#!{sys.executable}\n{body}")
        p.chmod(0o755)
        return str(p)

    def replay(self, binary, argv=(), timeout=30, env=None):
        with mock.patch.object(rg, "TMP", str(self.tmp)):
            return rg._run_one(({"rec": str(self.tmp / "rec"), "argv": list(argv), "stdin": None}, binary, [],
                                env or {}, timeout))


class DevFull(unittest.TestCase):
    """F-66: a replayed call that names /dev/full fails with ENOSPC by design; replay must not abort as on a full
    disk."""

    def test_a_call_that_writes_to_dev_full_is_its_result(self):
        r = {"rec": "x", "rc": 1, "err": "Error writing output: No space left on device", "argv": ["cms", "-out", "/dev/full"]}
        self.assertIsNone(rg.disk_error(r))
        rg.check_disk(r)                            # no SystemExit

    def test_other_calls_still_abort_on_a_full_disk(self):
        r = {"rec": "x", "rc": 1, "err": "llc: error: No space left on device", "argv": ["-o", "out.s", "in.ll"]}
        self.assertEqual(rg.disk_error(r), "No space left on device")
        with self.assertRaises(SystemExit):
            rg.check_disk(r)


class PrefOption(Base):
    """-o names an output file (llc, curl), which the replay points into its job dir, but tshark's -o is a
    preference `prefname:value`: kept, so the call still reads its input."""

    def test_a_preference_is_kept_and_an_output_file_is_moved(self):
        echo = self.tool("import sys\nprint(' '.join(sys.argv[1:]), file=sys.stderr)\nsys.exit(3)\n")
        r = self.replay(echo, ["-r", "in.pcap", "-o", "tls.keylog_file:keys.txt", "-o", "nameres.x:TRUE"])
        self.assertIn("-o tls.keylog_file:keys.txt -o nameres.x:TRUE", r["err"], r)
        r = self.replay(echo, ["in.ll", "-o", "/tmp/x/out.s"])
        self.assertIn("-o ", r["err"])
        self.assertNotIn("/tmp/x/out.s", r["err"], r)


class JobDir(Base):
    """F-65: each pytest temp path of an argument goes into the job's own dir, also inside a script."""

    def mkdtemp(self):
        return Path(tempfile.mkdtemp(dir=self.tmp))

    def test_a_path_inside_a_script(self):
        user = f"hostiso2-{uuid.uuid4().hex[:8]}"                 # no such dir in this /tmp
        f = f"/tmp/pytest-of-{user}/pytest-33/popen-gw8/test_roundtrip_via_file0/peg.jimage"
        script = f'\n(spit "{f}" (marshal p))\n(def q (unmarshal (slurp "{f}")))\n'
        td = str(self.mkdtemp())
        self.assertEqual(rg.in_job_dir(script, td), script.replace(f"/tmp/pytest-of-{user}/pytest-33/popen-gw8", td))
        self.assertTrue(os.path.isdir(f"{td}/test_roundtrip_via_file0"))
        self.assertEqual(os.listdir(td), ["test_roundtrip_via_file0"])          # nothing made from the script's rest
        sh = self.tool("import re, sys\nfor p in re.findall(r'\"(/[^\"]+)\"', sys.argv[2]):\n"
                       "    open(p, 'a').close(); open(p).read()\n")
        r = self.replay(sh, ["-e", script])
        self.assertEqual((r["rc"], r["sig"]), (0, ""), r["err"])
        self.assertFalse(os.path.exists(f"/tmp/pytest-of-{user}"))            # the host's /tmp untouched

    def test_argument_paths_as_before(self):
        pre = "/tmp/pytest-of-u/pytest-3/popen-gw1/"
        for x, want, made in (
                (f"{pre}test_v0/obj_dir", "TD/test_v0/obj_dir", ["test_v0"]),
                (f"--Mdir={pre}t0/o", "--Mdir=TD/t0/o", ["t0"]),
                (f"-Wl,{pre}t0/lib", "-Wl,TD/t0/lib", ["t0"]),
                ("/tmp/pytest-of-u/pytest-3/t1/s0/log.txt", "TD/t1/s0/log.txt", ["t1", "t1/s0"]),
                (f"a{pre}t0/x", f"a{pre}t0/x", []),
                ("/tmp/other/t0/x", "/tmp/other/t0/x", []), ("-e", "-e", [])):
            td = self.mkdtemp()
            self.assertEqual(rg.in_job_dir(x, str(td)).replace(str(td), "TD"), want, x)
            self.assertEqual(sorted(str(p.relative_to(td)) for p in td.rglob("*")), made, x)


IDLE = "import socket, time\n{listen}\n{before}\nwhile True:\n    {loop}\n"
TCP = 's = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen()'
UNIX = 's = socket.socket(socket.AF_UNIX); s.bind("srv.sock"); s.listen()'        # in the job's dir (its cwd)


class Server(Base):
    """call: an idle server is stopped with rc 0; nothing else that runs long is."""

    def setUp(self):
        super().setUp()
        p = mock.patch.object(rg, "SERVER_IDLE", 0.5)
        p.start()
        self.addCleanup(p.stop)

    def timed(self, body, timeout):
        t0 = time.monotonic()
        r = self.replay(self.tool(body), timeout=timeout)
        return r, time.monotonic() - t0

    def test_an_idle_server_is_not_a_hang(self):
        for listen in (TCP, UNIX):
            r, t = self.timed(IDLE.format(listen=listen, before="", loop="time.sleep(1)"), timeout=30)
            self.assertEqual((r["rc"], r["sig"], r["err"]), (0, "", ""), listen)
            self.assertIn("stopped as idle", r["server"])
            self.assertLess(t, 10, listen)

    def test_a_busy_server_still_times_out(self):
        r, t = self.timed(IDLE.format(listen=TCP, before="", loop="pass"), timeout=4)
        self.assertEqual((r["rc"], r["sig"]), ("timeout", "TIMEOUT"))
        self.assertNotIn("server", r)
        self.assertGreaterEqual(t, 4)

    def test_a_call_that_does_not_listen_still_times_out(self):
        r, _ = self.timed(IDLE.format(listen="", before="", loop="time.sleep(1)"), timeout=3)
        self.assertEqual((r["rc"], r["sig"]), ("timeout", "TIMEOUT"))
        self.assertNotIn("server", r)

    def test_a_crash_after_it_listened_counts(self):
        r, _ = self.timed(IDLE.format(listen=TCP, before="import os, signal; time.sleep(0.3); "
                                      "os.kill(os.getpid(), signal.SIGSEGV)", loop="pass"), timeout=30)
        self.assertEqual(r["rc"], -11)
        self.assertTrue(r["sig"].startswith("CRASH(rc=-11)"), r["sig"])

    def test_a_report_before_it_went_idle_counts(self):
        r, _ = self.timed(IDLE.format(listen=TCP, before="import sys; sys.stderr.write('srv.c:7:3: runtime error: "
                                      "signed integer overflow\\n'); sys.stderr.flush()", loop="time.sleep(1)"),
                          timeout=30)
        self.assertEqual((r["rc"], r["sig"]), ("ubsan", "UBSAN: signed integer overflow @ srv.c"))
        self.assertIn("server", r)

    def test_a_server_that_exits_keeps_its_status(self):
        r, _ = self.timed(TCP.join(("import socket, sys\n", "\nsys.exit('bind: Address already in use')\n")), 30)
        self.assertEqual((r["rc"], r["sig"]), (1, "DIAG(rc=1): bind: Address already in use"))
        self.assertNotIn("server", r)


class Symbolized(Base):
    """F-63: a CRASH signature reads its stack's function names, so the replay never turns symbolization off: the
    replayed binary gets the caller's env as given (no LLVM_DISABLE_SYMBOLIZATION, no symbolize=0 added), and a
    frame's function names the signature."""

    def test_the_replay_keeps_symbolization_and_the_frame_signs(self):
        body = ("import os, sys\n"
                "if os.environ.get('LLVM_DISABLE_SYMBOLIZATION') or 'symbolize=0' in os.environ.get('ASAN_OPTIONS', ''):\n"
                "    print('#0 0x55 in ?? ??:0', file=sys.stderr)\n"
                "else:\n"
                "    print('#0 0x55 in visitCall(int) /src/pass.cpp:12', file=sys.stderr)\n"
                "sys.stderr.flush(); os.kill(os.getpid(), 11)\n")
        r = self.replay(self.tool(body), env={"ASAN_OPTIONS": "detect_leaks=0"})
        self.assertEqual(r["sig"], "CRASH(rc=-11): visitCall(int) @ pass.cpp")


class Signatures(unittest.TestCase):
    """The signature and failure-site rules (F-64): pinned outputs of each kind, exit statuses that are no signal."""

    def test_signatures_pinned(self):
        for rc, err, sig in (
                (-6, "==1==ERROR: AddressSanitizer: heap-use-after-free on address 0x602000000010\n    #0 0x4f1 in "
                     "__asan_memcpy /x/asan_rtl.cpp:1\n    #1 0x55d in jv_free /src/jq/src/jv.c:1203:5\n",
                 "ASAN heap-use-after-free: jv_free @ jv.c"),
                (1, "/src/md4c/src/md4c.c:4511:20: runtime error: index 32 out of bounds for type 'char [32]'\n",
                 "UBSAN: index N out of bounds for type 'char [N]' @ md4c.c"),
                (-6, "llc: /src/llvm/lib/CodeGen/SelectionDAG/DAGCombiner.cpp:23961: SDValue visitX(SDNode *): "
                     "Assertion `N0.getValueType() == VT && \"bad\"' failed.\n",
                 'ASSERT: N0.getValueType() == VT && "bad" @ DAGCombiner.cpp'),
                (-6, "Assertion 'type.isInteger()' failed\n  in file /src/slang/source/ast/Expr.cpp, line 120\n",
                 "ASSERT: type.isInteger() @ Expr.cpp"),
                (-6, "Supposedly unreachable code was executed\n  in file /src/slang/source/ast/Stmt.cpp, line 88\n",
                 "UNREACHABLE @ Stmt.cpp"),
                (1, "ASSERTION VIOLATION\nFile: ../src/smt/theory_lra.cpp\nLine: 2001\nfalse\n",
                 "ASSERT: false @ theory_lra.cpp"),
                (-6, "Fatal failure within void cvc5::internal::proof::EoPrinter::print(std::ostream&) at "
                     "/o/src/proof/eo/eo_printer.cpp:872\nCheck failure\n", "FATAL: Check failure @ eo_printer.cpp"),
                (-6, "[bitwuzla] Internal error at /b/src/solver/bv/bv_solver.cpp:211\nunreachable\n",
                 "FATAL: unreachable @ bv_solver.cpp"),
                (1, "ERROR: Assert `cell->type == ID($add)' failed in passes/opt/opt_expr.cc:1402.\n",
                 "ASSERT: cell->type == ID($add) @ opt_expr.cc"),
                (1, "%Error: Internal Error: t.v:3:1: ../V3Width.cpp:5613: Unsupported: width of node\n",
                 "INTERNAL: Unsupported: width of node @ V3Width.cpp"),
                (1, "INTERNAL Error: Attempted to access index 3 within vector of size 3\n",
                 "INTERNAL: Attempted to access index N within vector of size N"),
                (-6, "terminate called after throwing an instance of 'std::out_of_range'\n  what():  vector::_M_range_check"
                     "\n", "UNCAUGHT std::out_of_range: vector::_M_range_check"),
                (-11, "#0 0x55 in foo::bar() /src/a.cc:3\n", "CRASH(rc=-11): foo::bar() @ a.cc"),
                (-6, "Internal errorerrors.cpp:2\nx\n", "CRASH(rc=-6): ?"),
                (-6, "Assertion failure../V3Ast.cpp:1\nx\n", "CRASH(rc=-6): ?"),
                (1, "%Error: Internal Error: abcV3Width.h:3: msg\n", "DIAG(rc=1): %Error: Internal Error: abcV3Width.h:N: msg")):
            self.assertEqual(rg.signature(rc, err), sig, err)

    def test_exit_status_is_no_signal(self):
        # the replay runs the binary directly, so a positive rc is its own exit status (git's die() 128, ffmpeg's
        # AVERROR 234): an error exit unless crash text says otherwise; a signal is a negative rc; a shell's $? keeps
        # 128+N as signal N for a crash signal only
        for rc, err, sig in (
                (128, "fatal: not a git repository (or any of the parent directories): .git\n",
                 "DIAG(rc=128): fatal: not a git repository (or any of the parent directories): .git"),
                (234, "Error opening input file abc.\nError opening input files: Invalid argument\n",
                 "DIAG(rc=234): Error opening input files: Invalid argument"),
                (254, "", "DIAG(rc=254): "),
                (-6, "LLVM ERROR: Cannot select: intrinsic %llvm.x86.aesni.aesenc\n", "CRASH(rc=-6): ?"),
                (-11, "", "CRASH(rc=-11): ?"),
                (134, "bash: line 1: 42 Aborted                 (core dumped) ./tool x\n", "CRASH(rc=134): ?")):
            self.assertEqual(rg.signature(rc, err), sig, (rc, err))
        self.assertEqual(rg.signature(134, "", shell=True), "CRASH(rc=-6): ?")
        self.assertEqual(rg.signature(139, "", "out\n", shell=True), "CRASH(rc=-11): ?")
        self.assertEqual(rg.signature(128, "fatal: x\n", shell=True), "DIAG(rc=128): fatal: x")
        self.assertEqual(rg.signature(234, "", "Conversion failed!\n", shell=True), "DIAG(rc=234): Conversion failed!")
        self.assertEqual(rg.signature(183, "Error opening input files: Invalid data found when processing input\n",
                                      shell=True),
                         "DIAG(rc=183): Error opening input files: Invalid data found when processing input")
        self.assertEqual(rg.signature(129, "usage: git pack\n", shell=True), "DIAG(rc=129): usage: git pack")

    def test_diag_keeps_stderrs_line(self):
        err = "Parse error near line 3: out of memory (7)\n"
        self.assertEqual(rg.signature(1, err, "\n96905\n"), "DIAG(rc=1): Parse error near line N: out of memory (N)")
        self.assertEqual(rg.signature(1, "", "Error: no such file\n"), "DIAG(rc=1): Error: no such file")
        self.assertEqual(rg.signature(1, err, "t.c:9: f: Assertion `n > 0' failed.\n"), "ASSERT: n > N @ t.c")

    def test_long_output_is_fast(self):
        t0 = time.monotonic()
        self.assertEqual(rg.signature(1, "a" * (64 << 10) + ".cc:3"), "DIAG(rc=1): " + "a" * 120)
        for rc, tok in ((134, "12:30: "), (134, "x.h:1: "), (134, "Internal error within "),
                        (1, "Internal error "), (1, "%Error: Internal Error: "), (1, "V3")):
            err = ("%Error: Internal Error: " if tok == "V3" else "") + tok * ((128 << 10) // len(tok))
            rg.signature(rc, err)
            failure_site(err + "\nfoo.c:3: void f(): Assertion `x' failed\n")
        self.assertLess(time.monotonic() - t0, 10)


class Sites(unittest.TestCase):
    """failsite.py: the failure site and root key a replay row and pretriage's generic_site read."""

    def test_ubsan_before_fatal(self):
        err = ("/o/src/prop/proof_cnf_stream.cpp:38:7: runtime error: load of value 190, which is not a valid value "
               "for type 'bool'\nFatal failure within void cvc5::internal::proof::EoPrinter::print(std::ostream&) "
               "at /o/src/proof/eo/eo_printer.cpp:872\nCheck failure\n\n d_pletMap.empty()\n")
        site = failure_site(err)
        self.assertEqual(site, {"kind": "fatal", "fn": "EoPrinter::print", "path": "/o/src/proof/eo/eo_printer.cpp",
                                "line": 872, "msg": "d_pletMap.empty()"})
        self.assertEqual(root_key(site), "fn:EoPrinter::print @ eo_printer.cpp")

    def test_invalid_output_message(self):
        out = ("[wasm-validator error in module] i64 != i32: segment offset must match memory index type, on \n"
               "(global.get $g)\nFatal: Last pass (memory64-lowering) broke validation. Run with BINARYEN_PASS_DEBUG=2\n")
        self.assertEqual(failure_site(out)["msg"], "Last pass (memory64-lowering) broke validation: "
                                                   "i64 != i32: segment offset must match memory index type")
        self.assertEqual(failure_site(out.split("\n", 2)[2])["msg"], "Last pass (memory64-lowering) broke validation")

    def test_gcc_ice_is_a_hard_failure(self):
        a = failure_site("t.c:3:1: internal compiler error: in vect_get_vec_defs, at tree-vect-stmts.cc:1234\n")
        self.assertEqual(a, {"kind": "ice", "msg": "in vect_get_vec_defs, at tree-vect-stmts.cc:1234",
                             "fn": "vect_get_vec_defs", "path": "tree-vect-stmts.cc", "line": 1234})
        b = failure_site("during RTL pass: expand\nt.c:2:1: internal compiler error: Segmentation fault\n"
                         "0x1 crash_signal\n\t../../gcc/toplev.cc:322\n"
                         "0x2 expand_expr_real_1(tree_node*)\n\t../../gcc/expr.cc:11000\n")
        self.assertEqual((b["fn"], b["msg"]), ("expand_expr_real_1", "Segmentation fault (during RTL pass: expand)"))
        out = ("r.c: In function 'f':\nr.c:4:6: error: incorrect type of vector 'constructor' elements\n"
               "during GIMPLE pass: vect\nr.c:4:6: internal compiler error: verify_gimple failed\n"
               "0x285bf1b internal_error(char const*, ...)\n\t../../gcc/diagnostic-global-context.cc:787\n"
               "0x1283cce verify_gimple_in_cfg(function*, bool, bool)\n\t../../gcc/tree-cfg.cc:5642\n")
        self.assertEqual(failure_site(out), {"kind": "ice", "msg": "verify_gimple failed: incorrect type of vector "
                                                                   "'constructor' elements (during GIMPLE pass: vect)"})

    def test_a_leak_is_a_site_after_every_other_event(self):
        sq = failure_site("Parse error near line 2: too many RIGHT JOINs\nMemory leaked: 216 bytes\n")
        self.assertEqual(sq, {"kind": "leak", "msg": "Memory leaked: 216 bytes"})
        ls = failure_site("\n=================================================================\n==534==ERROR: "
                          "LeakSanitizer: detected memory leaks\n\nDirect leak of 80 byte(s) in 1 object(s) "
                          "allocated from:\n    #6 0x5 in exprDup /s/src/expr.c:1666\n")
        self.assertEqual(ls, {"kind": "leak", "msg": "LeakSanitizer: detected memory leaks"})
        self.assertEqual((root_key(sq), root_key(ls), group_key("089", sq)), ("", "", "cid:089"))
        for first in ("t.c:9: f: Assertion `n > 0' failed.\n", "/s/a.c:3:1: runtime error: signed integer overflow\n"):
            self.assertEqual(failure_site(first + "Memory leaked: 8 bytes\n"), failure_site(first))
        self.assertIsNone(failure_site("printf('Memory leaked: 8 bytes')\n").get("kind"))

    def test_anonymous_namespace_key(self):
        def key(fn):
            return root_key(failure_site(
                "==1==ERROR: AddressSanitizer: heap-use-after-free on address 0x1\n"
                f"    #0 0x5 in (anonymous namespace)::{fn}(llvm::LiveInterval const&) /o/lib/CodeGen/RA.cpp:10:3\n"))
        self.assertEqual((key("RAGreedy::tryEvict"), key("RAGreedy::trySplit")),
                         ("fn:RAGreedy::tryEvict @ RA.cpp", "fn:RAGreedy::trySplit @ RA.cpp"))

    def test_key_without_fn(self):
        def key(path, msg, kind="ubsan"):
            return root_key({"kind": kind, "msg": msg, **({"path": path, "line": 9} if path else {})})
        bool_load = "load of value {}, which is not a valid value for type 'bool'"
        self.assertEqual(key("/t/src/theory/arith/a.cpp", bool_load.format(190)), key("/u/a.cpp", bool_load.format(2)))
        self.assertNotEqual(key("/t/src/theory/arith/a.cpp", bool_load.format(190)),
                            key("/t/src/proof/b.cpp", bool_load.format(2)))
        self.assertEqual(key(None, "Last pass (memory64-lowering) broke validation: i64 != i32: x", "invalid output"),
                         "msg:invalid output: last pass (memory64-lowering) broke validation: i64 != i32: x")


REPORT = ("==4242==ERROR: AddressSanitizer: heap-buffer-overflow on address 0x602000000011 at pc 0x4005d6 bp 0x1 sp 0x2\n"
          "READ of size 1 at 0x602000000011 thread T0\n"
          "    #0 0x4005d6 in parse_header lib/http.c:123:5\n"
          "    #1 0x4006a1 in main src/tool_main.c:20:3\n"
          "SUMMARY: AddressSanitizer: heap-buffer-overflow lib/http.c:123:5 in parse_header\n")

# the CLI: its first argument says what it does; the ASan report goes to ASAN_OPTIONS' log_path when one is set
FAKE = """#!%(py)s
import os, re, signal, sys, time
REPORT = %(report)r
def report():
    m = re.search(r"log_path='([^']*)'", os.environ.get("ASAN_OPTIONS", ""))
    if m:
        open("%%s.%%d" %% (m.group(1), os.getpid()), "w").write(REPORT)
    else:
        sys.stderr.write(REPORT)
a = sys.argv[1:]
m = a[0] if a else ""
if m == "asan":
    print("before the report", file=sys.stderr); report(); sys.exit(1)
if m == "segv":
    print("about to crash", file=sys.stderr); sys.stderr.flush(); os.kill(os.getpid(), signal.SIGSEGV)
if m == "big":
    sys.stderr.write("x" * (3 << 20)); sys.stderr.write("THE END\\n"); sys.exit(2)
if m == "cat":
    sys.stdout.write(sys.stdin.read()); sys.exit(0)
if m == "serve":
    print("ready", flush=True)
    while True: time.sleep(1)
if m == "args":
    print(" ".join(a), file=sys.stderr); sys.exit(0)
sys.exit(int(m) if m.isdigit() else 0)
"""


def script(p: Path, text: str) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    p.chmod(0o755)
    return p


class InSuite(unittest.TestCase):
    """Shared by the in-suite tests here and in test_capture.py: a fake CLI, a corpus, a call through a wrapper."""

    def setUp(self):
        self.t = Path(tempfile.mkdtemp(dir=os.environ.get("TMPDIR")))
        self.addCleanup(shutil.rmtree, self.t, True)
        self.fake = script(self.t / "bin" / "tool", FAKE % {"py": sys.executable, "report": REPORT})
        self.corpus = self.t / "corpus"
        self.corpus.mkdir()

    def wrapper(self, real: Path, out: Path, *, env=(), extra=(), extra_at="end", in_suite=True) -> Path:
        return make_wrapper("tool", real, out, in_suite=in_suite, env=env, extra=extra, extra_at=extra_at)

    def call(self, w: Path, *args: str, test: str = "t.py::test_a (call)", corpus: Path | None = None,
             stdin: bytes = b"") -> subprocess.CompletedProcess:
        return subprocess.run([str(w), *args], input=stdin, capture_output=True, timeout=60,
                              env=fakes.child_env({"SWEFUZZ_CORPUS": str(corpus or self.corpus), "PYTEST_CURRENT_TEST": test}))

    def recs(self, corpus: Path | None = None) -> list[Path]:
        return sorted((p for p in (corpus or self.corpus).iterdir() if p.is_dir()),
                      key=lambda p: (json.loads((p / "call.json").read_text())["test"],
                                     json.loads((p / "call.json").read_text())["call"]))


class Records(InSuite):
    """F-71: in-suite records read as run's rows (records), the release twin paired by test and call (base --pair)."""

    def capture(self, corpus, real, env=()):
        w = self.wrapper(real, corpus.parent / f"w-{corpus.name}", env=env)
        corpus.mkdir(exist_ok=True)
        for m in ("asan", "0", "segv", "3"):
            self.call(w, m, corpus=corpus)
        return corpus

    def rg(self, *args) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-m", "swefuzz.bugs.replay", *args], capture_output=True, text=True,
                              cwd=ROOT, env=fakes.child_env())

    def rows(self, f: Path) -> dict:
        return {Path(r["rec"]).name: r for r in map(json.loads, f.read_text().splitlines())}

    def test_rows_have_runs_keys_and_signature(self):
        san = "ASAN_OPTIONS=detect_leaks=0:log_path=/nowhere/asan"         # each moved: the record's, run's own
        c = self.capture(self.t / "corpus-o", self.fake, env=[san])
        R, run = self.t / "records.jsonl", self.t / "run.jsonl"
        p = self.rg("records", "--out", str(R), str(c))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("done 4 fails=3", p.stdout)
        # run on the same records with the same binary and env: the rows records gives, as run's
        p = self.rg("run", "--jobs", "2", "--bin", str(self.fake), "--env", san, "--out", str(run), str(c))
        self.assertEqual(p.returncode, 0, p.stderr)
        got, want = self.rows(R), self.rows(run)
        self.assertEqual(sorted(got), sorted(want))
        for k, r in got.items():
            self.assertEqual(sorted(r), sorted(want[k]), k)
            self.assertEqual({x: r.get(x) for x in ("rc", "sig", "site", "key", "argv", "test")},
                             {x: want[k].get(x) for x in ("rc", "sig", "site", "key", "argv", "test")}, k)
        asan = next(r for r in got.values() if r["argv"][0] == "asan")
        rec = Path(asan["rec"])
        self.assertEqual((rec / "err").read_text(), "before the report\n")       # the report: in the logs
        self.assertEqual(asan["sig"], rg.signature(1, "before the report\n" + rg.sanitizer_text(str(rec / "san"))))
        self.assertIn("heap-buffer-overflow", asan["sig"])
        self.assertEqual(asan["site"], {"kind": "asan", "msg": "heap-buffer-overflow"})
        p = self.rg("report", "--in", str(R))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("heap-buffer-overflow", p.stdout)

    def test_base_pairs_by_test_and_call_index(self):
        c = self.capture(self.t / "corpus-o", self.fake, env=["ASAN_OPTIONS=detect_leaks=0"])
        rel = script(self.t / "relbin" / "tool", "#!/bin/sh\nexit 0\n")
        rc = self.t / "corpus-r"
        rc.mkdir()
        w = self.wrapper(rel, self.t / "w-rel")
        self.call(w, "asan", corpus=rc)
        self.call(w, "segv", test="t.py::test_other (call)", corpus=rc)
        R = self.t / "records.jsonl"
        self.assertEqual(self.rg("records", "--out", str(R), str(c)).returncode, 0)
        p = self.rg("base", "--in", str(R), "--pair", str(rc))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("release baseline for 2 failures written (1 paired, 1 unpaired)", p.stdout)
        by = {r["argv"][0]: r for r in self.rows(R).values()}
        self.assertEqual((by["asan"]["rc_rel"], by["asan"]["sig_rel"]), (0, ""))
        self.assertNotIn("rc_rel", by["segv"])                 # an argv alike in another test is no pair
        self.assertEqual(by["segv"]["rel_unpaired"], "no release record of t.py::test_a (call) call 2")
        for m in ("0", "3"):
            self.assertFalse({"rc_rel", "rel_unpaired"} & set(by[m]), m)

    def test_a_signal_the_test_sent_is_no_failure(self):
        w = self.wrapper(self.fake, self.t / "w")
        p = subprocess.Popen([str(w), "serve"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, env=fakes.child_env({"SWEFUZZ_CORPUS": str(self.corpus),
                                                                          "PYTEST_CURRENT_TEST": "t.py::test_s (call)"}))
        self.assertEqual(p.stdout.readline(), b"ready\n")
        p.terminate()
        self.assertEqual(p.wait(timeout=30), -signal.SIGTERM)
        p.stdout.close(), p.stderr.close()
        [rec] = self.recs()
        row, why = rg.record_row(str(rec))
        self.assertEqual((row["rc"], row["sig"]), (0, ""), why)
        self.assertIn("SIGTERM passed on", row["server"])


class Contained(unittest.TestCase):
    """F-65: Replay runs `run` and `base --bin` in a target container (Sandbox.target): writable the record dirs and
    the results file's dir, read-only the package, the binary's dir and the interpreter; records, pair and report run
    here. The fake sandbox runs the command here, so the rows are real."""

    def setUp(self):
        self.t = Path(tempfile.mkdtemp(dir=os.environ.get("TMPDIR")))
        self.addCleanup(shutil.rmtree, self.t, True)
        self.bin = script(self.t / "bin" / "tool", f"#!{sys.executable}\nimport os, sys\n"
                          "if 'bad' in sys.argv: print(\"t.c:3: f: Assertion `x' failed.\", file=sys.stderr); os.abort()\n")
        self.rel = script(self.t / "rel" / "tool", "#!/bin/sh\nexit 0\n")
        for d, args in (("s1", ["ok"]), ("s1", ["bad"]), ("s2", ["bad"])):
            rec = self.t / "corpus" / d / uuid.uuid4().hex
            rec.mkdir(parents=True)
            (rec / "argv.json").write_text(json.dumps({"argv": args, "inputs": [], "cwd": "/", "test": f"{d}::t"}))

    def test_run_base_and_report(self):
        sb = fakes.FakeSandbox()
        r = rg.Replay(self.t / "replay", sandbox=sb, jobs=2, python=sys.executable)
        dirs = sorted((self.t / "corpus").iterdir())
        r.run(dirs, self.bin, env=["ASAN_OPTIONS=detect_leaks=0"])
        r.base(self.rel)
        report = Path(r.report()).read_text()
        self.assertTrue(report.startswith("2 runs, 1 failures, 1 signatures\n"), report)   # two records, one key
        self.assertIn("ASSERT: x @ t.c", report)
        self.assertIn("release: {'ok': 1}", report)
        self.assertEqual([c["cmd"][3] for c in sb.calls], ["run", "base"])
        run, base = sb.calls
        # the container gets the interpreter's real path (a symlinked toolchain dir is not mounted under its link)
        self.assertEqual(run["cmd"][:3], [os.path.realpath(sys.executable), "-m", "swefuzz.bugs.replay"])
        self.assertIn(os.path.dirname(os.path.dirname(os.path.realpath(sys.executable))), run["ro"])
        self.assertEqual(set(run["rw"]), {*map(str, dirs), str(self.t / "replay")})
        self.assertIn(str(self.bin.parent), run["ro"])
        self.assertIn(rg.PACKAGE_ROOT, run["ro"])
        self.assertEqual((run["cpus"], run["vars"]["PYTHONPATH"]), (2, rg.PACKAGE_ROOT))
        self.assertIn("--env=ASAN_OPTIONS=detect_leaks=0", run["cmd"])
        rec = json.loads((self.t / "replay" / "results.jsonl").read_text().splitlines()[0])
        bad = [json.loads(x) for x in (self.t / "replay" / "results.jsonl").read_text().splitlines()
               if json.loads(x)["rc"]]
        self.assertEqual(set(base["rw"]), {str(Path(bad[0]["rec"]).parent), str(self.t / "replay")})
        self.assertEqual(rec["key_v"], rg.KEY_V)

    def test_a_failing_step_raises(self):
        r = rg.Replay(self.t / "replay", sandbox=fakes.FakeSandbox(), jobs=1)
        (self.t / "empty").mkdir()
        with self.assertRaises(RuntimeError):
            r.run([self.t / "empty"], self.bin)                 # NO RESULT: nothing replayed


if __name__ == "__main__":
    unittest.main()
