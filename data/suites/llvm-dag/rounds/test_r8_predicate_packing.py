"""Narrow packed comparison masks, including AVX512 subvector mask casts."""
import ctypes
import re

import pytest

from test_r1_scalar import compile_library, signed


def module():
    definitions, cases = [], []
    for n in (16, 32, 64):
        for bits in (8, 16, 32, 64):
            vt, bt = f"<{n} x i{bits}>", f"<{n} x i1>"
            for width in (8, 16, 32):
                if width >= n:
                    continue
                for mask in (7, 85, (1 << (width-1))-1):
                    for pred in ("eq", "slt", "ult"):
                        for form in ("truncate", "extract"):
                            name = f"r8_packmask_{len(cases)}"
                            lines = [f"%a = load {vt}, ptr %p, align 1",
                                     f"%b = load {vt}, ptr %q, align 1",
                                     f"%cmp = icmp {pred} {vt} %a, %b"]
                            if form == "truncate":
                                lines += [f"%all = bitcast {bt} %cmp to i{n}",
                                          f"%small = trunc i{n} %all to i{width}"]
                            else:
                                index = "<" + ", ".join(f"i32 {j}" for j in range(width)) + ">"
                                lines += [f"%sub = shufflevector {bt} %cmp, {bt} poison, <{width} x i32> {index}",
                                          f"%small = bitcast <{width} x i1> %sub to i{width}"]
                            lines += [f"%masked = and i{width} %small, {mask}",
                                      f"%r = zext i{width} %masked to i64",
                                      "store i64 %r, ptr %out, align 1", "ret void"]
                            definitions.append(f"define void @{name}(ptr %p, ptr %q, ptr %out) {{\n" + "\n".join(lines) + "\n}")
                            cases.append((name, n, bits, width, mask, pred))
    return "\n".join(definitions), cases


@pytest.mark.parametrize("cpu", ["x86-64", "haswell"])
def test_packed_mask_values(run_cli, tmp_path, cpu):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp", "-mcpu=" + cpu)
    for name, n, bits, width, mask, pred in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p]*3, None
        full = (1 << bits)-1
        for seed in (0, full, 1 << (bits-1)):
            a = [(seed+j*37)&full for j in range(n)]
            b = [a[j] if j%3 == 0 else (seed+j*11+7)&full for j in range(n)]
            def pack(xs):
                return (ctypes.c_ubyte*(n*bits//8))(*b"".join(x.to_bytes(bits//8, "little") for x in xs))
            out = (ctypes.c_uint64*2)(0, 0x9876543210abcdef)
            fn(pack(a), pack(b), out)
            compare = (lambda x,y: x == y) if pred == "eq" else (lambda x,y: signed(x,bits) < signed(y,bits)) if pred == "slt" else (lambda x,y: x < y)
            expected = sum(int(compare(a[j], b[j])) << j for j in range(width)) & mask
            assert list(out) == [expected, 0x9876543210abcdef], (name, seed)


@pytest.mark.parametrize("features", [
    "+avx512f,+avx512bw,+avx512vl,+avx512dq",
    "+avx512f,+avx512bw,+avx512vl,-avx512dq",
])
def test_packed_masks_in_legal_mask_registers(run_cli, tmp_path, features):
    ir, cases = module()
    source = tmp_path / "masks.ll"
    source.write_text(ir)
    result = run_cli("-mtriple=x86_64-unknown-linux-gnu", "-O3", "-disable-cgp",
                     "-mcpu=x86-64", "-mattr=" + features, "-fast-isel=false",
                     "-verify-machineinstrs", str(source), "-o", "-", timeout=90)
    assert result.exit_code == 0, result.stderr
    assert re.findall(r"^(r8_packmask_\d+):", result.stdout, re.M) == [x[0] for x in cases]
    assert re.findall(r"^\s*(retq)\s*$", result.stdout, re.M) == ["retq"]*len(cases)
    assert "kmovd" in result.stdout
    assert "vpcmp" in result.stdout
