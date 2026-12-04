"""Scalar vscale expressions whose bounded result is target independent."""
import ctypes

import pytest

from test_r1_scalar import compile_library


def bounded_module(include_i64=True):
    declarations, definitions, cases = set(), [], []
    for bits in (32, 64):
        if bits == 64 and not include_i64:
            continue
        t = f"i{bits}"
        declarations.add(f"declare {t} @llvm.vscale.{t}()")
        for op in ("umin", "umax", "smin", "smax"):
            declarations.add(f"declare {t} @llvm.{op}.{t}({t}, {t})")
            for form, expression, low, high in (
                ("direct", "%x = add "+t+" %scale, 0", 1, 16),
                ("mul", "%x = mul "+t+" %scale, 3", 3, 48),
                ("shl", "%x = shl "+t+" %scale, 2", 4, 64),
                ("add", "%a = mul "+t+" %scale, 3\n%x = add "+t+" %a, %scale", 4, 64),
                ("sub", "%a = mul "+t+" %scale, 5\n%x = sub "+t+" %a, %scale", 4, 64),
                ("negative", "%x = sub "+t+" 0, %scale", -16, -1),
            ):
                if form == "negative" and op.startswith('u'):
                    continue
                if bits == 64 and form == "shl":
                    continue
                constant = low-1 if op.endswith('min') else high+1
                name = f"r4_vscale_{len(cases)}"
                body = f"%scale = call {t} @llvm.vscale.{t}()\n{expression}\n%r = call {t} @llvm.{op}.{t}({t} %x, {t} {constant})"
                definitions.append(f"define {t} @{name}() vscale_range(1, 16) {{\n{body}\nret {t} %r\n}}")
                cases.append((name, bits, constant))
    return "\n".join(sorted(declarations)+definitions), cases


@pytest.mark.parametrize("sorting", ["true", "false"])
def test_bounded_vscale_arithmetic_folds(run_cli, tmp_path, sorting):
    ir, cases = bounded_module(include_i64=sorting == "true")
    lib = compile_library(run_cli, tmp_path, ir, '-O2', '-disable-cgp', '-combiner-topological-sorting='+sorting)
    for name, bits, expected in cases:
        fn = getattr(lib, name)
        fn.argtypes = []
        fn.restype = ctypes.c_uint32 if bits == 32 else ctypes.c_uint64
        assert fn() == expected&((1<<bits)-1), name
