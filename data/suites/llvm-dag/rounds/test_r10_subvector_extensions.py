"""Explicit subvector extraction from shared widened values."""
import ctypes
import re

import pytest

from test_r1_scalar import compile_library, signed


def module():
    defs, decls, cases = [], set(), []
    for small, wide, n, k in ((8, 32, 16, 4), (16, 32, 8, 4), (16, 64, 8, 2),
                              (32, 64, 8, 4), (8, 16, 32, 8), (8, 32, 32, 8)):
        st, wt, sub = f"<{n} x i{small}>", f"<{n} x i{wide}>", f"<{k} x i{wide}>"
        nt = f"<{k} x i{small}>"
        ext = f"llvm.vector.extract.v{k}i{wide}.v{n}i{wide}"
        decls.add(f"declare {sub} @{ext}({wt}, i64 immarg)")
        for index in (0, k, n-k):
            for opcode in ("zext", "sext"):
                for mode in ("mask", "sign", "trunc", "badmask"):
                    for keep in (False, True):
                        name = f"r10_subext_{len(cases)}"
                        body = [f"%src = load {st}, ptr %p, align 1", f"%ext = {opcode} {st} %src to {wt}",
                                f"%e = call {sub} @{ext}({wt} %ext, i64 {index})"]
                        if mode in ("mask", "badmask"):
                            mask = (1 << small)-1 if mode == "mask" else (1 << small)-2
                            c = "<" + ", ".join(f"i{wide} {mask}" for _ in range(k)) + ">"
                            body.append(f"%r = and {sub} %e, {c}")
                            rt = sub
                        else:
                            body.append(f"%tr = trunc {sub} %e to {nt}")
                            if mode == "sign":
                                body.append(f"%r = sext {nt} %tr to {sub}")
                                rt = sub
                            else:
                                body.append(f"%r = or {nt} %tr, zeroinitializer")
                                rt = nt
                        body.append(f"store {rt} %r, ptr %out, align 1")
                        if keep:
                            body.append(f"store {wt} %ext, ptr %extra, align 1")
                        defs.append(f"define void @{name}(ptr %p, ptr %out, ptr %extra) {{\n" + "\n".join(body) + "\nret void\n}")
                        cases.append((name, small, wide, n, k, index, opcode, mode, keep))
    return "\n".join(sorted(decls)+defs), cases


@pytest.mark.parametrize("cpu", ["x86-64", "haswell"])
def test_extract_from_shared_extensions(run_cli, tmp_path, cpu):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp", "-mcpu="+cpu,
                          "-combiner-topological-sorting=false")
    buf = ctypes.c_ubyte*256
    for name, small, wide, n, k, index, opcode, mode, keep in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p]*3, None
        for seed in (0, (1 << small)-1):
            a = [(seed + 37*j) & ((1 << small)-1) for j in range(n)]
            values = a[index:index+k]
            if mode == "sign":
                values = [signed(x, small) for x in values]
            elif mode == "badmask":
                values = [x & ~1 for x in values]
            pack = lambda xs, bits: b"".join((x & ((1 << bits)-1)).to_bytes(bits//8, "little") for x in xs)
            data = pack(values, small if mode == "trunc" else wide)
            expected = bytearray([0x5a]*256)
            if keep:
                whole = pack([signed(x, small) if opcode == "sext" else x for x in a], wide)
                expected[:len(whole)] = whole
            out, extra = buf(*([0xa5]*256)), buf(*([0x5a]*256))
            fn(buf(*pack(a, small)), out, extra)
            assert bytes(out) == data + bytes([0xa5])*(256-len(data)), (name, seed)
            assert bytes(extra) == expected, (name, seed)


def test_avx512_shared_extension_extraction(run_cli, tmp_path):
    ir, cases = module()
    source = tmp_path/"extract.ll"
    source.write_text(ir)
    result = run_cli("-mtriple=x86_64", "-mcpu=skylake-avx512", "-O2", "-disable-cgp",
                     "-fast-isel=false", "-verify-machineinstrs", str(source), "-o", "-", timeout=90)
    assert result.exit_code == 0, result.stderr
    assert re.findall(r"^(r10_subext_\d+):", result.stdout, re.M) == [c[0] for c in cases]
    assert re.findall(r"^\s*(retq)\s*$", result.stdout, re.M) == ["retq"]*len(cases)
