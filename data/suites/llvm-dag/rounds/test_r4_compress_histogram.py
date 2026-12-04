"""Vector compression and repeated-address histogram updates through llc."""
import ctypes

import pytest

from test_r1_scalar import compile_library


def compress_module():
    declarations, definitions, cases = set(), [], []
    for bits, n in ((8, 16), (16, 8), (32, 4), (64, 2), (32, 8), (32, 16), (64, 8)):
        vt, bt = f"<{n} x i{bits}>", f"<{n} x i1>"
        intrinsic = f"llvm.experimental.vector.compress.v{n}i{bits}"
        declarations.add(f"declare {vt} @{intrinsic}({vt}, {bt}, {vt})")
        for selected in ([], list(range(n)), [0], [n-1], list(range(0, n, 2)), list(range(n//2, n))):
            for passthru in ("%b", "poison", "undef"):
                name = f"r4_compress_{len(cases)}"
                mask = "<"+", ".join("i1 true" if j in selected else "i1 false" for j in range(n))+">"
                lines = [f"%a = load {vt}, ptr %p, align 1", f"%b = load {vt}, ptr %q, align 1", f"%r = call {vt} @{intrinsic}({vt} %a, {bt} {mask}, {vt} {passthru})"]
                # Only defined lanes are observed when the passthrough is undef.
                count = n if passthru == "%b" else len(selected)
                for j in range(count):
                    lines += [f"%x{j} = extractelement {vt} %r, i32 {j}", f"%dest{j} = getelementptr i8, ptr %out, i64 {j*bits//8}", f"store i{bits} %x{j}, ptr %dest{j}, align 1"]
                definitions.append(f"define void @{name}(ptr %p, ptr %q, ptr %out) {{\n"+"\n".join(lines)+"\nret void\n}")
                cases.append((name, bits, n, selected, passthru))
        # Dynamic mask retains VECTOR_COMPRESS until the target expands it.
        name = f"r4_compress_{len(cases)}"
        body = f"%a = load {vt}, ptr %p, align 1\n%b = load {vt}, ptr %q, align 1\n%mask = icmp ult {vt} %a, %b\n%r = call {vt} @{intrinsic}({vt} %a, {bt} %mask, {vt} %b)\nstore {vt} %r, ptr %out, align 1"
        definitions.append(f"define void @{name}(ptr %p, ptr %q, ptr %out) {{\n{body}\nret void\n}}")
        cases.append((name, bits, n, None, "%b"))
    return "\n".join(sorted(declarations)+definitions), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp"), ("-O3", "-disable-cgp", "-mcpu=haswell")])
def test_vector_compress_masks_and_passthrough(run_cli, tmp_path, options):
    ir, cases = compress_module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    for name, bits, n, selected, passthru in cases:
        ty = {8:ctypes.c_uint8, 16:ctypes.c_uint16, 32:ctypes.c_uint32, 64:ctypes.c_uint64}[bits]
        array = ty*n
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p]*3
        fn.restype = None
        mask = (1<<bits)-1
        for seed in (0, mask):
            a = [(seed+j*37)&mask for j in range(n)]
            b = [(seed+j*19+3)&mask for j in range(n)]
            indexes = [j for j in range(n) if a[j]<b[j]] if selected is None else selected
            expected = [a[j] for j in indexes]
            if passthru == "%b":
                expected += b[len(expected):]
            expected += [0xa5]*(n-len(expected))
            aa, bb, out = array(*a), array(*b), array(*([0xa5]*n))
            fn(aa, bb, out)
            assert list(out) == expected, (name, seed)


def histogram_module():
    declarations, definitions, cases = set(), [], []
    for bits in (8, 16, 32, 64):
        for n in (2, 4, 8):
            vt, pt, bt = f"<{n} x i32>", f"<{n} x ptr>", f"<{n} x i1>"
            for op in ("add", "uadd.sat", "umin", "umax"):
                intrinsic = f"llvm.experimental.vector.histogram.{op}.v{n}p0.i{bits}"
                declarations.add(f"declare void @{intrinsic}({pt}, i{bits}, {bt})")
                for form in ("all", "none", "even", "dynamic"):
                    for indexkind in ("zext", "sext", "plain"):
                        name = f"r4_histogram_{len(cases)}"
                        lines = [f"%idx = load {vt}, ptr %indexes, align 1"]
                        if indexkind == "plain":
                            ix = "%idx"
                        else:
                            lines += [f"%narrow = trunc {vt} %idx to <{n} x i8>", f"%extended = {indexkind} <{n} x i8> %narrow to {vt}"]
                            ix = "%extended"
                        lines += [f"%ptrs = getelementptr i{bits}, ptr %mem, {vt} {ix}"]
                        if form == "dynamic":
                            lines += [f"%mask = icmp ne {vt} %idx, zeroinitializer"]
                            mask = "%mask"
                        else:
                            mask = "<"+", ".join("i1 true" if form == "all" or form == "even" and j%2 == 0 else "i1 false" for j in range(n))+">"
                        lines += [f"call void @{intrinsic}({pt} %ptrs, i{bits} %increment, {bt} {mask})"]
                        definitions.append(f"define void @{name}(ptr %indexes, ptr %mem, i{bits} %increment) {{\n"+"\n".join(lines)+"\nret void\n}")
                        cases.append((name, bits, n, op, form))
    return "\n".join(sorted(declarations)+definitions), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp"), ("-O3", "-disable-cgp", "-mcpu=haswell")])
def test_histogram_aliasing_updates(run_cli, tmp_path, options):
    ir, cases = histogram_module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    for name, bits, n, op, form in cases:
        ty = {8:ctypes.c_uint8, 16:ctypes.c_uint16, 32:ctypes.c_uint32, 64:ctypes.c_uint64}[bits]
        memory = ty*16
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ty]
        fn.restype = None
        limit = (1<<bits)-1
        for increment in (0, 7, limit):
            indexes = [j//2 for j in range(n)]
            values = [(limit-j*3)&limit for j in range(16)]
            expected = values[:]
            for j, idx in enumerate(indexes):
                if form == "none" or form == "even" and j%2 or form == "dynamic" and idx == 0:
                    continue
                x = expected[idx]
                expected[idx] = (x+increment)&limit if op == "add" else min(x+increment, limit) if op == "uadd.sat" else min(x, increment) if op == "umin" else max(x, increment)
            ii, mem = (ctypes.c_uint32*n)(*indexes), memory(*values)
            fn(ii, mem, increment)
            assert list(mem) == expected, (name, increment)
