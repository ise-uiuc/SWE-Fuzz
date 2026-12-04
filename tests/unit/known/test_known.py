"""swefuzz/known.py: an Unknown is never a fact, read never makes a failed read Known, absent= is a declared file's
absence only. One test per guarantee (Guarantees; LAZY: each lazy form at each place a Known is made), the basics the
callers lean on, and the protocol table: every special method the language gives a value raises on a Known, an Unknown
and a Known that would hold one, derived from dir(), not listed by hand.

    python3.12 -m unittest tests.unit.known.test_known
"""
import collections.abc
import contextlib
import csv
import dataclasses
import gzip
import http.client
import io
import json
import math
import operator
import os
import pickle
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path


from swefuzz import known
from swefuzz.known import Held, Known, Unknown, need, read, same, show

U = Unknown("s", "o", "ValueError: no")


def raise_(e):
    raise e


def bad_json():
    return read("inner", "x", json.loads, "{")


def git_rev(d):
    return subprocess.check_output([os.path.join(d, "git"), "rev-parse", "HEAD"])


def run(coro):
    """Drive a coroutine to its first await: `async with x` and `async for` call x's method there."""
    try:
        coro.send(None)
    finally:
        coro.close()


async def _await(x):
    await x


async def _async_with(x):
    async with x:
        pass


async def _async_for(x):
    async for _ in x:
        pass


def _with(x):
    with x:
        pass


def _unpack(x):
    a, b = x
    return a, b


def rows(p):
    with p.open() as f:
        for line in f:
            yield json.loads(line)


def inner_rows():
    yield bad_json().get()


async def _one():
    return 1


# Each lazy form, at each place a Known is made (fn's answer, absent='s, a Known made by hand, a part of a container)
# -> what read gives (an Unknown: its site or the start of its why) in a directory d with a file "x" holding b"\xff\n"
# and "j" holding "{": read evaluates the lazy value inside its try, so a failure is an Unknown, not a raise later
LAZY = {
    "Path.iterdir of a missing directory": (lambda d: read("ls", d, Path.iterdir, d / "none"), "FileNotFoundError"),
    "Path.iterdir, the declared absence": (lambda d: read("ls", d, Path.iterdir, d / "none", absent=(d / "none", [])),
                                           []),
    "Path.glob: a list": (lambda d: read("g", d, Path.glob, d, "j"), ["j"]),
    "a generator reader, its file missing": (lambda d: read("r", d, rows, d / "none"), "FileNotFoundError"),
    "a generator reader, a line not JSON": (lambda d: read("r", d, rows, d / "j"), "JSONDecodeError"),
    "a generator of an inner read: its Unknown": (lambda d: read("r", d, inner_rows), "inner"),
    "map": (lambda d: read("m", d, map, json.loads, ["1", "{"]), "JSONDecodeError"),
    "filter": (lambda d: read("f", d, filter, json.loads, ["{"]), "JSONDecodeError"),
    "zip": (lambda d: read("z", d, zip, rows(d / "none"), [1]), "FileNotFoundError"),
    "a file object, not text": (lambda d: read("o", d, open, d / "x"), "UnicodeDecodeError"),
    "a Known made by hand": (lambda d: Known(map(int, "12")), [1, 2]),
    "a lazy part of a tuple": (lambda d: read("t", d, lambda: (Path(d, "none").iterdir(), 1)), "TypeError"),
    "a lazy part of a dict": (lambda d: read("t", d, lambda: {"a": map(int, "1")}), "TypeError"),
    "a coroutine": (lambda d: read("c", d, _one), "TypeError"),
}


# each special method of known.PROTOCOL -> a use of the language that calls it; on a Known it raises TypeError("use
# .get()"), on an Unknown its Held, and a Known that would hold an Unknown raises its Held when it is made. A method no
# syntax reaches first (another raises before it: __exit__ after __enter__) is called as itself.
PROTOCOL = {
    "__abs__": abs, "__add__": lambda x: x + 1, "__radd__": lambda x: 1 + x, "__iadd__": lambda x: operator.iadd(x, 1),
    "__sub__": lambda x: x - 1, "__rsub__": lambda x: 1 - x, "__isub__": lambda x: operator.isub(x, 1),
    "__mul__": lambda x: x * 2, "__rmul__": lambda x: 2 * x, "__imul__": lambda x: operator.imul(x, 2),
    "__truediv__": lambda x: x / 1, "__rtruediv__": lambda x: 1 / x, "__itruediv__": lambda x: operator.itruediv(x, 1),
    "__floordiv__": lambda x: x // 1, "__rfloordiv__": lambda x: 1 // x,
    "__ifloordiv__": lambda x: operator.ifloordiv(x, 1),
    "__mod__": lambda x: x % 1, "__rmod__": lambda x: 1 % x, "__imod__": lambda x: operator.imod(x, 1),
    "__divmod__": lambda x: divmod(x, 1), "__rdivmod__": lambda x: divmod(1, x),
    "__pow__": lambda x: x ** 2, "__rpow__": lambda x: 2 ** x, "__ipow__": lambda x: operator.ipow(x, 2),
    "__matmul__": lambda x: x @ 1, "__rmatmul__": lambda x: 1 @ x, "__imatmul__": lambda x: operator.imatmul(x, 1),
    "__lshift__": lambda x: x << 1, "__rlshift__": lambda x: 1 << x, "__ilshift__": lambda x: operator.ilshift(x, 1),
    "__rshift__": lambda x: x >> 1, "__rrshift__": lambda x: 1 >> x, "__irshift__": lambda x: operator.irshift(x, 1),
    "__and__": lambda x: x & 1, "__rand__": lambda x: 1 & x, "__iand__": lambda x: operator.iand(x, 1),
    "__or__": lambda x: x | 1, "__ror__": lambda x: 1 | x, "__ior__": lambda x: operator.ior(x, 1),
    "__xor__": lambda x: x ^ 1, "__rxor__": lambda x: 1 ^ x, "__ixor__": lambda x: operator.ixor(x, 1),
    "__neg__": lambda x: -x, "__pos__": lambda x: +x, "__invert__": lambda x: ~x,
    "__round__": round, "__trunc__": math.trunc, "__floor__": math.floor, "__ceil__": math.ceil,
    "__int__": int, "__float__": float, "__complex__": complex, "__index__": lambda x: [1, 2][x],
    "__bytes__": bytes, "__bool__": lambda x: 1 if x else 0, "__str__": str, "__format__": lambda x: f"{x:>3}",
    "__fspath__": os.fspath, "__hash__": lambda x: {x},
    "__eq__": lambda x: x == "current", "__ne__": lambda x: x != "FIXED", "__lt__": lambda x: x < 1,
    "__le__": lambda x: x <= 1, "__gt__": lambda x: x > 1, "__ge__": lambda x: x >= 1,
    "__len__": len, "__iter__": _unpack, "__next__": next, "__reversed__": reversed,
    "__contains__": lambda x: "a" in x, "__getitem__": lambda x: x["a"],
    "__setitem__": lambda x: operator.setitem(x, "a", 1), "__delitem__": lambda x: operator.delitem(x, "a"),
    "__length_hint__": lambda x: x.__length_hint__(), "__alloc__": lambda x: x.__alloc__(),
    "__call__": lambda x: x(), "__enter__": _with, "__exit__": lambda x: x.__exit__(None, None, None),
    "__aenter__": lambda x: run(_async_with(x)), "__aexit__": lambda x: run(x.__aexit__(None, None, None)),
    "__aiter__": lambda x: run(_async_for(x)), "__anext__": anext,
    "__await__": lambda x: run(_await(x)),
    "__buffer__": memoryview, "__release_buffer__": lambda x: x.__release_buffer__(memoryview(b"")),     # 3.12+
}
SHAPES = {"Known": lambda: Known(1), "Unknown": lambda: U, "Known holding an Unknown": lambda: Known((1, [U]))}


def dunders(t):
    return {d for d in dir(t) if d[:2] == d[-2:] == "__" and len(d) > 4}


@dataclasses.dataclass(frozen=True, eq=False)
class _Plain:
    value: object


class Protocol(unittest.TestCase):
    def test_protocol_closed(self):
        # The dunders of the language's value types, its ABCs and a dataclass, as
        # this Python gives them: each is a row (it raises) or ALLOWED with its why; a name Python adds fails here
        lang = set().union(*map(dunders, (
            object, _Plain, bool, int, float, complex, str, bytes, bytearray, list, tuple, dict, set, frozenset,
            memoryview, os.PathLike, contextlib.AbstractContextManager, contextlib.AbstractAsyncContextManager,
            *(getattr(collections.abc, n) for n in collections.abc.__all__))))
        own = dunders(Known) | dunders(Unknown)
        self.assertEqual(lang - set(PROTOCOL) - set(known.ALLOWED), set(), "a special method with no row")
        self.assertEqual(own - known.PROTOCOL - set(known.ALLOWED), set(), "Known/Unknown define one of neither")
        self.assertEqual(known.PROTOCOL - set(PROTOCOL), set(), "an installed raiser with no row")
        self.assertEqual(known.PROTOCOL & set(known.ALLOWED), set())
        self.assertLessEqual(set(known.EXTRA), set(PROTOCOL))
        for name, why in known.ALLOWED.items():
            self.assertTrue(isinstance(why, str) and why.strip(), name)

    def test_protocol_raises(self):
        # every row on each shape: a Known TypeError("use .get()"), an Unknown its own Held, a Known with an Unknown
        # inside never made
        for name in sorted(known.PROTOCOL):
            use = PROTOCOL[name]
            for shape, make in SHAPES.items():
                with self.subTest(name=name, shape=shape):
                    if shape == "Known":
                        with self.assertRaisesRegex(TypeError, r"use \.get\(\)"):
                            use(make())
                    else:
                        with self.assertRaises(Held) as e:
                            use(make())
                        self.assertIs(e.exception.unknown, U)

    def test_limit_identity_in_containers(self):
        # a stated limit: a container tests identity before ==, so one and the same Unknown
        # is "in" a list that holds it with no method called; two reads are two objects, which raise
        self.assertTrue([U] == [U])
        self.assertTrue(U in [U])
        with self.assertRaises(Held):
            [U] == [Unknown("s", "o", "ValueError: no")]


class Basics(unittest.TestCase):
    def test_get(self):
        self.assertEqual(read("s", "o", int, "3").get(), 3)
        with self.assertRaises(Held) as e:
            U.get()
        self.assertIs(e.exception.unknown, U)
        self.assertEqual(U.line(), "unknown: s of o not read (ValueError: no); held until it reads")

    def test_absent_not_declared_is_unknown(self):
        with tempfile.TemporaryDirectory() as d:
            r = read("s", "o", Path.read_text, Path(d, "none"))
        self.assertIsInstance(r, Unknown)
        self.assertTrue(r.why.startswith("FileNotFoundError"))

    def test_other_oserror_with_absent_is_unknown(self):
        with tempfile.TemporaryDirectory() as d:
            r = read("s", "o", Path.read_text, Path(d), absent=(Path(d), ""))       # IsADirectoryError
        self.assertIsInstance(r, Unknown)

    def test_held_inside_is_its_own_unknown(self):
        self.assertEqual(read("outer", "x", lambda: bad_json().get()).site, "inner")

    def test_need(self):
        self.assertEqual(need({"a": 0}, "a"), {"a": 0})
        for bad in ({}, {"a": None}, "a"):
            with self.assertRaises(KeyError):
                need(bad, "a")

    def test_same_show(self):
        self.assertTrue(same(Known({"a": 1}), Known({"a": 1})))
        self.assertFalse(same(Known(1), Known(2)))
        self.assertFalse(same(Known(1), U))
        with self.assertRaises(TypeError):
            same(Known(1), 1)
        self.assertEqual(show(Known(2.25), ".1f"), "2.2")
        self.assertEqual(show(3), "3")
        self.assertEqual(show(U), "unknown (ValueError: no)")


class Guarantees(unittest.TestCase):
    def test_returned_unknown_is_not_known(self):
        # read never wraps a reader's returned Unknown in Known
        r = read("outer", "x", bad_json)
        self.assertIsInstance(r, Unknown)
        self.assertEqual(r.site, "inner")
        self.assertTrue(same(read("outer", "x", lambda: Known(3)), Known(3)))
        with self.assertRaises(Held):
            Known(U)

    def test_absent_is_the_declared_file_only(self):
        # absent= makes only the declared file's FileNotFoundError Known(absent), not any inside fn
        with tempfile.TemporaryDirectory() as d:
            a, b = Path(d, "a.json"), Path(d, "b.json")
            self.assertIsInstance(read("pushed", "r", subprocess.check_output, [os.path.join(d, "git"), "rev-parse"],
                                       absent=(a, None)), Unknown)       # a missing executable is no absence

            def both(p):
                return json.loads(Path(json.loads(p.read_text())["next"]).read_text())
            self.assertTrue(same(read("a", "r", both, a, absent=(a, {})), Known({})))
            a.write_text(json.dumps({"next": str(b)}))
            self.assertIsInstance(read("a", "r", both, a, absent=(a, {})), Unknown)     # b, not declared
            self.assertIsInstance(read("a", "r", both, a, absent=(str(a), {})), Unknown)
            a.unlink()
            self.assertTrue(same(read("a", "r", both, a, absent=(str(a), {})), Known({})))     # a str path the same
            for undeclared in ({}, None, (1, 2), (Known(str(a)), {})):
                with self.assertRaises(TypeError):
                    read("a", "r", both, a, absent=undeclared)
            # the declared file's own path did not read: the answer is that Unknown, not a fact of absence
            self.assertIs(read("a", "r", both, a, absent=(U, {})), U)

    def test_unknown_is_no_value(self):
        # == and hash do not answer for an Unknown; show() gives its line, not its repr
        for use in (lambda: U == "current", lambda: U != "FIXED", lambda: U in ("current", "aged"),
                    lambda: U in {"a"}, lambda: "current" == U, lambda: Known(1) == U):
            with self.assertRaises(Held):
                use()
        self.assertEqual(show(U), "unknown (ValueError: no)")
        self.assertTrue(same(U, Unknown("s", "o", "ValueError: no")))
        self.assertFalse(same(U, Unknown("s", "o", "other")))

    def test_known_has_no_truth_value(self):
        # a Known has no truth value, Known(False) included
        for v in (False, 0, None, True):
            with self.assertRaises(TypeError):
                bool(Known(v))

    def test_truth_test_inside_read_names_inner(self):
        # a truth test of an Unknown inside read gives that Unknown, under the inner site
        self.assertEqual(read("outer", "x", lambda: bool(bad_json())).site, "inner")
        with self.assertRaises(Held):
            bool(U)

    def test_errors_one_class(self):
        # errors= takes one exception class
        r = read("s", "o", raise_, subprocess.CalledProcessError(3, "git"), errors=subprocess.CalledProcessError)
        self.assertIsInstance(r, Unknown)
        self.assertTrue(r.why.startswith("CalledProcessError"))

    def test_errors_of_gzip_http_subprocess(self):
        # these errors are Unknowns, not a traceback
        data = gzip.compress(b"x" * 10000)
        sleep = [sys.executable, "-c", "import time; time.sleep(5)"]
        for why, r in (("EOFError", read("s", "o", gzip.decompress, data[:-12])),
                       ("error", read("s", "o", gzip.decompress, data[:12] + b"\xff" * 40)),        # zlib.error
                       ("IncompleteRead", read("s", "o", raise_, http.client.IncompleteRead(b""))),
                       ("TimeoutExpired", read("s", "o", lambda: subprocess.run(sleep, timeout=0.1))),
                       ("CalledProcessError", read("s", "o", raise_, subprocess.CalledProcessError(3, "git")))):
            self.assertIsInstance(r, Unknown, why)
            self.assertTrue(r.why.startswith(why), r.why)

    def test_errors_of_archives_and_parsers(self):
        # these errors are Unknowns too, not a traceback
        for why, r in (("BadZipFile", read("s", "o", zipfile.ZipFile, io.BytesIO(b"not a zip"))),
                       ("ReadError", read("s", "o", lambda: tarfile.open(fileobj=io.BytesIO(b"not a tar")))),
                       ("UnpicklingError", read("s", "o", pickle.loads, b"\x80\x04garbage.")),
                       ("Error", read("s", "o", lambda: list(csv.reader(['"a'], strict=True)))),
                       ("error", read("s", "o", struct.unpack, ">I", b"\x00")),
                       ("StopIteration", read("s", "o", next, iter(())))):
            self.assertIsInstance(r, Unknown, why)
            self.assertTrue(r.why.startswith(why), r.why)

    def test_lazy_answer_is_read_in_the_try(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            (d / "x").write_bytes(b"\xff\n")
            (d / "j").write_text("{")
            for form, (make, want) in LAZY.items():
                with self.subTest(form=form), warnings.catch_warnings():
                    warnings.simplefilter("ignore", RuntimeWarning)         # the coroutine refused, never awaited
                    r = make(d)
                    if isinstance(want, str):
                        self.assertIsInstance(r, Unknown)
                        self.assertTrue(r.site == want or r.why.startswith(want), r)
                    else:
                        self.assertIsInstance(r, Known)
                        self.assertIsInstance(r.get(), list)
                        self.assertEqual([x.name if isinstance(x, Path) else x for x in r.get()], want)
            with self.assertRaises(FileNotFoundError):                      # by hand, outside read: it raises there
                Known(Path(t, "none").iterdir())
            f = open(d / "j")
            self.assertTrue(same(read("o", d, lambda: f), Known(["{"])))
            self.assertTrue(f.closed)                                       # read, done with: closed
        # a Known inside the value is no lazy part, though a Known is an Iterator to isinstance
        self.assertIsInstance(read("k", "o", lambda: (Known(1), 2)), Known)

    def test_held_pickles(self):
        # Held pickles, so a pool worker's Held reaches the parent as itself
        h = pickle.loads(pickle.dumps(Held(U)))
        self.assertIsInstance(h, Held)
        self.assertTrue(same(h.unknown, U))
        self.assertEqual(str(h), U.line())
        self.assertTrue(same(pickle.loads(pickle.dumps(Known([1]))), Known([1])))

    def test_two_failed_reads_are_no_fact(self):
        # Unknown == Unknown is no comparison: two failed reads are neither "unchanged" nor "stale"
        with tempfile.TemporaryDirectory() as d:
            before, after = read("head", "repo", git_rev, d), read("head", "repo", git_rev, d)
            stored, current = read("stored", "m", git_rev, d), read("current", "m", git_rev, d)
        for use in (lambda: before == after, lambda: before != after, lambda: [before] == [after],
                    lambda: stored != current, lambda: stored in [current], lambda: (before,) == (after,)):
            with self.assertRaises(Held):
                use()

    def test_known_is_no_raw_value(self):
        # a Known is no raw value: comparing it to one raises (use .get())
        for use in (lambda: Known("x") == "x", lambda: Known("FIXED") != "FIXED", lambda: "x" == Known("x"),
                    lambda: Known(1) == Known(1), lambda: hash(Known(1)), lambda: {Known(1)}):
            with self.assertRaisesRegex(TypeError, r"use \.get\(\)"):
                use()

    def test_unknown_inside_known(self):
        # a value holding an Unknown is that Unknown, never Known
        self.assertIs(read("outer", "o", lambda: (U, 1)), U)
        for value in ((U, 1), [1, [U]], {"a": {"b": U}}, {"a": [U]}):     # no set holds one: hash raises
            with self.assertRaises(Held) as e:
                Known(value)
            self.assertIs(e.exception.unknown, U)
        loop = [1]
        loop.append(loop)
        self.assertIsInstance(Known(loop), Known)                   # a list that holds itself: walked once
        # an Unknown argument is the answer, under its own site, not a TypeError of the outer one
        self.assertIs(read("outer", "o", json.loads, U), U)
        with self.assertRaises(Held):
            need(U, "a")

    def test_an_unknown_is_no_text(self):
        # an Unknown is no text: str() and format() raise, so it never becomes a path
        with tempfile.TemporaryDirectory() as d:
            sha = read("sha", "repo", git_rev, d)
            for use in (lambda: Path(d, f"{sha}.json"), lambda: Path(d, sha), lambda: "%s" % sha,
                        lambda: os.path.join(d, sha), lambda: "{}".format(sha)):
                with self.assertRaises(Held):
                    use()
            # a report says it; an Unknown of what a read was for is text of its line, not a raise later
            self.assertTrue(show(sha).startswith("unknown (FileNotFoundError"))
            self.assertEqual(show([1, sha]), show(sha))
            self.assertIn("of unknown (", Unknown("s", sha, "w").line())
            self.assertIn(f"of {d} not read", Unknown("s", Path(d), "w").line())


if __name__ == "__main__":
    unittest.main()
