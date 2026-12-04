"""A read's answer: Known(value) when the read succeeded, Unknown(site, of, why) when it failed or its answer lacks a
field it must have. A failed read is Unknown, never 0 or empty: using an Unknown as a value raises, and only a
Known's .get() gives the value. read() makes the answer, need() checks its fields, show() prints it.
"""
from __future__ import annotations

import collections.abc
import contextlib
import csv
import http.client
import os
import pickle
import struct
import subprocess
import tarfile
import zipfile
import zlib
from dataclasses import dataclass

# what a read raises: OSError (a file, the network: urllib's HTTPError too), ValueError (JSON, a check of the answer),
# KeyError, TypeError, AttributeError, IndexError (an answer of another shape), EOFError and zlib.error (a truncated or
# corrupt gzip), http.client.HTTPException (IncompleteRead, BadStatusLine), subprocess.SubprocessError
# (CalledProcessError, TimeoutExpired), an archive's, a pickle's, a CSV's or a struct's error and StopIteration
# (next(d.glob(...))); a caller adds its own (errors=)
ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, EOFError, zlib.error,
          http.client.HTTPException, subprocess.SubprocessError, zipfile.BadZipFile, tarfile.TarError,
          pickle.UnpicklingError, csv.Error, struct.error, StopIteration)

# the special methods not installed, each with why it gives no fact of the read
ALLOWED = {
    "__repr__": "the dataclass repr names the type: tracebacks and test messages; never an id or a path",
    "__reduce__": "pickle: a pool's worker returns an answer, a Held carries its Unknown",
    "__reduce_ex__": "pickle, as __reduce__",
    "__getstate__": "pickle (3.11+): the fields, as __reduce__",
    "__getnewargs__": "pickle: absent, so the default protocol rebuilds the fields",
    "__slotnames__": "pickle: copyreg's cache of the slot names, set on the class by the first pickle",
    "__class__": "the type: isinstance(x, Known) is how a consumer tells the two apart",
    "__getattribute__": "the attribute machinery: .get(), .line(), .site",
    "__setattr__": "frozen: the dataclass's raises FrozenInstanceError",
    "__delattr__": "frozen, as __setattr__",
    "__dir__": "introspection: names, no value",
    "__sizeof__": "the object's memory, not the read's",
    "__init__": "the dataclass's: the fields",
    "__new__": "object's: makes the instance",
    "__post_init__": "the dataclass hook: refuses a nested Unknown, makes of and why text",
    "__init_subclass__": "class-level hook, no instance",
    "__subclasshook__": "class-level isinstance hook of the ABCs, no instance",
    "__class_getitem__": "class-level subscript (type hints), no instance",
    "__getformat__": "a float classmethod, no instance",
    "__setformat__": "a float classmethod, no instance",
    "__abstractmethods__": "an ABC's attribute, not a method",
    "__slots__": "an attribute, not a method",
    "__dict__": "the fields' storage (vars(), same())",
    "__weakref__": "an attribute, not a method",
    "__doc__": "an attribute, not a method",
    "__module__": "an attribute, not a method",
    "__annotations__": "an attribute, not a method",
    "__dataclass_fields__": "an attribute, not a method",
    "__dataclass_params__": "an attribute, not a method",
    "__match_args__": "`case Known(v)` matches by isinstance, then the field: a Known's value, an Unknown's fields",
}
# the data model's names that no type of _SOURCES defines on every Python: the matmul family, the in-place forms that
# fall back to the binary ones, operator.length_hint, bytes() and complex() before 3.11
EXTRA = ("__matmul__", "__rmatmul__", "__imatmul__", "__ifloordiv__", "__itruediv__", "__imod__", "__ipow__",
         "__ilshift__", "__irshift__", "__length_hint__", "__bytes__", "__complex__")
# the language's value types and protocols: every special method one of them has is one an answer must not answer
_SOURCES = (object, bool, int, float, complex, str, bytes, bytearray, list, tuple, dict, set, frozenset, memoryview,
            os.PathLike, contextlib.AbstractContextManager, contextlib.AbstractAsyncContextManager,
            *(getattr(collections.abc, n) for n in collections.abc.__all__))
PROTOCOL = frozenset({d for t in _SOURCES for d in dir(t) if d[:2] == d[-2:] == "__" and len(d) > 4}
                     | set(EXTRA)) - set(ALLOWED)
_SHAPES = (list, tuple, set, frozenset, dict)
# an answer not read yet: its read runs, and fails, where it is iterated or awaited
_LAZY = (collections.abc.Iterator, collections.abc.Awaitable, collections.abc.AsyncIterator)


class _Nothing:
    def __repr__(self):
        return "NOTHING"


NOTHING = _Nothing()                # read's absent= not passed: an absent file is Unknown like any failed read


def _parts(x):
    """x and everything in its list, tuple, set, frozenset or dict values (a Known's value too), in order; each
    container once (a list that holds itself)."""
    todo, seen = [x], set()
    while todo:
        y = todo.pop()
        yield y
        if isinstance(y, Known):
            todo.append(y.value)
        elif isinstance(y, _SHAPES) and id(y) not in seen:
            seen.add(id(y))
            todo += reversed(list(y.values() if isinstance(y, dict) else y))


def _first_unknown(x):
    """The first Unknown in x or anywhere in its parts, or None."""
    return next((y for y in _parts(x) if isinstance(y, Unknown)), None)


def _lazy(y) -> bool:
    """Is y an answer not read yet (_LAZY); a Known or an Unknown is none (each has every method of _LAZY, raising)."""
    return isinstance(y, _LAZY) and not isinstance(y, (Known, Unknown))


def _closed(cls, raiser):
    """Install raiser for every name of PROTOCOL on cls: an answer has no value but through .get()."""
    def method(name):
        def raises(self, *args, **kwargs):
            raiser(self, name, args)
        raises.__name__ = name
        return raises
    for name in PROTOCOL:
        setattr(cls, name, method(name))
    return cls


def _known_raises(self, name, args):
    # an Unknown operand is the fact that is missing: its Held names its site (Known(1) == u)
    for a in args:
        if isinstance(a, Unknown):
            raise Held(a)
    raise TypeError(f"{self!r}: {name}: a Known is no value; use .get()")


def _unknown_raises(self, name, args):
    raise Held(self)


@dataclass(frozen=True, eq=False)
class Known:
    value: object

    def __post_init__(self):
        # a Known of an answer is that answer: a reader that returns an inner read's Unknown raises its Held, which
        # read returns as it is; one that returns a Known is that Known (a Known(Unknown) would pass every
        # isinstance(r, Known)); an Unknown inside the value is the same (Known((u, 1)) raises u's Held)
        v = self.value.value if isinstance(self.value, Known) else self.value
        # an iterator is read here, inside read's try: a failure while reading it is the Unknown, not a raise where
        # it is used (read(..., Path.iterdir, missing) is never Known(<generator>)); an awaitable cannot be read here,
        # and a lazy part is refused, not rebuilt: its container's type is the reader's (a namedtuple, a defaultdict)
        if _lazy(v) and isinstance(v, collections.abc.Iterator):
            try:
                v = list(it := v)
            finally:
                getattr(it, "close", lambda: None)()        # a file, a generator, os.scandir: read, done with
        object.__setattr__(self, "value", v)
        if (u := _first_unknown(v)) is not None:
            raise Held(u)
        if (z := next(filter(_lazy, _parts(v)), None)) is not None:
            raise TypeError(f"{z!r}: an answer not read yet: read it inside fn (list(...), await)")

    def get(self):
        return self.value


@dataclass(frozen=True, eq=False)
class Unknown:
    site: str                   # the read: a key of the module's fault table (its test's SITES)
    of: str                     # what it was read for: an item's URL or key, a file, a repo
    why: str

    def __post_init__(self):
        # of and why are text of the line, made once: a Path or an answer given as of cannot raise in line() later
        if not isinstance(self.site, str):
            raise TypeError(f"site is a str constant, not {self.site!r}")
        object.__setattr__(self, "of", show(self.of))
        object.__setattr__(self, "why", show(self.why))

    def line(self) -> str:
        return f"unknown: {self.site} of {self.of} not read ({self.why}); held until it reads"

    def get(self):
        raise Held(self)


# one closed protocol (every special method of PROTOCOL raises), not one method per case
_closed(Known, _known_raises)
_closed(Unknown, _unknown_raises)


class Held(Exception):
    """An Unknown raised through a reader that cannot return it at every level (Unknown.get)."""

    def __init__(self, unknown: Unknown):
        super().__init__(unknown.line())
        self.unknown = unknown

    def __reduce__(self):
        # a Held raised in a process pool's worker reaches the parent as itself
        return Held, (self.unknown,)


def read(site: str, of: str, fn, *args, absent=NOTHING, errors=()) -> Known | Unknown:
    # one class or several, checked at each call, not at the first failure
    errors = (errors,) if isinstance(errors, type) else tuple(errors)
    # what the read is given is read first: an Unknown among args (or as absent='s path or value) is the answer,
    # under its own site, not a TypeError of this one
    if (u := _first_unknown((args, absent))) is not None:
        return u
    # absent= names the file whose absence is the fact: a missing executable or another file fn reads is a failed
    # read
    if absent is not NOTHING and not (isinstance(absent, tuple) and len(absent) == 2
                                      and isinstance(absent[0], (str, os.PathLike))
                                      and not isinstance(absent[0], Known)):
        raise TypeError(f"absent= is (path, value): the file whose absence is the fact and its value, not {absent!r}")
    try:
        return Known(fn(*args))
    except Held as e:
        return e.unknown
    except ERRORS + errors as e:
        if absent is not NOTHING and isinstance(e, FileNotFoundError) and e.filename == os.fspath(absent[0]):
            return Known(absent[1])
        return Unknown(site, of, f"{type(e).__name__}: {str(e)[:200]}")


def need(answer, *keys):
    if isinstance(answer, Unknown):
        answer.get()
    for k in keys:
        if not isinstance(answer, dict) or answer.get(k) is None:
            raise KeyError(f"answer without {k!r}")
    return answer


def same(a, b) -> bool:
    """Tests only: a and b are answers of one type with equal fields (an answer has no ==)."""
    if not (isinstance(a, (Known, Unknown)) and isinstance(b, (Known, Unknown))):
        raise TypeError(f"same() compares answers, not {a!r} and {b!r}")
    return type(a) is type(b) and vars(a) == vars(b)


def show(x, spec: str = "") -> str:
    """Reports only: "unknown (why)" for an Unknown, a Known or a value with one anywhere in it (one unknown part is no
    known total); format(value, spec) for any other Known or value."""
    if (u := _first_unknown(x)) is not None:
        return f"unknown ({u.why})"
    return format(x.value if isinstance(x, Known) else x, spec)
