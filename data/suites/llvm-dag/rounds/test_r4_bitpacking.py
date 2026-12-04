"""Generic carryless multiply and bit deposit/extract intrinsics."""
import ctypes

import pytest

from test_r1_scalar import compile_library


def bit_operation(a, b, op, bits):
    if op == "clmul":
        return _clmul(a, b, bits)
    result, rank = 0, 0
    for bit in range(bits):
        if b & (1<<bit):
            if op == "pext":
                result |= ((a>>bit)&1)<<rank
            else:
                result |= ((a>>rank)&1)<<bit
            rank += 1
    return result


def _clmul(a, b, bits):
    result = 0
    for bit in range(bits):
        if b & (1<<bit):
            result ^= a<<bit
    return result & ((1<<bits)-1)


def bitpacking_module():
    declarations, definitions, cases = set(), [], []
    for bits in (8, 16, 32, 64):
        for n in (1, 3, 4, 8):
            vt = f"i{bits}" if n == 1 else f"<{n} x i{bits}>"
            suffix = f"i{bits}" if n == 1 else f"v{n}i{bits}"
            for op in ("clmul", "pext", "pdep"):
                declarations.add(f"declare {vt} @llvm.{op}.{suffix}({vt}, {vt})")
                for mask in (None, 0, 1, 8, 1<<(bits-1), (1<<bits)-1, ((1<<bits)-1)//3):
                    for commute in ((False, True) if op == "clmul" and mask is not None else (False,)):
                        name = f"r4_bitpack_{len(cases)}"
                        rhs = "%b" if mask is None else str(mask) if n == 1 else "<"+", ".join(f"i{bits} {mask}" for _ in range(n))+">"
                        x, y = (rhs, "%a") if commute else ("%a", rhs)
                        body = f"%a = load {vt}, ptr %p, align 1\n%b = load {vt}, ptr %q, align 1\n%r = call {vt} @llvm.{op}.{suffix}({vt} {x}, {vt} {y})\nstore {vt} %r, ptr %out, align 1"
                        definitions.append(f"define void @{name}(ptr %p, ptr %q, ptr %out) {{\n{body}\nret void\n}}")
                        cases.append((name, bits, n, op, mask))
    return "\n".join(sorted(declarations)+definitions), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp"), ("-O3", "-disable-cgp", "-mcpu=haswell")])
def test_carryless_products_and_bit_masks(run_cli, tmp_path, options):
    ir, cases = bitpacking_module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    for name, bits, n, op, constant in cases:
        ty = {8:ctypes.c_uint8, 16:ctypes.c_uint16, 32:ctypes.c_uint32, 64:ctypes.c_uint64}[bits]
        array = ty*n
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p]*3
        fn.restype = None
        mask = (1<<bits)-1
        for seed in (0, mask, mask//3, 1<<(bits-1)):
            aa = [(seed+j*37)&mask for j in range(n)]
            bb = [(mask//5+j*19)&mask for j in range(n)]
            a, b, out = array(*aa), array(*bb), array()
            fn(a, b, out)
            expected = [bit_operation(x, y if constant is None else constant, op, bits) for x, y in zip(aa, bb)]
            assert list(out) == expected, (name, seed)
