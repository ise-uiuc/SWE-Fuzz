"""`a`: one namespace over the suite modules (MODULES) for the tests that patch a name the modules share
(`mock.patch.object(a, "round_plan", ...)`). Each module holds its own reference to a shared name: reading a name on
`a` gives the definition; setting one sets it in every module that holds it (the owner and its importers), and deleting
it (mock's restore) puts each module's own value back."""

from __future__ import annotations

import types

from swefuzz.feedback import gap_report, target_check
from swefuzz.suite import accept, cli, incremental, items, merge, runner, testfiles

# the defining modules first: items.py also has job-level wrappers named target_check and merge_r0
MODULES = (testfiles, runner, incremental, accept, merge, target_check, gap_report, cli, items)


class _Suite(types.ModuleType):
    def __getattr__(self, name):
        for m in MODULES:
            if name in vars(m):
                return vars(m)[name]
        raise AttributeError(name)

    def __setattr__(self, name, value):
        mods = [m for m in MODULES if name in vars(m)]
        if not mods:
            raise AttributeError(f"no suite module has {name}")
        saved = self.__dict__.setdefault("_saved", {})
        saved.setdefault(name, []).append([(m, vars(m)[name]) for m in mods])
        for m in mods:
            setattr(m, name, value)

    def __delattr__(self, name):
        for m, v in self.__dict__["_saved"][name].pop():
            setattr(m, name, v)


a = _Suite("suite")
