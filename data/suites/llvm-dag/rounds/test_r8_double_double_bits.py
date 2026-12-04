"""The bitcast folds for the two IEEE doubles in ppc_fp128 on x86."""
import ctypes
import struct

import pytest

from test_r1_scalar import compile_library


def module(double_double=True):
    definitions, declarations, cases = [], set(), []
    for t, bits in (("ppc_fp128", 128), ("fp128", 128), ("double", 64),
                    ("float", 32)):
        if t == "ppc_fp128" and not double_double:
            continue
        for op in ("fneg", "fabs", "copysign"):
            for frozen in (False, True):
                name = f"r8_fpbits_{len(cases)}"
                body = [f"%x = load i{bits}, ptr %p, align 1",
                        f"%fp = bitcast i{bits} %x to {t}"]
                if frozen:
                    body.append(f"%fr = freeze {t} %fp")
                x = "%fr" if frozen else "%fp"
                suffix = {"ppc_fp128": "ppcf128", "fp128": "f128",
                          "float": "f32", "double": "f64"}[t]
                if op == "fneg":
                    body.append(f"%r = fneg {t} {x}")
                elif op == "fabs":
                    declarations.add(f"declare {t} @llvm.fabs.{suffix}({t})")
                    body.append(f"%r = call {t} @llvm.fabs.{suffix}({t} {x})")
                else:
                    declarations.add(f"declare {t} @llvm.copysign.{suffix}({t}, {t})")
                    one = {"ppc_fp128": "0xM3FF00000000000000000000000000000",
                           "fp128": "0xL00000000000000003FFF000000000000",
                           "float": "1.0", "double": "1.0"}[t]
                    body.append(f"%r = call {t} @llvm.copysign.{suffix}({t} {one}, {t} {x})")
                body += [f"%bc = bitcast {t} %r to i{bits}",
                         f"store i{bits} %bc, ptr %out, align 1", "ret void"]
                definitions.append(f"define void @{name}(ptr %p, ptr %out) {{\n" + "\n".join(body) + "\n}")
                cases.append((name, t, bits, op))
    return "\n".join(sorted(declarations) + definitions), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp"),
                                     ("-O3", "-disable-cgp", "-mcpu=haswell")])
def test_extended_float_bit_patterns(run_cli, tmp_path, options):
    ir, cases = module(double_double="-mcpu=haswell" not in options)
    lib = compile_library(run_cli, tmp_path, ir, *options)
    buf = ctypes.c_ubyte * 32
    for name, t, bits, op in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p]*2, None
        for negative in (False, True):
            if t == "ppc_fp128":
                # LLVM little-endian double-double bitcasts place the high
                # component in the low 64 bits of the integer representation.
                high = int.from_bytes(struct.pack("<d", -2. if negative else 2.), "little")
                low = int.from_bytes(struct.pack("<d", -2.**-55 if negative else 2.**-55), "little")
                value = high | (low << 64)
                flip = (1 << 63) | (1 << 127)
                if op == "copysign":
                    expected = 0x3ff0000000000000 ^ (flip if negative else 0)
                else:
                    expected = value ^ (flip if op == "fneg" or negative else 0)
            else:
                sign = 1 << (bits-1)
                one = {"fp128": 0x3fff << 112, "double": 0x3ff << 52,
                       "float": 0x7f << 23}[t]
                two = {"fp128": 0x4000 << 112, "double": 0x400 << 52,
                       "float": 0x80 << 23}[t]
                value = two | (sign if negative else 0)
                expected = (value ^ sign if op == "fneg" else value & ~sign
                            if op == "fabs" else one | (value & sign))
            p, out = buf(*value.to_bytes(bits//8, "little")), buf(*([0xcd]*32))
            fn(p, out)
            assert bytes(out) == expected.to_bytes(bits//8, "little") + bytes([0xcd])*(32-bits//8), (name, negative)
