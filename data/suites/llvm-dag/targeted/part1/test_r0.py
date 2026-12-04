import ctypes
import re
import pytest
from test_r1_scalar import compile_library


# ---- targeted: DAGCombiner__anonymous_namespace_DAGCombiner_visitFSUBForFMACombine_llvm_SDNode_lambda_llvm_SDValue_5_operator_llvm_SDValue_const ----
# Run FSUB/FMA expression shapes through llc's IR interface.
# 
# The available X86 target inherits enableAggressiveFMAFusion(EVT) == false.
# These inputs reach the gate at DAGCombiner.cpp:19201; the guarded folds
# require a target backend that is absent from this build.
SHAPES = ("float", "double", "extend_addend", "extend_fma")


def expression(name, shape, right, flags, shared="none"):
    """Build the four operand layouts in the six documented FSUB folds."""
    narrow = "float" if shape != "double" else "double"
    wide = "float" if shape == "float" else "double"
    fused_type = wide if shape == "extend_addend" else narrow
    suffix = "f32" if fused_type == "float" else "f64"
    body = [
        f"%product = fmul {flags} {narrow} %u, %v",
    ]
    addend = "%product"
    if shape == "extend_addend":
        body.append("%addend = fpext float %product to double")
        addend = "%addend"
    body.append(
        f"%fused = call {fused_type} @llvm.fma.{suffix}("
        f"{fused_type} %x, {fused_type} %y, {fused_type} {addend})"
    )
    operand = "%fused"
    if shape == "extend_fma":
        body.append("%extended = fpext float %fused to double")
        operand = "%extended"
    lhs, rhs = ("%z", operand) if right else (operand, "%z")
    body.append(f"%result = fsub {flags} {wide} {lhs}, {rhs}")
    if shared == "product":
        body.append(f"store volatile {narrow} %product, ptr %extra, align 1")
    elif shared == "fused":
        body.append(f"store volatile {fused_type} %fused, ptr %extra, align 1")
    body.append(f"ret {wide} %result")
    args = (f"{fused_type} %x, {fused_type} %y, {narrow} %u, "
            f"{narrow} %v, {wide} %z, ptr %extra")
    return f"define {wide} @{name}({args}) {{\n" + "\n".join(body) + "\n}\n"


DECLARATIONS = """
declare float @llvm.fma.f32(float, float, float)
declare double @llvm.fma.f64(double, double, double)
"""


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("right", [False, True], ids=["fma-minus-z", "z-minus-fma"])
def test_fma_subtraction_assembly(run_cli, shape, right):
    ir = DECLARATIONS + expression("fma_sub", shape, right, "reassoc contract")
    result = run_cli(
        "-mtriple=x86_64-unknown-linux-gnu", "-mcpu=haswell", "-O2",
        "-fast-isel=false", "-disable-cgp", "-verify-machineinstrs",
        "-o", "-", "-", stdin=ir,
    )
    assert result.exit_code == 0, result.stderr
    assert re.search(r"\bvfmadd(?:132|213|231)s[sd]\b", result.stdout), result.stdout
    assert re.search(r"\bvsub(?:ss|sd)\b", result.stdout), result.stdout
    if shape.startswith("extend_"):
        assert "vcvtss2sd" in result.stdout, result.stdout


@pytest.mark.parametrize("optimization", ["-O2", "-O3"])
def test_fma_subtraction_values_and_shared_operands(run_cli, tmp_path, optimization):
    definitions, cases = [], []
    for shape in SHAPES:
        for right in (False, True):
            for flags in ("contract", "reassoc contract", "reassoc nsz contract", "fast"):
                for shared in ("none", "product", "fused"):
                    name = f"fma_sub_{len(cases)}"
                    definitions.append(expression(name, shape, right, flags, shared))
                    cases.append((name, shape, right, shared))
    lib = compile_library(
        run_cli, tmp_path, DECLARATIONS + "\n".join(definitions),
        optimization, "-disable-cgp", "-mcpu=haswell", "-verify-machineinstrs",
    )
    # Dyadic inputs make every intermediate exact at either precision, so
    # the oracle remains valid under permitted contraction/reassociation.
    inputs = ((2., 4., 3., 8., 5.), (-4., 2., .5, -8., 3.),
              (.5, 16., -.5, 4., -2.), (0., 4., 2., 8., 16.))
    for name, shape, right, shared in cases:
        narrow = ctypes.c_double if shape == "double" else ctypes.c_float
        wide = ctypes.c_float if shape == "float" else ctypes.c_double
        fused_type = wide if shape == "extend_addend" else narrow
        fn = getattr(lib, name)
        fn.argtypes = [fused_type, fused_type, narrow, narrow, wide, ctypes.c_void_p]
        fn.restype = wide
        for x, y, u, v, z in inputs:
            extra = (ctypes.c_ubyte * 16)(*([0xcc] * 16))
            fused = x * y + u * v
            expected = z - fused if right else fused - z
            assert fn(x, y, u, v, z, extra) == expected, (name, x, y, u, v, z)
            expected_bytes = bytearray([0xcc] * 16)
            if shared != "none":
                stored = narrow(u * v) if shared == "product" else fused_type(fused)
                raw = bytes(stored)
                expected_bytes[:len(raw)] = raw
            assert bytes(extra) == expected_bytes, name


@pytest.mark.parametrize("triple", ["aarch64-unknown-linux-gnu", "powerpc64le-unknown-linux-gnu",
                                    "nvptx64-nvidia-cuda", "amdgcn-amd-amdhsa"])
def test_aggressive_fusion_backends_are_unavailable(run_cli, triple):
    ir = DECLARATIONS + expression("fma_sub", "double", False, "fast")
    result = run_cli(f"-mtriple={triple}", "-O2", "-o", "-", "-", stdin=ir)
    assert result.exit_code != 0
    assert "unable to get target for" in result.stderr, result.stderr
    assert triple in result.stderr, result.stderr

from test_r2_carries_and_averages import carry_average_module
from test_r3_truncation_shapes import truncation_module


# ---- targeted: DAGCombiner__anonymous_namespace_DAGCombiner_visitTRUNCATE_llvm_SDNode ----
# Exercise truncate combines through llc's IR and object interfaces.
@pytest.mark.parametrize("cpu", ["x86-64", "haswell"])
def test_extract_build_and_saturating_truncation_values(run_cli, tmp_path, cpu):
    ir, cases = truncation_module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp",
                          "-mcpu=" + cpu, "-verify-machineinstrs")
    array = ctypes.c_ubyte * 256
    for name, oracle in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p] * 3 + [ctypes.c_uint32]
        fn.restype = None
        for seed, index in ((0, 0), (173, 3)):
            p = bytes((j * 19 + seed) & 255 for j in range(256))
            q = bytes((j * 37 + seed + 3) & 255 for j in range(256))
            pp, qq, out = array(*p), array(*q), array(*([0xcc] * 256))
            fn(pp, qq, out, index)
            assert bytes(out) == oracle(p, q, index), (name, index)
            assert bytes(pp) == p
            assert bytes(qq) == q


@pytest.mark.parametrize("cpu", ["x86-64", "haswell"])
def test_carry_and_average_truncation_values(run_cli, tmp_path, cpu):
    ir, cases = carry_average_module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp",
                          "-mcpu=" + cpu, "-verify-machineinstrs")
    array = ctypes.c_ubyte * 128
    for name, loaded, written, oracle in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 3, None
        pairs = [(bytes([a] * 128), bytes([b] * 128))
                 for a, b in ((0, 0), (255, 1), (0, 255), (255, 255), (128, 127))]
        pairs.append((bytes((j * 19 + 7) & 255 for j in range(128)),
                      bytes((j * 31 + 11) & 255 for j in range(128))))
        for p, q in pairs:
            pp, qq, out = array(*p), array(*q), array(*([0xcc] * 128))
            fn(pp, qq, out)
            assert bytes(out) == oracle(p, q) + bytes([0xcc] * (128 - written)), name
            assert bytes(pp) == p
            assert bytes(qq) == q


def scalar_select_module():
    defs = []
    for src in (16, 32, 64, 128):
        for dst in (1, 8, 16, 32, 64):
            if dst >= src:
                continue
            for shared in (False, True):
                name = f"select_{src}_{dst}_{int(shared)}"
                body = [f"%s = select i1 %c, i{src} %a, i{src} %b",
                        f"%r = trunc i{src} %s to i{dst}"]
                if shared:
                    body.append(f"store volatile i{src} %s, ptr %out, align 1")
                body.append(f"ret i{dst} %r")
                defs.append(f"define i{dst} @{name}(i1 %c, i{src} %a, i{src} %b, ptr %out) {{\n"
                            + "\n".join(body) + "\n}")
    for n, bits in ((2, 32), (4, 16), (8, 8), (4, 32), (2, 64)):
        t = f"<{n} x i{bits}>"
        defs.append(f"define i{bits} @bitcast_{n}_{bits}({t} %v) {{\n"
                    f"%b = bitcast {t} %v to i{n * bits}\n"
                    f"%r = trunc i{n * bits} %b to i{bits}\nret i{bits} %r\n}}")
    return "\n".join(defs)


@pytest.mark.parametrize("triple,cpu", [("x86_64-unknown-linux-gnu", "x86-64"),
                                        ("i386-unknown-linux-gnu", "pentium4"),
                                        ("x86_64-unknown-linux-gnu", "haswell")])
def test_scalar_selects_and_vector_bitcasts(run_cli, triple, cpu):
    ir = scalar_select_module()
    result = run_cli("-mtriple=" + triple, "-mcpu=" + cpu, "-O2",
                     "-fast-isel=false", "-disable-cgp", "-verify-machineinstrs",
                     "-o", "-", "-", stdin=ir, timeout=90)
    assert result.exit_code == 0, result.stderr
    for name in re.findall(r"define .*?@(\w+)\(", ir):
        assert re.search(rf"^{name}:", result.stdout, re.MULTILINE), name
    assert re.search(r"\bcmov\w+\b", result.stdout), result.stdout
    assert re.search(r"\b(?:v?movd|v?pextr\w*)\b", result.stdout), result.stdout


def average_variants_module():
    defs, cases = [], []
    # Mixed extensions keep signed averages from being simplified before
    # visitTRUNCATE; live wide stores exercise the one-use guards.
    for n, widebits, dstbits in ((16, 16, 8), (8, 32, 16), (32, 16, 8),
                                  (16, 32, 16), (4, 64, 32)):
        wide, dst = f"<{n} x i{widebits}>", f"<{n} x i{dstbits}>"
        for ext0, ext1 in (("zext", "zext"), ("sext", "sext"),
                           ("zext", "sext"), ("sext", "zext"),
                           ("none", "zext"), ("zext", "none"),
                           ("mask", "mask"), ("none", "none")):
            for shift in ("ashr", "lshr"):
                for shared in (False, True, "half", "operands"):
                    name = f"average_variant_{len(cases)}"
                    body = []
                    for j, ext in enumerate((ext0, ext1)):
                        p = "%p" if j == 0 else "%q"
                        t = dst if ext in ("zext", "sext") else wide
                        body.append(f"%in{j} = load {t}, ptr {p}, align 1")
                        if ext in ("zext", "sext"):
                            body.append(f"%a{j} = {ext} {t} %in{j} to {wide}")
                        elif ext == "mask":
                            mask = "<" + ", ".join([f"i{widebits} {(1 << dstbits)-1}"] * n) + ">"
                            body.append(f"%a{j} = and {wide} %in{j}, {mask}")
                        else:
                            body.append(f"%a{j} = add {wide} %in{j}, zeroinitializer")
                    ones = "<" + ", ".join([f"i{widebits} 1"] * n) + ">"
                    body += [f"%x = xor {wide} %a0, %a1",
                             f"%half = {shift} {wide} %x, {ones}",
                             f"%o = or {wide} %a0, %a1",
                             f"%avg = sub {wide} %o, %half",
                             f"%r = trunc {wide} %avg to {dst}",
                             f"store {dst} %r, ptr %out, align 1"]
                    if shared is True:
                        body += ["%extra = getelementptr i8, ptr %out, i64 256",
                                 f"store {wide} %avg, ptr %extra, align 1"]
                    elif shared == "half":
                        body += ["%extra = getelementptr i8, ptr %out, i64 256",
                                 f"store volatile {wide} %half, ptr %extra, align 1"]
                    elif shared == "operands":
                        body += ["%extra0 = getelementptr i8, ptr %out, i64 256",
                                 "%extra1 = getelementptr i8, ptr %out, i64 384",
                                 f"store volatile {wide} %a0, ptr %extra0, align 1",
                                 f"store volatile {wide} %a1, ptr %extra1, align 1"]
                    defs.append(f"define void @{name}(ptr %p, ptr %q, ptr %out) {{\n"
                                + "\n".join(body) + "\nret void\n}")
                    cases.append((name, n, widebits, dstbits, ext0, ext1, shift, shared))
    return "\n".join(defs), cases


@pytest.mark.parametrize("cpu", ["x86-64", "haswell"])
@pytest.mark.parametrize("sorting", ["true", "false"])
def test_mixed_and_shared_average_values(run_cli, tmp_path, cpu, sorting):
    ir, cases = average_variants_module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp",
                          "-mcpu=" + cpu, "-verify-machineinstrs",
                          "-combiner-topological-sorting=" + sorting)
    array = ctypes.c_ubyte * 512
    for name, n, wb, db, e0, e1, shift, shared in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 3, None
        for seed in (0, 173):
            p = bytes((j * 19 + seed) & 255 for j in range(512))
            q = bytes((j * 37 + seed + 3) & 255 for j in range(512))
            pp, qq, out = array(*p), array(*q), array(*([0xcc] * 512))
            fn(pp, qq, out)
            expected = bytearray([0xcc] * 512)
            for j in range(n):
                values = []
                for data, ext in ((p, e0), (q, e1)):
                    bits = db if ext in ("zext", "sext") else wb
                    x = int.from_bytes(data[j * bits // 8:(j + 1) * bits // 8], "little")
                    if ext == "sext" and x >= 1 << (db - 1):
                        x -= 1 << db
                    if ext == "mask":
                        x &= (1 << db) - 1
                    values.append(x & ((1 << wb) - 1))
                a, b = values
                x = a ^ b
                if shift == "ashr" and x >= 1 << (wb - 1):
                    x -= 1 << wb
                avg = ((a | b) - (x >> 1)) & ((1 << wb) - 1)
                expected[j * db // 8:(j + 1) * db // 8] = (avg & ((1 << db)-1)).to_bytes(db//8, "little")
                if shared is True:
                    expected[256+j*wb//8:256+(j+1)*wb//8] = avg.to_bytes(wb//8, "little")
                elif shared == "half":
                    expected[256+j*wb//8:256+(j+1)*wb//8] = ((x >> 1) & ((1 << wb)-1)).to_bytes(wb//8, "little")
                elif shared == "operands":
                    expected[256+j*wb//8:256+(j+1)*wb//8] = a.to_bytes(wb//8, "little")
                    expected[384+j*wb//8:384+(j+1)*wb//8] = b.to_bytes(wb//8, "little")
            assert bytes(out) == expected, name
            assert bytes(pp) == p
            assert bytes(qq) == q


def scalable_truncation_module():
    decls, defs, cases = set(), [], []
    for sb, db in ((16, 8), (32, 16), (64, 32), (32, 8)):
        for k in (2, 4, 8, 16):
            n = k * 2
            src, dst, sub = f"<vscale x {n} x i{sb}>", f"<vscale x {n} x i{db}>", f"<{k} x i{db}>"
            intrinsic = f"llvm.vector.extract.v{k}i{db}.nxv{n}i{db}"
            decls.add(f"declare {sub} @{intrinsic}({dst}, i64 immarg)")
            name = f"scalable_truncate_{sb}_{db}_{k}"
            defs.append(f"define void @{name}(i{sb} %x, ptr %out) {{\n"
                        f"%i = insertelement {src} poison, i{sb} %x, i32 0\n"
                        f"%s = shufflevector {src} %i, {src} poison, <vscale x {n} x i32> zeroinitializer\n"
                        f"%t = trunc {src} %s to {dst}\n"
                        f"%v = call {sub} @{intrinsic}({dst} %t, i64 0)\n"
                        f"store {sub} %v, ptr %out, align 1\nret void\n}}")
            cases.append((name, sb, db, k))
    return "\n".join(sorted(decls) + defs), cases


def test_scalable_splat_truncation_eliminated_before_legalization(run_cli, tmp_path):
    ir, cases = scalable_truncation_module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp", "-mcpu=haswell",
                          "-combiner-topological-sorting=true")
    types = {16: ctypes.c_uint16, 32: ctypes.c_uint32, 64: ctypes.c_uint64}
    array = ctypes.c_ubyte * 128
    for name, sb, db, k in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [types[sb], ctypes.c_void_p], None
        for x in (0, 1, (1 << db)-1, 1 << db, (1 << sb)-1, 0x123456789abcdef0 & ((1 << sb)-1)):
            out = array(*([0xcc] * 128))
            fn(x, out)
            assert bytes(out) == (x & ((1 << db)-1)).to_bytes(db//8, "little") * k + bytes([0xcc]) * (128-k*db//8)


def packed_build_module():
    defs, cases = [], []
    for bits, n, ratio in ((8, 32, 2), (16, 16, 2), (32, 8, 2),
                           (8, 64, 2), (16, 32, 2), (32, 16, 2),
                           (8, 64, 8), (16, 32, 4)):
        for dstbits in sorted(set((bits, bits // 2, 32 if ratio > 2 else bits))):
            if dstbits < 8:
                continue
            if dstbits >= bits * ratio:
                continue
            t, wide, dst = f"<{n} x i{bits}>", f"<{n//ratio} x i{bits*ratio}>", f"<{n//ratio} x i{dstbits}>"
            for shared in ("none", "build", "bitcast"):
                name = f"packed_build_{len(cases)}"
                body, v = [], "poison"
                for j in range(n):
                    body += [f"%p{j} = getelementptr i8, ptr %p, i64 {j*bits//8}",
                             f"%x{j} = load volatile i{bits}, ptr %p{j}, align 1",
                             f"%v{j} = insertelement {t} {v}, i{bits} %x{j}, i32 {j}"]
                    v = f"%v{j}"
                body += [f"%bc = bitcast {t} {v} to {wide}",
                         f"%tr = trunc {wide} %bc to {dst}",
                         f"%sq = mul {dst} %tr, %tr",
                         f"store {dst} %sq, ptr %out, align 1"]
                if shared != "none":
                    body.append("%extra = getelementptr i8, ptr %out, i64 128")
                    body.append(f"store volatile {t if shared == 'build' else wide} {v if shared == 'build' else '%bc'}, ptr %extra, align 1")
                defs.append(f"define void @{name}(ptr %p, ptr %out) {{\n" + "\n".join(body) + "\nret void\n}")
                cases.append((name, bits, n, dstbits, shared, ratio))
    # Floating BUILD_VECTOR lanes deliberately differ from integer truncate
    # lanes while every vector type remains legal with AVX512.
    body, v = [], "poison"
    for j in range(16):
        body += [f"%p{j} = getelementptr i8, ptr %p, i64 {j*4}",
                 f"%x{j} = load volatile float, ptr %p{j}, align 1",
                 f"%v{j} = insertelement <16 x float> {v}, float %x{j}, i32 {j}"]
        v = f"%v{j}"
    body += [f"%bc = bitcast <16 x float> {v} to <8 x i64>",
             "%tr = trunc <8 x i64> %bc to <8 x i32>",
             "%sq = mul <8 x i32> %tr, %tr",
             "store <8 x i32> %sq, ptr %out, align 1"]
    defs.append("define void @packed_float_build(ptr %p, ptr %out) {\n" + "\n".join(body) + "\nret void\n}")
    cases.append(("packed_float_build", 32, 16, 32, "none", 2))
    return "\n".join(defs), cases


@pytest.mark.parametrize("cpu", ["haswell", "skylake-avx512"])
@pytest.mark.parametrize("sorting", ["true", "false"])
def test_packed_build_vector_assembly(run_cli, cpu, sorting):
    ir, cases = packed_build_module()
    result = run_cli("-mtriple=x86_64-unknown-linux-gnu", "-mcpu=" + cpu,
                     "-O2", "-disable-cgp", "-fast-isel=false", "-verify-machineinstrs",
                     "-combiner-topological-sorting=" + sorting,
                     "-o", "-", "-", stdin=ir, timeout=90)
    assert result.exit_code == 0, result.stderr
    for name, *_ in cases:
        assert re.search(rf"^{name}:", result.stdout, re.MULTILINE), name
    assert "vpshufb" in result.stdout or "vpmov" in result.stdout


def test_packed_build_vector_values(run_cli, tmp_path):
    ir, cases = packed_build_module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp", "-mcpu=haswell")
    array = ctypes.c_ubyte * 256
    for name, bits, n, db, shared, ratio in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 2, None
        p = bytes((j * 37 + 173) & 255 for j in range(256))
        pp, out = array(*p), array(*([0xcc] * 256))
        fn(pp, out)
        expected = bytearray([0xcc] * 256)
        expected[:n//ratio*db//8] = b"".join(
            ((int.from_bytes(p[j*bits//8:j*bits//8+db//8], "little") ** 2) & ((1 << db)-1)).to_bytes(db//8, "little")
            for j in range(0, n, ratio))
        if shared != "none":
            expected[128:128+n*bits//8] = p[:n*bits//8]
        assert bytes(out) == expected, name
        assert bytes(pp) == p


def carry_diamond_module():
    defs, decls, cases = [], set(), []
    for bits in (32, 64, 128, 256):
        t = f"i{bits}"
        intrinsic = f"llvm.uadd.with.overflow.i{bits}"
        pair = f"{{ {t}, i1 }}"
        decls.add(f"declare {pair} @{intrinsic}({t}, {t})")
        for dst in (8, 16, 32, 64):
            if dst >= bits:
                continue
            name = f"carry_diamond_{bits}_{dst}"
            defs.append(f"""define void @{name}(ptr %p, ptr %q, ptr %out, i8 %c) {{
  %a = load {t}, ptr %p, align 1
  %b = load {t}, ptr %q, align 1
  %cin = trunc i8 %c to i1
  %ci = zext i1 %cin to {t}
  %x = call {pair} @{intrinsic}({t} %a, {t} %b)
  %sum = extractvalue {pair} %x, 0
  %cx = extractvalue {pair} %x, 1
  %y = call {pair} @{intrinsic}({t} %sum, {t} %ci)
  %total = extractvalue {pair} %y, 0
  %cy = extractvalue {pair} %y, 1
  %carry = or i1 %cx, %cy
  %flag = zext i1 %carry to i8
  %r = trunc {t} %total to i{dst}
  store i{dst} %r, ptr %out, align 1
  %extra = getelementptr i8, ptr %out, i64 64
  store i8 %flag, ptr %extra, align 1
  ret void
}}""")
            cases.append((name, bits, dst))
    return "\n".join(sorted(decls) + defs), cases


@pytest.mark.parametrize("sorting", ["true", "false"])
def test_truncated_add_with_live_carry_out(run_cli, tmp_path, sorting):
    ir, cases = carry_diamond_module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp",
                          "-combiner-topological-sorting=" + sorting)
    array = ctypes.c_ubyte * 128
    for name, bits, db in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 3 + [ctypes.c_uint8], None
        for a, b, c in ((0, 0, 0), (0, 0, 1), ((1 << bits)-1, 0, 1),
                        ((1 << bits)-1, (1 << bits)-1, 1),
                        (1 << (bits-1), (1 << (bits-1))-1, 0)):
            p = array(*a.to_bytes(bits//8, "little"))
            q = array(*b.to_bytes(bits//8, "little"))
            out = array(*([0xcc] * 128))
            fn(p, q, out, c)
            expected = bytearray([0xcc] * 128)
            expected[:db//8] = ((a+b+c) & ((1 << db)-1)).to_bytes(db//8, "little")
            expected[64] = int(a+b+c >= 1 << bits)
            assert bytes(out) == expected, (name, a, b, c)


def test_truncate_saturated_subtraction_without_extension(run_cli, tmp_path):
    ir = """
declare <16 x i16> @llvm.usub.sat.v16i16(<16 x i16>, <16 x i16>)
define void @raw_usubsat(ptr %p, ptr %q, ptr %out) {
  %a = load <16 x i16>, ptr %p, align 1
  %b = load <16 x i16>, ptr %q, align 1
  %s = call <16 x i16> @llvm.usub.sat.v16i16(<16 x i16> %a, <16 x i16> %b)
  %r = trunc <16 x i16> %s to <16 x i8>
  store <16 x i8> %r, ptr %out, align 1
  ret void
}
"""
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp", "-mcpu=haswell")
    fn = lib.raw_usubsat
    fn.argtypes, fn.restype = [ctypes.c_void_p] * 3, None
    array = ctypes.c_uint16 * 16
    a = array(*[0, 1, 255, 256, 65535, 32768, 17, 300] * 2)
    b = array(*[1, 0, 257, 1, 32768, 65535, 18, 12] * 2)
    out = (ctypes.c_ubyte * 32)(*([0xcc] * 32))
    fn(a, b, out)
    assert bytes(out) == bytes(max(x-y, 0) & 255 for x, y in zip(a, b)) + bytes([0xcc] * 16)


def saturated_subtract_variants():
    decls, defs, cases = set(), [], []
    for n, wb, db in ((16, 32, 8), (8, 32, 16), (16, 64, 8), (8, 64, 16)):
        wide, dst = f"<{n} x i{wb}>", f"<{n} x i{db}>"
        intrinsic = f"llvm.usub.sat.v{n}i{wb}"
        decls.add(f"declare {wide} @{intrinsic}({wide}, {wide})")
        for lb in sorted(set((db, db * 2, wb))):
            name = f"saturated_subtract_{n}_{wb}_{db}_{lb}"
            narrow = f"<{n} x i{lb}>"
            body = [f"%in = load {narrow}, ptr %p, align 1",
                    f"%b = load {wide}, ptr %q, align 1"]
            lhs = "%in"
            if lb != wb:
                body.append(f"%a = zext {narrow} %in to {wide}")
                lhs = "%a"
            body += [f"%s = call {wide} @{intrinsic}({wide} {lhs}, {wide} %b)",
                     f"%r = trunc {wide} %s to {dst}",
                     f"store {dst} %r, ptr %out, align 1"]
            defs.append(f"define void @{name}(ptr %p, ptr %q, ptr %out) {{\n" + "\n".join(body) + "\nret void\n}")
            cases.append((name, n, wb, db, lb))
    return "\n".join(sorted(decls) + defs), cases


@pytest.mark.parametrize("sorting", ["true", "false"])
def test_saturated_subtract_with_larger_extended_lhs(run_cli, tmp_path, sorting):
    ir, cases = saturated_subtract_variants()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp", "-mcpu=haswell",
                          "-combiner-topological-sorting=" + sorting)
    array = ctypes.c_ubyte * 128
    for name, n, wb, db, lb in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 3, None
        for seed in (0, 173):
            p = bytes((j*19+seed) & 255 for j in range(128))
            q = bytes((j*31+seed+3) & 255 for j in range(128))
            pp, qq, out = array(*p), array(*q), array(*([0xcc]*128))
            fn(pp, qq, out)
            expected = bytearray([0xcc]*128)
            for j in range(n):
                a = int.from_bytes(p[j*lb//8:(j+1)*lb//8], "little")
                b = int.from_bytes(q[j*wb//8:(j+1)*wb//8], "little")
                expected[j*db//8:(j+1)*db//8] = (max(a-b, 0) & ((1 << db)-1)).to_bytes(db//8, "little")
            assert bytes(out) == expected, name


@pytest.mark.parametrize("sorting", ["true", "false"])
def test_truncate_bitcast_of_floating_build_arguments(run_cli, sorting):
    args = ", ".join(f"double %a{j}" for j in range(8))
    lines, v = [], "zeroinitializer"
    for j in range(8):
        lines.append(f"%v{j} = insertelement <8 x double> {v}, double %a{j}, i32 {j}")
        v = f"%v{j}"
    lines += [f"%bc = bitcast <8 x double> {v} to <8 x i64>",
              "%tr = trunc <8 x i64> %bc to <8 x i32>",
              "%sq = mul <8 x i32> %tr, %tr",
              "ret <8 x i32> %sq"]
    ir = f"define <8 x i32> @floating_build({args}) {{\n" + "\n".join(lines) + "\n}"
    result = run_cli("-mtriple=x86_64-unknown-linux-gnu", "-mcpu=skylake-avx512",
                     "-O2", "-fast-isel=false", "-disable-cgp", "-verify-machineinstrs",
                     "-combiner-topological-sorting=" + sorting,
                     "-o", "-", "-", stdin=ir)
    assert result.exit_code == 0, result.stderr
    assert "floating_build:" in result.stdout
    assert "vpmulld" in result.stdout
    assert "vpmovqd" in result.stdout
    for skip in range(1, 61):
        first = "0" if skip == 1 else f"0-{skip-1}"
        result = run_cli("-mtriple=x86_64-unknown-linux-gnu", "-mcpu=skylake-avx512",
                         "-O2", "-fast-isel=false", "-disable-cgp", "-verify-machineinstrs",
                         "-combiner-topological-sorting=" + sorting,
                         f"-debug-counter=dagcombine={first}:{skip+4}-100000",
                         "-o", "-", "-", stdin=ir)
        assert result.exit_code == 0, (skip, result.stderr)
        assert "floating_build:" in result.stdout
        assert "vpmulld" in result.stdout, (skip, result.stdout)


@pytest.mark.parametrize("sb0,sb1,wb", [(8, 8, 16), (16, 8, 32), (8, 16, 32)])
def test_average_values_with_selected_dag_combines(run_cli, tmp_path, sb0, sb1, wb):
    # LLVM exposes this option for reducing optimizer reproducers. Keep a
    # signed shift live while selectively postponing early DAG combines.
    ones = "<" + ", ".join([f"i{wb} 1"] * 16) + ">"
    ir = f"""
define void @ceil_shared_shift(ptr %p, ptr %q, ptr %out) {{
  %x = load <16 x i{sb0}>, ptr %p, align 1
  %y = load <16 x i{sb1}>, ptr %q, align 1
  %a = zext <16 x i{sb0}> %x to <16 x i{wb}>
  %b = zext <16 x i{sb1}> %y to <16 x i{wb}>
  %xor = xor <16 x i{wb}> %a, %b
  %half = ashr <16 x i{wb}> %xor, {ones}
  %or = or <16 x i{wb}> %a, %b
  %avg = sub <16 x i{wb}> %or, %half
  %tr = trunc <16 x i{wb}> %avg to <16 x i8>
  store <16 x i8> %tr, ptr %out, align 1
  %extra = getelementptr i8, ptr %out, i64 64
  store volatile <16 x i{wb}> %half, ptr %extra, align 1
  ret void
}}
"""
    array = ctypes.c_ubyte * 128
    for skip in range(1, 41):
        for length in (1, 2, 4):
            directory = tmp_path / f"combine_{skip}_{length}"
            directory.mkdir()
            first = "0" if skip == 1 else f"0-{skip-1}"
            chunks = f"{first}:{skip+length}-100000"
            lib = compile_library(run_cli, directory, ir, "-O2", "-disable-cgp",
                                  "-mcpu=haswell", "-debug-counter=dagcombine=" + chunks)
            fn = lib.ceil_shared_shift
            fn.argtypes, fn.restype = [ctypes.c_void_p] * 3, None
            for seed in (0, 173):
                p = bytes((j*19+seed) & 255 for j in range(128))
                q = bytes((j*37+seed+3) & 255 for j in range(128))
                pp, qq, out = array(*p), array(*q), array(*([0xcc]*128))
                fn(pp, qq, out)
                expected = bytearray([0xcc]*128)
                aa = [int.from_bytes(p[j*sb0//8:(j+1)*sb0//8], "little") for j in range(16)]
                bb = [int.from_bytes(q[j*sb1//8:(j+1)*sb1//8], "little") for j in range(16)]
                expected[:16] = bytes(((a+b+1)//2) & 255 for a, b in zip(aa, bb))
                expected[64:64+16*wb//8] = b"".join(((a^b)//2).to_bytes(wb//8, "little") for a, b in zip(aa, bb))
                assert bytes(out) == expected, (skip, length)

import math
from test_r1_floating import fcompare


# ---- targeted: DAGCombiner__getMinMaxOpcodeForCompareFold_llvm_SDValue_llvm_SDValue_bool_llvm_ISD_CondCode_unsigned_int_llvm_SelectionDAG_bool_bool ----
# Exercise FP compare/minmax folds through llc's IR-to-object interface.
PREDICATES = ("olt", "ole", "ogt", "oge", "ult", "ule", "ugt", "uge")


def compare_module(shapes=(("float", 1), ("double", 1), ("float", 4), ("double", 2))):
    definitions, cases = [], []
    for fp, lanes in shapes:
        vt = fp if lanes == 1 else f"<{lanes} x {fp}>"
        bt = "i1" if lanes == 1 else f"<{lanes} x i1>"
        it = "i32" if lanes == 1 else f"<{lanes} x i32>"
        for flags in ("", "nnan "):
            for logic in ("and", "or"):
                for pred in PREDICATES:
                    name = f"compare_{fp}_{lanes}_{flags.strip() or 'nan'}_{logic}_{pred}"
                    definitions.append(f"""
define void @{name}(ptr %pa, ptr %pb, ptr %pc, ptr %out) {{
  %a = load {vt}, ptr %pa, align 1
  %b = load {vt}, ptr %pb, align 1
  %c = load {vt}, ptr %pc, align 1
  %left = fcmp {flags}{pred} {vt} %a, %c
  %right = fcmp {flags}{pred} {vt} %b, %c
  %both = {logic} {bt} %left, %right
  %result = zext {bt} %both to {it}
  store {it} %result, ptr %out, align 1
  ret void
}}
""")
                    cases.append((name, fp, lanes, flags, logic, pred))
    return "\n".join(definitions), cases


@pytest.mark.parametrize("cpu", ("x86-64", "haswell"))
def test_fp_compare_logic_results(run_cli, tmp_path, cpu):
    ir, cases = compare_module()
    library = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp",
                              f"-mcpu={cpu}")
    for name, fp, lanes, flags, logic, pred in cases:
        array = (ctypes.c_float if fp == "float" else ctypes.c_double) * lanes
        out_type = ctypes.c_uint32 * (lanes + 1)
        fn = getattr(library, name)
        fn.argtypes = [ctypes.c_void_p] * 4
        fn.restype = None
        triples = [(-2., 3., 1.), (3., -2., 1.), (1., 1., 1.),
                   (0., -0., 0.), (math.inf, -math.inf, 7.)]
        if not flags:
            triples += [(math.nan, 1., 2.), (1., math.nan, 2.),
                        (1., 2., math.nan), (math.nan, math.nan, 2.)]
        for triple in triples:
            values = [[triple[(i + lane) % 3] for lane in range(lanes)]
                      for i in range(3)]
            args = [array(*v) for v in values]
            out = out_type(*([99] * (lanes + 1)))
            fn(*args, out)
            expected = []
            for a, b, c in zip(*values):
                left, right = fcompare(a, c, pred), fcompare(b, c, pred)
                expected.append(int(left and right if logic == "and" else left or right))
            assert list(out) == expected + [99], (name, triple)


@pytest.mark.parametrize("options,shapes", [
    (("-mcpu=x86-64",), (("half", 1), ("x86_fp80", 1), ("fp128", 1))),
    (("-mcpu=skylake-avx512",), (("float", 8), ("float", 16), ("double", 4), ("double", 8))),
    (("-mcpu=sapphirerapids",), (("half", 1), ("half", 8), ("half", 16), ("half", 32))),
    (("-mcpu=x86-64", "-mattr=+avx10.2-512"),
     (("half", 1), ("float", 1), ("double", 1), ("float", 16), ("double", 8))),
])
def test_fp_compare_logic_target_features(run_cli, options, shapes):
    ir, cases = compare_module(shapes)
    result = run_cli("-mtriple=x86_64-unknown-linux-gnu", "-O2", "-disable-cgp",
                     "-fast-isel=false", "-filetype=asm", *options,
                     "-o", "-", "-", stdin=ir, timeout=90)
    assert result.exit_code == 0, result.stderr
    # Each independent compare/logic function must survive code generation.
    for name, *_ in cases:
        assert re.search(rf"^{re.escape(name)}:", result.stdout, re.MULTILINE), name
    assert re.search(r"\b(?:v?u?comis[sdh]|v?cmpp[sdh]|v?cmp[a-z]*p[sdh]|fucom[a-z]*|callq?)\b",
                     result.stdout), result.stdout


@pytest.mark.parametrize("triple", ("aarch64-unknown-linux-gnu", "riscv64-unknown-linux-gnu"))
def test_minmax_target_unavailable(run_cli, triple):
    result = run_cli(f"-mtriple={triple}", "-o", "-", "-",
                     stdin="define i32 @probe() { ret i32 0 }\n")
    assert result.exit_code != 0
    assert "unable to get target" in result.stderr.lower(), result.stderr

# ---- targeted: DAGCombiner__anonymous_namespace_DAGCombiner_visitPTRADD_llvm_SDNode ----
# User-facing pointer arithmetic probes for DAGCombiner::visitPTRADD.
# 
# The shipped X86 backend inherits shouldPreservePtrArith() == false, so
# getMemBasePlusOffset creates ADD, not PTRADD. These tests exercise the relevant
# IR shapes and check their compiled behavior; unreachable.md records the gate.
def pointer_module(bits=64):
    integer = f"i{bits}"
    bodies = {
        "zero_offset": "%r = getelementptr i8, ptr %p, {t} 0",
        "null_base": "%r = getelementptr i8, ptr null, {t} %x",
        "dynamic": "%r = getelementptr i8, ptr %p, {t} %x",
        "two_constants": (
            "%a = getelementptr i8, ptr %p, {t} 13\n"
            "%r = getelementptr i8, ptr %a, {t} 29"
        ),
        "constant_dynamic": (
            "%a = getelementptr i8, ptr %p, {t} 13\n"
            "%r = getelementptr i8, ptr %a, {t} %x"
        ),
        "dynamic_constant": (
            "%a = getelementptr i8, ptr %p, {t} %x\n"
            "%r = getelementptr i8, ptr %a, {t} 29"
        ),
        "two_dynamic": (
            "%a = getelementptr i8, ptr %p, {t} %x\n"
            "%r = getelementptr i8, ptr %a, {t} %y"
        ),
        "shared_inner": (
            "%a = getelementptr i8, ptr %p, {t} 13\n"
            "store volatile ptr %a, ptr %out\n"
            "%r = getelementptr i8, ptr %a, {t} %x"
        ),
        "sum_constant_right": (
            "%sum = add {t} %x, 29\n"
            "%r = getelementptr i8, ptr %p, {t} %sum"
        ),
        "sum_constant_left": (
            "%sum = add {t} 29, %x\n"
            "%r = getelementptr i8, ptr %p, {t} %sum"
        ),
        "sum_dynamic": (
            "%sum = add {t} %x, %y\n"
            "%r = getelementptr i8, ptr %p, {t} %sum"
        ),
        "sum_shared": (
            "%sum = add {t} %x, 29\n"
            "store volatile {t} %sum, ptr %out\n"
            "%r = getelementptr i8, ptr %p, {t} %sum"
        ),
        "sum_nuw": (
            "%sum = add nuw {t} %x, 29\n"
            "%r = getelementptr inbounds nuw i8, ptr %p, {t} %sum"
        ),
        "disjoint": (
            "%address = ptrtoint ptr %p to {t}\n"
            "%aligned = and {t} %address, -256\n"
            "%base = inttoptr {t} %aligned to ptr\n"
            "%offset = and {t} %x, 255\n"
            "%r = getelementptr i8, ptr %base, {t} %offset"
        ),
        "global_dynamic_constant": (
            "%a = getelementptr i8, ptr @buffer, {t} %x\n"
            "%r = getelementptr i8, ptr %a, {t} 29"
        ),
    }
    definitions = ["@buffer = global [4096 x i8] zeroinitializer, align 256"]
    for name, body in bodies.items():
        definitions.append(
            f"define {integer} @{name}(ptr %p, {integer} %x, "
            f"{integer} %y, ptr %out) {{\n"
            + body.format(t=integer)
            + f"\n%value = ptrtoint ptr %r to {integer}\nret {integer} %value\n}}"
        )
    return "\n".join(definitions), tuple(bodies)


@pytest.mark.parametrize("opt", ["-O0", "-O2"])
def test_pointer_shapes_execute_correctly(run_cli, tmp_path, opt):
    ir, names = pointer_module()
    lib = compile_library(run_cli, tmp_path, ir, opt, "-disable-cgp",
                          "-verify-machineinstrs")
    memory = (ctypes.c_ubyte * 4096)()
    base = ctypes.addressof(memory) + 1024
    global_base = ctypes.addressof((ctypes.c_ubyte * 4096).in_dll(lib, "buffer"))
    for x, y in [(0, 0), (7, 11), (255, 17), (-13, 23), (-29, -31)]:
        expected = {
            "zero_offset": base,
            "null_base": x,
            "dynamic": base + x,
            "two_constants": base + 42,
            "constant_dynamic": base + 13 + x,
            "dynamic_constant": base + x + 29,
            "two_dynamic": base + x + y,
            "shared_inner": base + 13 + x,
            "sum_constant_right": base + x + 29,
            "sum_constant_left": base + x + 29,
            "sum_dynamic": base + x + y,
            "sum_shared": base + x + 29,
            "sum_nuw": base + x + 29,
            "disjoint": (base & ~255) + (x & 255),
            "global_dynamic_constant": global_base + x + 29,
        }
        for name in names:
            # NUW arguments and the inbounds result must stay in the allocation.
            if name == "sum_nuw" and x < 0:
                continue
            function = getattr(lib, name)
            function.argtypes = [ctypes.c_void_p, ctypes.c_int64,
                                 ctypes.c_int64, ctypes.c_void_p]
            function.restype = ctypes.c_uint64
            out = ctypes.c_uint64(0)
            assert function(base, x, y, ctypes.byref(out)) == (
                expected[name] & ((1 << 64) - 1)
            ), (name, x, y)
            if name == "shared_inner":
                assert out.value == base + 13
            elif name == "sum_shared":
                assert out.value == (x + 29) & ((1 << 64) - 1)


@pytest.mark.parametrize("bits,triple", [
    (32, "i386-unknown-linux-gnu"),
    (64, "x86_64-unknown-linux-gnu"),
])
@pytest.mark.parametrize("model,relocation", [
    ("small", "static"), ("small", "pic"), ("large", "static"),
])
def test_pointer_shapes_compile_for_available_targets(run_cli, bits, triple,
                                                       model, relocation):
    ir, names = pointer_module(bits)
    result = run_cli(f"-mtriple={triple}", f"-code-model={model}",
                     f"-relocation-model={relocation}", "-O2",
                     "-fast-isel=false", "-disable-cgp", "-verify-machineinstrs",
                     "-o", "-", "-", stdin=ir)
    assert result.exit_code == 0, result.stderr
    for name in names:
        assert re.search(rf"^{name}:", result.stdout, re.MULTILINE), name
    assert re.search(r"\bret[lq]?\b", result.stdout), result.stdout
    assert "buffer" in result.stdout


@pytest.mark.parametrize("triple", [
    "aarch64-unknown-linux-gnu", "amdgcn-amd-amdhsa",
])
def test_ptradd_capable_backends_are_unavailable(run_cli, triple):
    ir, _ = pointer_module()
    result = run_cli(f"-mtriple={triple}", "-O2", "-fast-isel=false",
                     "-o", "-", "-", stdin=ir)
    assert result.exit_code != 0
    assert "unable to get target for" in result.stderr, result.stderr
    assert triple in result.stderr, result.stderr

from test_r2_memory_chains import aligned_bytes
from test_r2_memory_chains import test_alias_metadata_and_lifetime_chains as _check_memory_chains


# ---- targeted: DAGCombiner__anonymous_namespace_DAGCombiner_mayAlias_llvm_SDNode_llvm_SDNode_const_lambda_llvm_SDNode_1_operator_llvm_SDNode_const ----
# Exercise DAG memory alias decisions through llc and executable objects.
@pytest.mark.parametrize("options", [
    ("-O2", "-disable-cgp", "-combiner-global-alias-analysis", "-combiner-use-tbaa"),
    ("-O3", "-combiner-global-alias-analysis=false", "-combiner-use-tbaa=false"),
])
def test_alias_metadata_and_lifetime_execution(run_cli, tmp_path, options):
    # The helper runs llc, links its object, and checks loads, stores and
    # lifetime-delimited stack objects against a byte-for-byte memory oracle.
    _check_memory_chains(run_cli, tmp_path, options)


def atomic_module():
    functions = []
    for load_atomic, store_atomic in ((True, True), (True, False), (False, True)):
        name = f"atomic_{int(load_atomic)}_{int(store_atomic)}"
        load = "load atomic i128, ptr %p monotonic" if load_atomic else "load volatile i128, ptr %p"
        store = "store atomic i128 %value, ptr %q monotonic" if store_atomic else "store volatile i128 %value, ptr %q"
        functions.append(f"""
define i64 @{name}(ptr %p, ptr %q, i64 %lo, i64 %hi) {{
  %l = zext i64 %lo to i128
  %h = zext i64 %hi to i128
  %hs = shl i128 %h, 64
  %value = or i128 %l, %hs
  %first = {load}, align 16
  {store}, align 16
  %second = {load}, align 16
  %diff = xor i128 %first, %second
  %a = trunc i128 %diff to i64
  %shift = lshr i128 %diff, 64
  %b = trunc i128 %shift to i64
  %r = xor i64 %a, %b
  ret i64 %r
}}
""")
    return "\n".join(functions)


def test_atomic_vector_lowering_preserves_aliasing(run_cli, tmp_path):
    # X86 lowers AVX i128 atomic accesses to LOAD/STORE nodes with atomic MMOs.
    lib = compile_library(run_cli, tmp_path, atomic_module(), "-O2", "-mcpu=haswell",
                          "-disable-cgp", "-verify-machineinstrs",
                          "-combiner-global-alias-analysis")
    lo, hi = 0x123456789ABCDEF0, 0xFEDCBA9876543210
    initial = bytes(range(16))
    value = lo.to_bytes(8, "little") + hi.to_bytes(8, "little")
    for name in ("atomic_1_1", "atomic_1_0", "atomic_0_1"):
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint64, ctypes.c_uint64]
        fn.restype = ctypes.c_uint64
        for aliases in (False, True):
            pb, p = aligned_bytes(initial)
            qb, q = (pb, p) if aliases else aligned_bytes(bytes([0xCC] * 16))
            expected = (int.from_bytes(initial[:8], "little") ^ lo ^
                        int.from_bytes(initial[8:], "little") ^ hi) if aliases else 0
            assert fn(p, q, lo, hi) == expected, (name, aliases)
            assert bytes(q) == value
            assert bytes(p) == (value if aliases else initial)


@pytest.mark.parametrize("use_aa", [True, False])
def test_invariant_and_volatile_reads(run_cli, tmp_path, use_aa):
    functions = []
    for first_invariant in (False, True):
        md = [", !invariant.load !0" if flag else "" for flag in
              (first_invariant, not first_invariant)]
        functions.append(f"""
define i64 @reads_{int(first_invariant)}(ptr %p, ptr %q) {{
  %a = load {"volatile " if first_invariant else ""}i64, ptr %p, align 8{md[0]}
  %b = load {"" if first_invariant else "volatile "}i64, ptr %q, align 8{md[1]}
  %r = xor i64 %a, %b
  ret i64 %r
}}
""")
    lib = compile_library(run_cli, tmp_path, "!0 = !{}\n" + "\n".join(functions),
                          "-O2", "-disable-cgp", "-verify-machineinstrs",
                          f"-combiner-global-alias-analysis={str(use_aa).lower()}")
    for name in ("reads_0", "reads_1"):
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        fn.restype = ctypes.c_uint64
        for a, b in ((0, 0), (17, 91), (0xFEDCBA9876543210, 0x123456789ABCDEF0)):
            p, q = ctypes.c_uint64(a), ctypes.c_uint64(b)
            assert fn(ctypes.byref(p), ctypes.byref(q)) == a ^ b


@pytest.mark.parametrize("use_aa", [True, False])
def test_dynamic_vector_extract_and_store(run_cli, tmp_path, use_aa):
    ir = """
define i32 @extract_store(ptr %p, ptr %q, i32 %index) {
  %v = load <8 x i32>, ptr %q, align 1
  %i = and i32 %index, 7
  %x = extractelement <8 x i32> %v, i32 %i
  store i32 %x, ptr %p, align 4
  ret i32 %x
}
"""
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp", "-mcpu=x86-64",
                          "-verify-machineinstrs",
                          f"-combiner-global-alias-analysis={str(use_aa).lower()}")
    fn = lib.extract_store
    fn.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32]
    fn.restype = ctypes.c_uint32
    for index in (0, 3, 7, 12, 0xFFFFFFFF):
        q = (ctypes.c_uint32 * 8)(*[0x12340000 + i * 91 for i in range(8)])
        initial = list(q)
        p = ctypes.c_uint32(0xDEADBEEF)
        expected = q[index & 7]
        assert fn(ctypes.byref(p), q, index) == expected
        assert p.value == expected
        assert list(q) == initial
        assert fn(ctypes.byref(q, 4), q, index) == expected
        initial[1] = expected
        assert list(q) == initial


@pytest.mark.parametrize("topological", [True, False])
def test_eliminated_scalable_accesses(run_cli, tmp_path, topological):
    # These vectors disappear before type legalization, so even the x86-only
    # compiler can accept them. Reverse traversal compares the dead load with
    # a following store before removing it; normal traversal also sees the
    # live load in the load/store-back pair.
    ir = """
define void @dead_scalable(ptr %p, ptr %q, i64 %x) {
  %v = load <vscale x 4 x i32>, ptr %p, align 8
  store volatile i64 %x, ptr %q, align 8
  ret void
}
define void @scalable_noop(ptr %p, ptr %q, i64 %x) {
  store i64 %x, ptr %q, align 8
  %v = load <vscale x 4 x i32>, ptr %p, align 8
  store <vscale x 4 x i32> %v, ptr %p, align 8
  ret void
}
define void @aggregate_then_noop(ptr %p, ptr %q, i64 %x) {
  %a = insertvalue {i64, i64} poison, i64 %x, 0
  %b = insertvalue {i64, i64} %a, i64 91, 1
  store {i64, i64} %b, ptr %q, align 16
  %v = load <vscale x 4 x i32>, ptr %p, align 16
  store <vscale x 4 x i32> %v, ptr %p, align 16
  ret void
}
define void @dead_scalable_then_aggregate(ptr %p, ptr %q, i64 %x) {
  %v = load <vscale x 4 x i32>, ptr %p, align 16
  %a = insertvalue {i64, i64} poison, i64 %x, 0
  %b = insertvalue {i64, i64} %a, i64 91, 1
  store {i64, i64} %b, ptr %q, align 16
  ret void
}
"""
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp",
                          "-verify-machineinstrs", "-combiner-global-alias-analysis",
                          f"-combiner-topological-sorting={str(topological).lower()}",
                          "-combiner-store-merging=false")
    for name in ("dead_scalable", "scalable_noop", "aggregate_then_noop",
                 "dead_scalable_then_aggregate"):
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint64]
        fn.restype = None
        for aliases in (False, True):
            pb, p = aligned_bytes(bytes(range(64)))
            qb, q = (pb, p) if aliases else aligned_bytes(bytes([0xCC] * 64))
            expected_p, expected_q = bytearray(p), bytearray(q)
            value = 0x123456789ABCDEF0
            expected_q[:8] = value.to_bytes(8, "little")
            if "aggregate" in name:
                expected_q[8:16] = (91).to_bytes(8, "little")
            if aliases:
                expected_p = expected_q
            fn(p, q, value)
            assert bytes(q) == expected_q, (name, aliases)
            assert bytes(p) == expected_p, (name, aliases)


@pytest.mark.parametrize("huge_first", [True, False])
@pytest.mark.parametrize("topological", [True, False])
def test_lifetime_sizes_beyond_location_size_limit(run_cli, huge_first, topological):
    # LocationSize degrades enormous frame-object sizes to unknown. Stop at
    # MIR after instruction selection, before laying out this stack frame.
    size = 1 << 62
    first, second = ("a", "b") if huge_first else ("b", "a")
    ir = f"""
declare void @llvm.lifetime.start.p0(ptr)
declare void @llvm.lifetime.end.p0(ptr)
define i64 @huge_lifetimes(i64 %x) {{
  %a = alloca [{size} x i8], align 16
  %b = alloca [16 x i8], align 16
  call void @llvm.lifetime.start.p0(ptr %a)
  call void @llvm.lifetime.start.p0(ptr %b)
  store volatile i64 %x, ptr %a, align 16
  store volatile i64 91, ptr %b, align 16
  %v = load volatile i64, ptr %b, align 16
  call void @llvm.lifetime.end.p0(ptr %{first})
  call void @llvm.lifetime.end.p0(ptr %{second})
  ret i64 %v
}}
"""
    result = run_cli("-mtriple=x86_64-unknown-linux-gnu", "-O2", "-disable-cgp",
                     "-fast-isel=false", "-verify-machineinstrs",
                     "-stop-after=finalize-isel", "-combiner-global-alias-analysis",
                     f"-combiner-topological-sorting={str(topological).lower()}",
                     "-o", "-", "-", stdin=ir)
    assert result.exit_code == 0, result.stderr
    assert re.search(rf"name: a,.*?size: {size}\b", result.stdout, re.DOTALL)
    body = result.stdout.split("body:             |", 1)[1]
    assert "volatile store (s64) into %ir.a" in body
    assert "volatile store (s64) into %ir.b" in body
    assert "volatile dereferenceable load (s64) from %ir.b" in body
    assert body.count("LIFETIME_START") == 2
    assert body.count("LIFETIME_END") == 2
    assert "RET 0, $rax" in body


def test_unknown_lifetime_size_in_windows_fixed_catch_objects(run_cli):
    # Win64 allocates catch objects as fixed frame indices with provisional
    # offset zero. Unlike ordinary alloca indices, their disjointness is not
    # established when one lifetime's size cannot fit LocationSize.
    ir = """
declare i32 @__CxxFrameHandler3(...)
declare void @may_throw()
declare void @llvm.lifetime.start.p0(ptr)
declare void @llvm.lifetime.end.p0(ptr)
define void @win64_fixed_lifetime() personality ptr @__CxxFrameHandler3 {
entry:
  %a = alloca [4611686018427387904 x i8], align 16
  %b = alloca [16 x i8], align 16
  invoke void @may_throw() to label %done unwind label %dispatch
dispatch:
  %cs = catchswitch within none [label %catch_a, label %catch_b] unwind to caller
catch_a:
  %cp = catchpad within %cs [ptr null, i32 64, ptr %a]
  call void @llvm.lifetime.start.p0(ptr %a)
  call void @llvm.lifetime.start.p0(ptr %b)
  call void @llvm.lifetime.end.p0(ptr %a)
  call void @llvm.lifetime.end.p0(ptr %b)
  catchret from %cp to label %done
catch_b:
  %cpb = catchpad within %cs [ptr null, i32 64, ptr %b]
  catchret from %cpb to label %done
done:
  ret void
}
"""
    result = run_cli("-mtriple=x86_64-pc-windows-msvc", "-O2", "-disable-cgp",
                     "-fast-isel=false", "-verify-machineinstrs",
                     "-stop-after=finalize-isel", "-combiner-global-alias-analysis",
                     "-o", "-", "-", stdin=ir)
    assert result.exit_code == 0, result.stderr
    fixed_stack = result.stdout.split("fixedStack:", 1)[1].split("stack:", 1)[0]
    assert "size: 4611686018427387904" in fixed_stack
    assert "size: 16," in fixed_stack
    assert fixed_stack.count("isAliased: true") == 2
    body = result.stdout.split("body:             |", 1)[1]
    assert body.count("LIFETIME_START %fixed-stack.") == 2
    assert body.count("LIFETIME_END %fixed-stack.") == 2
    assert body.count("CATCHRET") == 2

# ---- targeted: DAGCombiner__canFoldInAddressingMode_llvm_SDNode_llvm_SDNode_llvm_SelectionDAG_llvm_TargetLowering_const ----
# Check addressing-mode decisions through llc's IR-to-assembly interface.
def address_module(offset):
    return f"""
declare <4 x i32> @llvm.masked.load.v4i32.p0(ptr, <4 x i1>, <4 x i32>)
declare void @llvm.masked.store.v4i32.p0(<4 x i32>, ptr, <4 x i1>)

define i32 @ordinary_load(ptr align 64 %base, i64 %index) {{
  %low = and i64 %index, 63
  %address = getelementptr i8, ptr %base, i64 {offset}
  %value = load i32, ptr %address, align 1
  ret i32 %value
}}
define void @ordinary_store(ptr align 64 %base, i64 %index, i32 %value) {{
  %low = and i64 %index, 63
  %address = getelementptr i8, ptr %base, i64 {offset}
  store i32 %value, ptr %address, align 1
  ret void
}}
define void @store_address(ptr align 64 %base, i64 %index, ptr %out) {{
  %low = and i64 %index, 63
  %address = getelementptr i8, ptr %base, i64 {offset}
  store ptr %address, ptr %out, align 8
  ret void
}}
define <4 x i32> @masked_load(ptr align 64 %base, i64 %index, <4 x i1> %mask) {{
  %low = and i64 %index, 63
  %address = getelementptr i8, ptr %base, i64 {offset}
  %value = call <4 x i32> @llvm.masked.load.v4i32.p0(ptr %address, <4 x i1> %mask, <4 x i32> zeroinitializer)
  ret <4 x i32> %value
}}
define void @masked_store(ptr align 64 %base, i64 %index, <4 x i1> %mask, <4 x i32> %value) {{
  %low = and i64 %index, 63
  %address = getelementptr i8, ptr %base, i64 {offset}
  call void @llvm.masked.store.v4i32.p0(<4 x i32> %value, ptr %address, <4 x i1> %mask)
  ret void
}}
define ptr @return_address(ptr align 64 %base, i64 %index) {{
  %low = and i64 %index, 63
  %address = getelementptr i8, ptr %base, i64 {offset}
  ret ptr %address
}}
"""


@pytest.mark.parametrize("offset", ["4", "%low"], ids=["immediate", "register"])
@pytest.mark.parametrize("cpu,masked_opcode", [
    ("haswell", "vpmaskmovd"),
    ("skylake-avx512", "vmovdqu32"),
])
def test_disjoint_pointer_offsets(run_cli, offset, cpu, masked_opcode):
    result = run_cli(
        "-mtriple=x86_64-unknown-linux-gnu", f"-mcpu={cpu}", "-O2",
        "-fast-isel=false", "-disable-cgp", "-verify-machineinstrs",
        "-o", "-", "-", stdin=address_module(offset),
    )
    assert result.exit_code == 0, result.stderr
    for name in ("ordinary_load", "ordinary_store", "store_address",
                 "masked_load", "masked_store", "return_address"):
        assert re.search(rf"^{name}:", result.stdout, re.M), result.stdout
    bodies = {
        name: result.stdout.split(name + ":", 1)[1].split(".Lfunc_end", 1)[0]
        for name in ("ordinary_load", "ordinary_store", "store_address",
                     "masked_load", "masked_store", "return_address")
    }
    for name in ("masked_load", "masked_store"):
        assert masked_opcode in bodies[name], bodies[name]
    assert re.search(r"\bmovl\b", bodies["ordinary_load"]), bodies["ordinary_load"]
    assert re.search(r"\bmovl\b", bodies["ordinary_store"]), bodies["ordinary_store"]
    if offset == "4":
        for name in ("ordinary_load", "ordinary_store", "masked_load", "masked_store"):
            assert "4(%rdi)" in bodies[name], bodies[name]
    for body in bodies.values():
        assert "retq" in body, body


@pytest.mark.parametrize("offset", [8, -8], ids=["increment", "decrement"])
@pytest.mark.parametrize("options", [(), ("-force-legal-indexing",)],
                         ids=["default", "indexing-flag"])
def test_live_pre_and_post_update_values(run_cli, tmp_path, offset, options):
    # Extra pointer uses would make pre/post-indexing profitable on a target
    # that supports it. X86 rejects both combines at getCombineLoadStoreParts.
    ir = f"""
define ptr @pre_load(ptr %base, ptr %out) {{
  %next = getelementptr i8, ptr %base, i64 {offset}
  %value = load volatile i64, ptr %next, align 8
  store i64 %value, ptr %out, align 8
  ret ptr %next
}}
define ptr @post_load(ptr %base, ptr %out) {{
  %value = load volatile i64, ptr %base, align 8
  store i64 %value, ptr %out, align 8
  %next = getelementptr i8, ptr %base, i64 {offset}
  ret ptr %next
}}
define ptr @pre_store(ptr %base, i64 %value) {{
  %next = getelementptr i8, ptr %base, i64 {offset}
  store volatile i64 %value, ptr %next, align 8
  ret ptr %next
}}
define ptr @post_store(ptr %base, i64 %value) {{
  store volatile i64 %value, ptr %base, align 8
  %next = getelementptr i8, ptr %base, i64 {offset}
  ret ptr %next
}}
define ptr @subtract_load(ptr %base, i64 %offset, ptr %out) {{
  %integer = ptrtoint ptr %base to i64
  %difference = sub i64 %integer, %offset
  %next = inttoptr i64 %difference to ptr
  %value = load volatile i64, ptr %next, align 8
  store i64 %value, ptr %out, align 8
  ret ptr %next
}}
"""
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp",
                          "-verify-machineinstrs", *options)
    initial = [0x1234567800000000 + i for i in range(9)]
    memory = (ctypes.c_uint64 * 9)(*initial)
    base = ctypes.addressof(memory) + 32
    next_index = 4 + offset // 8
    out = ctypes.c_uint64()
    for name, index in (("pre_load", next_index), ("post_load", 4)):
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        fn.restype = ctypes.c_void_p
        assert fn(base, ctypes.byref(out)) == base + offset
        assert out.value == initial[index]
        assert list(memory) == initial
    subtract = lib.subtract_load
    subtract.argtypes = [ctypes.c_void_p, ctypes.c_int64, ctypes.c_void_p]
    subtract.restype = ctypes.c_void_p
    for delta in (-16, 0, 16):
        assert subtract(base, delta, ctypes.byref(out)) == base - delta
        assert out.value == initial[4 - delta // 8]
        assert list(memory) == initial
    expected = initial.copy()
    for name, index, value in (("pre_store", next_index, 0xFEDCBA9876543210),
                               ("post_store", 4, 0x8765432101234567)):
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p, ctypes.c_uint64]
        fn.restype = ctypes.c_void_p
        assert fn(base, value) == base + offset
        expected[index] = value
        assert list(memory) == expected


def test_available_target_barrier(run_cli):
    version = run_cli("--version")
    assert version.exit_code == 0, version.stderr
    registered = version.stdout.split("Registered Targets:", 1)[1]
    targets = re.findall(r"^\s*(\S+)\s+-", registered, re.M)
    assert set(targets) == {"x86", "x86-64"}, version.stdout
    result = run_cli("-mtriple=aarch64-unknown-linux-gnu", "-o", "-", "-",
                     stdin="define void @f() { ret void }\n")
    assert result.exit_code != 0
    assert "unable to get target for 'aarch64-unknown-linux-gnu'" in result.stderr

# ---- targeted: DAGCombiner__shouldCombineToPostInc_llvm_SDNode_llvm_SDValue_llvm_SDNode_llvm_SDValue_llvm_SDValue_llvm_ISD_MemIndexedMode_llvm_SelectionDAG_llvm_TargetLowering_const ----
# Post-update memory operations through llc's IR and object interfaces.
# 
# The supplied X86-only build rejects indexed operations before calling
# shouldCombineToPostInc. These cases probe that gate with live updated pointers;
# unreachable.md documents the resulting barrier for the requested branches.
def post_update_module(offset):
    return f"""
define ptr @post_load(ptr %base, i64 %delta, ptr %out) {{
  %value = load volatile i64, ptr %base, align 8
  %next = getelementptr i8, ptr %base, i64 {offset}
  store i64 %value, ptr %out, align 8
  ret ptr %next
}}
define ptr @post_store(ptr %base, i64 %delta, i64 %value) {{
  store volatile i64 %value, ptr %base, align 8
  %next = getelementptr i8, ptr %base, i64 {offset}
  ret ptr %next
}}
define ptr @post_subtract(ptr %base, i64 %delta, ptr %out) {{
  %value = load volatile i64, ptr %base, align 8
  %integer = ptrtoint ptr %base to i64
  %difference = sub i64 %integer, %delta
  %next = inttoptr i64 %difference to ptr
  store i64 %value, ptr %out, align 8
  ret ptr %next
}}
define ptr @later_memory_user(ptr %base, i64 %delta, ptr %out) {{
  %first = load volatile i64, ptr %base, align 8
  store volatile i64 %first, ptr %base, align 8
  %second = load volatile i64, ptr %base, align 8
  %next = getelementptr i8, ptr %base, i64 {offset}
  %sum = add i64 %first, %second
  store i64 %sum, ptr %out, align 8
  ret ptr %next
}}
define ptr @foldable_address_user(ptr %base, i64 %delta, ptr %out) {{
  %first = load volatile i64, ptr %base, align 8
  %other = getelementptr i8, ptr %base, i64 8
  %second = load volatile i64, ptr %other, align 8
  %next = getelementptr i8, ptr %base, i64 {offset}
  %sum = add i64 %first, %second
  store i64 %sum, ptr %out, align 8
  ret ptr %next
}}
"""


@pytest.mark.parametrize("offset", [8, -8, 0, "%delta"],
                         ids=["increment", "decrement", "zero", "register"])
@pytest.mark.parametrize("options", [(), ("-force-legal-indexing",)],
                         ids=["default", "globalisel-indexing-flag"])
def test_post_update_memory_values(run_cli, tmp_path, offset, options):
    # compile_library invokes run_cli to produce the object being executed.
    lib = compile_library(run_cli, tmp_path, post_update_module(offset),
                          "-O2", "-disable-cgp", "-verify-machineinstrs", *options)
    initial = [0x1234567800000000 + index for index in range(9)]
    array_type = ctypes.c_uint64 * len(initial)
    for delta in (-16, 0, 16):
        memory = array_type(*initial)
        base = ctypes.addressof(memory) + 4 * 8
        advance = delta if offset == "%delta" else offset
        for name, expected in (("post_load", initial[4]),
                               ("later_memory_user", 2 * initial[4]),
                               ("foldable_address_user", initial[4] + initial[5])):
            fn = getattr(lib, name)
            fn.argtypes = [ctypes.c_void_p, ctypes.c_int64, ctypes.c_void_p]
            fn.restype = ctypes.c_void_p
            out = ctypes.c_uint64(0)
            assert fn(base, delta, ctypes.byref(out)) == base + advance, name
            assert out.value == expected, name
            assert list(memory) == initial, name

        subtract = lib.post_subtract
        subtract.argtypes = [ctypes.c_void_p, ctypes.c_int64, ctypes.c_void_p]
        subtract.restype = ctypes.c_void_p
        out = ctypes.c_uint64(0)
        assert subtract(base, delta, ctypes.byref(out)) == base - delta
        assert out.value == initial[4]
        assert list(memory) == initial

        store = lib.post_store
        store.argtypes = [ctypes.c_void_p, ctypes.c_int64, ctypes.c_uint64]
        store.restype = ctypes.c_void_p
        value = 0xFEDCBA9876543210
        assert store(base, delta, value) == base + advance
        expected_memory = initial.copy()
        expected_memory[4] = value
        assert list(memory) == expected_memory


@pytest.mark.parametrize("offset", [16, -16], ids=["increment", "decrement"])
@pytest.mark.parametrize("triple", ["x86_64-unknown-linux-gnu",
                                    "i686-unknown-linux-gnu"])
def test_masked_post_update_assembly(run_cli, offset, triple):
    pointer_type = "i64" if triple.startswith("x86_64") else "i32"
    ir = f"""
declare <4 x i32> @llvm.masked.load.v4i32.p0(ptr, <4 x i1>, <4 x i32>)
declare void @llvm.masked.store.v4i32.p0(<4 x i32>, ptr, <4 x i1>)
define ptr @post_masked_load(ptr %base, <4 x i1> %mask, ptr %out) {{
  %value = call <4 x i32> @llvm.masked.load.v4i32.p0(
      ptr %base, <4 x i1> %mask, <4 x i32> zeroinitializer)
  store <4 x i32> %value, ptr %out, align 1
  %next = getelementptr i8, ptr %base, {pointer_type} {offset}
  ret ptr %next
}}
define ptr @post_masked_store(ptr %base, <4 x i1> %mask, <4 x i32> %value) {{
  call void @llvm.masked.store.v4i32.p0(
      <4 x i32> %value, ptr %base, <4 x i1> %mask)
  %next = getelementptr i8, ptr %base, {pointer_type} {offset}
  ret ptr %next
}}
"""
    result = run_cli(f"-mtriple={triple}", "-mcpu=haswell", "-O2",
                     "-fast-isel=false", "-disable-cgp", "-verify-machineinstrs",
                     "-o", "-", "-", stdin=ir)
    assert result.exit_code == 0, result.stderr
    for name in ("post_masked_load", "post_masked_store"):
        match = re.search(rf"^{name}:.*?^\s*\.Lfunc_end\d+:",
                          result.stdout, re.MULTILINE | re.DOTALL)
        assert match is not None, result.stdout
        body = match.group(0)
        assert "vpmaskmovd" in body, body
        assert re.search(r"\bret[ql]\b", body), body
        assert re.search(rf"\b(?:add[ql]|lea[ql])\b[^\n]*\$?{offset}\b", body), body


@pytest.mark.parametrize("triple", ["aarch64-unknown-linux-gnu",
                                    "armv7-unknown-linux-gnueabihf",
                                    "riscv64-unknown-linux-gnu"])
def test_post_indexing_backends_are_unavailable(run_cli, triple):
    result = run_cli(f"-mtriple={triple}", "-O2", "-o", "-", "-",
                     stdin=post_update_module(8))
    assert result.exit_code != 0
    assert "unable to get target for" in result.stderr, result.stderr
    assert triple in result.stderr, result.stderr


def test_registered_targets(run_cli):
    result = run_cli("--version")
    assert result.exit_code == 0, result.stderr
    targets = re.findall(r"^\s*(\S+)\s+-\s+.+$",
                         result.stdout.split("Registered Targets:", 1)[1], re.MULTILINE)
    assert set(targets) == {"x86", "x86-64"}, result.stdout

# ---- targeted: DAGCombiner__anonymous_namespace_DAGCombiner_tryStoreMergeOfLoads_llvm_SmallVectorImpl_anonymous_namespace_DAGCombiner_MemOpLink_unsigned_int_llvm_EVT_llvm_SDNode_bool_bool_bool ----
# Exercise store-of-load merging through llc's IR-to-object interface.
def copies(prefer_width=0):
    definitions, cases = [], []
    for ty, size in (("i8", 1), ("i16", 2), ("i32", 4), ("i64", 8),
                     ("<4 x i32>", 16)):
        for count in (2, 3, 4, 5, 8):
            for layout in ("forward", "reverse", "separate", "gap"):
                offsets = list(range(count))
                if layout == "reverse":
                    offsets.reverse()
                if layout == "gap":
                    offsets = [2 * i for i in offsets]
                for load_align, store_align in ((1, 1), (64, 1), (1, 64), (64, 64)):
                    for keep, nofloat in ((False, False), (True, False), (True, True)):
                        name = f"copy_{len(cases)}"
                        body = []
                        for i, off in enumerate(offsets):
                            base = "%q" if layout == "separate" and i % 2 else "%p"
                            alignment = min(load_align, (off * size) & -(off * size)) if off else load_align
                            body += [f"%lp{i} = getelementptr i8, ptr {base}, i64 {off * size}",
                                     f"%v{i} = load {ty}, ptr %lp{i}, align {alignment}"]
                        for i in range(count):
                            alignment = min(store_align, (i * size) & -(i * size)) if i else store_align
                            body += [f"%sp{i} = getelementptr i8, ptr %out, i64 {i * size}",
                                     f"store {ty} %v{i}, ptr %sp{i}, align {alignment}"]
                        if keep:
                            body += [f"store volatile {ty} %v0, ptr %extra, align 1"]
                        attr = " noimplicitfloat" if nofloat else ""
                        if prefer_width:
                            attr += f' "prefer-vector-width"="{prefer_width}"'
                        definitions.append(f"define void @{name}(ptr noalias %p, ptr noalias %q, "
                                           f"ptr noalias %out, ptr noalias %extra){attr} {{\n"
                                           + "\n".join(body) + "\nret void\n}")
                        cases.append((name, size, offsets, layout, keep))
    return "\n".join(definitions), cases


@pytest.mark.parametrize("options,prefer_width", [
    (("-mcpu=x86-64",), 0),
    (("-mcpu=x86-64", "-mattr=-sse,-sse2,-mmx"), 0),
    (("-mcpu=x86-64", "-mattr=+slow-unaligned-mem-16"), 0),
    (("-mcpu=haswell", "-mattr=+slow-unaligned-mem-32"), 0),
    (("-mcpu=haswell",), 32),
    (("-mcpu=x86-64", "-combiner-store-merge-dependence-limit=0"), 0),
])
def test_copy_layout_alignment_and_shared_values(run_cli, tmp_path, options, prefer_width):
    ir, cases = copies(prefer_width)
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp",
                          "-verify-machineinstrs", *options)
    p = bytes((7 + 29 * j) & 255 for j in range(512))
    q = bytes((181 + 37 * j) & 255 for j in range(512))
    for name, size, offsets, layout, keep in cases:
        owners_views = [aligned_bytes(data) for data in (p, q, bytes([0xcc]) * 512,
                                                        bytes([0xa5]) * 512)]
        pp, qq, out, extra = [view for owner, view in owners_views]
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 4, None
        fn(pp, qq, out, extra)
        chunks = [(q if layout == "separate" and i % 2 else p)[off * size:(off + 1) * size]
                  for i, off in enumerate(offsets)]
        expected = b"".join(chunks)
        assert bytes(out) == expected + bytes([0xcc]) * (512 - len(expected)), name
        assert bytes(extra) == (chunks[0] + bytes([0xa5]) * (512 - size)
                                if keep else bytes([0xa5]) * 512), name
        assert bytes(pp) == p, name
        assert bytes(qq) == q, name


def test_copy_with_large_address_dependency(run_cli, tmp_path):
    # The stores share an address expression whose DAG exceeds the merger's
    # bounded predecessor search. At a=b=0 and c=1 this expression is zero.
    body = ["%x0 = add i64 %a, %b"]
    for i in range(1, 1200):
        op, arg = (("add", "%a"), ("xor", "%b"), ("mul", "%c"))[i % 3]
        body.append(f"%x{i} = {op} i64 %x{i - 1}, {arg}")
    body += ["%dest = getelementptr i8, ptr %out, i64 %x1199",
             "%p1 = getelementptr i8, ptr %p, i64 4",
             "%s1 = getelementptr i8, ptr %dest, i64 4",
             "%v0 = load i32, ptr %p, align 1",
             "%v1 = load i32, ptr %p1, align 1",
             "store i32 %v0, ptr %dest, align 1",
             "store i32 %v1, ptr %s1, align 1", "ret void"]
    ir = ("define void @large_address(ptr noalias %p, ptr noalias %out, "
          "i64 %a, i64 %b, i64 %c) {\n" + "\n".join(body) + "\n}")
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp", "-mcpu=x86-64")
    buf = ctypes.c_ubyte * 32
    data = bytes((j * 29 + 7) & 255 for j in range(32))
    inp, out = buf(*data), buf(*([0xcc] * 32))
    fn = lib.large_address
    fn.argtypes, fn.restype = [ctypes.c_void_p] * 2 + [ctypes.c_uint64] * 3, None
    fn(inp, out, 0, 0, 1)
    assert bytes(out) == data[:8] + bytes([0xcc]) * 24
    assert bytes(inp) == data


def test_32bit_copy_merge_from_stdin(run_cli):
    # i64 is illegal in this target; reversed i32 loads cannot be combined
    # with an i64 rotate. Ordinary adjacent byte copies can still merge.
    ir = """
define void @copy_bytes(ptr noalias %p, ptr noalias %out) {
  %p1 = getelementptr i8, ptr %p, i32 1
  %o1 = getelementptr i8, ptr %out, i32 1
  %a = load i8, ptr %p, align 1
  %b = load i8, ptr %p1, align 1
  store i8 %a, ptr %out, align 1
  store i8 %b, ptr %o1, align 1
  ret void
}
define void @swap_words(ptr noalias %p, ptr noalias %out) {
  %p1 = getelementptr i8, ptr %p, i32 4
  %o1 = getelementptr i8, ptr %out, i32 4
  %a = load i32, ptr %p, align 1
  %b = load i32, ptr %p1, align 1
  store i32 %b, ptr %out, align 1
  store i32 %a, ptr %o1, align 1
  ret void
}
"""
    result = run_cli("-mtriple=i386-unknown-linux-gnu", "-mcpu=i686",
                     "-mattr=-sse,-sse2,-mmx", "-O2", "-disable-cgp",
                     "-fast-isel=false", "-verify-machineinstrs", "-o", "-", stdin=ir)
    assert result.exit_code == 0, result.stderr
    copy = result.stdout.split("copy_bytes:", 1)[1].split(".Lfunc_end0", 1)[0]
    swap = result.stdout.split("swap_words:", 1)[1].split(".Lfunc_end1", 1)[0]
    assert "movzwl" in copy and "movw" in copy
    assert "4(" in swap and swap.count("movl") >= 6
    assert "roll" not in swap and "rorl" not in swap

from test_r9_concat_insertions import module as concat_module


# ---- targeted: DAGCombiner__anonymous_namespace_DAGCombiner_visitINSERT_SUBVECTOR_llvm_SDNode_and1 ----
# Exercise scalar/subvector combines through llc's public IR interface.
def vector(n, bits):
    return f"<{n} x i{bits}>"


def intrinsic(kind, n, k, bits):
    return f"llvm.vector.{kind}.v{n}i{bits}.v{k}i{bits}"


def fixed_insert_module():
    declarations, definitions, cases = set(), [], []
    for bits, n, k in ((8,16,4),(16,8,2),(32,8,2),(32,4,1),
                       (64,4,1),(8,6,2),(8,5,1),(16,6,2),(32,6,2)):
        for source_n in (k, n, n*2):
            for dest_n in (n, n*2):
                for index in (0, k):
                    for base in ('undef','poison','load'):
                        name = f'insert_{len(cases)}'
                        vt, st, et = vector(dest_n,bits),vector(source_n,bits),vector(k,bits)
                        ext = intrinsic('extract',k,source_n,bits)
                        ins = intrinsic('insert',dest_n,k,bits)
                        declarations.add(f'declare {et} @{ext}({st}, i64 immarg)')
                        declarations.add(f'declare {vt} @{ins}({vt}, {et}, i64 immarg)')
                        extindex = index if index+k <= source_n else 0
                        body = [f'%src = load {st}, ptr %srcp, align 1',
                                f'%sub = call {et} @{ext}({st} %src, i64 {extindex})']
                        operand = base
                        if base == 'load':
                            body.append(f'%base = load {vt}, ptr %basep, align 1')
                            operand = '%base'
                        body += [f'%r = call {vt} @{ins}({vt} {operand}, {et} %sub, i64 {index})',
                                 f'store {vt} %r, ptr %out, align 1','ret void']
                        definitions.append(f'define void @{name}(ptr %srcp, ptr %basep, ptr %out) {{\n'+'\n'.join(body)+'\n}')
                        cases.append((name,bits,source_n,dest_n,k,extindex,index,base))
    return '\n'.join(sorted(declarations)+definitions),cases


@pytest.mark.parametrize('cpu',['x86-64','haswell'])
def test_insert_extracted_subvector_values(run_cli,tmp_path,cpu):
    ir,cases = fixed_insert_module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu='+cpu,'-verify-machineinstrs')
    for name,bits,sn,dn,k,ei,ii,base in cases:
        ty = {8:ctypes.c_uint8,16:ctypes.c_uint16,32:ctypes.c_uint32,64:ctypes.c_uint64}[bits]
        src = (ty*sn)(*[19+i*11 for i in range(sn)])
        old = (ty*dn)(*[161+i for i in range(dn)])
        out = (ty*(dn+1))(*([77]*(dn+1)))
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*3,None
        fn(src,old,out)
        assert list(out)[ii:ii+k] == list(src)[ei:ei+k],name
        if base == 'load':
            expected = list(old)
            expected[ii:ii+k] = list(src)[ei:ei+k]
            assert list(out)[:dn] == expected,name
        assert out[dn] == 77,name


@pytest.mark.parametrize('cpu',['x86-64','haswell'])
def test_concat_insertion_values(run_cli,tmp_path,cpu):
    ir,cases = concat_module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu='+cpu,'-verify-machineinstrs')
    for name,bits,n,k,index,keep in cases:
        ty = {8:ctypes.c_uint8,16:ctypes.c_uint16,32:ctypes.c_uint32,64:ctypes.c_uint64}[bits]
        a,b,c = (ty*n)(*range(n)),(ty*n)(*range(51,51+n)),(ty*k)(*range(121,121+k))
        out,extra = (ty*(2*n+1))(*([91]*(2*n+1))),(ty*(2*n+1))(*([93]*(2*n+1)))
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*5,None
        fn(a,b,c,out,extra)
        expected = list(a)+list(b)
        expected[index:index+k] = list(c)
        assert list(out) == expected+[91],name
        assert list(extra) == (list(a)+list(b)+[93] if keep else [93]*(2*n+1)),name


def scalar_module():
    definitions,cases = [],[]
    for bits in (8,16,32,64):
        for sn in (2,4,8,16):
            for dn in (2,4,8):
                for index in (0,sn-1,'variable'):
                    for op in ('copy','add','sub','xor','shared_rhs'):
                        name = f'scalar_{len(cases)}'
                        st,dt = vector(sn,bits),vector(dn,bits)
                        ix = '%index' if index == 'variable' else str(index)
                        body = [f'%v = load volatile {st}, ptr %p, align 1',f'%e = extractelement {st} %v, i32 {ix}']
                        scalar = '%e'
                        if op != 'copy':
                            rhs = '7'
                            opcode = op
                            if op == 'shared_rhs':
                                opcode,rhs = 'add','%other'
                                body += [f'%other = load i{bits}, ptr %q, align 1',f'store volatile i{bits} %other, ptr %extra, align 1']
                            body += [f'%s = {opcode} i{bits} %e, {rhs}']
                            scalar = '%s'
                        body += [f'%r = insertelement {dt} poison, i{bits} {scalar}, i32 0',
                                 f'store {dt} %r, ptr %out, align 1','ret void']
                        definitions.append(f'define void @{name}(ptr %p, ptr %q, ptr %out, ptr %extra, i32 %index) {{\n'+'\n'.join(body)+'\n}')
                        cases.append((name,bits,sn,dn,index,op))
    return '\n'.join(definitions),cases


@pytest.mark.parametrize('cpu',['x86-64','haswell'])
def test_scalar_extraction_and_binop_values(run_cli,tmp_path,cpu):
    ir,cases = scalar_module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu='+cpu,'-verify-machineinstrs')
    for name,bits,sn,dn,index,op in cases:
        ty = {8:ctypes.c_uint8,16:ctypes.c_uint16,32:ctypes.c_uint32,64:ctypes.c_uint64}[bits]
        src,other = (ty*sn)(*[81+i*9 for i in range(sn)]),ty(7)
        out,extra = (ty*(dn+1))(*([79]*(dn+1))),ty(99)
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*4+[ctypes.c_uint32],None
        for dynamic_index in ((0,sn-1) if index == 'variable' else (index,)):
            fn(src,ctypes.byref(other),out,ctypes.byref(extra),dynamic_index)
            value = src[dynamic_index]
            expected = {'copy':value,'add':value+7,'sub':value-7,'xor':value^7,'shared_rhs':value+7}[op]
            assert out[0] == expected & ((1<<bits)-1),name
            assert out[dn] == 79,name
            assert extra.value == (7 if op in ('shared_rhs','shared_const') else 99),name


SCALABLE_IR = '''
declare <vscale x 8 x i32> @llvm.vector.insert.nxv8i32.nxv4i32(<vscale x 8 x i32>, <vscale x 4 x i32>, i64 immarg)
define void @scalable_splat(ptr %p, ptr %out, i32 %x) {
  %one = insertelement <vscale x 4 x i32> poison, i32 %x, i64 0
  %splat = shufflevector <vscale x 4 x i32> %one, <vscale x 4 x i32> poison, <vscale x 4 x i32> zeroinitializer
  %r = call <vscale x 8 x i32> @llvm.vector.insert.nxv8i32.nxv4i32(<vscale x 8 x i32> undef, <vscale x 4 x i32> %splat, i64 0)
  store <vscale x 8 x i32> %r, ptr %out
  ret void
}
'''


def test_scalable_vector_diagnostic(run_cli):
    result = run_cli('-mtriple=x86_64-unknown-linux-gnu','-O2','-fast-isel=false','-disable-cgp','-o','-','-',stdin=SCALABLE_IR)
    assert result.exit_code != 0
    assert 'LLVM ERROR:' in result.stderr, result.stderr
    assert 'scalable' in result.stderr.lower(), result.stderr


def concat_scalar_module():
    definitions,cases = [],[]
    for bits in (8,16,32,64):
        for sn in (2,4,8,16):
            for dn in (2,4,8):
                for index in (0,sn-1,'variable'):
                    for op in ('copy','add','sub','shared_rhs','shared_const','scalar_arg'):
                        name = f'concat_scalar_{len(cases)}'
                        st,dt,one = vector(sn,bits),vector(dn,bits),vector(1,bits)
                        ix = '%index' if index == 'variable' else str(index)
                        body = [f'%v = load volatile {st}, ptr %p, align 1',f'%e = extractelement {st} %v, i32 {ix}']
                        scalar = '%e'
                        if op != 'copy':
                            opcode = 'sub' if op in ('sub','shared_rhs') else 'add'
                            rhs = '%x' if op in ('shared_rhs','scalar_arg') else '7'
                            lhs = '%x' if op == 'scalar_arg' else '%e'
                            body += [f'%s = {opcode} i{bits} {lhs}, {rhs}']
                            scalar = '%s'
                            if op in ('shared_rhs','shared_const'):
                                body += [f'store volatile i{bits} '+('%x' if op=='shared_rhs' else '7')+', ptr %extra, align 1']
                        mask = '<'+', '.join('i32 0' if i==0 else 'i32 poison' for i in range(dn))+'>'
                        body += [f'%one = bitcast i{bits} {scalar} to {one}',
                                 f'%r = shufflevector {one} %one, {one} poison, <{dn} x i32> {mask}',
                                 f'store {dt} %r, ptr %out, align 1','ret void']
                        definitions.append(f'define void @{name}(ptr %p, ptr %out, ptr %extra, i32 %index, i{bits} %x) {{\n'+'\n'.join(body)+'\n}')
                        cases.append((name,bits,sn,dn,index,op))
    return '\n'.join(definitions),cases


@pytest.mark.parametrize('sorting',[False,True])
def test_scalar_concat_values(run_cli,tmp_path,sorting):
    ir,cases = concat_scalar_module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu=haswell',
                          '-combiner-topological-sorting='+str(sorting).lower(),'-verify-machineinstrs')
    for name,bits,sn,dn,index,op in cases:
        ty = {8:ctypes.c_uint8,16:ctypes.c_uint16,32:ctypes.c_uint32,64:ctypes.c_uint64}[bits]
        src,out,extra = (ty*sn)(*[81+i*9 for i in range(sn)]),(ty*(dn+1))(*([79]*(dn+1))),ty(99)
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*3+[ctypes.c_uint32,ty],None
        for di in ((0,sn-1) if index == 'variable' else (index,)):
            fn(src,out,ctypes.byref(extra),di,7)
            value = src[di]
            expected = {'copy':value,'add':value+7,'sub':value-7,'shared_rhs':value-7,'shared_const':value+7,'scalar_arg':14}[op]
            assert out[0] == expected & ((1<<bits)-1),name
            assert out[dn] == 79,name
            assert extra.value == (7 if op in ('shared_rhs','shared_const') else 99),name


def bitcast_insert_module():
    declarations,definitions,cases = set(),[],[]
    # Destination element counts deliberately include odd/non-power-of-two sizes.
    for dbits,sbits,k,n in ((8,32,4,6),(8,32,4,8),(16,32,2,5),
                            (16,24,3,6),(24,16,2,4),(32,16,2,4),
                            (8,64,8,12),(16,64,4,6),(32,64,2,3),
                            (8,16,2,3),(16,8,2,4),(32,8,2,4)):
        for base in ('undef','same','different'):
            for index in (0,k):
                if index+k > n:
                    continue
                db = dbits*n
                if base != 'undef' and db % sbits:
                    continue
                dt,subt,srct = vector(n,dbits),vector(k,dbits),vector(k*dbits//sbits,sbits)
                # For the non-dividing 24/16 case k*dbits is still a whole source vector.
                if k*dbits % sbits:
                    continue
                name = f'bitcast_insert_{len(cases)}'
                ins = intrinsic('insert',n,k,dbits)
                declarations.add(f'declare {dt} @{ins}({dt}, {subt}, i64 immarg)')
                body = [f'%s = load volatile {srct}, ptr %p, align 1',f'%sub = bitcast {srct} %s to {subt}']
                operand = 'undef'
                if base != 'undef':
                    bbits = sbits if base == 'same' else (16 if sbits != 16 else 32)
                    if db % bbits:
                        continue
                    bt = vector(db//bbits,bbits)
                    body += [f'%b = load volatile {bt}, ptr %q, align 1',f'%base = bitcast {bt} %b to {dt}']
                    operand = '%base'
                body += [f'%r = call {dt} @{ins}({dt} {operand}, {subt} %sub, i64 {index})',
                         f'store {dt} %r, ptr %out, align 1','ret void']
                definitions.append(f'define void @{name}(ptr %p, ptr %q, ptr %out) {{\n'+'\n'.join(body)+'\n}')
                cases.append((name,dbits,k,n,index,base))
    return '\n'.join(sorted(declarations)+definitions),cases


@pytest.mark.parametrize('sorting',[False,True])
def test_bitcast_insert_bytes(run_cli,tmp_path,sorting):
    ir,cases = bitcast_insert_module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu=haswell',
                          '-combiner-topological-sorting='+str(sorting).lower(),'-verify-machineinstrs')
    for name,bits,k,n,index,base in cases:
        size,subsize,offset = n*bits//8,k*bits//8,index*bits//8
        src = (ctypes.c_ubyte*subsize)(*[21+i*3 for i in range(subsize)])
        old = (ctypes.c_ubyte*size)(*[111+i for i in range(size)])
        out = (ctypes.c_ubyte*(size+1))(*([79]*(size+1)))
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*3,None
        fn(src,old,out)
        assert list(out)[offset:offset+subsize] == list(src),name
        if base != 'undef':
            expected = list(old)
            expected[offset:offset+subsize] = list(src)
            assert list(out)[:size] == expected,name
        assert out[size] == 79,name


@pytest.mark.parametrize('sorting',[False,True])
def test_insertion_of_different_bitcast_element_types(run_cli,tmp_path,sorting):
    ir = """
declare <8 x i32> @llvm.vector.insert.v8i32.v4i32(<8 x i32>, <4 x i32>, i64 immarg)
define <8 x i32> @mixed_bitcasts(<4 x i64> %a, <4 x float> %b) noinline {
  %av = add <4 x i64> %a, <i64 1, i64 1, i64 1, i64 1>
  %base = bitcast <4 x i64> %av to <8 x i32>
  %bv = fadd <4 x float> %b, <float 1.0, float 1.0, float 1.0, float 1.0>
  %sub = bitcast <4 x float> %bv to <4 x i32>
  %r = call <8 x i32> @llvm.vector.insert.v8i32.v4i32(<8 x i32> %base, <4 x i32> %sub, i64 0)
  ret <8 x i32> %r
}
define void @mixed_wrapper(ptr %p, ptr %q, ptr %out) {
  %a = load <4 x i64>, ptr %p, align 1
  %b = load <4 x float>, ptr %q, align 1
  %r = call <8 x i32> @mixed_bitcasts(<4 x i64> %a, <4 x float> %b)
  store <8 x i32> %r, ptr %out, align 1
  ret void
}
"""
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu=haswell','-verify-machineinstrs',
                          '-combiner-topological-sorting='+str(sorting).lower())
    src = (ctypes.c_uint64*4)(123,456,789,1023)
    sub = (ctypes.c_float*4)(1.0,2.0,4.0,8.0)
    out = (ctypes.c_ubyte*33)(*([99]*33))
    fn = lib.mixed_wrapper
    fn.argtypes,fn.restype = [ctypes.c_void_p]*3,None
    fn(src,sub,out)
    expected_sub = bytes((ctypes.c_float*4)(2.0,3.0,5.0,9.0))
    expected_base = bytes((ctypes.c_uint64*4)(124,457,790,1024))
    assert bytes(out) == expected_sub+expected_base[16:]+bytes([99])


def odd_concat_module():
    declarations,definitions,cases = set(),[],[]
    for n,k in ((3,2),(5,2),(5,3),(6,4),(7,3),(4,3),(8,3),(8,5),(16,3)):
        for index in range(0,2*n-k+1,k):
            name = f'odd_concat_{len(cases)}'
            half,dt,sub = vector(n,32),vector(2*n,32),vector(k,32)
            ins = intrinsic('insert',2*n,k,32)
            declarations.add(f'declare {dt} @{ins}({dt}, {sub}, i64 immarg)')
            mask = '<'+', '.join(f'i32 {i}' for i in range(2*n))+'>'
            body = [f'%a = load volatile {half}, ptr %p, align 1',f'%b = load volatile {half}, ptr %q, align 1',
                    f'%s = load volatile {sub}, ptr %s, align 1',
                    f'%cat = shufflevector {half} %a, {half} %b, <{2*n} x i32> {mask}',
                    f'%r = call {dt} @{ins}({dt} %cat, {sub} %s, i64 {index})',
                    f'store {dt} %r, ptr %out, align 1','ret void']
            # Do not reuse an SSA argument name for its loaded value.
            body = [line.replace('%s = load','%sub = load').replace(f'{sub} %s,',f'{sub} %sub,') for line in body]
            definitions.append(f'define void @{name}(ptr %p, ptr %q, ptr %s, ptr %out) {{\n'+'\n'.join(body)+'\n}')
            cases.append((name,n,k,index))
    return '\n'.join(sorted(declarations)+definitions),cases


def test_insert_across_odd_concat_boundaries(run_cli,tmp_path):
    ir,cases = odd_concat_module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu=haswell','-verify-machineinstrs')
    for name,n,k,index in cases:
        ty = ctypes.c_uint32
        a,b,s = (ty*n)(*range(n)),(ty*n)(*range(31,31+n)),(ty*k)(*range(71,71+k))
        out = (ty*(2*n+1))(*([99]*(2*n+1)))
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*4,None
        fn(a,b,s,out)
        expected = list(a)+list(b)
        expected[index:index+k] = list(s)
        assert list(out) == expected+[99],name


def scalable_splat_module():
    declarations = '''
declare <vscale x 8 x i32> @llvm.vector.insert.nxv8i32.nxv4i32(<vscale x 8 x i32>, <vscale x 4 x i32>, i64 immarg)
declare <2 x i32> @llvm.vector.extract.v2i32.nxv8i32(<vscale x 8 x i32>, i64 immarg)
'''
    definitions,cases = [],[]
    for kind in ('constant','variable','same'):
        name = 'splat_'+kind
        body = ['%one = insertelement <vscale x 4 x i32> poison, i32 %x, i64 0',
                '%sub = shufflevector <vscale x 4 x i32> %one, <vscale x 4 x i32> poison, <vscale x 4 x i32> zeroinitializer']
        sub,base = ('splat (i32 7)' if kind=='constant' else '%sub'),'undef'
        if kind=='same':
            body += ['%bone = insertelement <vscale x 8 x i32> poison, i32 %x, i64 0',
                     '%base = shufflevector <vscale x 8 x i32> %bone, <vscale x 8 x i32> poison, <vscale x 8 x i32> zeroinitializer']
            base='%base'
        body += [f'%r = call <vscale x 8 x i32> @llvm.vector.insert.nxv8i32.nxv4i32(<vscale x 8 x i32> {base}, <vscale x 4 x i32> {sub}, i64 0)',
                 '%e = call <2 x i32> @llvm.vector.extract.v2i32.nxv8i32(<vscale x 8 x i32> %r, i64 0)',
                 'store <2 x i32> %e, ptr %out, align 1','ret void']
        definitions.append(f'define void @{name}(i32 %x, ptr %out) {{\n'+'\n'.join(body)+'\n}')
        cases.append((name,kind))
    return declarations+'\n'.join(definitions),cases


def test_scalable_splats_fold_to_fixed_vectors(run_cli,tmp_path):
    ir,cases = scalable_splat_module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-combiner-topological-sorting','-verify-machineinstrs')
    for name,kind in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_uint32,ctypes.c_void_p],None
        for x in (0,19,0xFEDCBA98):
            out = (ctypes.c_uint32*3)(99,99,99)
            fn(x,out)
            assert list(out) == ([7,7,99] if kind=='constant' else [x,x,99]),name


def predicate_scalar_module():
    definitions = []
    for sn in (2,4,8,16,32,64):
        for dn in (2,4,8,16,32,64):
            for op in ('copy','xor','and','or','shared_rhs'):
                name = f'predicate_{sn}_{dn}_{op}'
                body = [f'%v = load volatile <{sn} x i1>, ptr %p, align 1',f'%e = extractelement <{sn} x i1> %v, i32 %index']
                val = '%e'
                if op!='copy':
                    opcode = 'xor' if op=='shared_rhs' else op
                    body += [f'%s = {opcode} i1 %e, %x']
                    val='%s'
                    if op=='shared_rhs':
                        body += ['store volatile i1 %x, ptr %extra, align 1']
                mask = '<'+', '.join('i32 0' if i==0 else 'i32 poison' for i in range(dn))+'>'
                body += [f'%one = bitcast i1 {val} to <1 x i1>',
                         f'%r = shufflevector <1 x i1> %one, <1 x i1> poison, <{dn} x i32> {mask}',
                         f'store <{dn} x i1> %r, ptr %out, align 1','ret void']
                definitions.append(f'define void @{name}(ptr %p, ptr %out, ptr %extra, i32 %index, i1 %x) {{\n'+'\n'.join(body)+'\n}')
    return '\n'.join(definitions)


def test_scalar_predicate_promotion(run_cli):
    result = run_cli('-mtriple=x86_64-unknown-linux-gnu','-mcpu=skylake-avx512','-O2',
                     '-fast-isel=false','-disable-cgp','-verify-machineinstrs','-o','-','-',
                     stdin=predicate_scalar_module(),timeout=90)
    assert result.exit_code == 0,result.stderr
    assert 'predicate_16_16_xor:' in result.stdout
    assert re.search(r'\bk[a-z0-9]+\b',result.stdout),result.stdout
    assert result.stdout.count('retq') == 6*6*5


def test_scalar_binop_with_shared_rhs(run_cli,tmp_path):
    ir = '''
define void @shared_rhs(ptr %p, ptr %out, ptr %extra, i32 %x) {
  %v = load volatile <4 x i32>, ptr %p, align 1
  %e = extractelement <4 x i32> %v, i32 2
  %rhs = xor i32 %x, 17
  %s = sub i32 %e, %rhs
  %one = bitcast i32 %s to <1 x i32>
  %r = shufflevector <1 x i32> %one, <1 x i32> poison, <4 x i32> <i32 0, i32 poison, i32 poison, i32 poison>
  store <4 x i32> %r, ptr %out, align 1
  store volatile i32 %rhs, ptr %extra, align 1
  ret void
}
'''
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-verify-machineinstrs')
    fn = lib.shared_rhs
    fn.argtypes,fn.restype = [ctypes.c_void_p]*3+[ctypes.c_uint32],None
    src = (ctypes.c_uint32*4)(51,61,71,81)
    for x in (0,7,0x12345678):
        out,extra = (ctypes.c_uint32*5)(99,99,99,99,99),ctypes.c_uint32()
        fn(src,out,ctypes.byref(extra),x)
        assert out[0] == (71-(x^17)) & 0xFFFFFFFF
        assert extra.value == x^17
        assert out[4] == 99


def truncated_scalar_module():
    definitions,cases = [],[]
    for sbits,dbits in ((16,8),(32,8),(32,16),(64,8),(64,16),(64,32),(8,1),(32,24)):
        for sn in (2,4,8):
            for dn in (2,4,8,16):
                for op in ('copy','add'):
                    name = f'truncated_scalar_{len(cases)}'
                    st,dt,one = vector(sn,sbits),vector(dn,dbits),vector(1,dbits)
                    mask = '<'+', '.join('i32 0' if i==0 else 'i32 poison' for i in range(dn))+'>'
                    body = [f'%v = load volatile {st}, ptr %p, align 1',f'%e = extractelement {st} %v, i32 %index',
                            f'%t = trunc i{sbits} %e to i{dbits}']
                    val='%t'
                    if op=='add':
                        body.append(f'%s = add i{dbits} %t, 1')
                        val='%s'
                    body += [f'%one = bitcast i{dbits} {val} to {one}',
                             f'%r = shufflevector {one} %one, {one} poison, <{dn} x i32> {mask}',
                             f'store {dt} %r, ptr %out, align 1','ret void']
                    definitions.append(f'define void @{name}(ptr %p,ptr %out,i32 %index) {{\n'+'\n'.join(body)+'\n}')
                    cases.append((name,sbits,dbits,sn,dn,op))
    return '\n'.join(definitions),cases


@pytest.mark.parametrize('cpu',['haswell','skylake-avx512'])
def test_truncated_scalars_in_vectors(run_cli,cpu):
    ir,cases = truncated_scalar_module()
    result = run_cli('-mtriple=x86_64-unknown-linux-gnu','-mcpu='+cpu,'-O2','-fast-isel=false',
                     '-disable-cgp','-verify-machineinstrs','-o','-','-',stdin=ir,timeout=90)
    assert result.exit_code == 0,result.stderr
    assert result.stdout.count('retq') == len(cases)
    assert 'truncated_scalar_0:' in result.stdout
    assert re.search(r'\b(vmov[a-z0-9]*|mov[a-z0-9]*)\b',result.stdout),result.stdout


@pytest.mark.parametrize('sorting',[False,True])
def test_insertion_of_late_undef_subvector(run_cli,tmp_path,sorting):
    ir = '''
declare <2 x i32> @llvm.vector.extract.v2i32.v4i32(<4 x i32>, i64 immarg)
declare <8 x i32> @llvm.vector.insert.v8i32.v2i32(<8 x i32>, <2 x i32>, i64 immarg)
define void @late_undef(i32 %x, ptr %out) {
  %src = insertelement <4 x i32> undef, i32 %x, i32 0
  %sub = call <2 x i32> @llvm.vector.extract.v2i32.v4i32(<4 x i32> %src, i64 2)
  %r = call <8 x i32> @llvm.vector.insert.v8i32.v2i32(<8 x i32> undef, <2 x i32> %sub, i64 2)
  %defined = insertelement <8 x i32> %r, i32 %x, i32 0
  store volatile <8 x i32> %defined, ptr %out, align 1
  ret void
}
'''
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu=haswell',
                          '-combiner-topological-sorting='+str(sorting).lower(),'-verify-machineinstrs')
    fn = lib.late_undef
    fn.argtypes,fn.restype = [ctypes.c_uint32,ctypes.c_void_p],None
    for value in (0,123,0x12345678):
        out = (ctypes.c_uint32*9)(*([99]*9))
        fn(value,out)
        assert out[0] == value
        assert out[8] == 99


def test_splatted_predicate_binops(run_cli):
    definitions = []
    for n in (2,4,8,16,32,64):
        for op in ('xor','and','or'):
            for index in sorted({0,1,n-1}):
                name = f'predicate_splat_{n}_{op}_{index}'
                const = '<'+', '.join('i1 true' if i%2==0 else 'i1 false' for i in range(n))+'>'
                mask = '<'+', '.join(f'i32 {index}' for _ in range(n))+'>'
                definitions.append(f'''define void @{name}(ptr %p,ptr %out) {{
  %v = load volatile <{n} x i1>, ptr %p, align 1
  %bo = {op} <{n} x i1> %v, {const}
  %r = shufflevector <{n} x i1> %bo, <{n} x i1> poison, <{n} x i32> {mask}
  store <{n} x i1> %r, ptr %out, align 1
  ret void
}}''')
    result = run_cli('-mtriple=x86_64-unknown-linux-gnu','-mcpu=skylake-avx512','-O2',
                     '-fast-isel=false','-disable-cgp','-verify-machineinstrs','-o','-','-',
                     stdin='\n'.join(definitions),timeout=90)
    assert result.exit_code == 0,result.stderr
    assert result.stdout.count('retq') == len(definitions)
    assert 'predicate_splat_16_xor_1:' in result.stdout
    assert re.search(r'\bk[a-z0-9]+\b',result.stdout),result.stdout

from test_r1_scalar import signed


# ---- targeted: DAGCombiner__anonymous_namespace_DAGCombiner_visitSIGN_EXTEND_INREG_llvm_SDNode_and1 ----
# CLI regression cases for sign-in-register and narrowed-load combines.
def check_assembly(run_cli, ir, cpu, *options):
    result = run_cli("-mtriple=x86_64-unknown-linux-gnu", "-mcpu=" + cpu,
                     "-O2", "-disable-cgp", "-fast-isel=false",
                     "-verify-machineinstrs", *options, "-o", "-", "-",
                     stdin=ir, timeout=90)
    assert result.exit_code == 0, result.stderr
    names = re.findall(r"^define .*?@([A-Za-z0-9_]+)\(", ir, re.M)
    assert names
    for name in names:
        body = re.search(rf"^{name}:.*?^\s*\.Lfunc_end\d+:", result.stdout,
                         re.M | re.S)
        assert body is not None, (name, result.stdout)
        assert re.search(r"\bretq\b", body.group(0)), body.group(0)
    return result.stdout


def range_module():
    defs, metadata, cases = [], [], []
    for src, dst in ((64, 32), (64, 16), (32, 16), (32, 8), (16, 8), (8, 8)):
        for lo, hi in ((0, 17), (1, 513), (129, 255), (251, 11)):
            lo, hi = lo % (1 << src), hi % (1 << src)
            if lo == hi:
                hi = (hi + 1) % (1 << src)
            tag = len(metadata)
            metadata.append(f"!{tag} = !{{i{src} {lo}, i{src} {hi}}}")
            name = f"narrow_range_{tag}"
            cases.append((name, src, dst, lo, hi))
            # A left shift keeps the initial load and extension from being
            # immediately folded to the source value.
            defs.append(f"""define i{dst} @{name}(ptr %p) {{
  %x = load i{src}, ptr %p, align 1, !range !{tag}
  %e = zext i{src} %x to i128
  %s = shl i128 %e, 1
  %r = trunc i128 %s to i{dst}
  ret i{dst} %r
}}""")
    return "\n".join(defs + metadata), cases


@pytest.mark.parametrize("cpu", ["x86-64", "haswell"])
def test_narrowing_load_range_metadata(run_cli, tmp_path, cpu):
    ir, cases = range_module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp",
                          "-mcpu=" + cpu, "-verify-machineinstrs")
    for name, src, dst, lo, hi in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p]
        fn.restype = ctypes.c_uint64 if dst == 64 else ctypes.c_uint32
        source_mask = (1 << src) - 1
        distance = (hi - lo) & source_mask
        for value in (lo, (hi-1) & source_mask,
                      (lo + distance//2) & source_mask):
            memory = ctypes.c_uint64(value)
            assert fn(ctypes.byref(memory)) & ((1 << dst)-1) == (value << 1) & ((1 << dst)-1), (name, value)
            assert memory.value == value


def volatile_extension_module():
    defs, cases = [], []
    for small in (1, 7, 8, 15, 16, 31, 32):
        for wide in (32, 64):
            if small >= wide:
                continue
            for volatile in ("", "volatile "):
                for ext in (small, max(1, small-1)):
                    for keep in (False, True):
                        name = f"volatile_ext_{len(defs)}"
                        cases.append((name, small, wide, ext, keep))
                        lines = [f"%l = load {volatile}i{small}, ptr %p, align 1",
                                 f"%z = zext i{small} %l to i{wide}",
                                 f"%sh = shl i{wide} %z, {wide-ext}",
                                 f"%r = ashr i{wide} %sh, {wide-ext}"]
                        if keep:
                            lines.append(f"store volatile i{wide} %z, ptr %extra, align 1")
                        lines.append(f"ret i{wide} %r")
                        defs.append(f"define i{wide} @{name}(ptr %p, ptr %extra) {{\n" + "\n".join(lines) + "\n}")
    return "\n".join(defs), cases


@pytest.mark.parametrize("order", ["true", "false"])
def test_volatile_and_shared_extending_loads(run_cli, tmp_path, order):
    ir, cases = volatile_extension_module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp",
                          "-mcpu=haswell", "-verify-machineinstrs",
                          "-combiner-topological-sorting=" + order)
    for name, small, wide, ext, keep in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        fn.restype = ctypes.c_uint64 if wide == 64 else ctypes.c_uint32
        for value in (0, 1, (1 << (small-1)), (1 << small)-1):
            memory = ctypes.c_uint64(value)
            extra = ctypes.c_uint64(0xCDBA9876543210EF)
            assert fn(ctypes.byref(memory), ctypes.byref(extra)) == signed(value, ext) & ((1 << wide)-1), (name, value)
            expected = ((0xCDBA9876543210EF & ~((1 << wide)-1)) | value
                        if keep else 0xCDBA9876543210EF)
            assert extra.value == expected, (name, value)
            assert memory.value == value


def masked_inreg_module():
    defs, decls = [], set()
    for n, bits in ((4, 32), (8, 32), (16, 32), (2, 64), (4, 64),
                    (8, 64), (8, 16), (16, 8)):
        vt, mt = f"<{n} x i{bits}>", f"<{n} x i1>"
        for kind in ("load", "gather", "expandload"):
            pt = f"<{n} x ptr>" if kind == "gather" else "ptr"
            intr = f"llvm.masked.{kind}.v{n}i{bits}." + (f"v{n}p0" if kind == "gather" else "p0")
            decls.add(f"declare {vt} @{intr}({pt}, {mt}, {vt})")
            for ext in (1, bits//2, bits-1):
                for mode in ("direct", "freeze", "multiuse", "freezeshared"):
                    name = f"masked_inreg_{len(defs)}"
                    lines = [f"%l = call {vt} @{intr}({pt} %p, {mt} %mask, {vt} %pass)"]
                    v = "%l"
                    if mode.startswith("freeze"):
                        lines.append(f"%f = freeze {vt} %l")
                        v = "%f"
                    c = "<" + ", ".join(f"i{bits} {bits-ext}" for _ in range(n)) + ">"
                    lines.extend([f"%s = shl {vt} {v}, {c}", f"%r = ashr {vt} %s, {c}",
                                  f"store {vt} %r, ptr %out, align 1"])
                    if mode in ("multiuse", "freezeshared"):
                        lines.append(f"store volatile {vt} {v}, ptr %extra, align 1")
                    lines.append("ret void")
                    defs.append(f"define void @{name}({pt} %p, {mt} %mask, {vt} %pass, ptr %out, ptr %extra) {{\n" + "\n".join(lines) + "\n}")
    return "\n".join(sorted(decls) + defs)


@pytest.mark.parametrize("cpu", ["haswell", "skylake-avx512"])
@pytest.mark.parametrize("order", ["true", "false"])
def test_masked_memory_paired_sign_shifts(run_cli, cpu, order):
    asm = check_assembly(run_cli, masked_inreg_module(), cpu,
                         "-combiner-topological-sorting=" + order)
    assert re.search(r"\b(?:v?ps[lr]a?w|v?ps[lr]a?d|v?ps[lr]a?q|sar[lq]|shl[lq])\b", asm), asm[:2000]


def native_masked_module():
    defs, decls, cases = [], set(), []
    for n, bits in ((4, 32), (2, 64)):
        vt, mt, pt = f"<{n} x i{bits}>", f"<{n} x i1>", f"<{n} x ptr>"
        for kind in ("load", "gather"):
            intr = f"llvm.masked.{kind}.v{n}i{bits}." + (f"v{n}p0" if kind == "gather" else "p0")
            argty = pt if kind == "gather" else "ptr"
            decls.add(f"declare {vt} @{intr}({argty}, {mt}, {vt})")
            for mode in ("direct", "freeze", "multiuse", "freezeshared"):
                name = f"native_masked_{len(cases)}"
                lines = [f"%controls = load <{n} x i32>, ptr %controls_p, align 1",
                         f"%mask = icmp slt <{n} x i32> %controls, zeroinitializer",
                         f"%pass = load {vt}, ptr %pass_p, align 1"]
                ptrarg = "%p"
                if kind == "gather":
                    offsets = "<" + ", ".join(f"i64 {2*i}" for i in range(n)) + ">"
                    lines.extend([f"%p0 = insertelement {pt} poison, ptr %p, i32 0",
                                  f"%bases = shufflevector {pt} %p0, {pt} poison, <{n} x i32> zeroinitializer",
                                  f"%ptrs = getelementptr i{bits}, {pt} %bases, <{n} x i64> {offsets}"])
                    ptrarg = "%ptrs"
                lines.append(f"%l = call {vt} @{intr}({argty} {ptrarg}, {mt} %mask, {vt} %pass)")
                v = "%l"
                if mode.startswith("freeze"):
                    lines.append(f"%f = freeze {vt} %l")
                    v = "%f"
                c = "<" + ", ".join(f"i{bits} {bits-16}" for _ in range(n)) + ">"
                lines.extend([f"%s = shl {vt} {v}, {c}", f"%r = ashr {vt} %s, {c}",
                              f"store {vt} %r, ptr %out, align 1"])
                if mode in ("multiuse", "freezeshared"):
                    lines.append(f"store volatile {vt} {v}, ptr %extra, align 1")
                lines.append("ret void")
                defs.append(f"define void @{name}(ptr %p, ptr %controls_p, ptr %pass_p, ptr %out, ptr %extra) {{\n" + "\n".join(lines) + "\n}")
                cases.append((name, n, bits, kind, mode))
    return "\n".join(sorted(decls) + defs), cases


@pytest.mark.parametrize("order", ["true", "false"])
def test_masked_sign_extraction_values(run_cli, tmp_path, order):
    ir, cases = native_masked_module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp",
                          "-mcpu=haswell", "-verify-machineinstrs",
                          "-combiner-topological-sorting=" + order)
    for name, n, bits, kind, mode in cases:
        word = ctypes.c_uint32 if bits == 32 else ctypes.c_uint64
        values = [(0x123400008001 + 0x172B*i) & ((1 << bits)-1) for i in range(2*n)]
        passes = [0xFEDCB2F1 + i*313 for i in range(n)]
        source, passthru = (word*(2*n))(*values), (word*n)(*passes)
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p]*5, None
        for flags in ([1]*n, [-1]*n, [(-1 if i % 2 else 1) for i in range(n)]):
            controls = (ctypes.c_int32*n)(*flags)
            out = (word*(n+1))(*([0xCD]* (n+1)))
            extra = (word*(n+1))(*([0xA5]* (n+1)))
            selected = [values[2*i if kind == "gather" else i] if flags[i] < 0 else passes[i]
                        for i in range(n)]
            fn(source, controls, passthru, out, extra)
            assert list(out) == [signed(x, 16) & ((1 << bits)-1) for x in selected] + [0xCD], (name, flags)
            assert list(extra) == (selected if mode in ("multiuse", "freezeshared") else [0xA5]*n) + [0xA5], (name, flags)
            assert list(source) == values


def test_llc_overrides_ir_byte_order_for_x86(run_cli):
    ir = '''target datalayout = "E-p:64:64"
define i8 @declared_big_endian(ptr %p) {
  %x = load i64, ptr %p, align 8
  %r = trunc i64 %x to i8
  ret i8 %r
}'''
    asm = check_assembly(run_cli, ir, "x86-64")
    assert "movzbl\t(%rdi), %eax" in asm, asm


@pytest.mark.parametrize("triple", ["powerpc64-unknown-linux-gnu", "s390x-unknown-linux-gnu"])
def test_big_endian_backends_are_unavailable(run_cli, triple):
    result = run_cli("-mtriple=" + triple, "-o", "-", "-",
                     stdin="define i32 @load(ptr %p) { %x = load i32, ptr %p\nret i32 %x }\n")
    assert result.exit_code != 0
    assert "unable to get target for" in result.stderr and triple in result.stderr, result.stderr

# ---- targeted: DAGCombiner__anonymous_namespace_DAGCombiner_visitEXTRACT_SUBVECTOR_llvm_SDNode_and3 ----
# Subvector combines exercised through llc's IR and object interfaces.
def fixed_module():
    decls, defs, cases = set(), [], []

    def vt(n, bits):
        return f"<{n} x i{bits}>"

    def extract(n, k, bits):
        name = f"llvm.vector.extract.v{k}i{bits}.v{n}i{bits}"
        decls.add(f"declare {vt(k,bits)} @{name}({vt(n,bits)}, i64 immarg)")
        return name

    def insert(n, k, bits):
        name = f"llvm.vector.insert.v{n}i{bits}.v{k}i{bits}"
        decls.add(f"declare {vt(n,bits)} @{name}({vt(n,bits)}, {vt(k,bits)}, i64 immarg)")
        return name

    def add(body, oracle):
        name = f"subvector_{len(cases)}"
        defs.append(f"define void @{name}(ptr %p, ptr %q, ptr %out, ptr %extra) {{\n"
                    + "\n".join(body) + "\nret void\n}")
        cases.append((name, oracle))

    def mask(indices):
        return "<" + ", ".join(f"i32 {i}" for i in indices) + ">"

    for bits in (8, 16, 32, 64):
        for size in (8, 16, 32, 64):
            n = size * 8 // bits
            if n < 4:
                continue
            t = vt(n, bits)
            for k in (1, n//4, n//2):
                sub, count = vt(k, bits), k*bits//8
                ext = extract(n, k, bits)
                for idx in (0, n-k):
                    off = idx*bits//8
                    for shared in (False, True):
                        body = [f"%a = load {t}, ptr %p, align 1", f"%f = freeze {t} %a",
                                f"%e = call {sub} @{ext}({t} %f, i64 {idx})",
                                f"store {sub} %e, ptr %out, align 1"]
                        if shared:
                            body.append(f"store {t} %a, ptr %extra, align 1")
                        add(body, lambda p,q,off=off,count=count:p[off:off+count])

                    # Keep a real arithmetic source, so load narrowing does
                    # not consume nested extracts before the visitor sees them.
                    half = vt(n//2,bits)
                    midext = extract(n,n//2,bits)
                    tail = extract(n//2,k,bits)
                    inner, outer = (0,idx) if idx < n//2 else (n//2,idx-n//2)
                    body = [f"%a = load {t}, ptr %p, align 1", f"%b = load {t}, ptr %q, align 1",
                            f"%v = xor {t} %a, %b", f"%m = call {half} @{midext}({t} %v, i64 {inner})",
                            f"%e = call {sub} @{tail}({half} %m, i64 {outer})",
                            f"store {sub} %e, ptr %out, align 1"]
                    add(body, lambda p,q,off=off,count=count:bytes(a^b for a,b in zip(p,q))[off:off+count])

                    ins = insert(n,k,bits)
                    body = [f"%a = load {t}, ptr %p, align 1", f"%b = load {sub}, ptr %q, align 1",
                            f"%i = call {t} @{ins}({t} %a, {sub} %b, i64 {idx})",
                            f"%e = call {sub} @{ext}({t} %i, i64 {idx})",
                            f"store {sub} %e, ptr %out, align 1", f"store {t} %i, ptr %extra, align 1"]
                    add(body, lambda p,q,count=count:q[:count])

                # Explicit full-width shuffle followed by an intrinsic extract.
                # These masks use one or two first subvectors, and keep the
                # remaining shuffle lanes live until demanded-lane combining.
                for order in ([i % k for i in range(k)], list(reversed(range(k))),
                              [i//2 + (n if i%2 else 0) for i in range(k)]):
                    fullmask = order + list(range(k,n))
                    body = [f"%a = load {t}, ptr %p, align 1", f"%b = load {t}, ptr %q, align 1",
                            f"%s = shufflevector {t} %a, {t} %b, <{n} x i32> {mask(fullmask)}",
                            f"%e = call {sub} @{ext}({t} %s, i64 0)", f"store {sub} %e, ptr %out, align 1"]
                    def oracle(p,q,order=order,n=n,bits=bits):
                        w = bits//8
                        return b"".join((p if i<n else q)[(i%n)*w:(i%n+1)*w] for i in order)
                    add(body, oracle)

            # Scalar loads prevent BUILD_VECTOR from collapsing to a vector
            # load. Extract through every integral element-width ratio.
            body = []
            for i in range(n):
                body += [f"%p{i} = getelementptr i8, ptr %p, i64 {i*bits//8}",
                         f"%s{i} = load volatile i{bits}, ptr %p{i}, align 1",
                         f"%v{i} = insertelement {t} " + ("poison" if i==0 else f"%v{i-1}") + f", i{bits} %s{i}, i32 {i}"]
            for destbits in (8,16,32,64):
                dn = size*8//destbits
                dst = vt(dn,destbits)
                for dk in (1,max(1,dn//2)):
                    ext = extract(dn,dk,destbits)
                    sub = vt(dk,destbits)
                    for idx in (0,dn-dk):
                        off,count = idx*destbits//8,dk*destbits//8
                        add(body + [f"%bc = bitcast {t} %v{n-1} to {dst}",
                                    f"%e = call {sub} @{ext}({dst} %bc, i64 {idx})",
                                    f"store {sub} %e, ptr %out, align 1"],
                            lambda p,q,off=off,count=count:p[off:off+count])
    return "\n".join(sorted(decls)+defs), cases


@pytest.mark.parametrize("cpu", ["x86-64", "haswell"])
@pytest.mark.parametrize("sorting", ["false", "true"])
def test_fixed_subvector_values(run_cli, tmp_path, cpu, sorting):
    ir, cases = fixed_module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp",
                          "-mcpu="+cpu, "-verify-machineinstrs",
                          "-combiner-topological-sorting="+sorting)
    buf = ctypes.c_ubyte*128
    for name, oracle in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p]*4, None
        for seed in (0,173):
            p = bytes((i*37+seed)&255 for i in range(128))
            q = bytes((i*19+seed+93)&255 for i in range(128))
            out, extra = buf(*([0xcc]*128)), buf(*([0xdd]*128))
            expected = oracle(p,q)
            fn(buf(*p),buf(*q),out,extra)
            assert bytes(out) == expected+bytes([0xcc])*(128-len(expected)), (name,cpu,sorting,seed)


def test_avx512_subvector_assembly(run_cli):
    ir, cases = fixed_module()
    result = run_cli("-mtriple=x86_64", "-mcpu=skylake-avx512", "-O2",
                     "-disable-cgp", "-fast-isel=false", "-verify-machineinstrs",
                     "-o", "-", "-", stdin=ir, timeout=120)
    assert result.exit_code == 0, result.stderr
    assert re.findall(r"^(subvector_\d+):",result.stdout,re.M) == [name for name,_ in cases]
    assert len(re.findall(r"^\s*retq\s*$",result.stdout,re.M)) == len(cases)


@pytest.mark.parametrize("cpu", ["x86-64", "haswell"])
def test_scalable_splat_eliminated_before_legalization(run_cli,tmp_path,cpu):
    from test_r9_scalable_splats import module
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp","-mcpu="+cpu)
    buf = ctypes.c_ubyte*128
    for case in cases:
        name,size = case[:2]
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*2,None
        p = bytes((j*37+173)&255 for j in range(128))
        out = buf(*([0xcc]*128))
        fn(buf(*p),out)
        expected = p[:size] if len(case)==2 else p[:case[2]]*case[3]
        assert bytes(out) == expected+bytes([0xcc])*(128-size),name


def scalable_module(include_nested=False):
    decls,defs,cases = set(),[],[]
    for bits,k in ((8,16),(16,8),(32,4),(64,2)):
        wide,mid,fixed = f"<vscale x {4*k} x i{bits}>",f"<vscale x {2*k} x i{bits}>",f"<{k} x i{bits}>"
        inner = f"llvm.vector.extract.nxv{2*k}i{bits}.nxv{4*k}i{bits}"
        outer = f"llvm.vector.extract.v{k}i{bits}.nxv{2*k}i{bits}"
        direct = f"llvm.vector.extract.v{k}i{bits}.nxv{4*k}i{bits}"
        decls.update((f"declare {mid} @{inner}({wide},i64 immarg)",
                      f"declare {fixed} @{outer}({mid},i64 immarg)",
                      f"declare {fixed} @{direct}({wide},i64 immarg)"))
        for constant in (False,True):
            for shared in (False,True):
                for nested in (False,True):
                    if (nested and (not include_nested or shared)) or (shared and not constant):
                        continue
                    name = f"scalable_{len(cases)}"
                    value = "37" if constant else "%x"
                    body = [f"%x = load i{bits},ptr %p,align 1",
                            f"%i = insertelement {wide} poison,i{bits} {value},i32 0",
                            f"%s = shufflevector {wide} %i,{wide} poison,<vscale x {4*k} x i32> zeroinitializer"]
                    if nested:
                        body += [f"%m = call {mid} @{inner}({wide} %s,i64 0)",
                                 f"%e = call {fixed} @{outer}({mid} %m,i64 0)"]
                    else:
                        body += [f"%e = call {fixed} @{direct}({wide} %s,i64 0)"]
                    body += [f"store {fixed} %e,ptr %out,align 1"]
                    if shared:
                        body += [f"%other = call {fixed} @{direct}({wide} %s,i64 {k})",
                                 f"store {fixed} %other,ptr %extra,align 1"]
                    defs.append(f"define void @{name}(ptr %p,ptr %out,ptr %extra) {{\n"+"\n".join(body)+"\nret void\n}")
                    cases.append((name,bits,k,constant,shared))
    return "\n".join(sorted(decls)+defs),cases


@pytest.mark.parametrize("sorting",["false","true"])
def test_constant_and_shared_scalable_splats(run_cli,tmp_path,sorting):
    ir,cases = scalable_module(include_nested=sorting=="true")
    lib = compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp","-mcpu=haswell",
                          "-combiner-topological-sorting="+sorting)
    buf = ctypes.c_ubyte*128
    p = bytes((i*37+173)&255 for i in range(128))
    for name,bits,k,constant,shared in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*3,None
        out,extra = buf(*([0xcc]*128)),buf(*([0xdd]*128))
        fn(buf(*p),out,extra)
        lane = (37).to_bytes(bits//8,"little") if constant else p[:bits//8]
        expected = lane*k
        assert bytes(out) == expected+bytes([0xcc])*(128-len(expected)),name
        assert bytes(extra) == (expected+bytes([0xdd])*(128-len(expected)) if shared else bytes([0xdd])*128),name


@pytest.mark.parametrize("features", ["-sse,-sse2,-mmx", "-sse2,+sse,+mmx"])
def test_scalarized_subvector_values(run_cli,tmp_path,features):
    ir,cases = fixed_module()
    lib = compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp","-mcpu=x86-64",
                          "-mattr="+features,"-verify-machineinstrs")
    buf = ctypes.c_ubyte*128
    p = bytes((i*37+173)&255 for i in range(128))
    q = bytes((i*19+93)&255 for i in range(128))
    for name,oracle in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*4,None
        out,extra = buf(*([0xcc]*128)),buf(*([0xdd]*128))
        fn(buf(*p),buf(*q),out,extra)
        expected = oracle(p,q)
        assert bytes(out) == expected+bytes([0xcc])*(128-len(expected)),name


@pytest.mark.parametrize("cpu",["x86-64","haswell"])
def test_casts_between_insert_and_extract(run_cli,tmp_path,cpu):
    from test_r5_subvector_casts import module
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp","-mcpu="+cpu)
    buf = ctypes.c_ubyte*256
    p = bytes((i*37+173)&255 for i in range(256))
    q = bytes((i*19+93)&255 for i in range(256))
    for name,oracle in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*3,None
        out = buf(*([0xa5]*256))
        fn(buf(*p),buf(*q),out)
        expected = bytes(oracle(p,q))
        assert bytes(out) == expected+bytes([0xa5])*(256-len(expected)),name


def partial_module():
    decls,defs,cases = set(),[],[]
    def vt(n,b):
        return f"<{n} x i{b}>"
    def ext(n,k,b):
        name = f"llvm.vector.extract.v{k}i{b}.v{n}i{b}"
        decls.add(f"declare {vt(k,b)} @{name}({vt(n,b)},i64 immarg)")
        return name
    def add(body,oracle):
        name = f"partial_{len(cases)}"
        defs.append(f"define void @{name}(ptr %p,ptr %q,ptr %out,ptr %extra) {{\n"+"\n".join(body)+"\nret void\n}")
        cases.append((name,oracle))
    for bits in (8,16,32,64):
        for n,m,k in ((12,6,4),(24,12,8),(16,8,4),(32,16,8),(8,4,2),(6,3,2),(8,6,4)):
            wide,mid,small = vt(n,bits),vt(m,bits),vt(k,bits)
            inner,outer = ext(n,m,bits),ext(m,k,bits)
            for first in range(0,n-m+1,m):
                for second in range(0,m-k+1,k):
                    off,count = (first+second)*bits//8,k*bits//8
                    add([f"%v = load volatile {wide},ptr %p,align 1",
                         f"%m = call {mid} @{inner}({wide} %v,i64 {first})",
                         f"%e = call {small} @{outer}({mid} %m,i64 {second})",
                         f"store {small} %e,ptr %out,align 1"],
                        lambda p,q,off=off,count=count:p[off:off+count])
            ins = f"llvm.vector.insert.v{n}i{bits}.v{m}i{bits}"
            decls.add(f"declare {wide} @{ins}({wide},{mid},i64 immarg)")
            direct = ext(n,k,bits)
            for first in range(0,n-m+1,m):
                for second in range(first,first+m-k+1,k):
                    if second%k:
                        continue
                    off,count = (second-first)*bits//8,k*bits//8
                    add([f"%v = load volatile {wide},ptr %p,align 1",f"%b = load volatile {mid},ptr %q,align 1",
                         f"%i = call {wide} @{ins}({wide} %v,{mid} %b,i64 {first})",
                         f"%e = call {small} @{direct}({wide} %i,i64 {second})",
                         f"store {small} %e,ptr %out,align 1",f"store {wide} %i,ptr %extra,align 1"],
                        lambda p,q,off=off,count=count:q[off:off+count])
    return "\n".join(sorted(decls)+defs),cases


@pytest.mark.parametrize("cpu",["x86-64","haswell"])
@pytest.mark.parametrize("sorting",["false","true"])
def test_non_power_of_two_nested_and_partial_inserts(run_cli,tmp_path,cpu,sorting):
    ir,cases = partial_module()
    lib = compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp","-mcpu="+cpu,
                          "-combiner-topological-sorting="+sorting,"-verify-machineinstrs")
    buf = ctypes.c_ubyte*256
    p = bytes((i*37+173)&255 for i in range(256))
    q = bytes((i*19+93)&255 for i in range(256))
    for name,oracle in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*4,None
        out,extra = buf(*([0xcc]*256)),buf(*([0xdd]*256))
        fn(buf(*p),buf(*q),out,extra)
        expected = oracle(p,q)
        assert bytes(out) == expected+bytes([0xcc])*(256-len(expected)),(name,cpu,sorting)


def predicate_module():
    decls,defs = set(),[]
    for n in (16,32,64):
        for k in (1,2,4,8,16):
            if k>=n:
                continue
            t,sub = f"<{n} x i1>",f"<{k} x i1>"
            ext = f"llvm.vector.extract.v{k}i1.v{n}i1"
            decls.add(f"declare {sub} @{ext}({t},i64 immarg)")
            for index in (0,k,n-k):
                name = f"predicate_{len(defs)}"
                # An i1 extraction can be cheap even though x86 cannot
                # represent its generic shuffle mask.
                mask = [i//2+(n if i%2 else 0) for i in range(k)] + list(range(k,n))
                mm = "<"+", ".join(f"i32 {i}" for i in mask)+">"
                defs.append(f"""define void @{name}(ptr %p,ptr %q,ptr %out) {{
%a = load volatile {t},ptr %p,align 1
%b = load volatile {t},ptr %q,align 1
%s = shufflevector {t} %a,{t} %b,<{n} x i32> {mm}
%e = call {sub} @{ext}({t} %s,i64 {index})
%r = zext {sub} %e to <{k} x i8>
store <{k} x i8> %r,ptr %out,align 1
ret void
}}""")
                mid = n//2
                me = f"llvm.vector.extract.v{mid}i1.v{n}i1"
                oe = f"llvm.vector.extract.v{k}i1.v{mid}i1"
                decls.update((f"declare <{mid} x i1> @{me}({t},i64 immarg)",
                              f"declare {sub} @{oe}(<{mid} x i1>,i64 immarg)"))
                if k<=mid:
                    name = f"predicate_{len(defs)}"
                    defs.append(f"""define void @{name}(ptr %p,ptr %out) {{
%a = load volatile {t},ptr %p,align 1
%m = call <{mid} x i1> @{me}({t} %a,i64 {mid})
%e = call {sub} @{oe}(<{mid} x i1> %m,i64 0)
%r = zext {sub} %e to <{k} x i8>
store <{k} x i8> %r,ptr %out,align 1
ret void
}}""")
    return "\n".join(sorted(decls)+defs),len(defs)


@pytest.mark.parametrize("cpu",["x86-64","haswell","skylake-avx512"])
def test_predicate_subvector_assembly(run_cli,cpu):
    ir,count = predicate_module()
    result = run_cli("-mtriple=x86_64","-mcpu="+cpu,"-O2","-disable-cgp",
                     "-fast-isel=false","-verify-machineinstrs","-o","-","-",stdin=ir,timeout=120)
    assert result.exit_code == 0,result.stderr
    assert re.findall(r"^(predicate_\d+):",result.stdout,re.M) == [f"predicate_{i}" for i in range(count)]
    assert len(re.findall(r"^\s*retq\s*$",result.stdout,re.M)) == count


def legalization_probes():
    return {
        "shuffle": """
declare <1 x i1> @llvm.vector.extract.v1i1.v16i1(<16 x i1>,i64 immarg)
define void @probe(<16 x i1> %a,<16 x i1> %b,ptr %out) {
%s = shufflevector <16 x i1> %a,<16 x i1> %b,<16 x i32> <i32 1,i32 16,i32 2,i32 17,i32 3,i32 18,i32 4,i32 19,i32 5,i32 20,i32 6,i32 21,i32 7,i32 22,i32 8,i32 23>
%e = call <1 x i1> @llvm.vector.extract.v1i1.v16i1(<16 x i1> %s,i64 0)
store <1 x i1> %e,ptr %out
ret void
}
""",
        "build": """
declare <8 x i1> @llvm.vector.extract.v8i1.v128i1(<128 x i1>,i64 immarg)
define void @probe(i8 %a,i8 %b,ptr %out) {
%v0 = insertelement <16 x i8> poison,i8 %a,i32 0
%v1 = insertelement <16 x i8> %v0,i8 %b,i32 1
%v2 = insertelement <16 x i8> %v1,i8 %a,i32 2
%v3 = insertelement <16 x i8> %v2,i8 %b,i32 3
%v4 = shufflevector <16 x i8> %v3,<16 x i8> poison,<16 x i32> <i32 0,i32 1,i32 2,i32 3,i32 0,i32 1,i32 2,i32 3,i32 0,i32 1,i32 2,i32 3,i32 0,i32 1,i32 2,i32 3>
%bc = bitcast <16 x i8> %v4 to <128 x i1>
%e = call <8 x i1> @llvm.vector.extract.v8i1.v128i1(<128 x i1> %bc,i64 8)
store <8 x i1> %e,ptr %out
ret void
}
""",
        "cast_insert": """
declare <16 x i8> @llvm.vector.insert.v16i8.v8i8(<16 x i8>,<8 x i8>,i64 immarg)
declare <2 x i32> @llvm.vector.extract.v2i32.v4i32(<4 x i32>,i64 immarg)
define void @probe(<16 x i8> %a,<8 x i8> %b,ptr %out) {
%i = call <16 x i8> @llvm.vector.insert.v16i8.v8i8(<16 x i8> %a,<8 x i8> %b,i64 0)
%bc = bitcast <16 x i8> %i to <4 x i32>
%e = call <2 x i32> @llvm.vector.extract.v2i32.v4i32(<4 x i32> %bc,i64 0)
store <2 x i32> %e,ptr %out,align 1
ret void
}
""",
        "concat": """
declare <8 x i32> @llvm.vector.extract.v8i32.v16i32(<16 x i32>,i64 immarg)
define void @probe(<4 x i32> %a,<4 x i32> %b,<4 x i32> %c,<4 x i32> %d,ptr %out) {
%ab = shufflevector <4 x i32> %a,<4 x i32> %b,<8 x i32> <i32 0,i32 1,i32 2,i32 3,i32 4,i32 5,i32 6,i32 7>
%cd = shufflevector <4 x i32> %c,<4 x i32> %d,<8 x i32> <i32 0,i32 1,i32 2,i32 3,i32 4,i32 5,i32 6,i32 7>
%all = shufflevector <8 x i32> %ab,<8 x i32> %cd,<16 x i32> <i32 0,i32 1,i32 2,i32 3,i32 4,i32 5,i32 6,i32 7,i32 8,i32 9,i32 10,i32 11,i32 12,i32 13,i32 14,i32 15>
%e = call <8 x i32> @llvm.vector.extract.v8i32.v16i32(<16 x i32> %all,i64 8)
store <8 x i32> %e,ptr %out,align 1
ret void
}
""",
    }


@pytest.mark.parametrize("kind",["shuffle","build","cast_insert","concat"])
def test_combiner_debug_counter_preserves_codegen(run_cli,kind):
    # llc's supported debug counter lets a developer reproduce combines at
    # later legalization stages by skipping an initial portion of the work.
    for start in (0,4,8,12,16,20,24,32,40,48,64,96,128):
        if kind == "shuffle" and start >= 64:
            continue
        result = run_cli("-mtriple=x86_64","-mcpu=skylake-avx512","-O2",
                         "-disable-cgp","-fast-isel=false","-verify-machineinstrs",
                         f"-debug-counter=dagcombine={start}-100000",
                         "-o","-","-",stdin=legalization_probes()[kind])
        assert result.exit_code == 0,(kind,start,result.stderr)
        assert "DebugCounter Error" not in result.stderr,result.stderr
        assert re.search(r"^probe:",result.stdout,re.M),result.stdout
        assert len(re.findall(r"^\s*retq\s*$",result.stdout,re.M)) == 1,result.stdout


def boolean_build_module():
    decls,defs,cases = set(),[],[]
    for n in (8,16,32):
        for k in (1,2,4,8):
            if k>=n:
                continue
            ext = f"llvm.vector.extract.v{k}i1.v{n}i1"
            decls.add(f"declare <{k} x i1> @{ext}(<{n} x i1>,i64 immarg)")
            for index in (0,n-k):
                name = f"boolean_build_{len(cases)}"
                body = []
                for i in range(n):
                    body += [f"%p{i} = getelementptr i8,ptr %p,i64 {i}",
                             f"%x{i} = load volatile i8,ptr %p{i},align 1",
                             f"%c{i} = icmp ult i8 %x{i},{(i*37+91)&255}",
                             f"%v{i} = insertelement <{n} x i1> "+("poison" if i==0 else f"%v{i-1}")+f",i1 %c{i},i32 {i}"]
                body += [f"%e = call <{k} x i1> @{ext}(<{n} x i1> %v{n-1},i64 {index})",
                         f"%r = zext <{k} x i1> %e to <{k} x i8>",
                         f"store <{k} x i8> %r,ptr %out,align 1"]
                defs.append(f"define void @{name}(ptr %p,ptr %out) {{\n"+"\n".join(body)+"\nret void\n}")
                cases.append((name,index,k))
    return "\n".join(sorted(decls)+defs),cases


@pytest.mark.parametrize("cpu",["x86-64","haswell"])
def test_single_boolean_from_promoted_build_operands(run_cli,tmp_path,cpu):
    ir,cases = boolean_build_module()
    lib = compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp","-mcpu="+cpu,
                          "-combiner-topological-sorting=false","-verify-machineinstrs")
    buf = ctypes.c_ubyte*128
    for name,index,k in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*2,None
        for seed in (0,173):
            p = bytes((i*19+seed)&255 for i in range(128))
            expected = bytes(int(p[i]<((i*37+91)&255)) for i in range(index,index+k))
            out = buf(*([0xcc]*128))
            fn(buf(*p),out)
            assert bytes(out) == expected+bytes([0xcc])*(128-k),(name,cpu,seed)


@pytest.mark.parametrize("k",[13,17,19,23,29])
def test_scalable_to_extended_fixed_nested_extract(run_cli,tmp_path,k):
    # These fixed vector lengths have extended EVTs, so X86's combine skips
    # its fixed-size query while the scalable inner extraction is pending.
    ir = f"""
declare <vscale x 32 x i32> @llvm.vector.extract.nxv32i32.nxv64i32(<vscale x 64 x i32>,i64 immarg)
declare <{k} x i32> @llvm.vector.extract.v{k}i32.nxv32i32(<vscale x 32 x i32>,i64 immarg)
define void @probe(i32 %x,ptr %out) {{
%i = insertelement <vscale x 64 x i32> poison,i32 %x,i32 0
%s = shufflevector <vscale x 64 x i32> %i,<vscale x 64 x i32> poison,<vscale x 64 x i32> zeroinitializer
%m = call <vscale x 32 x i32> @llvm.vector.extract.nxv32i32.nxv64i32(<vscale x 64 x i32> %s,i64 0)
%e = call <{k} x i32> @llvm.vector.extract.v{k}i32.nxv32i32(<vscale x 32 x i32> %m,i64 0)
store <{k} x i32> %e,ptr %out,align 1
ret void
}}
"""
    lib = compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp","-mcpu=haswell",
                          "-combiner-topological-sorting=false","-verify-machineinstrs")
    fn = lib.probe
    fn.argtypes,fn.restype = [ctypes.c_uint32,ctypes.c_void_p],None
    buf = ctypes.c_ubyte*128
    for x in (0,37,0x80000001,0xffffffff):
        out = buf(*([0xcc]*128))
        fn(x,out)
        expected = x.to_bytes(4,"little")*k
        assert bytes(out) == expected+bytes([0xcc])*(128-4*k),(k,x)


@pytest.mark.parametrize("sorting",["false","true"])
def test_shared_scalable_splat_with_frozen_use(run_cli,tmp_path,sorting):
    ir = """
declare <13 x i32> @llvm.vector.extract.v13i32.nxv32i32(<vscale x 32 x i32>,i64 immarg)
define void @probe(ptr %p,ptr %out,ptr %extra) {
%x = load volatile i32,ptr %p,align 1
%i = insertelement <vscale x 32 x i32> poison,i32 %x,i32 0
%s = shufflevector <vscale x 32 x i32> %i,<vscale x 32 x i32> poison,<vscale x 32 x i32> zeroinitializer
%e = call <13 x i32> @llvm.vector.extract.v13i32.nxv32i32(<vscale x 32 x i32> %s,i64 0)
%f = freeze <vscale x 32 x i32> %s
%other = call <13 x i32> @llvm.vector.extract.v13i32.nxv32i32(<vscale x 32 x i32> %f,i64 0)
store <13 x i32> %e,ptr %out,align 1
store <13 x i32> %other,ptr %extra,align 1
ret void
}
"""
    lib = compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp","-mcpu=haswell",
                          "-combiner-topological-sorting="+sorting,"-verify-machineinstrs")
    fn = lib.probe
    fn.argtypes,fn.restype = [ctypes.c_void_p]*3,None
    buf = ctypes.c_ubyte*128
    for x in (0,37,0x80000001,0xffffffff):
        inp = ctypes.c_uint32(x)
        out,extra = buf(*([0xcc]*128)),buf(*([0xdd]*128))
        fn(ctypes.byref(inp),out,extra)
        expected = x.to_bytes(4,"little")*13
        assert bytes(out) == expected+bytes([0xcc])*76,x
        assert bytes(extra) == expected+bytes([0xdd])*76,x


@pytest.mark.parametrize("cpu",["x86-64","haswell"])
def test_extract_repeated_concatenation(run_cli,tmp_path,cpu):
    ir = """
declare <8 x i32> @llvm.vector.extract.v8i32.v16i32(<16 x i32>,i64 immarg)
define void @probe(ptr %p,ptr %q,ptr %out) {
%a = load volatile <4 x i32>,ptr %p,align 1
%b = load volatile <4 x i32>,ptr %q,align 1
%s = shufflevector <4 x i32> %a,<4 x i32> %b,<16 x i32> <i32 0,i32 1,i32 2,i32 3,i32 4,i32 5,i32 6,i32 7,i32 0,i32 1,i32 2,i32 3,i32 4,i32 5,i32 6,i32 7>
%e = call <8 x i32> @llvm.vector.extract.v8i32.v16i32(<16 x i32> %s,i64 8)
store <8 x i32> %e,ptr %out,align 1
ret void
}
"""
    lib = compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp","-mcpu="+cpu,
                          "-verify-machineinstrs")
    fn = lib.probe
    fn.argtypes,fn.restype = [ctypes.c_void_p]*3,None
    buf = ctypes.c_ubyte*128
    p = bytes((i*37+173)&255 for i in range(128))
    q = bytes((i*19+93)&255 for i in range(128))
    out = buf(*([0xcc]*128))
    fn(buf(*p),buf(*q),out)
    assert bytes(out) == p[:16]+q[:16]+bytes([0xcc])*96

# ---- targeted: DAGCombiner__anonymous_namespace_DAGCombiner_ForwardStoreValueToDirectLoad_llvm_LoadSDNode_lambda_llvm_LoadSDNode_llvm_SDValue_llvm_SDValue_1_operator_llvm_LoadSDNode_llvm_SDValue_llvm_SDValue_const_and1 ----
# Store-to-load forwarding through llc's normal IR/object interface.
def forwarding_module():
    definitions, cases = [], []
    types = [("i8", 1), ("i16", 2), ("i32", 4), ("i64", 8),
             ("i128", 16), ("half", 2), ("bfloat", 2), ("float", 4),
             ("double", 8), ("<1 x i64>", 8), ("<2 x i32>", 8),
             ("<4 x i16>", 8), ("<8 x i8>", 8), ("<2 x float>", 8),
             ("<2 x i64>", 16), ("<4 x i32>", 16), ("<8 x i16>", 16),
             ("<16 x i8>", 16), ("<4 x float>", 16), ("<2 x double>", 16),
             ("<8 x i32>", 32), ("<4 x i64>", 32), ("<8 x float>", 32),
             ("<16 x i32>", 64), ("<8 x double>", 64)]
    for st, ss in types:
        for lt, ls in types:
            if ls > ss:
                continue
            for offset in sorted({0, ss - ls}):
                name = f"forward_{len(cases)}"
                definitions.append(f"""define void @{name}(ptr %src, ptr %mem, ptr %out) {{
  %value = load {st}, ptr %src, align 1
  store {st} %value, ptr %mem, align 1
  %address = getelementptr i8, ptr %mem, i64 {offset}
  %result = load {lt}, ptr %address, align 1
  store {lt} %result, ptr %out, align 1
  ret void
}}""")
                cases.append((name, ss, ls, offset))
    return "\n".join(definitions), cases


@pytest.mark.parametrize("cpu", ["x86-64", "haswell"])
def test_forwarding_memory_types_and_offsets(run_cli, tmp_path, cpu):
    ir, cases = forwarding_module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp",
                          f"-mcpu={cpu}", "-verify-machineinstrs")
    for name, store_size, load_size, offset in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 3, None
        for seed in (17, 193):
            # Finite half/bfloat values as well as arbitrary integer bytes.
            source = bytes((seed + j * 19) & 0x7f for j in range(128))
            backing = [aligned_bytes(x) for x in
                       (source, bytes([0xa5]) * 128, bytes([0xcc]) * 128)]
            fn(*(x[1] for x in backing))
            assert bytes(backing[0][1]) == source, name
            assert bytes(backing[1][1]) == source[:store_size] + bytes([0xa5]) * (128 - store_size), name
            assert bytes(backing[2][1]) == source[offset:offset + load_size] + bytes([0xcc]) * (128 - load_size), name


def test_avx512_forwarding_assembly(run_cli):
    ir, cases = forwarding_module()
    result = run_cli("-mtriple=x86_64-linux-gnu", "-mcpu=skylake-avx512",
                     "-O2", "-disable-cgp", "-verify-machineinstrs",
                     "-o", "-", "-", stdin=ir, timeout=90)
    assert result.exit_code == 0, result.stderr
    for name, _, _, _ in cases:
        assert f"{name}:" in result.stdout, name
    assert "%zmm" in result.stdout
    assert result.stdout.count("\tretq") == len(cases)


@pytest.mark.parametrize("triple", ["aarch64-unknown-linux-gnu", "powerpc64-unknown-linux-gnu", "s390x-unknown-linux-gnu"])
def test_missing_indexed_and_big_endian_backends(run_cli, triple):
    result = run_cli(f"-mtriple={triple}", "-o", "-", "-",
                     stdin="define i64 @read(ptr %p) { %v = load i64, ptr %p\nret i64 %v }\n")
    assert result.exit_code != 0
    assert "unable to get target for" in result.stderr
    assert triple in result.stderr


def test_big_endian_ir_layout_is_overridden(run_cli):
    ir = '''target datalayout = "E-p:64:64"
define i32 @low_word(ptr %p, i64 %x) {
  store i64 %x, ptr %p, align 8
  %v = load i32, ptr %p, align 4
  ret i32 %v
}
'''
    result = run_cli("-mtriple=x86_64-linux-gnu", "-O2", "-disable-cgp",
                     "-o", "-", "-", stdin=ir)
    assert result.exit_code == 0, result.stderr
    assert re.search(r"mov[ql]\s+%(?:rsi|esi),\s*%(?:rax|eax)", result.stdout), result.stdout
    assert "shrq" not in result.stdout


def extension_module():
    definitions, cases = [], []
    for lanes in (1, 2, 4, 8, 16):
        for src_bits in (16, 32, 64):
            for mem_bits in (8, 16, 32):
                if mem_bits >= src_bits:
                    continue
                for out_bits in (16, 32, 64):
                    if out_bits <= mem_bits:
                        continue
                    for ext in ("sext", "zext"):
                        def ty(bits):
                            return f"i{bits}" if lanes == 1 else f"<{lanes} x i{bits}>"
                        st, mt, lt = ty(src_bits), ty(mem_bits), ty(out_bits)
                        name = f"extend_{len(cases)}"
                        definitions.append(f"""define void @{name}(ptr %src, ptr %mem, ptr %out) {{
  %value = load {st}, ptr %src, align 1
  %truncated = trunc {st} %value to {mt}
  store {mt} %truncated, ptr %mem, align 1
  %loaded = load {mt}, ptr %mem, align 1
  %extended = {ext} {mt} %loaded to {lt}
  store {lt} %extended, ptr %out, align 1
  ret void
}}""")
                        cases.append((name, lanes, src_bits // 8, mem_bits // 8, out_bits // 8, ext))
    return "\n".join(definitions), cases


@pytest.mark.parametrize("sorting", ["false", "true"])
def test_truncated_stores_and_extending_loads(run_cli, tmp_path, sorting):
    ir, cases = extension_module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp",
                          "-mcpu=haswell", f"-combiner-topological-sorting={sorting}",
                          "-verify-machineinstrs")
    for name, lanes, ss, ms, os, ext in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 3, None
        for seed in (17, 193):
            source = bytes((seed + j * 37) & 255 for j in range(128))
            stored = b"".join(source[j * ss:j * ss + ms] for j in range(lanes))
            extended = b"".join(int.from_bytes(stored[j * ms:(j + 1) * ms], "little",
                                signed=ext == "sext").to_bytes(os, "little", signed=ext == "sext")
                                for j in range(lanes))
            backing = [aligned_bytes(x) for x in
                       (source, bytes([0xa5]) * 128, bytes([0xcc]) * 128)]
            fn(*(x[1] for x in backing))
            assert bytes(backing[1][1]) == stored + bytes([0xa5]) * (128 - len(stored)), name
            assert bytes(backing[2][1]) == extended + bytes([0xcc]) * (128 - len(extended)), name


def test_address_space_mismatch_prevents_forwarding(run_cli):
    result = run_cli("-mtriple=x86_64-linux-gnu", "-O2", "-disable-cgp",
                     "-verify-machineinstrs", "-o", "-", "-", stdin='''
define i64 @different_spaces(ptr %p, i64 %x) {
  store i64 %x, ptr %p, align 8
  %other = addrspacecast ptr %p to ptr addrspace(1)
  %v = load i64, ptr addrspace(1) %other, align 8
  ret i64 %v
}
''')
    assert result.exit_code == 0, result.stderr
    assert re.search(r"movq\s+%rsi,\s*\(%rdi\)", result.stdout), result.stdout
    assert re.search(r"movq\s+\(%rdi\),\s*%rax", result.stdout), result.stdout


@pytest.mark.parametrize("cpu", ["pentium", "pentium4"])
def test_32bit_scalar_bitcast_legality(run_cli, cpu):
    definitions = []
    for index, (st, lt) in enumerate((("i32", "float"), ("float", "i32"),
                                      ("i64", "double"), ("double", "i64"))):
        definitions.append(f"""define void @cast_{index}(ptr %src, ptr %mem, ptr %out) {{
  %v = load {st}, ptr %src, align 8
  store {st} %v, ptr %mem, align 8
  %r = load {lt}, ptr %mem, align 8
  store {lt} %r, ptr %out, align 8
  ret void
}}""")
    result = run_cli("-mtriple=i386-unknown-linux-gnu", f"-mcpu={cpu}",
                     "-O2", "-disable-cgp", "-verify-machineinstrs",
                     "-o", "-", "-", stdin="\n".join(definitions))
    assert result.exit_code == 0, result.stderr
    assert result.stdout.count("\tretl") == 4, result.stdout
    assert all(f"cast_{i}:" in result.stdout for i in range(4))


@pytest.mark.parametrize("sorting", ["false", "true"])
def test_promoted_subbyte_loads(run_cli, tmp_path, sorting):
    definitions, cases = [], []
    for bits in (1, 2, 3, 7, 9, 15, 17, 31):
        for ext in ("sext", "zext"):
            name = f"subbyte_{bits}_{ext}"
            definitions.append(f"""define i64 @{name}(ptr %p, i64 %x) {{
  %v = trunc i64 %x to i{bits}
  store i{bits} %v, ptr %p, align 1
  %loaded = load i{bits}, ptr %p, align 1
  %result = {ext} i{bits} %loaded to i64
  ret i64 %result
}}""")
            cases.append((name, bits, ext))
    lib = compile_library(run_cli, tmp_path, "\n".join(definitions), "-O2",
                          "-disable-cgp", f"-combiner-topological-sorting={sorting}")
    for name, bits, ext in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p, ctypes.c_uint64], ctypes.c_int64
        for value in (0, 1, (1 << bits) - 1, 0xFEDCBA9876543210):
            memory = (ctypes.c_ubyte * 8)(*([0xa5] * 8))
            result = value & ((1 << bits) - 1)
            if ext == "sext" and result & (1 << (bits - 1)):
                result -= 1 << bits
            assert fn(memory, value) == result, (name, value)
            assert int.from_bytes(memory, "little") & ((1 << bits) - 1) == value & ((1 << bits) - 1)


def special_forwarding_module():
    definitions = []
    # Floating extending loads cannot be represented by an integer mask or by
    # extendLoadedValueToExtension's integer-only extension switch.
    for st, mt, lt in (("x86_fp80", "float", "x86_fp80"),
                       ("x86_fp80", "double", "x86_fp80"),
                       ("double", "float", "double"),
                       ("float", "half", "float"),
                       ("<4 x float>", "<4 x half>", "<4 x float>"),
                       ("<8 x float>", "<8 x half>", "<8 x float>")):
        name = f"fp_{len(definitions)}"
        definitions.append(f"""define void @{name}(ptr %src, ptr %mem, ptr %out) {{
  %v = load {st}, ptr %src, align 1
  %t = fptrunc {st} %v to {mt}
  store {mt} %t, ptr %mem, align 1
  %l = load {mt}, ptr %mem, align 1
  %r = fpext {mt} %l to {lt}
  store {lt} %r, ptr %out, align 1
  ret void
}}""")
    for lanes in (2, 4, 8, 16, 32):
        for bits in (1, 2, 3, 7, 8, 16):
            for ext in ("sext", "zext"):
                st, mt = f"<{lanes} x i32>", f"<{lanes} x i{bits}>"
                name = f"predicate_{len(definitions)}"
                definitions.append(f"""define void @{name}(ptr %src, ptr %mem, ptr %out) {{
  %v = load {st}, ptr %src, align 1
  %t = trunc {st} %v to {mt}
  store {mt} %t, ptr %mem, align 1
  %l = load {mt}, ptr %mem, align 1
  %r = {ext} {mt} %l to {st}
  store {st} %r, ptr %out, align 1
  ret void
}}""")
    return "\n".join(definitions), len(definitions)


@pytest.mark.parametrize("cpu", ["haswell", "skylake-avx512", "sapphirerapids"])
@pytest.mark.parametrize("sorting", ["false", "true"])
def test_floating_and_predicate_extensions(run_cli, cpu, sorting):
    ir, count = special_forwarding_module()
    result = run_cli("-mtriple=x86_64-linux-gnu", f"-mcpu={cpu}", "-O2",
                     "-disable-cgp", "-verify-machineinstrs",
                     f"-combiner-topological-sorting={sorting}",
                     "-o", "-", "-", stdin=ir, timeout=90)
    assert result.exit_code == 0, result.stderr
    assert result.stdout.count("\tretq") == count, result.stdout
    assert all(f"fp_{i}:" in result.stdout for i in range(6))
    assert "fstp" in result.stdout, result.stdout


@pytest.mark.parametrize("skip", [0, 4, 8, 12, 16, 20, 24, 32, 48, 64])
def test_delayed_scalar_forwarding(run_cli, skip):
    ir = '''define x86_fp80 @rounded_extended(ptr %p, x86_fp80 %x) {
  %t = fptrunc x86_fp80 %x to float
  store float %t, ptr %p, align 4
  %l = load float, ptr %p, align 4
  %r = fpext float %l to x86_fp80
  ret x86_fp80 %r
}
define double @extended(ptr %p, float %x) {
  store float %x, ptr %p, align 4
  %l = load float, ptr %p, align 4
  %r = fpext float %l to double
  ret double %r
}
define i64 @signed_truncate(ptr %p, i64 %x) {
  %t = trunc i64 %x to i8
  store i8 %t, ptr %p, align 1
  %l = load i8, ptr %p, align 1
  %r = sext i8 %l to i64
  ret i64 %r
}
define float @bits_to_float(ptr %p, i32 %x) {
  store i32 %x, ptr %p, align 4
  %l = load float, ptr %p, align 4
  ret float %l
}
define i32 @float_to_bits(ptr %p, float %x) {
  store float %x, ptr %p, align 4
  %l = load i32, ptr %p, align 4
  ret i32 %l
}
'''
    result = run_cli("-mtriple=i386-linux-gnu", "-mcpu=pentium", "-O2",
                     "-disable-cgp", "-verify-machineinstrs",
                     f"-debug-counter=dagcombine={skip}-99999",
                     "-o", "-", "-", stdin=ir)
    assert result.exit_code == 0, result.stderr
    assert result.stdout.count("\tretl") == 5, result.stdout
    assert "fld" in result.stdout and "fstp" in result.stdout, result.stdout


def test_undef_base_is_not_forwarded(run_cli):
    result = run_cli("-mtriple=x86_64-linux-gnu", "-O2", "-disable-cgp",
                     "-verify-machineinstrs", "-o", "-", "-", stdin='''
define i32 @undef_base(i64 %x) {
  store i64 %x, ptr undef, align 8
  %v = load i32, ptr undef, align 4
  ret i32 %v
}
''')
    assert result.exit_code == 0, result.stderr
    assert "undef_base:" in result.stdout
    assert re.search(r"movl\s+\([^\n]+\),\s*%eax", result.stdout), result.stdout
    assert "\tretq" in result.stdout


@pytest.mark.parametrize("skip", [0, 4, 8, 12, 16, 24, 32])
def test_32bit_illegal_integer_store_bitcast(run_cli, skip):
    result = run_cli("-mtriple=i386-linux-gnu", "-mcpu=pentium4", "-O2",
                     "-disable-cgp", "-verify-machineinstrs",
                     f"-debug-counter=dagcombine={skip}-99999",
                     "-o", "-", "-", stdin='''
define double @wide_cast(ptr %p, i64 %x) {
  store i64 %x, ptr %p, align 8
  %v = load double, ptr %p, align 8
  ret double %v
}
''')
    assert result.exit_code == 0, result.stderr
    assert "wide_cast:" in result.stdout and "\tretl" in result.stdout
    assert "fldl" in result.stdout, result.stdout


@pytest.mark.parametrize("sorting,skip", [("false", 3), ("true", 9)])
def test_scalable_undef_forwarding_disappears_before_legalization(run_cli, sorting, skip):
    # Delay the initial visits to stores, so the intervening load forwards
    # before x86 tries to lower a scalable memory operation.
    result = run_cli("-mtriple=x86_64-linux-gnu", "-O2", "-disable-cgp",
                     f"-combiner-topological-sorting={sorting}",
                     f"-debug-counter=dagcombine={skip}-99999",
                     "-verify-machineinstrs", "-o", "-", "-", stdin='''
define void @scalable_undef(ptr %p, ptr %out) {
  store <vscale x 4 x i32> undef, ptr %p, align 16
  %v = load <vscale x 4 x i32>, ptr %p, align 16
  store <vscale x 4 x i32> %v, ptr %out, align 16
  ret void
}
''')
    assert result.exit_code == 0, result.stderr
    body = result.stdout.split("# %bb.0:", 1)[1].split(".Lfunc_end0:", 1)[0]
    assert body.strip() == "retq", result.stdout


@pytest.mark.parametrize("skip", range(6))
def test_fixed_load_from_scalable_store_is_rejected(run_cli, skip):
    result = run_cli("-mtriple=x86_64-linux-gnu", "-O2", "-disable-cgp",
                     f"-debug-counter=dagcombine={skip}-99999", "-verify-machineinstrs",
                     "-o", "-", "-", stdin='''
define i32 @mixed_scalability(ptr %p) {
  store <vscale x 4 x i32> undef, ptr %p, align 16
  %v = load i32, ptr %p, align 4
  ret i32 %v
}
''')
    assert result.exit_code == 0, result.stderr
    assert re.search(r"movl\s+\(%rdi\),\s*%eax", result.stdout), result.stdout


@pytest.mark.parametrize("offset", [0, 4])
@pytest.mark.parametrize("skip", range(6))
def test_scalable_load_with_disappearing_value(run_cli, offset, skip):
    result = run_cli("-mtriple=x86_64-linux-gnu", "-O2", "-disable-cgp",
                     f"-debug-counter=dagcombine={skip}-99999", "-verify-machineinstrs",
                     "-o", "-", "-", stdin=f'''
define i32 @dead_scalable_value(ptr %p) {{
  store <vscale x 4 x i32> undef, ptr %p, align 16
  %q = getelementptr i8, ptr %p, i64 {offset}
  %v = load <vscale x 4 x i32>, ptr %q, align 16
  %zero = and <vscale x 4 x i32> %v, zeroinitializer
  %x = extractelement <vscale x 4 x i32> %zero, i32 0
  ret i32 %x
}}
''')
    assert result.exit_code == 0, result.stderr
    assert re.search(r"xorl\s+%eax,\s*%eax", result.stdout), result.stdout
    assert "\tretq" in result.stdout


@pytest.mark.parametrize("skip", [0, 4, 8, 12, 16, 24, 32, 48])
def test_predicate_load_from_truncated_vector_store(run_cli, skip):
    definitions = []
    for lanes in (2, 4, 8, 16):
        for bits in (1, 8, 16):
            definitions.append(f'''define <8 x i1> @narrow_{lanes}_{bits}(ptr %p, <{lanes} x i32> %v) {{
  %t = trunc <{lanes} x i32> %v to <{lanes} x i{bits}>
  store <{lanes} x i{bits}> %t, ptr %p, align 1
  %x = load <8 x i1>, ptr %p, align 1
  ret <8 x i1> %x
}}
''')
    result = run_cli("-mtriple=x86_64-linux-gnu", "-mcpu=skylake-avx512",
                     "-O2", "-disable-cgp", f"-debug-counter=dagcombine={skip}-99999",
                     "-verify-machineinstrs", "-o", "-", "-", stdin="\n".join(definitions))
    assert result.exit_code == 0, result.stderr
    assert result.stdout.count("\tretq") == len(definitions), result.stdout
    assert "%k" in result.stdout, result.stdout


@pytest.mark.parametrize("cpu", ["knl", "skylake-avx512"])
def test_predicate_bitcast_profitability_without_dq(run_cli, cpu):
    result = run_cli("-mtriple=x86_64-linux-gnu", f"-mcpu={cpu}", "-mattr=-avx512dq",
                     "-O2", "-disable-cgp", "-verify-machineinstrs",
                     "-o", "-", "-", stdin='''
define i8 @packed_mask(ptr %p, <8 x i1> %mask) {
  store <8 x i1> %mask, ptr %p, align 1
  %v = load i8, ptr %p, align 1
  ret i8 %v
}
''')
    assert result.exit_code == 0, result.stderr
    assert "packed_mask:" in result.stdout
    assert re.search(r"kmov[wd]\s+%k0,\s*%eax", result.stdout), result.stdout
    assert re.search(r"movb\s+%al,\s*\(%rdi\)", result.stdout), result.stdout
    assert "\tretq" in result.stdout


@pytest.mark.parametrize("sorting", ["false", "true"])
@pytest.mark.parametrize("skip", [2, 8])
def test_floating_truncation_cannot_use_integer_mask(run_cli, sorting, skip):
    result = run_cli("-mtriple=i386-linux-gnu", "-mcpu=pentium", "-O2",
                     "-disable-cgp", f"-combiner-topological-sorting={sorting}",
                     f"-debug-counter=dagcombine=0-{skip - 1}:{skip + 1}-99999",
                     "-verify-machineinstrs", "-o", "-", "-", stdin='''
define x86_fp80 @fp_mask(ptr %p, x86_fp80 %x) {
  %t = fptrunc x86_fp80 %x to float
  store float %t, ptr %p, align 4
  %l = load float, ptr %p, align 4
  %r = fpext float %l to x86_fp80
  ret x86_fp80 %r
}
''')
    assert result.exit_code == 0, result.stderr
    assert "fstps" in result.stdout and "flds" in result.stdout, result.stdout
    assert "\tretl" in result.stdout


@pytest.mark.parametrize("sorting", ["false", "true"])
@pytest.mark.parametrize("skip", [0, 1, 2, 4, 8])
def test_odd_integer_store_sizes_and_vector_elements(run_cli, sorting, skip):
    definitions = []
    for bits in (24, 40, 48, 80, 96, 112):
        for lanes, elt in ((1, 16), (1, 32), (1, 64), (2, 16), (2, 32)):
            vt = f"<{lanes} x i{elt}>"
            definitions.append(f'''define {vt} @odd_{bits}_{lanes}_{elt}(ptr %p, i{bits} %v) {{
  store i{bits} %v, ptr %p, align 1
  %x = load {vt}, ptr %p, align 1
  ret {vt} %x
}}
''')
    result = run_cli("-mtriple=x86_64-linux-gnu", "-O2", "-disable-cgp",
                     f"-combiner-topological-sorting={sorting}",
                     f"-debug-counter=dagcombine={skip}-99999", "-verify-machineinstrs",
                     "-o", "-", "-", stdin="\n".join(definitions))
    assert result.exit_code == 0, result.stderr
    assert result.stdout.count("\tretq") == len(definitions), result.stdout
    assert "odd_24_1_16:" in result.stdout


@pytest.mark.parametrize("sorting", ["false", "true"])
@pytest.mark.parametrize("skip", [0, 4, 8, 16, 32])
def test_odd_stores_to_legal_predicate_loads(run_cli, sorting, skip):
    definitions = []
    for bits in (24, 40, 48, 80, 96, 112):
        for lanes in (1, 2, 8, 16, 32, 64):
            vt = f"<{lanes} x i1>"
            definitions.append(f'''define {vt} @mask_{bits}_{lanes}(ptr %p, i{bits} %v) {{
  store i{bits} %v, ptr %p, align 1
  %x = load {vt}, ptr %p, align 1
  ret {vt} %x
}}
''')
    result = run_cli("-mtriple=x86_64-linux-gnu", "-mcpu=skylake-avx512",
                     "-O2", "-disable-cgp", f"-combiner-topological-sorting={sorting}",
                     f"-debug-counter=dagcombine={skip}-99999", "-verify-machineinstrs",
                     "-o", "-", "-", stdin="\n".join(definitions))
    assert result.exit_code == 0, result.stderr
    assert result.stdout.count("\tretq") == len(definitions), result.stdout
    assert "mask_24_16:" in result.stdout

# ---- targeted: DAGCombiner__anonymous_namespace_DAGCombiner_visitSTORE_llvm_SDNode_and2 ----
# Exercise store DAG combines through llc's IR and object interfaces.
def compile_asm(run_cli, ir, *options):
    result = run_cli("-mtriple=x86_64-unknown-linux-gnu", "-O2",
                     "-fast-isel=false", "-disable-cgp", "-verify-machineinstrs",
                     *options, "-o", "-", "-", stdin=ir, timeout=90)
    assert result.exit_code == 0, result.stderr
    assert re.search(r"\bret[lq]?\b", result.stdout), result.stdout
    return result.stdout


def scalar_stores():
    return """
define void @volatile_undef(ptr %p) {
  store volatile i32 undef, ptr %p, align 4
  ret void
}
define void @copy_float(ptr %p, ptr %q) {
  %x = load float, ptr %p, align 4
  store float %x, ptr %q, align 4
  ret void
}
define void @volatile_roundtrip(ptr %p) {
  %x = load volatile i32, ptr %p, align 4
  store volatile i32 %x, ptr %p, align 4
  ret void
}
define void @prior_volatile(ptr %p, i32 %a, i32 %b) {
  store volatile i32 %a, ptr %p, align 4
  store i32 %b, ptr %p, align 4
  ret void
}
define void @different_store_width(ptr %p, i8 %a, i32 %b) {
  store i8 %a, ptr %p, align 1
  store i32 %b, ptr %p, align 1
  ret void
}
define void @undef_pointer(ptr %p, i32 %a, i32 %b) {
  store i32 %a, ptr undef, align 1
  store i32 %b, ptr %p, align 1
  ret void
}
define void @space_mismatch(ptr %p, ptr addrspace(1) %q, i32 %a, i32 %b) {
  store i32 %a, ptr addrspace(1) %q, align 1
  store i32 %b, ptr %p, align 1
  ret void
}
define void @opaque_constant(ptr %p) {
  %opaque = bitcast i32 305419896 to i32
  %narrow = trunc i32 %opaque to i8
  store i8 %narrow, ptr %p, align 1
  ret void
}
define void @shared_trunc(ptr %p, ptr %q, i32 %x) {
  %t = trunc i32 %x to i8
  store i8 %t, ptr %p, align 1
  store volatile i8 %t, ptr %q, align 1
  ret void
}
define void @different_load_width(ptr %p) {
  %x = load i32, ptr %p, align 1
  %t = trunc i32 %x to i8
  store i8 %t, ptr %p, align 1
  ret void
}
define void @pack(ptr %p, i32 %lo, i32 %hi) {
  %l = zext i32 %lo to i64
  %h = zext i32 %hi to i64
  %s = shl i64 %h, 32
  %v = or i64 %l, %s
  store i64 %v, ptr %p, align 1
  ret void
}
define void @pack_float(ptr %p, i32 %lo, float %hi) {
  %bits = bitcast float %hi to i32
  %l = zext i32 %lo to i64
  %h = zext i32 %bits to i64
  %s = shl i64 %h, 32
  %v = or i64 %l, %s
  store i64 %v, ptr %p, align 1
  ret void
}
define void @wide_opaque(ptr %p) {
  %opaque = bitcast i8 120 to i8
  store i8 %opaque, ptr %p, align 1
  ret void
}
define void @load_space_cast(ptr %p) {
  %q = addrspacecast ptr %p to ptr addrspace(1)
  %v = load i32, ptr addrspace(1) %q, align 1
  store i32 %v, ptr %p, align 1
  ret void
}
define i32 @live_load_different_width(ptr %p) {
  %x = load i32, ptr %p, align 1
  %t = trunc i32 %x to i8
  store i8 %t, ptr %p, align 1
  ret i32 %x
}
define void @same_value_different_memory_type(ptr %p) {
  store i1 true, ptr %p, align 1
  store i8 1, ptr %p, align 1
  ret void
}
define void @opaque_i1(ptr %p) {
  %opaque = bitcast i1 true to i1
  store i1 %opaque, ptr %p, align 1
  ret void
}
define void @opaque_i7(ptr %p) {
  %opaque = bitcast i7 -1 to i7
  store i7 %opaque, ptr %p, align 1
  ret void
}
define void @last_volatile(ptr %p, i32 %a, i32 %b) {
  store volatile i32 %a, ptr %p, align 4
  store volatile i32 %b, ptr %p, align 4
  ret void
}
define void @same_value_space_cast(ptr %p, i32 %v) {
  %q = addrspacecast ptr %p to ptr addrspace(1)
  store i32 %v, ptr addrspace(1) %q, align 4
  store i32 %v, ptr %p, align 4
  ret void
}
define void @scalar_extload_store(ptr %p) {
  %small = load i8, ptr %p, align 1
  %wide = sext i8 %small to i32
  store i32 %wide, ptr %p, align 1
  ret void
}
"""


@pytest.mark.parametrize("options", [(), ("-O0",), ("-force-split-store",),
                                     ("-mtriple=i386-unknown-linux-gnu",)])
def test_store_guards_and_packed_values(run_cli, options):
    assembly = compile_asm(run_cli, scalar_stores(), *options)
    for name in ("volatile_undef", "copy_float", "opaque_constant", "pack"):
        assert re.search(rf"^{name}:", assembly, re.MULTILINE), assembly
    assert re.search(r"\bmov[bwlq]\b", assembly), assembly


def test_store_values(run_cli, tmp_path):
    lib = compile_library(run_cli, tmp_path, scalar_stores(), "-O2",
                          "-disable-cgp", "-force-split-store")
    output = (ctypes.c_ubyte * 16)(*([0xA5] * 16))
    lib.opaque_constant.argtypes = [ctypes.c_void_p]
    lib.opaque_constant(output)
    assert bytes(output) == bytes([0x78] + [0xA5] * 15)
    lib.pack.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32]
    lib.pack(output, 0x12345678, 0xFEDCBA98)
    assert bytes(output) == bytes.fromhex("7856341298badcfe") + bytes([0xA5] * 8)
    lib.copy_float.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    source = ctypes.c_uint32(0x7FC01234)
    lib.copy_float(ctypes.byref(source), output)
    assert bytes(output)[:4] == bytes.fromhex("3412c07f")


def concat_trunc_module():
    definitions = []
    for n, src, dst in ((2, 64, 32), (4, 64, 32), (4, 32, 16),
                        (8, 32, 16), (8, 16, 8), (16, 16, 8),
                        (8, 64, 32), (16, 32, 16), (16, 32, 8), (32, 16, 8)):
        for shared in ("none", "low", "high"):
            for align in (1, 16, 64):
                v, t, cat = f"<{n} x i{src}>", f"<{n} x i{dst}>", f"<{2*n} x i{dst}>"
                mask = "<" + ", ".join(f"i32 {j}" for j in range(2*n)) + ">"
                extra = (f"store volatile {t} %{'l' if shared == 'low' else 'h'}, ptr %extra, align 1"
                         if shared != "none" else "")
                definitions.append(f"""
define void @cat_{n}_{src}_{dst}_{shared}_{align}(ptr %pa, ptr %pb, ptr %out, ptr %extra) {{
  %a = load {v}, ptr %pa, align 1
  %b = load {v}, ptr %pb, align 1
  %l = trunc {v} %a to {t}
  %h = trunc {v} %b to {t}
  %c = shufflevector {t} %l, {t} %h, <{2*n} x i32> {mask}
  store {cat} %c, ptr %out, align {align}
  {extra}
  ret void
}}
""")
    return "\n".join(definitions)


@pytest.mark.parametrize("cpu", ["x86-64", "haswell", "skylake-avx512"])
def test_concatenated_vector_truncations(run_cli, cpu):
    assembly = compile_asm(run_cli, concat_trunc_module(), f"-mcpu={cpu}")
    assert "cat_8_32_16_high_1:" in assembly
    assert re.search(r"\b(?:v?mov\w*|v?pmov\w*)\b", assembly), assembly


def masked_store_module():
    definitions = []
    for n in (2, 4, 8, 16):
        for bits in (32, 64):
            vt, mt = f"<{n} x i{bits}>", f"<{n} x i1>"
            for volatile in (False, True):
                for reverse in (False, True):
                    name = f"mask_{n}_{bits}_{int(volatile)}_{int(reverse)}"
                    lhs, rhs = ("%old", "%new") if reverse else ("%new", "%old")
                    definitions.append(f"""
define void @{name}(ptr %p, ptr %q, ptr %cmp) {{
  %old = load {'volatile ' if volatile else ''}{vt}, ptr %p, align 1
  %new = load {vt}, ptr %q, align 1
  %c = load {vt}, ptr %cmp, align 1
  %m = icmp sgt {vt} %c, zeroinitializer
  %s = select {mt} %m, {vt} {lhs}, {vt} {rhs}
  store {vt} %s, ptr %p, align 1
  ret void
}}
""")
    return "\n".join(definitions)


@pytest.mark.parametrize("cpu,features", [
    ("haswell", ""), ("znver3", ""),
    ("skylake-avx512", ""), ("knl", "-avx512vl"),
])
def test_select_load_store_masks(run_cli, cpu, features):
    options = (f"-mattr={features}",) if features else ()
    assembly = compile_asm(run_cli, masked_store_module(), f"-mcpu={cpu}", *options)
    assert "mask_8_32_0_0:" in assembly
    if cpu == "haswell":
        assert "vpmaskmovd" in assembly, assembly
    elif cpu in ("skylake-avx512", "knl"):
        assert re.search(r"\{%k[1-7]\}", assembly), assembly
    else:
        assert "vmovdqu" in assembly, assembly


def mixed_concat_module():
    defs = []
    for n, low, high, dst in ((16, 32, 16, 8), (16, 32, 64, 16),
                             (8, 64, 32, 16), (8, 64, 16, 8),
                             (16, 32, 32, 16), (8, 64, 64, 32)):
        for shared in (False, True):
            lo, hi, half, full = (f"<{n} x i{b}>" for b in (low, high, dst, dst))
            full = f"<{2*n} x i{dst}>"
            mask = "<" + ", ".join(f"i32 {i}" for i in range(2*n)) + ">"
            extra = f"store volatile {half} %h, ptr %extra, align 1" if shared else ""
            defs.append(f"""
define void @mixed_{n}_{low}_{high}_{dst}_{int(shared)}(ptr %a, ptr %b, ptr %out, ptr %extra) {{
  %x = load {lo}, ptr %a, align 1
  %y = load {hi}, ptr %b, align 1
  %l = trunc {lo} %x to {half}
  %h = trunc {hi} %y to {half}
  %c = shufflevector {half} %l, {half} %h, <{2*n} x i32> {mask}
  store {full} %c, ptr %out, align 1
  {extra}
  ret void
}}
""")
    return "\n".join(defs)


@pytest.mark.parametrize("features", ["+avx512f,-avx512bw,-avx512vl",
                                    "+avx512f,+avx512vl,+avx512bw"])
@pytest.mark.parametrize("sorting", ["true", "false"])
def test_mixed_concat_truncation_legality(run_cli, features, sorting):
    assembly = compile_asm(run_cli, mixed_concat_module(), "-mcpu=skylake-avx512",
                           f"-mattr={features}", f"-combiner-topological-sorting={sorting}")
    assert "mixed_16_32_16_8_1:" in assembly
    assert "vpmov" in assembly, assembly


def test_masked_store_address_spaces_and_scalar_conditions(run_cli):
    defs = []
    for n in (4, 8, 16):
        vt = f"<{n} x i32>"
        for scalar in (False, True):
            mask = "i1 %c" if scalar else f"<{n} x i1> %m"
            defs.append(f"""
define void @space_mask_{n}_{int(scalar)}(ptr %p, {vt} %v, {vt} %cmp, i1 %c) {{
  %q = addrspacecast ptr %p to ptr addrspace(1)
  %old = load {vt}, ptr addrspace(1) %q, align 1
  %m = icmp sgt {vt} %cmp, zeroinitializer
  %s = select {mask}, {vt} %v, {vt} %old
  store {vt} %s, ptr %p, align 1
  ret void
}}
define void @scalar_mask_{n}_{int(scalar)}(ptr %p, {vt} %v, {vt} %cmp, i1 %c) {{
  %old = load {vt}, ptr %p, align 1
  %m = icmp sgt {vt} %cmp, zeroinitializer
  %s = select {mask}, {vt} %v, {vt} %old
  store {vt} %s, ptr %p, align 1
  ret void
}}
""")
    assembly = compile_asm(run_cli, "\n".join(defs), "-mcpu=knl", "-mattr=-avx512vl")
    assert "space_mask_4_0:" in assembly
    assert re.search(r"\{%k[1-7]\}", assembly), assembly


@pytest.mark.parametrize("cpu", ["haswell", "knl", "skylake-avx512"])
def test_masked_store_extending_loads(run_cli, cpu):
    defs = []
    for n in (4, 8, 16):
        for low, high in ((8, 32), (16, 32), (32, 64)):
            small, vt, mt = f"<{n} x i{low}>", f"<{n} x i{high}>", f"<{n} x i1>"
            for ext in ("sext", "zext"):
                defs.append(f"""
define void @extend_mask_{n}_{low}_{high}_{ext}(ptr %p, {vt} %v, {vt} %cmp) {{
  %old = load {small}, ptr %p, align 1
  %wide = {ext} {small} %old to {vt}
  %m = icmp sgt {vt} %cmp, zeroinitializer
  %s = select {mt} %m, {vt} %v, {vt} %wide
  store {vt} %s, ptr %p, align 1
  ret void
}}
define void @extend_store_{n}_{low}_{high}_{ext}(ptr %p) {{
  %old = load {small}, ptr %p, align 1
  %wide = {ext} {small} %old to {vt}
  store {vt} %wide, ptr %p, align 1
  ret void
}}
""")
    assembly = compile_asm(run_cli, "\n".join(defs), f"-mcpu={cpu}")
    assert "extend_mask_8_16_32_sext:" in assembly
    assert re.search(r"\bv?pmov[sz]x", assembly), assembly


@pytest.mark.parametrize("order", ["same", "smaller", "larger", "distinct", "fixed_first", "fixed_last"])
def test_unsupported_scalable_stores(run_cli, order):
    small, large = "<vscale x 4 x i32>", "<vscale x 8 x i32>"
    first, second = ((large, small) if order == "smaller" else
                     (small, large) if order == "larger" else
                     ("i32", small) if order == "fixed_first" else
                     (small, "i32") if order == "fixed_last" else (small, small))
    q = "%q" if order == "distinct" else "%p"
    ir = f"""
define void @scalable_stores(ptr %p, ptr %q) {{
  store {first} zeroinitializer, ptr %p, align 4
  store {second} zeroinitializer, ptr {q}, align 4
  ret void
}}
"""
    result = run_cli("-mtriple=x86_64", "-O2", "-fast-isel=false", "-disable-cgp",
                     "-o", "-", "-", stdin=ir, timeout=30)
    assert result.exit_code != 0, result.stdout
    assert "scalable" in result.stderr.lower(), result.stderr
    assert "LLVM ERROR" in result.stderr, result.stderr


@pytest.mark.parametrize("sorting", ["true", "false"])
@pytest.mark.parametrize("distinct", [False, True])
def test_dead_scalable_predecessor_store(run_cli, sorting, distinct):
    assembly = compile_asm(run_cli, f"""
define void @dead_scalable(ptr %p, ptr %q, i32 %x) {{
  store <vscale x 4 x i32> undef, ptr %p, align 4
  store i32 %x, ptr {'%q' if distinct else '%p'}, align 4
  ret void
}}
""", f"-combiner-topological-sorting={sorting}")
    assert "movl" in assembly, assembly


DELAYED_INPUTS = {
    "mask": """
define void @delayed(ptr %p, <4 x i32> %v, <4 x i32> %cmp) {
  %old = load <4 x i32>, ptr %p, align 1
  %m = icmp sgt <4 x i32> %cmp, zeroinitializer
  %s = select <4 x i1> %m, <4 x i32> %v, <4 x i32> %old
  store <4 x i32> %s, ptr %p, align 1
  ret void
}
""",
    "concat": """
define void @delayed(ptr %a, ptr %b, ptr %out) {
  %x = load <16 x i32>, ptr %a, align 1
  %y = load <16 x i16>, ptr %b, align 1
  %l = trunc <16 x i32> %x to <16 x i8>
  %h = trunc <16 x i16> %y to <16 x i8>
  %c = shufflevector <16 x i8> %l, <16 x i8> %h, <32 x i32> <i32 0, i32 1, i32 2, i32 3, i32 4, i32 5, i32 6, i32 7, i32 8, i32 9, i32 10, i32 11, i32 12, i32 13, i32 14, i32 15, i32 16, i32 17, i32 18, i32 19, i32 20, i32 21, i32 22, i32 23, i32 24, i32 25, i32 26, i32 27, i32 28, i32 29, i32 30, i32 31>
  store <32 x i8> %c, ptr %out, align 1
  ret void
}
""",
    "pack": """
define void @delayed(ptr %p, float %lo, i32 %hi) {
  %bits = bitcast float %lo to i32
  %l = zext i32 %bits to i64
  %h = zext i32 %hi to i64
  %s = shl i64 %h, 32
  %v = or i64 %l, %s
  store i64 %v, ptr %p, align 1
  ret void
}
""",
}


@pytest.mark.parametrize("kind", DELAYED_INPUTS)
@pytest.mark.parametrize("skip", range(0, 100, 4))
def test_store_combines_after_delayed_operand_visits(run_cli, kind, skip):
    assembly = compile_asm(run_cli, DELAYED_INPUTS[kind], "-mcpu=knl",
                           "-mattr=-avx512bw,-avx512vl", "-disable-select-optimize",
                           "-combiner-topological-sorting=false",
                           f"-debug-counter=dagcombine={skip}-99999")
    assert "delayed:" in assembly
    assert re.search(r"\b(?:v?mov\w*|v?pmov\w*)\b", assembly), assembly


@pytest.mark.parametrize("skip", range(12))
@pytest.mark.parametrize("shape", ["fixed", "equal", "smaller", "distinct", "undef_pointer"])
def test_forwarded_scalable_value_removes_store(run_cli, skip, shape):
    vt = "<vscale x 4 x i32>"
    prior = "i32" if shape == "fixed" else "<vscale x 8 x i32>" if shape == "smaller" else vt
    pointer = "undef" if shape == "undef_pointer" else "%q" if shape == "distinct" else "%p"
    ir = f"""
define void @forwarded_store(ptr %p, ptr %q) {{
  store {vt} undef, ptr %q, align 4
  %v = load {vt}, ptr %q, align 4
  store {prior} undef, ptr %p, align 4
  store {vt} %v, ptr {pointer}, align 4
  ret void
}}
"""
    result = run_cli("-mtriple=x86_64", "-O2", "-fast-isel=false", "-disable-cgp",
                     "-combiner-topological-sorting=false",
                     f"-debug-counter=dagcombine={skip}-99999", "-o", "-", "-", stdin=ir)
    if result.exit_code == 0:
        body = result.stdout.split("# %bb.0:", 1)[1].split(".Lfunc_end0:", 1)[0]
        assert body.strip() == "retq", result.stdout
    else:
        assert "LLVM ERROR" in result.stderr and "scalable" in result.stderr.lower(), result.stderr


@pytest.mark.parametrize("sorting", ["true", "false"])
@pytest.mark.parametrize("tbaa", [False, True])
def test_narrow_store_demanded_bits(run_cli, sorting, tbaa):
    defs = []
    for bits in (1, 7, 15, 24, 31):
        for op in ("or", "xor", "and", "add"):
            mask = ((1 << 32) - (1 << bits)) if op == "and" else (1 << bits)
            if op == "and":
                mask = ((1 << 32) - 1) ^ (1 << bits)
            md1, md2 = (", !tbaa !3", ", !tbaa !4") if tbaa else ("", "")
            defs.append(f"""
define void @narrow_{bits}_{op}(ptr %p, i32 %x) {{
  %first = trunc i32 %x to i{bits}
  store i{bits} %first, ptr %p, align 1{md1}
  %changed = {op} i32 %x, {mask}
  %second = trunc i32 %changed to i{bits}
  store i{bits} %second, ptr %p, align 1{md2}
  ret void
}}
""")
    metadata = '''
!0 = !{!"store types"}
!1 = !{!"first", !0}
!2 = !{!"second", !0}
!3 = !{!1, !1, i64 0}
!4 = !{!2, !2, i64 0}
'''
    assembly = compile_asm(run_cli, "\n".join(defs) + metadata,
                           f"-combiner-topological-sorting={sorting}", "-combiner-use-tbaa=true")
    assert "narrow_7_or:" in assembly
    assert "movb" in assembly, assembly


@pytest.mark.parametrize("cpu", ["knl", "skylake-avx512"])
def test_bitwise_blend_stores(run_cli, cpu):
    defs = []
    for n, bits in ((4, 32), (8, 32), (2, 64), (4, 64)):
        vt, mt = f"<{n} x i{bits}>", f"<{n} x i1>"
        ones = "<" + ", ".join(f"i{bits} -1" for _ in range(n)) + ">"
        for variant in ("or", "xor"):
            body = (f"%a = and {vt} %old, %inv\n%b = and {vt} %v, %wide\n%s = or {vt} %a, %b"
                    if variant == "or" else
                    f"%diff = xor {vt} %old, %v\n%active = and {vt} %diff, %wide\n%s = xor {vt} %active, %old")
            defs.append(f"""
define void @blend_{n}_{bits}_{variant}(ptr %p, {vt} %v, {vt} %c) {{
  %old = load {vt}, ptr %p, align 1
  %mask = icmp sgt {vt} %c, zeroinitializer
  %wide = sext {mt} %mask to {vt}
  %inv = xor {vt} %wide, {ones}
  {body}
  store {vt} %s, ptr %p, align 1
  ret void
}}
""")
    assembly = compile_asm(run_cli, "\n".join(defs), f"-mcpu={cpu}", "-mattr=-avx512vl")
    assert "blend_4_32_or:" in assembly
    assert "vmov" in assembly, assembly


@pytest.mark.parametrize("cpu", ["knl", "skylake-avx512"])
def test_concat_truncations_from_live_vector_arguments(run_cli, cpu):
    defs = []
    for n, low, high, dst in ((16, 32, 16, 8), (16, 32, 32, 16),
                             (8, 64, 64, 32), (8, 64, 32, 16),
                             (8, 32, 16, 8), (4, 64, 32, 16)):
        a, b, half, full = f"<{n} x i{low}>", f"<{n} x i{high}>", f"<{n} x i{dst}>", f"<{2*n} x i{dst}>"
        mask = "<" + ", ".join(f"i32 {j}" for j in range(2*n)) + ">"
        for shared in (False, True):
            extra = f"store volatile {half} %h, ptr %extra, align 1" if shared else ""
            defs.append(f"""
define {a} @args_{n}_{low}_{high}_{dst}_{int(shared)}({a} %x, {b} %y, ptr %out, ptr %extra) {{
  %l = trunc {a} %x to {half}
  %h = trunc {b} %y to {half}
  %c = shufflevector {half} %l, {half} %h, <{2*n} x i32> {mask}
  store {full} %c, ptr %out, align 1
  {extra}
  ret {a} %x
}}
""")
    ir = "\n".join(defs).replace(") {", ') "min-legal-vector-width"="512" "prefer-vector-width"="512" {')
    assembly = compile_asm(run_cli, ir, f"-mcpu={cpu}", "-combiner-topological-sorting=false")
    assert "args_16_32_32_16_1:" in assembly
    assert "vpmov" in assembly, assembly


@pytest.mark.parametrize("sorting", ["true", "false"])
@pytest.mark.parametrize("optimization", ["-O0", "-O2"])
def test_chained_volatile_stores(run_cli, sorting, optimization):
    body = "\n".join(f"store volatile i32 {j}, ptr %p, align 4" for j in range(8))
    assembly = compile_asm(run_cli, f"define void @volatile_chain(ptr %p) {{\n{body}\nret void\n}}",
                           optimization, f"-combiner-topological-sorting={sorting}")
    assert len(re.findall(r"\bmovl\b.*\(%rdi\)", assembly)) == 8, assembly


def test_vector_store_results_and_untouched_lanes(run_cli, tmp_path):
    lib = compile_library(run_cli, tmp_path, concat_trunc_module() + masked_store_module(),
                          "-O2", "-disable-cgp", "-mcpu=haswell")
    source = (ctypes.c_uint32 * 8)(*[0xABCD0000 + 17 * j for j in range(8)])
    other = (ctypes.c_uint32 * 8)(*[0x12340000 + 31 * j for j in range(8)])
    out = (ctypes.c_uint16 * 17)(*([0xA5A5] * 17))
    extra = (ctypes.c_uint16 * 9)(*([0xB6B6] * 9))
    fn = lib.cat_8_32_16_high_1
    fn.argtypes = [ctypes.c_void_p] * 4
    fn(source, other, out, extra)
    assert list(out) == [x & 0xFFFF for x in list(source) + list(other)] + [0xA5A5]
    assert list(extra) == [x & 0xFFFF for x in other] + [0xB6B6]
    old = (ctypes.c_int32 * 9)(*range(100, 109))
    new = (ctypes.c_int32 * 8)(*range(200, 208))
    conditions = (ctypes.c_int32 * 8)(-1, 0, 1, -2, 2, 0, -3, 3)
    mask = lib.mask_8_32_0_0
    mask.argtypes = [ctypes.c_void_p] * 3
    mask(old, new, conditions)
    assert list(old) == [200 + j if conditions[j] > 0 else 100 + j for j in range(8)] + [108]


@pytest.mark.parametrize("cpu", ["haswell", "knl", "skylake-avx512"])
def test_concat_with_returned_high_truncation(run_cli, cpu):
    ir = """
define <8 x i16> @returned_high(ptr %a, ptr %b, ptr %out) {
  %x = load volatile <8 x i32>, ptr %a, align 1
  %y = load volatile <8 x i32>, ptr %b, align 1
  %l = trunc <8 x i32> %x to <8 x i16>
  %h = trunc <8 x i32> %y to <8 x i16>
  %c = shufflevector <8 x i16> %l, <8 x i16> %h, <16 x i32> <i32 0, i32 1, i32 2, i32 3, i32 4, i32 5, i32 6, i32 7, i32 8, i32 9, i32 10, i32 11, i32 12, i32 13, i32 14, i32 15>
  store <16 x i16> %c, ptr %out, align 1
  ret <8 x i16> %h
}
"""
    assembly = compile_asm(run_cli, ir, f"-mcpu={cpu}")
    assert "returned_high:" in assembly
    assert "vmov" in assembly, assembly

import struct


# ---- targeted: DAGCombiner__anonymous_namespace_DAGCombiner_visitSELECT_llvm_SDNode_and2 ----
# CLI regression tests for scalar SelectionDAG select combines.
def integer_select_module():
    definitions, declarations, cases = [], set(), []
    for bits in (8, 16, 32, 64):
        t = f"i{bits}"
        mask = (1 << bits) - 1

        def add(body, oracle):
            name = f"select_int_{len(cases)}"
            definitions.append(
                f"define {t} @{name}({t} %a, {t} %b, {t} %c, {t} %d) {{\n"
                + body + f"\nret {t} %r\n}}"
            )
            cases.append((name, bits, oracle))

        conds = f"%p = icmp ult {t} %a, %b\n%q = icmp ult {t} %c, %d\n"
        for op in ("and", "or"):
            add(conds + f"%pq = {op} i1 %p, %q\n%r = select i1 %pq, {t} %a, {t} %c",
                lambda a,b,c,d,op=op: a if ((a<b and c<d) if op=="and" else (a<b or c<d)) else c)
        for side in ("true", "false"):
            for common in (False, True):
                tv, fv = ("%a", "%c") if side == "true" else ("%a", "%d")
                if side == "true":
                    outer_tv,outer_fv = "%inner", "%c" if common else "%d"
                else:
                    outer_tv,outer_fv = "%a" if common else "%c", "%inner"
                add(conds + f"%inner = select i1 %q, {t} {tv}, {t} {fv}\n"
                    f"%r = select i1 %p, {t} {outer_tv}, {t} {outer_fv}",
                    lambda a,b,c,d,side=side,common=common:
                    ((a if c<d else c) if a<b else (c if common else d)) if side=="true"
                    else ((a if common else c) if a<b else (a if c<d else d)))
        for pred in ("eq", "ne"):
            for cmp in (17, 42, 99):
                add(f"%p = icmp ult {t} %a, %b\n%inner = select i1 %p, {t} 17, {t} 42\n"
                    f"%q = icmp {pred} {t} %inner, {cmp}\n%r = select i1 %q, {t} %c, {t} %d",
                    lambda a,b,c,d,pred=pred,cmp=cmp:
                    c if (((17 if a<b else 42)==cmp) == (pred=="eq")) else d)
            # Equal APInts in distinct opaque/non-opaque constant nodes.
            add(f"%opaque = bitcast {t} 17 to {t}\n%p = icmp ult {t} %a, %b\n"
                f"%inner = select i1 %p, {t} %opaque, {t} 17\n"
                f"%q = icmp {pred} {t} %inner, 17\n%r = select i1 %q, {t} %c, {t} %d",
                lambda a,b,c,d,pred=pred: c if pred=="eq" else d)
        intr = f"llvm.usub.with.overflow.i{bits}"
        declarations.add(f"declare {{{t}, i1}} @{intr}({t}, {t})")
        for inverse in (False, True):
            for other in ("reverse", "add", "wrong_left", "wrong_right", "independent"):
                operations = {
                    "reverse": f"sub {t} %b, %a",
                    "add": f"add {t} %a, %b",
                    "wrong_left": f"sub {t} %c, %a",
                    "wrong_right": f"sub {t} %b, %c",
                    "independent": f"sub {t} %c, %d",
                }
                tv,fv = ("%diff", "%other") if inverse else ("%other", "%diff")
                add(f"%ov = call {{{t}, i1}} @{intr}({t} %a, {t} %b)\n"
                    f"%diff = extractvalue {{{t}, i1}} %ov, 0\n"
                    f"%borrow = extractvalue {{{t}, i1}} %ov, 1\n%other = {operations[other]}\n"
                    f"%r = select i1 %borrow, {t} {tv}, {t} {fv}",
                    lambda a,b,c,d,inverse=inverse,other=other:
                    (a-b) if ((a<b)==inverse) else
                    {"reverse":b-a,"add":a+b,"wrong_left":c-a,"wrong_right":b-c,"independent":c-d}[other])
        for amount,threshold in ((7,mask-7),(7,mask-6),(7,mask-9)):
            add(f"%s = add {t} %a, {amount}\n%p = icmp ugt {t} %a, {threshold}\n"
                f"%r = select i1 %p, {t} -1, {t} %s",
                lambda a,b,c,d,amount=amount,threshold=threshold,mask=mask: mask if a>threshold else a+amount)
        add(f"%s = add {t} %a, %b\n%p = icmp ugt {t} %a, %c\n"
            f"%r = select i1 %p, {t} -1, {t} %s",
            lambda a,b,c,d,mask=mask: mask if a>c else a+b)
        add(f"%s = add {t} %a, 7\n%p = icmp ugt {t} %a, %c\n"
            f"%r = select i1 %p, {t} -1, {t} %s",
            lambda a,b,c,d,mask=mask: mask if a>c else a+7)
        add(f"%s = add {t} %b, 7\n%p = icmp ugt {t} %a, %c\n"
            f"%r = select i1 %p, {t} -1, {t} %s",
            lambda a,b,c,d,mask=mask: mask if a>c else b+7)
        for pred in ("ult", "ugt"):
            threshold = 19
            amount = -threshold if pred=="ult" else ~threshold
            tv,fv = ("%a","%sum") if pred=="ult" else ("%sum","%a")
            add(f"%sum = add {t} %a, {amount}\n%p = icmp {pred} {t} %a, {threshold}\n"
                f"%r = select i1 %p, {t} {tv}, {t} {fv}",
                lambda a,b,c,d,pred=pred,amount=amount: a if (a<19 if pred=="ult" else a<=19) else a+amount)
    return "\n".join(sorted(declarations)+definitions), cases


@pytest.mark.parametrize("topological", [False, True])
def test_integer_selects(run_cli, tmp_path, topological):
    ir, cases = integer_select_module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp",
                          f"-combiner-topological-sorting={str(topological).lower()}")
    for name,bits,oracle in cases:
        ty = {8:ctypes.c_uint8,16:ctypes.c_uint16,32:ctypes.c_uint32,64:ctypes.c_uint64}[bits]
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ty]*4,ty
        mask = (1 << bits)-1
        for values in ((0,0,0,0),(1,2,3,4),(4,3,2,1),(5,5,19,42),
                       (mask,1,mask-7,mask-6),(mask-8,mask,17,42),
                       (mask-7,1,17,42),(mask-6,2,42,17),(mask-5,3,19,20),
                       (0,mask,42,17),(mask//2,mask//2+1,mask,0)):
            assert fn(*values) == oracle(*values)&mask, (name,values)


def floating_select_module():
    definitions,cases = [],[]
    for pred in ("olt","ole","ogt","oge","ult","ule","ugt","uge","oeq","one"):
        for flags in ("", "nsz", "nnan nsz"):
            for rhs in ("variable", "one", "zero", "negative"):
                name = f"select_fp_{len(cases)}"
                right = {"variable":"%b","one":"1.0","zero":"0.0","negative":"-2.0"}[rhs]
                definitions.append(f"define double @{name}(double %a, double %b) {{\n"
                    f"%p = fcmp {flags} {pred} double %a, {right}\n"
                    f"%r = select {flags} i1 %p, double %a, double {right}\nret double %r\n}}")
                cases.append((name,pred,flags,rhs))
    # Legal fast-math select with unrelated arms: min/max matching must fail.
    definitions.append("define double @unrelated(double %a,double %b,double %c,double %d) {\n"
                       "%p = fcmp nnan nsz olt double %a,%b\n"
                       "%r = select nnan nsz i1 %p,double %c,double %d\nret double %r\n}")
    return "\n".join(definitions),cases


@pytest.mark.parametrize("topological", [False, True])
def test_floating_selects(run_cli, tmp_path, topological):
    ir,cases = floating_select_module()
    lib = compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp",
                          f"-combiner-topological-sorting={str(topological).lower()}")
    for name,pred,flags,rhs in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_double]*2,ctypes.c_double
        values = [(-3.,2.),(5.,-7.),(1.,1.),(-0.,0.),(0.,-0.)]
        if "nnan" not in flags:
            values += [(math.nan,2.),(2.,math.nan)]
        for a,b in values:
            b = {"variable":b,"one":1.,"zero":0.,"negative":-2.}[rhs]
            unordered = math.isnan(a) or math.isnan(b)
            condition = ((pred.startswith("u") and unordered) or
                         (not unordered and {"lt":a<b,"le":a<=b,"gt":a>b,"ge":a>=b,"eq":a==b,"ne":a!=b}[pred[1:]]))
            expected = a if condition else b
            actual = fn(a,b)
            if math.isnan(expected):
                assert math.isnan(actual), (name,a,b)
            elif "nsz" in flags and expected == 0:
                assert actual == 0, (name,a,b)
            else:
                assert struct.pack("d",actual) == struct.pack("d",expected), (name,a,b)
    fn = lib.unrelated
    fn.argtypes,fn.restype = [ctypes.c_double]*4,ctypes.c_double
    assert fn(1.,2.,17.,42.) == 17.
    assert fn(2.,1.,17.,42.) == 42.


def mixed_condition_module():
    definitions,cases = [],[]
    declarations = ["@borrow_trace = internal global i1 false",
                    "declare i32 @llvm.umin.i32(i32, i32)",
                    "declare {i1, i1} @llvm.usub.with.overflow.i1(i1, i1)",
                    "declare {i32, i1} @llvm.usub.with.overflow.i32(i32, i32)"]
    for side in ("true","false"):
        for condition in ("compare","trunc","borrow","difference"):
            name = f"mixed_{len(cases)}"
            setup = "%ov = call {i32, i1} @llvm.usub.with.overflow.i32(i32 %a,i32 %b)\n%p = extractvalue {i32, i1} %ov,1\n"
            inner = {
                "compare":"%q = icmp ult i32 %c,%d\n",
                "trunc":"%q = trunc i32 %c to i1\n",
                "borrow":"%other = call {i32, i1} @llvm.usub.with.overflow.i32(i32 %c,i32 %d)\n%q = extractvalue {i32, i1} %other,1\n",
                "difference":"%cb = trunc i32 %c to i1\n%db = trunc i32 %d to i1\n%other = call {i1, i1} @llvm.usub.with.overflow.i1(i1 %cb,i1 %db)\n%q = extractvalue {i1, i1} %other,0\n",
            }[condition]
            tv,fv = ("%inner","%d") if side=="true" else ("%c","%inner")
            definitions.append(f"define i32 @{name}(i32 %a,i32 %b,i32 %c,i32 %d) {{\n"
                +setup+inner+f"%inner = select i1 %q,i32 %c,i32 %d\n%r = select i1 %p,i32 {tv},i32 {fv}\nret i32 %r\n}}")
            cases.append((name,side,condition))
    definitions.append("define i32 @one_bit_difference(i32 %a,i32 %b,i32 %c,i32 %d) {\n"
        "%ab = trunc i32 %a to i1\n%bb = trunc i32 %b to i1\n"
        "%ov = call {i1, i1} @llvm.usub.with.overflow.i1(i1 %ab,i1 %bb)\n"
        "%p = extractvalue {i1, i1} %ov,0\n%borrow = extractvalue {i1, i1} %ov,1\n"
        "store volatile i1 %borrow,ptr @borrow_trace\n"
        "%r = select i1 %p,i32 %c,i32 %d\nret i32 %r\n}")
    # XOR of scalar UMIN becomes an inner select with an i8 SETCC, while
    # the outer borrow remains i1. Both nested-select type guards reject it.
    for side in ("true","false"):
        tv,fv = ("%inner","0") if side=="true" else ("%cx","%inner")
        definitions.append(f"define i32 @minxor_{side}(i32 %a,i32 %b,i32 %c,i32 %d) {{\n"
            "%ov = call {i32, i1} @llvm.usub.with.overflow.i32(i32 %a,i32 %b)\n"
            "%p = extractvalue {i32, i1} %ov,1\n"
            "%minimum = call i32 @llvm.umin.i32(i32 %c,i32 19)\n"
            "%inner = xor i32 %minimum,19\n%cx = xor i32 %c,19\n"
            f"%r = select i1 %p,i32 {tv},i32 {fv}\nret i32 %r\n}}")
    for side in ("true","false"):
        tv,fv = ("%p","%q") if side=="true" else ("%q","%p")
        definitions.append(f"define i32 @borrow_value_{side}(i32 %a,i32 %b,i32 %c,i32 %d) {{\n"
            "%ov = call {i32, i1} @llvm.usub.with.overflow.i32(i32 %a,i32 %b)\n"
            "%p = extractvalue {i32, i1} %ov,1\n%q = trunc i32 %c to i1\n"
            f"%selected = select i1 %p,i1 {tv},i1 {fv}\n%r = zext i1 %selected to i32\nret i32 %r\n}}")
    return "\n".join(declarations+definitions),cases


@pytest.mark.parametrize("topological", [False, True])
def test_mixed_condition_types(run_cli,tmp_path,topological):
    ir,cases = mixed_condition_module()
    lib = compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp",
                          f"-combiner-topological-sorting={str(topological).lower()}")
    values = [(1,2,3,4),(2,1,3,4),(1,2,4,3),(2,1,4,3),(5,5,17,42),(0,0,42,17)]
    for name,side,condition in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_uint32]*4,ctypes.c_uint32
        for a,b,c,d in values:
            q = {"compare":c<d,"borrow":c<d,"trunc":bool(c&1),"difference":bool((c^d)&1)}[condition]
            inner = c if q else d
            expected = (inner if a<b else d) if side=="true" else (c if a<b else inner)
            assert fn(a,b,c,d) == expected, (name,a,b,c,d)
    fn = lib.one_bit_difference
    fn.argtypes,fn.restype = [ctypes.c_uint32]*4,ctypes.c_uint32
    for a,b,c,d in values:
        assert fn(a,b,c,d) == (c if (a^b)&1 else d)
    for side in ("true","false"):
        fn = getattr(lib,f"minxor_{side}")
        fn.argtypes,fn.restype = [ctypes.c_uint32]*4,ctypes.c_uint32
        for a,b,c,d in values:
            inner = min(c,19)^19
            expected = (inner if a<b else 0) if side=="true" else (c^19 if a<b else inner)
            assert fn(a,b,c,d) == expected, (side,a,b,c,d)
        fn = getattr(lib,f"borrow_value_{side}")
        fn.argtypes,fn.restype = [ctypes.c_uint32]*4,ctypes.c_uint32
        for a,b,c,d in values:
            expected = (a<b or bool(c&1)) if side=="true" else (a<b and bool(c&1))
            assert fn(a,b,c,d) == int(expected), (side,a,b,c,d)


@pytest.mark.parametrize("predicate", ["eq", "ne"])
def test_transient_amx_select_cc(run_cli, predicate):
    # AMX SELECT_CC is legal in the DAG table. The nested add/sub cancels
    # after SELECT becomes SELECT_CC, so instruction selection sees one tile.
    ir = f"""
declare x86_amx @llvm.x86.tileloadd64.internal(i16, i16, ptr, i64)
declare void @llvm.x86.tilestored64.internal(i16, i16, ptr, i64, x86_amx)
define void @tile_select(i32 %c, i32 %d, ptr %a, ptr %b, ptr %out) {{
  %x = call x86_amx @llvm.x86.tileloadd64.internal(i16 16, i16 64, ptr %a, i64 64)
  %y = call x86_amx @llvm.x86.tileloadd64.internal(i16 16, i16 64, ptr %b, i64 64)
  %incremented = add i32 %c, 1
  %restored = sub i32 %incremented, 1
  %p = icmp {predicate} i32 %restored, %c
  %r = select i1 %p, x86_amx %x, x86_amx %y
  call void @llvm.x86.tilestored64.internal(i16 16, i16 64, ptr %out, i64 64, x86_amx %r)
  ret void
}}
"""
    result = run_cli("-mtriple=x86_64-unknown-linux-gnu", "-O2", "-disable-cgp",
                     "-fast-isel=false", "-combiner-topological-sorting=false",
                     "-mattr=+amx-tile", "-verify-machineinstrs", "-o", "-", "-", stdin=ir)
    assert result.exit_code == 0, result.stderr
    selected_pointer = "%rdx" if predicate == "eq" else "%rcx"
    load = re.search(rf"tileloadd\s+\({selected_pointer},[^)]*\),\s*(%tmm\d+)", result.stdout)
    assert load is not None, result.stdout
    assert re.search(rf"tilestored\s+{load.group(1)},\s*\(%r8,[^)]*\)", result.stdout), result.stdout
    assert "tilerelease" in result.stdout and "retq" in result.stdout

from test_r1_scalar import compare
from test_r11_shared_comparisons import comparison_module
from test_r2_fp_integer_clamps import clamp_module


# ---- targeted: DAGCombiner__foldAndOrOfSETCC_llvm_SDNode_llvm_SelectionDAG_and2 ----
# User-facing llc regressions for AND/OR of comparisons and FP clamps.
@pytest.mark.parametrize("cpu", ["x86-64", "haswell"])
def test_shared_integer_comparisons(run_cli, tmp_path, cpu):
    ir, cases = comparison_module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp", "-mcpu=" + cpu)
    buf = ctypes.c_ubyte * 512
    for name, bits, n, pred, logic, operands, absk in cases:
        mask = (1 << bits) - 1
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 5, None
        for seed in (-63, -17, -3, -1, 0, 1, 3, 17, 63, 1 << (bits - 1)):
            values = {f"%{x}": [(seed + j * 13 + i * 17) & mask for j in range(n)]
                      for i, x in enumerate("abcd")}
            arrays = [buf(*b"".join(v.to_bytes(bits // 8, "little") for v in values[f"%{x}"]))
                      for x in "abcd"]
            def val(x):
                if x.startswith("%"):
                    return values[x]
                k = int(x) if n == 1 else int(x.split(",")[0].split()[-1].rstrip(">"))
                return [k & mask] * n
            a, b, c, d, rp = operands
            left = [compare(x, y, pred, bits) for x, y in zip(val(a), val(b))]
            right = [compare(x, y, rp, bits) for x, y in zip(val(c), val(d))]
            expected = bytearray([0xa5] * 512)
            expected[:n] = bytes(int(x and y) if logic == "and" else int(x or y)
                                 for x, y in zip(left, right))
            if absk is not None:
                expected[256:256 + n * (bits // 8)] = b"".join(
                    (abs(signed(x, bits)) & mask).to_bytes(bits // 8, "little")
                    for x in values["%a"])
            out = buf(*([0xa5] * 512))
            fn(*arrays, out)
            assert bytes(out) == expected, (cpu, name, seed)


@pytest.mark.parametrize("cpu", ["x86-64", "haswell"])
def test_equality_constants_and_live_abs(run_cli, tmp_path, cpu):
    defs, declarations, cases = [], set(), []
    for bits, n in ((32, 1), (8, 16), (16, 8), (32, 4), (64, 2)):
        vt = f"i{bits}" if n == 1 else f"<{n} x i{bits}>"
        bt = "i1" if n == 1 else f"<{n} x i1>"
        ot = "i8" if n == 1 else f"<{n} x i8>"
        suffix = f"i{bits}" if n == 1 else f"v{n}i{bits}"
        intrinsic = f"llvm.abs.{suffix}"
        declarations.add(f"declare {vt} @{intrinsic}({vt}, i1)")
        def constant(k):
            return str(k) if n == 1 else "<" + ", ".join(f"i{bits} {k}" for _ in range(n)) + ">"
        for k0, k1 in ((-17, 17), (17, -17), (3, 19), (-1, -17), (3, 12), (17, 17)):
            for live_abs in (False, True):
                for pred, logic in (("eq", "or"), ("ne", "and")):
                    name = f"eq_{len(cases)}"
                    body = [f"%a = load {vt}, ptr %p, align 1"]
                    if live_abs:
                        # Keep ABS in the DAG so -17/17 comparisons can reuse it.
                        body += [f"%ab = call {vt} @{intrinsic}({vt} %a, i1 false)",
                                 f"store volatile {vt} %ab, ptr %absout, align 1"]
                    body += [f"%x = icmp {pred} {vt} %a, {constant(k0)}",
                             f"%y = icmp {pred} {vt} %a, {constant(k1)}",
                             f"%z = {logic} {bt} %x, %y", f"%r = zext {bt} %z to {ot}",
                             f"store {ot} %r, ptr %out, align 1", "ret void"]
                    defs.append(f"define void @{name}(ptr %p, ptr %out, ptr %absout) {{\n" + "\n".join(body) + "\n}")
                    cases.append((name, bits, n, k0, k1, live_abs, pred, logic))
    lib = compile_library(run_cli, tmp_path, "\n".join(sorted(declarations) + defs),
                          "-O2", "-disable-cgp", "-mcpu=" + cpu)
    buf = ctypes.c_ubyte * 128
    for name, bits, n, k0, k1, live_abs, pred, logic in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 3, None
        for seed in (-17, -1, 0, 3, 12, 17, 19, 63, -(1 << (bits - 1))):
            mask = (1 << bits) - 1
            vals = [(seed + j) & mask for j in range(n)]
            inp = buf(*b"".join(x.to_bytes(bits // 8, "little") for x in vals))
            out, absout = buf(*([0xa5] * 128)), buf(*([0xa5] * 128))
            fn(inp, out, absout)
            expected = [int(x == (k0 & mask) or x == (k1 & mask)) for x in vals]
            if pred == "ne":
                expected = [1 - x for x in expected]
            assert bytes(out) == bytes(expected) + b"\xa5" * (128 - n), (name, seed)
            if live_abs:
                expected_abs = b"".join((abs(signed(x, bits)) & mask).to_bytes(bits // 8, "little") for x in vals)
                assert bytes(absout) == expected_abs + b"\xa5" * (128 - len(expected_abs)), (name, seed)


def test_mixed_nan_classification(run_cli, tmp_path):
    defs, cases = [], []
    for n in (1, 4):
        bt = "i1" if n == 1 else f"<{n} x i1>"
        ot = "i8" if n == 1 else f"<{n} x i8>"
        for at, btype in (("float", "float"), ("float", "double"), ("double", "float")):
            # Mixed element types must keep separate self-comparisons.
            avt = at if n == 1 else f"<{n} x {at}>"
            bvt = btype if n == 1 else f"<{n} x {btype}>"
            for lp, rp in (("ord", "uno"), ("uno", "ord"), ("ord", "ord"), ("uno", "uno")):
                for logic in ("and", "or"):
                    name = f"nan_{len(cases)}"
                    defs.append(f"""define void @{name}(ptr %pa, ptr %pb, ptr %out) {{
%a = load {avt}, ptr %pa, align 1
%b = load {bvt}, ptr %pb, align 1
%x = fcmp {lp} {avt} %a, %a
%y = fcmp {rp} {bvt} %b, %b
%z = {logic} {bt} %x, %y
%r = zext {bt} %z to {ot}
store {ot} %r, ptr %out, align 1
ret void
}}""")
                    cases.append((name, n, at, btype, lp, rp, logic))
    lib = compile_library(run_cli, tmp_path, "\n".join(defs), "-O2", "-disable-cgp", "-mcpu=haswell")
    for name, n, at, btype, lp, rp, logic in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 3, None
        aty = (ctypes.c_float if at == "float" else ctypes.c_double) * n
        bty = (ctypes.c_float if btype == "float" else ctypes.c_double) * n
        outty = ctypes.c_ubyte * (n + 1)
        for a in (math.nan, -0.0, math.inf, 3.0):
            for b in (math.nan, 0.0, -math.inf, -3.0):
                left = math.isnan(a) if lp == "uno" else not math.isnan(a)
                right = math.isnan(b) if rp == "uno" else not math.isnan(b)
                expected = int(left and right) if logic == "and" else int(left or right)
                out = outty(*([0xa5] * (n + 1)))
                fn(aty(*([a] * n)), bty(*([b] * n)), out)
                assert bytes(out) == bytes([expected] * n + [0xa5]), (name, a, b)


def test_integer_clamps_between_fp_conversions(run_cli, tmp_path):
    ir, cases = clamp_module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp", "-mcpu=haswell")
    for name, fp, bits, n, unsigned, safezero, clamps in cases:
        ty = ctypes.c_float if fp == "float" else ctypes.c_double
        it = {8: ctypes.c_uint8, 16: ctypes.c_uint16, 32: ctypes.c_uint32, 64: ctypes.c_uint64}[bits]
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 3, None
        values = [float((j * 7) % 64) + 0.75 for j in range(n)]
        out = (ty * (n + 1))(*([1234.0] * (n + 1)))
        fn((ty * n)(*values), (it * n)(*([19] * n)), out)
        expected = []
        for x in values:
            v = int(x)
            for op, k in clamps:
                v = (min if op == "min" else max)(v, 19 if k is None else k)
            expected.append(float(v))
        assert list(out) == expected + [1234.0], name

from fractions import Fraction


# ---- targeted: DAGCombiner__anonymous_namespace_DAGCombiner_visitFADDForFMACombine_llvm_SDNode_lambda_llvm_SDValue_llvm_SDValue_llvm_SDValue_llvm_SDValue_llvm_SDValue_4_operator_llvm_SDValue_llvm_SDValue_llvm_SDValue_llvm_SDValue_llvm_SDValue_const_and1 ----
# Run mixed-precision FADD/FMA patterns through llc's public interface.
# 
# The supplied X86 backend disables aggressive FMA fusion. These regressions
# check the rounding boundaries of both requested nested-FMA shapes and their
# commuted forms, even when contraction/reassociation is permitted in the IR.
def mixed_precision_module(add_flags):
    definitions = [
        "declare double @llvm.fma.f64(double, double, double)",
        "declare float @llvm.fma.f32(float, float, float)",
    ]
    cases = []
    for shape in ("wide_fma", "narrow_fma", "plain_extend"):
        for commute in (False, True):
            for contract_mul in (False, True):
                name = f"{shape}_{int(commute)}_{int(contract_mul)}"
                mul_flags = "contract " if contract_mul else ""
                body = [f"%product = fmul {mul_flags}float %u, %v"]
                if shape == "wide_fma":
                    body += [
                        "%extended = fpext float %product to double",
                        "%nested = call double @llvm.fma.f64(double %x, double %y, double %extended)",
                    ]
                elif shape == "narrow_fma":
                    body += [
                        "%xx = fptrunc double %x to float",
                        "%yy = fptrunc double %y to float",
                        "%single = call float @llvm.fma.f32(float %xx, float %yy, float %product)",
                        "%nested = fpext float %single to double",
                    ]
                else:
                    body += ["%nested = fpext float %product to double"]
                lhs, rhs = ("%z", "%nested") if commute else ("%nested", "%z")
                body += [f"%result = fadd {add_flags}double {lhs}, {rhs}",
                         "ret double %result"]
                definitions.append(
                    f"define double @{name}(double %x, double %y, float %u, float %v, double %z) {{\n"
                    + "\n".join(body) + "\n}"
                )
                cases.append((name, shape))
    return "\n".join(definitions), cases


def f32(value):
    return struct.unpack("=f", struct.pack("=f", value))[0]


def expected_result(shape, x, y, u, v, z):
    # The chosen inputs have no double-rounding ambiguity. Fraction computes
    # the fused product-plus-add exactly before the prescribed IEEE rounding.
    product = f32(float(Fraction(f32(u)) * Fraction(f32(v))))
    if shape == "wide_fma":
        inner = float(Fraction(x) * Fraction(y) + Fraction(product))
    elif shape == "narrow_fma":
        inner = f32(float(Fraction(f32(x)) * Fraction(f32(y)) + Fraction(product)))
    else:
        inner = product
    return inner + z


@pytest.mark.parametrize("cpu,optimization,add_flags,extra", [
    ("haswell", "-O2", "contract ", ()),
    ("znver3", "-O3", "fast ", ("-combiner-topological-sorting=false",)),
])
def test_nested_fma_extension_rounding(run_cli, tmp_path, cpu, optimization, add_flags, extra):
    ir, cases = mixed_precision_module(add_flags)
    options = (optimization, "-disable-cgp", f"-mcpu={cpu}", *extra)
    assembly = run_cli("-mtriple=x86_64-unknown-linux-gnu", "-fast-isel=false",
                       *options, "-o", "-", stdin=ir)
    assert assembly.exit_code == 0, assembly.stderr
    for name, shape in cases:
        match = re.search(rf"^{name}:.*?^\s*\.Lfunc_end\d+:",
                          assembly.stdout, re.MULTILINE | re.DOTALL)
        assert match, (name, assembly.stdout)
        instructions = match.group()
        assert "vmulss" in instructions, (name, instructions)
        assert "vcvtss2sd" in instructions, (name, instructions)
        assert "vaddsd" in instructions, (name, instructions)
        if shape != "plain_extend":
            suffix = "ss" if shape == "narrow_fma" else "sd"
            assert re.search(rf"\bvfmadd\d*{suffix}\b", instructions), (name, instructions)

    library = compile_library(run_cli, tmp_path, ir, *options)
    samples = [
        (2.0, 4.0, 0.5, 8.0, 0.25),
        (-4.0, 0.5, -2.0, 4.0, -0.125),
        (0.5, -8.0, 4.0, 2.0, 16.0),
        # The float product rounds to 1. Widening the multiplication or
        # moving the outer addition inside it would change cancellation.
        (-1.0, 1.0, 1.0 + 2.0**-23, 1.0 - 2.0**-23, 2.0**-50),
        # The narrow FMA rounds away this offset before the extension.
        (1.0, 1.0, 2.0**-12, 2.0**-12, -1.0),
    ]
    for name, shape in cases:
        function = getattr(library, name)
        function.argtypes = [ctypes.c_double, ctypes.c_double,
                             ctypes.c_float, ctypes.c_float, ctypes.c_double]
        function.restype = ctypes.c_double
        for sample in samples:
            expected = expected_result(shape, *sample)
            actual = function(*sample)
            assert struct.pack("=d", actual) == struct.pack("=d", expected), (name, sample, actual, expected)


@pytest.mark.parametrize("triple", [
    "aarch64-unknown-linux-gnu", "powerpc64le-unknown-linux-gnu",
    "nvptx64-nvidia-cuda", "amdgcn-amd-amdhsa", "sparc-unknown-linux-gnu",
])
def test_aggressive_fusion_backends_are_unavailable_DAGCombiner__anonymous_namespace_DAGCombiner_visitFADDForFMACombine_llvm_SDNode_lambda_llvm_SDValue_llvm_SDValue_llvm_SDValue_llvm_SDValue_llvm_SDValue_4_operator_llvm_SDValue_llvm_SDValue_llvm_SDValue_llvm_SDValue_llvm_SDValue_const_and1(run_cli, triple):
    # These are the targets that override enableAggressiveFMAFusion in this
    # source tree; the supplied executable registers only X86 targets.
    result = run_cli(f"-mtriple={triple}", "-o", "-",
                     stdin="define double @add(double %a, double %b) {\n"
                           "%r = fadd contract double %a, %b\nret double %r\n}\n")
    assert result.exit_code != 0
    assert f"unable to get target for '{triple}'" in result.stderr, result.stderr

from test_r7_shuffle_binops import test_splat_shuffle_and_constant_tail_arithmetic as check_shuffle
from test_r8_select_extloads import test_extload_select_metadata as check_extloads


# ---- targeted: DAGCombiner__anonymous_namespace_DAGCombiner_SimplifySelectOps_llvm_SDNode_llvm_SDValue_llvm_SDValue_and4 ----
# Exercise select/load and vector combines through llc's public IR interface.
@pytest.mark.parametrize("options", [("-O2", "-disable-cgp"),
                                     ("-O3", "-disable-cgp", "-mcpu=haswell")])
def test_existing_vector_and_extload_shapes(run_cli, tmp_path, options):
    shuffle_dir, load_dir = tmp_path / "shuffle", tmp_path / "load"
    shuffle_dir.mkdir()
    load_dir.mkdir()
    check_shuffle(run_cli, shuffle_dir, options)
    check_extloads(run_cli, load_dir, options)


def load_module():
    defs, cases = [], []
    for bits in (8, 16, 32, 64):
        for mode in ("plain", "left_volatile", "right_volatile", "both_volatile",
                     "left_atomic", "right_atomic", "both_atomic", "different_as",
                     "chain_condition", "right_chain_condition", "dependent_ptr",
                     "reverse_dependent_ptr", "different_size"):
            name = f"load_choice_{len(cases)}"
            t = f"i{bits}"
            body = []
            leftptr, rightptr = "%p", "%q"
            if mode == "different_as":
                body += ["%q1 = addrspacecast ptr %q to ptr addrspace(1)"]
                rightptr = "%q1"
            left = " volatile" if mode in ("left_volatile", "both_volatile") else " atomic" if mode in ("left_atomic", "both_atomic") else ""
            right = " volatile" if mode in ("right_volatile", "both_volatile") else " atomic" if mode in ("right_atomic", "both_atomic") else ""
            lorder = " unordered" if "atomic" in left else ""
            rorder = " unordered" if "atomic" in right else ""
            if mode == "reverse_dependent_ptr":
                body += [f"%b = load {t}, ptr %q, align {bits//8}",
                         f"%idx = and {t} %b, 7", f"%pp = getelementptr i8, ptr %p, {t} %idx"]
                leftptr = "%pp"
            body += [f"%a = load{left} {t}, ptr {leftptr}{lorder}, align {bits//8}"]
            if mode == "dependent_ptr":
                body += [f"%idx = and {t} %a, 7", f"%qq = getelementptr i8, ptr %q, {t} %idx"]
                rightptr = "%qq"
            if mode != "reverse_dependent_ptr":
                rty = "ptr addrspace(1)" if mode == "different_as" else "ptr"
                if mode == "different_size" and bits > 8:
                    body += [f"%small = load i8, ptr %q, align 1", f"%b = zext i8 %small to {t}"]
                else:
                    body += [f"%b = load{right} {t}, {rty} {rightptr}{rorder}, align {bits//8}"]
            if "chain_condition" in mode:
                body += ["%cp = getelementptr i8, ptr %p, i64 16",
                         "%cq = getelementptr i8, ptr %q, i64 16",
                         "store i8 1, ptr %cp", "store i8 0, ptr %cq",
                         f"%condload = load volatile i8, ptr {'%cq' if mode.startswith('right') else '%cp'}",
                         "%c = icmp ne i8 %condload, 0"]
            else:
                body += ["%c = icmp ne i32 %condition, 0"]
            body += [f"%r = select i1 %c, {t} %a, {t} %b", f"ret {t} %r"]
            defs += [f"define {t} @{name}(ptr %p, ptr %q, i32 %condition) {{\n" + "\n".join(body) + "\n}"]
            cases += [(name, bits, mode)]
    return "\n".join(defs), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp"),
                                     ("-O3", "-disable-cgp", "-combiner-topological-sorting=true")])
def test_load_select_guards(run_cli, tmp_path, options):
    ir, cases = load_module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    raw = ctypes.c_ubyte * 32
    for name, bits, mode in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32]
        fn.restype = {8: ctypes.c_uint8, 16: ctypes.c_uint16, 32: ctypes.c_uint32, 64: ctypes.c_uint64}[bits]
        for condition in (0, 1):
            p = bytes([0xf9] * 32)
            q = bytes(range(32))
            a = int.from_bytes(p[:bits//8], "little")
            offset = (a & 7) if mode == "dependent_ptr" else 0
            b = q[0] if mode == "different_size" and bits > 8 else int.from_bytes(q[offset:offset+bits//8], "little")
            c = (not mode.startswith("right")) if "chain_condition" in mode else condition
            assert fn(raw(*p), raw(*q), condition) == (a if c else b), name


def cast_module():
    defs, cases = [], []
    for src, dst, op in (("float", "double", "fpext"), ("half", "float", "fpext"),
                         ("i8", "i32", "sext"), ("i16", "i64", "zext"),
                         ("i1", "i64", "sext")):
        for n in (2, 4, 8):
            for idx in (0, 1):
                st, dt = f"<{n} x {src}>", f"<{n} x {dst}>"
                name = f"cast_splat_{len(cases)}"
                mask = "<" + ", ".join(f"i32 {idx}" for _ in range(n)) + ">"
                defs += [f"define void @{name}(ptr %p, ptr %out) {{\n%a = load {st}, ptr %p, align 1\n%s = shufflevector {st} %a, {st} poison, <{n} x i32> {mask}\n%r = {op} {st} %s to {dt}\nstore {dt} %r, ptr %out, align 1\nret void\n}}"]
                cases += [(name, src, dst, op, n, idx)]
    return "\n".join(defs), cases


def test_vector_cast_splats(run_cli, tmp_path):
    ir, cases = cast_module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp")
    for name, src, dst, op, n, idx in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p, ctypes.c_void_p], None
        if src in ("float", "half"):
            inputs = struct.pack("<" + ("f" if src == "float" else "e") * n, *[j + 0.5 for j in range(n)])
            expected = struct.pack("<" + ("d" if dst == "double" else "f") * n, *([idx + 0.5] * n))
        else:
            bits, outbits = int(src[1:]), int(dst[1:])
            values = [(17 + 91*j) & ((1 << bits)-1) for j in range(n)]
            inputs = bytes([sum(v << j for j, v in enumerate(values))]) if bits == 1 else b"".join(v.to_bytes(bits//8, "little") for v in values)
            value = signed(values[idx], bits) if op == "sext" else values[idx]
            expected = (value & ((1 << outbits)-1)).to_bytes(outbits//8, "little") * n
        inp = ctypes.create_string_buffer(inputs)
        out = ctypes.create_string_buffer(len(expected))
        fn(inp, out)
        assert out.raw == expected, name


def test_unsplatted_vector_casts(run_cli, tmp_path):
    ir = """define void @unsplat(ptr %p, ptr %q, ptr %out) {
  %a = load <4 x float>, ptr %p, align 1
  %b = fpext <4 x float> %a to <4 x double>
  store <4 x double> %b, ptr %out, align 1
  %i = load <4 x i16>, ptr %q, align 1
  %e = sext <4 x i16> %i to <4 x i32>
  %o = getelementptr i8, ptr %out, i64 32
  store <4 x i32> %e, ptr %o, align 1
  ret void
}
"""
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp")
    fn = lib.unsplat
    fn.argtypes, fn.restype = [ctypes.c_void_p]*3, None
    out = ctypes.create_string_buffer(48)
    fn(ctypes.create_string_buffer(struct.pack("<4f", 0.5, -2., 3., 4.)),
       ctypes.create_string_buffer(struct.pack("<4h", -32768, -1, 0, 32767)), out)
    assert out.raw == struct.pack("<4d4i", 0.5, -2., 3., 4., -32768, -1, 0, 32767)


def sqrt_module():
    defs, cases = [], []
    for pred in ("olt", "ult", "ole", "oeq"):
        for threshold in ("0.0", "1.0", "%y", "other_input"):
            name = f"sqrt_guard_{len(cases)}"
            cmpx, limit = ("%y", "0.0") if threshold == "other_input" else ("%x", threshold)
            defs += [f"define double @{name}(double %x, double %y) {{\n%s = call double @llvm.sqrt.f64(double %x)\n%c = fcmp {pred} double {cmpx}, {limit}\n%r = select i1 %c, double 0x7FF8000000000000, double %s\nret double %r\n}}"]
            cases += [(name, pred, threshold)]
    return "declare double @llvm.sqrt.f64(double)\n" + "\n".join(defs), cases


def test_sqrt_comparison_guards(run_cli, tmp_path):
    ir, cases = sqrt_module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp")
    for name, pred, threshold in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_double]*2, ctypes.c_double
        for x in (0., 0.25, 4., -1., math.nan):
            y = 2.
            limit = y if threshold == "%y" else 0. if threshold == "other_input" else float(threshold)
            compare = y if threshold == "other_input" else x
            cmp = compare < limit if pred in ("olt", "ult") else compare <= limit if pred == "ole" else compare == limit
            cmp |= pred == "ult" and math.isnan(compare)
            result = fn(x, y)
            if cmp or x < 0 or math.isnan(x):
                assert math.isnan(result), (name, x)
            else:
                assert result == math.sqrt(x), (name, x)


def mixed_insert_module():
    defs, decls, cases = [], set(), []
    for bits in (8, 16, 32, 64):
        for n in (8, 16):
            vt = f"<{n} x i{bits}>"
            for leftn, rightn in ((n//2, n//4), (n//4, n//2)):
                for op in ("add", "sub", "xor"):
                    for index in (0, n//2):
                        name = f"unequal_insert_{len(cases)}"
                        lt, rt = f"<{leftn} x i{bits}>", f"<{rightn} x i{bits}>"
                        li = f"llvm.vector.insert.v{n}i{bits}.v{leftn}i{bits}"
                        ri = f"llvm.vector.insert.v{n}i{bits}.v{rightn}i{bits}"
                        decls.add(f"declare {vt} @{li}({vt}, {lt}, i64 immarg)")
                        decls.add(f"declare {vt} @{ri}({vt}, {rt}, i64 immarg)")
                        body = f"%a = load {lt}, ptr %p, align 1\n%b = load {rt}, ptr %q, align 1\n%x = call {vt} @{li}({vt} undef, {lt} %a, i64 {index})\n%y = call {vt} @{ri}({vt} undef, {rt} %b, i64 {index})\n%r = {op} {vt} %x, %y\nstore {vt} %r, ptr %out, align 1\nret void"
                        defs += [f"define void @{name}(ptr %p, ptr %q, ptr %out) {{\n{body}\n}}"]
                        cases += [(name, bits, n, min(leftn, rightn), op, index)]
    return "\n".join(sorted(decls) + defs), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp"), ("-O3", "-disable-cgp", "-mcpu=haswell")])
def test_unequal_insert_widths(run_cli, tmp_path, options):
    ir, cases = mixed_insert_module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    raw = ctypes.c_ubyte * 128
    for name, bits, n, common, op, index in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p]*3, None
        p, q = bytes(range(128)), bytes(reversed(range(128)))
        out = raw()
        fn(raw(*p), raw(*q), out)
        for j in range(common):
            a = int.from_bytes(p[j*bits//8:(j+1)*bits//8], "little")
            b = int.from_bytes(q[j*bits//8:(j+1)*bits//8], "little")
            expected = {"add": a+b, "sub": a-b, "xor": a^b}[op] & ((1 << bits)-1)
            off = (index+j)*bits//8
            assert bytes(out)[off:off+bits//8] == expected.to_bytes(bits//8, "little"), (name, j)


def promoted_load_module():
    defs, cases = [], []
    for small in (1, 3, 7, 8, 9, 15, 16, 17, 31):
        for wide in sorted({small, min(63, small+1), 32, 63}):
            if wide < small:
                continue
            for left in ("sext", "zext"):
                for right in ("sext", "zext"):
                    for mask_result in (False, True):
                        name = f"promoted_choice_{len(cases)}"
                        body = [f"%a = load i{small}, ptr %p, align 1", f"%b = load i{small}, ptr %q, align 1"]
                        if small != wide:
                            body += [f"%x = {left} i{small} %a to i{wide}", f"%y = {right} i{small} %b to i{wide}"]
                        x, y = ("%x", "%y") if small != wide else ("%a", "%b")
                        body += ["%c = icmp ne i32 %condition, 0", f"%r = select i1 %c, i{wide} {x}, i{wide} {y}"]
                        if mask_result:
                            body += [f"%m = and i{wide} %r, {(1 << small)-1}"]
                        body += [f"%result = zext i{wide} {'%m' if mask_result else '%r'} to i64", "ret i64 %result"]
                        defs += [f"define i64 @{name}(ptr %p, ptr %q, i32 %condition) {{\n" + "\n".join(body) + "\n}"]
                        cases += [(name, small, wide, left, right, mask_result)]
    return "\n".join(defs), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp"), ("-O3", "-disable-cgp", "-combiner-topological-sorting=true")])
def test_promoted_load_choices(run_cli, tmp_path, options):
    ir, cases = promoted_load_module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    raw = ctypes.c_ubyte * 8
    for name, small, wide, left, right, mask_result in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p]*2 + [ctypes.c_uint32], ctypes.c_uint64
        a, b = (1 << small)-1, 1 << (small-1)
        for c in (0, 1):
            value, ext = (a, left) if c else (b, right)
            if ext == "sext" and wide != small:
                value = signed(value, small)
            expected = value & ((1 << (small if mask_result else wide))-1)
            assert fn(raw(*a.to_bytes(8, "little")), raw(*b.to_bytes(8, "little")), c) == expected, name


def test_invariant_and_volatile_load_choices(run_cli, tmp_path):
    ir = """@stable = constant i32 37
define i32 @right_volatile(ptr %q, i1 %c) {
 %a = load i32, ptr @stable
 %b = load volatile i32, ptr %q
 %r = select i1 %c, i32 %a, i32 %b
 ret i32 %r
}
define i32 @mixed_condition(ptr %q, ptr %cp) {
 %a = load i32, ptr @stable
 %b = load i32, ptr %q
 store i8 1, ptr %cp
 %cx = load volatile i8, ptr %cp
 %cc = icmp ne i8 %cx, 0
 %r = select i1 %cc, i32 %a, i32 %b
 ret i32 %r
}
"""
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp")
    fn = lib.right_volatile
    fn.argtypes, fn.restype = [ctypes.c_void_p, ctypes.c_bool], ctypes.c_uint32
    value = ctypes.c_uint32(91)
    assert fn(ctypes.byref(value), False) == 91
    assert fn(ctypes.byref(value), True) == 37
    fn = lib.mixed_condition
    fn.argtypes, fn.restype = [ctypes.c_void_p]*2, ctypes.c_uint32
    condition = ctypes.c_uint8(0)
    assert fn(ctypes.byref(value), ctypes.byref(condition)) == 37
    assert condition.value == 1


def test_unequal_concat_widths(run_cli, tmp_path):
    # Widening shuffles make CONCAT_VECTORS with two versus four operands.
    ir = """define void @concat_widths(ptr %p, ptr %q, ptr %out) {
 %a = load <2 x i32>, ptr %p, align 1
 %b = load <4 x i32>, ptr %q, align 1
 %x = shufflevector <2 x i32> %a, <2 x i32> poison, <8 x i32> <i32 0,i32 1,i32 poison,i32 poison,i32 poison,i32 poison,i32 poison,i32 poison>
 %y = shufflevector <4 x i32> %b, <4 x i32> poison, <8 x i32> <i32 0,i32 1,i32 2,i32 3,i32 poison,i32 poison,i32 poison,i32 poison>
 %r = add <8 x i32> %x, %y
 store <8 x i32> %r, ptr %out, align 1
 ret void
}
"""
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp")
    fn = lib.concat_widths
    fn.argtypes, fn.restype = [ctypes.c_void_p]*3, None
    p = (ctypes.c_uint32*2)(0xffffffff, 17)
    q = (ctypes.c_uint32*4)(1, 91, 3, 4)
    out = (ctypes.c_uint32*8)()
    fn(p, q, out)
    assert list(out)[:2] == [0, 108]


def test_64_bit_address_space_on_32_bit_x86(run_cli):
    ir = """define i32 @pointer_choice(ptr %p, ptr %q, i1 %c) {
 %px = addrspacecast ptr %p to ptr addrspace(272)
 %qx = addrspacecast ptr %q to ptr addrspace(272)
 %a = load i32, ptr addrspace(272) %px
 %b = load i32, ptr addrspace(272) %qx
 %r = select i1 %c, i32 %a, i32 %b
 ret i32 %r
}
"""
    result = run_cli("-mtriple=i386-unknown-linux-gnu", "-O2", "-disable-cgp", "-o", "-", stdin=ir)
    assert result.exit_code == 0, result.stderr
    assert "pointer_choice:" in result.stdout
    assert "retl" in result.stdout
    assert result.stdout.count("movl") >= 2


def test_splat_extension_with_software_floating_point(run_cli):
    ir = """define void @soft_splat(ptr %p, ptr %out) {
 %a = load <4 x float>, ptr %p, align 1
 %s = shufflevector <4 x float> %a, <4 x float> poison, <4 x i32> zeroinitializer
 %r = fpext <4 x float> %s to <4 x double>
 store <4 x double> %r, ptr %out, align 1
 ret void
}
"""
    result = run_cli("-mtriple=x86_64-unknown-linux-gnu", "-O2", "-disable-cgp",
                     "-mattr=+soft-float,-sse,-sse2", "-o", "-", stdin=ir)
    assert result.exit_code == 0, result.stderr
    assert "soft_splat:" in result.stdout
    assert "__extendsfdf2" in result.stdout
    assert result.stdout.count("movq\t%rax,") == 4

# ---- targeted: DAGCombiner__anonymous_namespace_DAGCombiner_visitFSUBForFMACombine_llvm_SDNode_lambda_llvm_SDValue_llvm_SDValue_3_operator_llvm_SDValue_llvm_SDValue_const_and5 ----
# Exercise FADD/FSUB contraction via llc's IR and object interfaces.
def arithmetic_module():
    definitions, cases = [], []

    def add(t, body, oracle, stores):
        name = f"combine_{len(cases)}"
        definitions.append(
            f"define {t} @{name}({t} %a, {t} %b, {t} %c, {t} %d, ptr %out) {{\n"
            + "\n".join(body) + f"\nret {t} %r\n}}")
        cases.append((name, t, oracle, stores))

    for t in ("float", "double"):
        for op in ("fsub", "fadd"):
            for xflags, yflags in (("contract", "contract"), ("", "contract"),
                                   ("contract", ""), ("", "")):
                for xuses, yuses in ((1, 1), (2, 1), (3, 2), (1, 2), (2, 2)):
                    body = [f"%x = fmul {xflags} {t} %a, %b",
                            f"%y = fmul {yflags} {t} %c, %d",
                            f"%r = {op} contract {t} %x, %y"]
                    stores = []
                    for v, count in (("x", xuses), ("y", yuses)):
                        for _ in range(count - 1):
                            i = len(stores)
                            body += [f"%p{i} = getelementptr {t}, ptr %out, i64 {i}",
                                     f"store volatile {t} %{v}, ptr %p{i}, align 1"]
                            stores.append(v)
                    add(t, body, op, stores)
        # Test the independent use guards on the negation and its multiply.
        for flags in ("", "contract"):
            for mul_shared, neg_shared in ((False, False), (True, False),
                                           (False, True), (True, True)):
                body = [f"%x = fmul {flags} {t} %a, %b",
                        f"%neg = fneg {t} %x",
                        f"%r = fsub contract {t} %neg, %c"]
                stores = []
                for v, shared in (("x", mul_shared), ("neg", neg_shared)):
                    if shared:
                        i = len(stores)
                        body += [f"%p{i} = getelementptr {t}, ptr %out, i64 {i}",
                                 f"store volatile {t} %{v}, ptr %p{i}, align 1"]
                        stores.append(v)
                add(t, body, "negative_sub", stores)
    return "\n".join(definitions), cases


@pytest.mark.parametrize("cpu", ["haswell", "x86-64"])
def test_contraction_flags_and_use_counts(run_cli, tmp_path, cpu):
    ir, cases = arithmetic_module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp",
                          f"-mcpu={cpu}", "-verify-machineinstrs")
    for name, t, op, stores in cases:
        ty = ctypes.c_float if t == "float" else ctypes.c_double
        fn = getattr(lib, name)
        fn.argtypes = [ty] * 4 + [ctypes.c_void_p]
        fn.restype = ty
        # All intermediates are exact at both precisions, including after FMA.
        for a, b, c, d in ((2., 4., 3., 8.), (-4., 2., .5, -8.),
                           (.5, 16., -.5, 4.), (0., 4., 2., 8.)):
            x, y = a * b, c * d
            expected = x - y if op == "fsub" else x + y
            if op == "negative_sub":
                expected = -x - c
            out = (ty * 4)(91., 91., 91., 91.)
            assert fn(a, b, c, d, out) == expected, (name, a, b, c, d)
            values = {"x": x, "y": y, "neg": -x}
            assert list(out) == [values[v] for v in stores] + [91.] * (4 - len(stores)), name


def extension_module_DAGCombiner__anonymous_namespace_DAGCombiner_visitFSUBForFMACombine_llvm_SDNode_lambda_llvm_SDValue_llvm_SDValue_3_operator_llvm_SDValue_llvm_SDValue_const_and5():
    definitions, cases = [], []
    for op in ("fsub", "fadd"):
        for right in (False, True):
            for inner in ("fmul contract", "fmul", "fadd contract"):
                for negation in ("none", "narrow", "wide"):
                    name = f"extend_{len(cases)}"
                    body = [f"%x = {inner} float %a, %b"]
                    v = "%x"
                    if negation == "narrow":
                        body.append("%neg = fneg float %x")
                        v = "%neg"
                    body.append(f"%ext = fpext float {v} to double")
                    v = "%ext"
                    if negation == "wide":
                        body.append("%wide_neg = fneg double %ext")
                        v = "%wide_neg"
                    lhs, rhs = ("%c", v) if right else (v, "%c")
                    body.append(f"%r = {op} contract double {lhs}, {rhs}")
                    # Keep the narrow expression live to prevent moving its sign
                    # into a multiply operand before the subtraction is visited.
                    body.append("store volatile float %x, ptr %out, align 1")
                    definitions.append(
                        f"define double @{name}(float %a, float %b, double %c, ptr %out) {{\n"
                        + "\n".join(body) + "\nret double %r\n}")
                    cases.append((name, op, right, inner, negation))
    return "\n".join(definitions), cases


def test_extensions_and_negations_preserve_values(run_cli, tmp_path):
    ir, cases = extension_module_DAGCombiner__anonymous_namespace_DAGCombiner_visitFSUBForFMACombine_llvm_SDNode_lambda_llvm_SDValue_llvm_SDValue_3_operator_llvm_SDValue_llvm_SDValue_const_and5()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp",
                          "-mcpu=haswell", "-verify-machineinstrs")
    for name, op, right, inner, negation in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_float, ctypes.c_float, ctypes.c_double,
                       ctypes.c_void_p]
        fn.restype = ctypes.c_double
        for a, b, c in ((2., 4., 3.), (-4., 2., .5), (.5, 16., -.5)):
            x = a + b if inner.startswith("fadd") else a * b
            v = -x if negation != "none" else x
            lhs, rhs = (c, v) if right else (v, c)
            out = ctypes.c_float(91.)
            assert fn(a, b, c, ctypes.byref(out)) == (lhs - rhs if op == "fsub" else lhs + rhs), name
            assert out.value == x, name


@pytest.mark.parametrize("flags", ["", "contract"])
def test_simple_contraction_assembly(run_cli, flags):
    ir = f"""
define double @subtract_product(double %a, double %b, double %c) {{
  %p = fmul {flags} double %a, %b
  %r = fsub contract double %c, %p
  ret double %r
}}
"""
    result = run_cli("-mtriple=x86_64-unknown-linux-gnu", "-mcpu=haswell",
                     "-O2", "-fast-isel=false", "-disable-cgp",
                     "-verify-machineinstrs", "-o", "-", "-", stdin=ir)
    assert result.exit_code == 0, result.stderr
    assert "subtract_product:" in result.stdout
    if flags:
        assert re.search(r"\bvfnmadd(?:132|213|231)sd\b", result.stdout), result.stdout
    else:
        assert "vmulsd" in result.stdout and "vsubsd" in result.stdout, result.stdout


def nested_module(duplicate_choices):
    definitions, cases = [], []
    for t, suffix in (("float", "f32"), ("double", "f64")):
        definitions.append(f"declare {t} @llvm.fma.{suffix}({t}, {t}, {t})")
        for right in (False, True):
            for duplicate in duplicate_choices:
                for depth in (1, 2):
                    name = f"nested_{len(cases)}"
                    body = [f"%mul = fmul contract {t} %c, %d",
                            f"%outer = call {t} @llvm.fma.{suffix}({t} %a, {t} %b, {t} %mul)"]
                    v = "%outer"
                    if depth == 2:
                        body.append(f"%outer2 = call {t} @llvm.fma.{suffix}({t} %a, {t} %c, {t} %outer)")
                        v = "%outer2"
                    lhs, rhs = ("%e", v) if right else (v, "%e")
                    body.append(f"%r = fadd reassoc contract {t} {lhs}, {rhs}")
                    if duplicate:
                        # After reassociating E into MUL, OUTER has exactly
                        # the operands of OTHER and must merge with that node.
                        body += [f"%inner = call {t} @llvm.fma.{suffix}({t} %c, {t} %d, {t} %e)",
                                 f"%other = call {t} @llvm.fma.{suffix}({t} %a, {t} %b, {t} %inner)",
                                 f"store volatile {t} %other, ptr %out, align 1"]
                    definitions.append(
                        f"define {t} @{name}({t} %a, {t} %b, {t} %c, {t} %d, {t} %e, ptr %out) {{\n"
                        + "\n".join(body) + f"\nret {t} %r\n}}")
                    cases.append((name, t, duplicate, depth))
    return "\n".join(definitions), cases


def test_nested_fma_reassociation_and_node_merging(run_cli, tmp_path):
    ir, cases = nested_module((False,))
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp",
                          "-mcpu=haswell", "-verify-machineinstrs")
    for name, t, duplicate, depth in cases:
        ty = ctypes.c_float if t == "float" else ctypes.c_double
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ty] * 5 + [ctypes.c_void_p], ty
        for a, b, c, d, e in ((2., 4., 3., 8., 5.),
                              (-4., 2., .5, -8., 3.),
                              (.5, 16., -.5, 4., -2.)):
            expected = a * b + c * d + e
            if depth == 2:
                expected += a * c
            out = ty(91.)
            assert fn(a, b, c, d, e, ctypes.byref(out)) == expected, name
            assert out.value == (a * b + c * d + e if duplicate else 91.), name


def test_nested_fma_deleted_node_assembly(run_cli):
    # Cover merging with an already existing FMA through the ordinary IR CLI.
    # The current compiler adds E twice for this shape; only validate its
    # successful FMA instruction selection here, not the incorrect values.
    ir, cases = nested_module((True,))
    result = run_cli("-mtriple=x86_64-unknown-linux-gnu", "-mcpu=haswell",
                     "-O2", "-fast-isel=false", "-disable-cgp",
                     "-verify-machineinstrs", "-o", "-", "-", stdin=ir)
    assert result.exit_code == 0, result.stderr
    for name, t, _, depth in cases:
        match = re.search(rf"^{name}:.*?^\s*\.Lfunc_end\d+:",
                          result.stdout, re.MULTILINE | re.DOTALL)
        assert match is not None, result.stdout
        assembly = match.group(0)
        suffix = "ss" if t == "float" else "sd"
        assert len(re.findall(rf"\bvfmadd(?:132|213|231){suffix}\b", assembly)) == depth + 1, assembly
        assert re.search(rf"\bvmov{suffix}\b.*\(%rdi\)", assembly), assembly
        assert "retq" in assembly, assembly


@pytest.mark.parametrize("triple", ["aarch64-unknown-linux-gnu",
                                    "powerpc64le-unknown-linux-gnu",
                                    "nvptx64-nvidia-cuda", "amdgcn-amd-amdhsa"])
def test_fusion_backends_absent_from_this_build(run_cli, triple):
    result = run_cli(f"-mtriple={triple}", "-O2", "-o", "-", "-", stdin="""
define float @fusion(float %a, float %b, float %c) {
  %p = fmul fast float %a, %b
  %r = fsub fast float %p, %c
  ret float %r
}
""")
    assert result.exit_code != 0
    assert "unable to get target for" in result.stderr, result.stderr
    assert triple in result.stderr, result.stderr

from test_r3_store_constants_casts import stores_module


# ---- targeted: DAGCombiner__anonymous_namespace_DAGCombiner_mergeStoresOfConstantsOrVecElts_llvm_SmallVectorImpl_anonymous_namespace_DAGCombiner_MemOpLink_llvm_EVT_unsigned_int_bool_bool_bool_and3 ----
# End-to-end llc regression cases for store merging and multiply sharing.
@pytest.mark.parametrize("options", [
    ("-mcpu=x86-64",),
    ("-mcpu=haswell",),
    ("-mcpu=x86-64", "-mattr=-sse,-sse2,-mmx"),
])
def test_constant_and_extracted_store_bytes(run_cli, tmp_path, options):
    ir, cases = stores_module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp", *options)
    for name, oracle in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 2, None
        for seed in (0, 71):
            data = bytes((seed + j * 17) & 127 for j in range(128))
            src_buffer, src = aligned_bytes(data)
            out_buffer, out = aligned_bytes(bytes([0xcc] * 128))
            expected = oracle(data)
            fn(src, out)
            assert bytes(out) == expected + bytes([0xcc]) * (128 - len(expected)), name
            assert bytes(src) == data, name


def mul_module():
    definitions, cases = [], []
    for bits, lanes in ((32, 1), (64, 1), (16, 8), (32, 4), (32, 8)):
        vt = f"i{bits}" if lanes == 1 else f"<{lanes} x i{bits}>"
        def const(k):
            return str(k) if lanes == 1 else "<" + ", ".join(f"i{bits} {k}" for _ in range(lanes)) + ">"
        for multiplier in (7, 13, 29, 32767):
            for other in ("same", "add_same", "add_other", "variable_add", "unrelated"):
                for reverse in (False, True):
                    name = f"shared_mul_{len(cases)}"
                    body = [f"%a = load {vt}, ptr %pa, align 1", f"%b = load {vt}, ptr %pb, align 1",
                            f"%x = add {vt} %a, {const(3)}"]
                    if other == "same":
                        operand = "%a"
                    elif other == "add_same":
                        body.append(f"%y = add {vt} %a, {const(11)}")
                        operand = "%y"
                    elif other == "add_other":
                        body.append(f"%y = add {vt} %b, {const(11)}")
                        operand = "%y"
                    elif other == "variable_add":
                        body.append(f"%y = add {vt} %a, %b")
                        operand = "%y"
                    else:
                        operand = "%b"
                    left, right = (const(multiplier), operand) if reverse else (operand, const(multiplier))
                    body += [f"%m = mul {vt} %x, {const(multiplier)}", f"%n = mul {vt} {left}, {right}",
                             f"store {vt} %m, ptr %out, align 1",
                             "%p1 = getelementptr i8, ptr %out, i64 64", f"store {vt} %n, ptr %p1, align 1",
                             "%p2 = getelementptr i8, ptr %out, i64 128", f"store {vt} %x, ptr %p2, align 1"]
                    if operand == "%y":
                        body += ["%p3 = getelementptr i8, ptr %out, i64 192", f"store {vt} %y, ptr %p3, align 1"]
                    definitions.append(f"define void @{name}(ptr %pa, ptr %pb, ptr %out) {{\n" + "\n".join(body) + "\nret void\n}")
                    cases.append((name, bits, lanes, multiplier, other))
    return "\n".join(definitions), cases


@pytest.mark.parametrize("options", [("-mcpu=x86-64",), ("-mcpu=haswell", "-combiner-topological-sorting=false")])
def test_shared_constant_multiplications(run_cli, tmp_path, options):
    ir, cases = mul_module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp", *options)
    buf = ctypes.c_ubyte * 256
    for name, bits, lanes, k, other in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 3, None
        mask = (1 << bits) - 1
        for seed in (0, 19, mask):
            a = [(seed + 37 * j) & mask for j in range(lanes)]
            b = [(mask - seed - 13 * j) & mask for j in range(lanes)]
            def pack(values):
                return b"".join((x & mask).to_bytes(bits // 8, "little") for x in values)
            second = {"same": a, "add_same": [x + 11 for x in a],
                      "add_other": [x + 11 for x in b], "variable_add": [x + y for x, y in zip(a, b)],
                      "unrelated": b}[other]
            expected = bytearray([0xa5] * 256)
            for offset, values in ((0, [(x + 3) * k for x in a]), (64, [x * k for x in second]), (128, [x + 3 for x in a])):
                data = pack(values)
                expected[offset:offset + len(data)] = data
            if other in ("add_same", "add_other", "variable_add"):
                data = pack(second)
                expected[192:192 + len(data)] = data
            out = buf(*([0xa5] * 256))
            fn(buf(*pack(a)), buf(*pack(b)), out)
            assert bytes(out) == expected, (name, seed)


def copy_module():
    definitions, cases = [], []
    for vt, size in (("i32", 4), ("float", 4), ("double", 8), ("half", 2),
                     ("<1 x float>", 4), ("<2 x float>", 8), ("<3 x float>", 12), ("<5 x float>", 20),
                     ("<4 x float>", 16), ("<2 x double>", 16), ("<3 x double>", 24)):
        for load_nt, store_nt in ((False, False), (True, False), (False, True)):
            for load_as, store_as in ((0, 0), (1, 0), (0, 1)):
                for la, sa in ((1, 1), (16, 16), (1, 16), (16, 1)):
                    name = f"fp_copy_{len(cases)}"
                    lp = "ptr addrspace(1)" if load_as else "ptr"
                    sp = "ptr addrspace(1)" if store_as else "ptr"
                    lm = ", !nontemporal !0" if load_nt else ""
                    sm = ", !nontemporal !0" if store_nt else ""
                    definitions.append(f"""define void @{name}({lp} %p, {sp} %out) {{
%x = load {vt}, {lp} %p, align {la}{lm}
store {vt} %x, {sp} %out, align {sa}{sm}
call void asm sideeffect "sfence", "~{{memory}}"()
ret void
}}""")
                    cases.append((name, size))
    # The store bitcast disappears in the DAG, exposing mismatched memory VTs.
    definitions.append("""define void @float_to_bits(ptr %p, ptr %out) {
%x = load float, ptr %p, align 4
%b = bitcast float %x to i32
store i32 %b, ptr %out, align 4
ret void
}""")
    cases.append(("float_to_bits", 4))
    return "\n".join(definitions) + "\n!0 = !{i32 1}\n", cases


@pytest.mark.parametrize("cpu", ["x86-64", "haswell"])
def test_fp_copy_memory_guards(run_cli, tmp_path, cpu):
    ir, cases = copy_module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp", "-mcpu=" + cpu)
    for name, size in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 2, None
        for seed in (0, 0x81):
            data = bytes((seed + j * 37) & 255 for j in range(64))
            src_buffer, src = aligned_bytes(data)
            out_buffer, out = aligned_bytes(bytes([0xcc] * 64))
            fn(src, out)
            assert bytes(out) == data[:size] + bytes([0xcc]) * (64 - size), name
            assert bytes(src) == data, name


def special_stores_module():
    definitions, cases = [], []
    def add(body, expected):
        name = f"store_shape_{len(cases)}"
        definitions.append(f"define void @{name}(ptr %p, ptr %out) {{\n" + "\n".join(body) + "\nret void\n}")
        cases.append((name, expected))
    # Explicit ptrtoint arithmetic is equivalent in the DAG to a GEP, while
    # getUnderlyingObject sees a different IR object for the inttoptr.
    for count in (2, 4, 16, 32):
        for bits in (8, 16, 32):
            body = ["%base = ptrtoint ptr %out to i64"]
            expected = bytearray()
            for j in range(count):
                if j % 2:
                    body += [f"%addr{j} = add i64 %base, {j * bits // 8}", f"%d{j} = inttoptr i64 %addr{j} to ptr"]
                else:
                    body += [f"%d{j} = getelementptr i8, ptr %out, i64 {j * bits // 8}"]
                value = (j * 17 + 3) & ((1 << bits) - 1)
                body += [f"store i{bits} {value}, ptr %d{j}, align 1"]
                expected.extend(value.to_bytes(bits // 8, "little"))
            add(body, lambda p, expected=bytes(expected): expected)
    # Constant vectors too small for a vector store can still enter the
    # integer-merge fallback (which deliberately rejects BUILD_VECTOR).
    for elem, eb, floating in (("i8", 8, False), ("i16", 16, False), ("i32", 32, False), ("float", 32, True), ("half", 16, True)):
        for lanes in (1, 2, 4):
            for count in (2, 3, 4):
                vt = f"<{lanes} x {elem}>"
                literal = "1.0" if elem == "float" else "0xH3C00" if elem == "half" else "3"
                values = "<" + ", ".join(f"{elem} {literal}" for _ in range(lanes)) + ">"
                body = []
                for j in range(count):
                    body += [f"%d{j} = getelementptr i8, ptr %out, i64 {j * lanes * eb // 8}", f"store {vt} {values}, ptr %d{j}, align 1"]
                value = 0x3f800000 if elem == "float" else 0x3c00 if elem == "half" else 3
                data = value.to_bytes(eb // 8, "little") * (lanes * count)
                add(body, lambda p, data=data: data)
    # Keep extraction visible: reverse lanes from a vector argument loaded
    # through a pointer, and alternate scalar/vector and integer/FP memory VTs.
    for bits, elem in ((8, "i8"), (16, "i16"), (32, "i32"), (64, "i64"), (32, "float")):
        for lanes in (2, 4, 8, 16):
            for src_vec, dest_vec in ((False, True), (True, False)):
                for dest_float in (False, True) if bits == 32 else (False,):
                    src = f"<{lanes} x {elem}>"
                    dst_elem = "float" if dest_float else f"i{bits}"
                    dst = f"<1 x {dst_elem}>" if dest_vec else dst_elem
                    body = [f"%v = load {src}, ptr %p, align 16"]
                    for j in range(lanes):
                        lane = lanes - 1 - j
                        if src_vec:
                            st = f"<1 x {elem}>"
                            body.append(f"%x{j} = shufflevector {src} %v, {src} poison, <1 x i32> <i32 {lane}>")
                        else:
                            st = elem
                            body.append(f"%x{j} = extractelement {src} %v, i32 {lane}")
                        body += [f"%c{j} = bitcast {st} %x{j} to {dst}", f"%d{j} = getelementptr i8, ptr %out, i64 {j * bits // 8}", f"store {dst} %c{j}, ptr %d{j}, align 1"]
                    def expected(p, bits=bits, lanes=lanes):
                        size = bits // 8
                        return b"".join(p[j * size:(j + 1) * size] for j in reversed(range(lanes)))
                    add(body, expected)
    return "\n".join(definitions), cases


@pytest.mark.parametrize("cpu", ["x86-64", "haswell"])
def test_store_shapes_and_underlying_objects(run_cli, tmp_path, cpu):
    ir, cases = special_stores_module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp", "-mcpu=" + cpu)
    for name, oracle in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 2, None
        data = bytes((31 + 43 * j) & 255 for j in range(256))
        src_buffer, src = aligned_bytes(data)
        out_buffer, out = aligned_bytes(bytes([0xa5] * 256))
        expected = oracle(data)
        fn(src, out)
        assert bytes(out) == expected + bytes([0xa5]) * (256 - len(expected)), name
        assert bytes(src) == data, name


def truncating_intrinsics_module():
    decls, defs, names = set(), [], []
    for sourcebits, destbits, code in ((64, 8, "qb"), (64, 16, "qw"), (64, 32, "qd"),
                                     (32, 8, "db"), (32, 16, "dw"), (16, 8, "wb")):
        for width in (128, 256, 512):
            lanes = width // sourcebits
            vt = f"<{lanes} x i{sourcebits}>"
            maskbits = max(8, lanes)
            intrinsic = f"llvm.x86.avx512.mask.pmov.{code}.mem.{width}"
            decls.add(f"declare void @{intrinsic}(ptr, {vt}, i{maskbits})")
            for count in (2, 4, 8):
                name = f"truncating_store_{len(names)}"
                body = []
                for j in range(count):
                    val = "<" + ", ".join(f"i{sourcebits} {0x12345 + j*19 + k*37}" for k in range(lanes)) + ">"
                    body += [f"%d{j} = getelementptr i8, ptr %out, i64 {j * lanes * destbits // 8}",
                             f"call void @{intrinsic}(ptr %d{j}, {vt} {val}, i{maskbits} -1)"]
                defs.append(f"define void @{name}(ptr %out) {{\n" + "\n".join(body) + "\nret void\n}")
                names.append(name)
    return "\n".join(sorted(decls) + defs), names


def test_avx512_constant_truncating_store_intrinsics(run_cli):
    ir, names = truncating_intrinsics_module()
    result = run_cli("-mtriple=x86_64-unknown-linux-gnu", "-mcpu=skylake-avx512",
                     "-O2", "-disable-cgp", "-fast-isel=false", "-verify-machineinstrs",
                     "-o", "-", "-", stdin=ir, timeout=90)
    assert result.exit_code == 0, result.stderr
    for name in names:
        match = re.search(rf"^{name}:.*?^\s*\.Lfunc_end\d+:", result.stdout, re.MULTILINE | re.DOTALL)
        assert match is not None, (name, result.stdout)
        asm = match.group(0)
        assert re.search(r"\bretq\b", asm), asm
        assert re.search(r"\b(?:v?mov\w*|vpmov\w*)\s+[^\n]*\(%rdi\)", asm), asm
        assert not re.search(r"\bcallq?\b", asm), asm


def mixed_extracts_module():
    defs, cases, decls = [], [], set()
    for bits, elem in ((8, "i8"), (16, "i16"), (32, "i32"), (64, "i64"), (32, "float")):
        for chunk in (1, 2, 4):
            for destbits, destelem in ((8, "i8"), (16, "i16"), (32, "i32"), (64, "i64"), (32, "float")):
                if bits * chunk % destbits:
                    continue
                destlanes = bits * chunk // destbits
                for variant in ("all_cast", "alternate", "alternate_scalar"):
                    n = 4 * chunk
                    src = f"<{n} x {elem}>"
                    st = elem if chunk == 1 else f"<{chunk} x {elem}>"
                    dt = destelem if destlanes == 1 else f"<{destlanes} x {destelem}>"
                    name = f"mixed_extract_{len(cases)}"
                    body = [f"%v = load {src}, ptr %p, align 16"]
                    for j in range(4):
                        lane = (3 - j) * chunk
                        if chunk == 1:
                            body.append(f"%v{j} = extractelement {src} %v, i32 {lane}")
                        else:
                            mask = "<" + ", ".join(f"i32 {lane+k}" for k in range(chunk)) + ">"
                            body.append(f"%v{j} = shufflevector {src} %v, {src} poison, <{chunk} x i32> {mask}")
                        dst = st if variant != "all_cast" and j % 2 else dt
                        if variant == "alternate_scalar" and chunk == 1 and j % 2:
                            dst = f"<1 x {elem}>"
                        value = f"%v{j}"
                        if dst != st:
                            body.append(f"%c{j} = bitcast {st} {value} to {dst}")
                            value = f"%c{j}"
                        body += [f"%d{j} = getelementptr i8, ptr %out, i64 {j * bits * chunk // 8}", f"store {dst} {value}, ptr %d{j}, align 1"]
                    defs.append(f"define void @{name}(ptr %p, ptr %out) {{\n" + "\n".join(body) + "\nret void\n}")
                    cases.append((name, bits * chunk // 8))
    # llvm.vector.extract preserves a one-element EXTRACT_SUBVECTOR instead
    # of the shuffle canonicalization used by the ordinary IR forms above.
    for elem, suffix, bits in (("i8", "i8", 8), ("i16", "i16", 16), ("i32", "i32", 32), ("float", "f32", 32), ("i64", "i64", 64)):
        src = f"<16 x {elem}>"
        sub = f"<1 x {elem}>"
        intrinsic = f"llvm.vector.extract.v1{suffix}.v16{suffix}"
        decls.add(f"declare {sub} @{intrinsic}({src}, i64 immarg)")
        for reverse in (False, True):
            name = f"mixed_extract_{len(cases)}"
            body = [f"%v = load {src}, ptr %p, align 16"]
            for j in range(16):
                lane = 15 - j
                scalar = bool(j % 2) != reverse
                dst = elem if scalar else sub
                if scalar:
                    body.append(f"%v{j} = extractelement {src} %v, i32 {lane}")
                else:
                    body.append(f"%v{j} = call {sub} @{intrinsic}({src} %v, i64 {lane})")
                body += [f"%d{j} = getelementptr i8, ptr %out, i64 {j * bits // 8}", f"store {dst} %v{j}, ptr %d{j}, align 1"]
            defs.append(f"define void @{name}(ptr %p, ptr %out) {{\n" + "\n".join(body) + "\nret void\n}")
            cases.append((name, bits // 8, 16))
    # Alternate real extraction types, rather than merely casting each result.
    for elem, other, bits in (("i32", "float", 32), ("i64", "double", 64)):
        for chunk in (1, 2, 4):
            src, src2 = f"<{4*chunk} x {elem}>", f"<{4*chunk} x {other}>"
            name = f"mixed_extract_{len(cases)}"
            body = [f"%v = load {src}, ptr %p, align 16", f"%w = bitcast {src} %v to {src2}"]
            for j in range(4):
                lane = (3 - j) * chunk
                et, vec, vn = (elem, src, "%v") if j % 2 else (other, src2, "%w")
                dst = et if chunk == 1 else f"<{chunk} x {et}>"
                if chunk == 1:
                    body.append(f"%v{j} = extractelement {vec} {vn}, i32 {lane}")
                else:
                    mask = "<" + ", ".join(f"i32 {lane+k}" for k in range(chunk)) + ">"
                    body.append(f"%v{j} = shufflevector {vec} {vn}, {vec} poison, <{chunk} x i32> {mask}")
                body += [f"%d{j} = getelementptr i8, ptr %out, i64 {j * bits * chunk // 8}", f"store {dst} %v{j}, ptr %d{j}, align 1"]
            defs.append(f"define void @{name}(ptr %p, ptr %out) {{\n" + "\n".join(body) + "\nret void\n}")
            cases.append((name, bits * chunk // 8))
    return "\n".join(sorted(decls) + defs), cases


@pytest.mark.parametrize("options", [
    ("-mcpu=x86-64",),
    ("-mcpu=haswell",),
    ("-mcpu=haswell", "-combiner-topological-sorting=false"),
])
def test_mixed_extract_store_types(run_cli, tmp_path, options):
    ir, cases = mixed_extracts_module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp", *options)
    for case in cases:
        name, size = case[:2]
        count = case[2] if len(case) == 3 else 4
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 2, None
        data = bytes((31 + 43 * j) & 255 for j in range(256))
        src_buffer, src = aligned_bytes(data)
        out_buffer, out = aligned_bytes(bytes([0xa5] * 256))
        expected = b"".join(data[j * size:(j + 1) * size] for j in reversed(range(count)))
        fn(src, out)
        assert bytes(out) == expected + bytes([0xa5]) * (256 - len(expected)), name
        assert bytes(src) == data, name

# ---- targeted: DAGCombiner__anonymous_namespace_DAGCombiner_visitLOAD_llvm_SDNode_and5 ----
# Exercise DAG load combining through llc's IR and object-file interfaces.
def forwarding_module_DAGCombiner__anonymous_namespace_DAGCombiner_visitLOAD_llvm_SDNode_and5():
    definitions, cases = [], []
    types = [(f"i{bits}", bits // 8) for bits in (8, 16, 32, 64)]
    types += [("half", 2), ("float", 4), ("double", 8)]
    types += [(f"<{n} x {elem}>", n * size)
              for elem, size in (("i8", 1), ("i16", 2), ("i32", 4),
                                 ("i64", 8), ("half", 2), ("float", 4), ("double", 8))
              for n in (1, 2, 3, 4, 8)]
    for st, ss in types:
        for lt, ls in types:
            if ls > ss:
                continue
            name = f"forward_{len(cases)}"
            definitions.append(f"""define void @{name}(ptr %p, ptr %q, ptr %out) {{
%a = load {st}, ptr %p, align 1
store {st} %a, ptr %q, align 1
%b = load {lt}, ptr %q, align 1
store {lt} %b, ptr %out, align 1
ret void
}}""")
            cases.append((name, ss, ls))
    return "\n".join(definitions), cases


@pytest.mark.parametrize("features", ["+sse2", "+avx2,+f16c"])
def test_forwarding_memory_representations(run_cli, tmp_path, features):
    ir, cases = forwarding_module_DAGCombiner__anonymous_namespace_DAGCombiner_visitLOAD_llvm_SDNode_and5()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp",
                          "-mcpu=x86-64", "-mattr=" + features)
    buf = ctypes.c_ubyte * 128
    # All half, float, and double interpretations are finite.
    data = bytes.fromhex("013002340338043c") * 16
    for name, ss, ls in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 3, None
        p, q, out = buf(*data), buf(*([0xa5] * 128)), buf(*([0xcc] * 128))
        fn(p, q, out)
        assert bytes(q) == data[:ss] + bytes([0xa5]) * (128 - ss), name
        assert bytes(out) == data[:ls] + bytes([0xcc]) * (128 - ls), name


def test_forwarding_narrow_extensions(run_cli, tmp_path):
    definitions, cases = [], []
    for sb in (8, 16, 32, 64):
        for lb in (8, 16, 32):
            if lb > sb:
                continue
            for ext in ("zext", "sext"):
                name = f"extend_{len(cases)}"
                definitions.append(f"""define i64 @{name}(ptr %p, i{sb} %value) {{
store i{sb} %value, ptr %p, align 1
%v = load i{lb}, ptr %p, align 1
%r = {ext} i{lb} %v to i64
ret i64 %r
}}""")
                cases.append((name, sb, lb, ext))
    lib = compile_library(run_cli, tmp_path, "\n".join(definitions), "-O2", "-disable-cgp")
    for name, sb, lb, ext in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p, ctypes.c_uint64], ctypes.c_uint64
        for value in (0, 1, (1 << sb) - 1, 1 << (sb - 1), 0x12345678 & ((1 << sb) - 1)):
            memory = (ctypes.c_ubyte * 16)(*([0xa5] * 16))
            low = value & ((1 << lb) - 1)
            expected = signed(low, lb) if ext == "sext" else low
            assert fn(memory, value) == expected & ((1 << 64) - 1), (name, value)
            assert bytes(memory) == value.to_bytes(sb // 8, "little") + bytes([0xa5]) * (16 - sb // 8)


@pytest.mark.parametrize("level", ["-O0", "-O2"])
def test_dead_and_atomic_loads(run_cli, tmp_path, level):
    ir = """@aligned = global [64 x i8] zeroinitializer, align 64
define i32 @dead_load(ptr %p) {
%unused = load i64, ptr %p, align 1
ret i32 37
}
define i32 @atomic_load(ptr %p) {
%v = load atomic i32, ptr %p unordered, align 4
ret i32 %v
}
define i32 @aligned_load() {
%p = getelementptr i8, ptr @aligned, i64 3
%v = load i32, ptr %p, align 1
ret i32 %v
}
"""
    lib = compile_library(run_cli, tmp_path, ir, level)
    lib.dead_load.argtypes, lib.dead_load.restype = [ctypes.c_void_p], ctypes.c_uint32
    lib.atomic_load.argtypes, lib.atomic_load.restype = [ctypes.c_void_p], ctypes.c_uint32
    lib.aligned_load.argtypes, lib.aligned_load.restype = [], ctypes.c_uint32
    value = ctypes.c_uint32(0xfedcba98)
    assert lib.dead_load(ctypes.byref(value)) == 37
    assert lib.atomic_load(ctypes.byref(value)) == value.value
    assert lib.aligned_load() == 0


def test_adjacent_integer_load_slices(run_cli, tmp_path):
    definitions, cases = [], []
    for bits in (32, 64):
        for lowbits in (8, 16, 32):
            if lowbits >= bits:
                continue
            for highbits in (8, 16, 32):
                if lowbits + highbits > bits:
                    continue
                for as_float in (False, True):
                    if as_float and (lowbits != 32 or highbits != 32):
                        continue
                    name = f"slice_{len(cases)}"
                    lowty, highty = f"i{lowbits}", f"i{highbits}"
                    body = [f"%v = load i{bits}, ptr %p, align 1",
                            f"%lo = trunc i{bits} %v to {lowty}",
                            f"%shift = lshr i{bits} %v, {lowbits}",
                            f"%hi = trunc i{bits} %shift to {highty}",
                            "%hp = getelementptr i8, ptr %out, i64 8"]
                    if as_float:
                        body += ["%lf = bitcast i32 %lo to float", "%hf = bitcast i32 %hi to float",
                                 "store float %lf, ptr %out, align 1", "store float %hf, ptr %hp, align 1"]
                    else:
                        body += [f"store {lowty} %lo, ptr %out, align 1", f"store {highty} %hi, ptr %hp, align 1"]
                    definitions.append(f"define void @{name}(ptr %p, ptr %out) {{\n" + "\n".join(body) + "\nret void\n}")
                    cases.append((name, lowbits // 8, highbits // 8))
    lib = compile_library(run_cli, tmp_path, "\n".join(definitions), "-O2", "-disable-cgp")
    buf = ctypes.c_ubyte * 32
    data = bytes.fromhex("0100803f02008040") * 4
    for name, lo, hi in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 2, None
        out = buf(*([0xa5] * 32))
        fn(buf(*data), out)
        expected = bytearray([0xa5] * 32)
        expected[:lo] = data[:lo]
        expected[8:8 + hi] = data[lo:lo + hi]
        assert bytes(out) == expected, name


@pytest.mark.parametrize("features", ["+sse2", "+avx2,+f16c", "+avx512fp16,+avx512vl"])
def test_floating_truncating_store_and_reload(run_cli, tmp_path, features):
    definitions, cases = [], []
    for src, dst, sfmt, dfmt in (("double", "float", "d", "f"),
                                 ("double", "half", "d", "e"),
                                 ("float", "half", "f", "e")):
        for n in (1, 2, 3, 4, 8, 16):
            st = src if n == 1 else f"<{n} x {src}>"
            dt = dst if n == 1 else f"<{n} x {dst}>"
            for pun in (False, True):
                name = f"fp_trunc_{len(cases)}"
                rt = (f"<{n} x i{16 if dst == 'half' else 32}>" if n > 1
                      else f"i{16 if dst == 'half' else 32}") if pun else dt
                definitions.append(f"""define void @{name}(ptr %p, ptr %q, ptr %out) {{
%v = load {st}, ptr %p, align 1
%n = fptrunc {st} %v to {dt}
store {dt} %n, ptr %q, align 1
%r = load {rt}, ptr %q, align 1
store {rt} %r, ptr %out, align 1
ret void
}}""")
                cases.append((name, sfmt, dfmt, n))
    ir = "\n".join(definitions)
    if "avx512" in features:
        # Compilation only: this ISA is not required on the machine running pytest.
        result = run_cli("-O2", "-disable-cgp", "-fast-isel=false", "-mcpu=x86-64",
                         "-mattr=" + features, "-o", "-", stdin=ir, timeout=90)
        assert result.exit_code == 0, result.stderr
        for name, _, _, _ in cases:
            assert re.search(r"^" + name + r":", result.stdout, re.M), name
        assert "vmov" in result.stdout and "retq" in result.stdout
        return
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp",
                          "-mcpu=x86-64", "-mattr=" + features)
    buf = ctypes.c_ubyte * 128
    for name, sfmt, dfmt, n in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 3, None
        values = [(-1 if j % 2 else 1) * (1.125 + j * 0.25) for j in range(n)]
        data, expected = struct.pack("<" + sfmt * n, *values), struct.pack("<" + dfmt * n, *values)
        q, out = buf(*([0xa5] * 128)), buf(*([0xcc] * 128))
        fn(buf(*data), q, out)
        assert bytes(q) == expected + bytes([0xa5]) * (128 - len(expected)), name
        assert bytes(out) == expected + bytes([0xcc]) * (128 - len(expected)), name


def test_split_global_load_alignment(run_cli, tmp_path):
    ir = """@source = global [16 x i64] [i64 0, i64 1, i64 2, i64 3, i64 4, i64 5, i64 6, i64 7, i64 8, i64 9, i64 10, i64 11, i64 12, i64 13, i64 14, i64 15], align 64
define void @split_global(ptr %out) {
%p = getelementptr i8, ptr @source, i64 16
%v = load <8 x i64>, ptr %p, align 1
store <8 x i64> %v, ptr %out, align 1
ret void
}
"""
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp", "-mcpu=x86-64")
    lib.split_global.argtypes, lib.split_global.restype = [ctypes.c_void_p], None
    out = (ctypes.c_uint64 * 10)(*([0xabcdef] * 10))
    lib.split_global(out)
    assert list(out) == list(range(2, 10)) + [0xabcdef, 0xabcdef]


@pytest.mark.parametrize("level", ["-O0", "-O2"])
@pytest.mark.parametrize("sorting", ["false", "true"])
def test_load_becomes_live_during_dead_chain_replacement(run_cli, tmp_path, level, sorting):
    # Aggregate loads exceeding the builder's 64 parallel chain limit flush
    # the first load's pending chain before constructing the second load.
    aggregate = "{ " + ", ".join(["i64"] * 65) + " }"
    ir = f"""define i64 @repeat_load(ptr %p) {{
%dead = load i64, ptr %p, align 8
%wide = load {aggregate}, ptr %p, align 8
%v = extractvalue {aggregate} %wide, 0
ret i64 %v
}}
"""
    lib = compile_library(run_cli, tmp_path, ir, level, "-disable-cgp",
                          "-combiner-topological-sorting=" + sorting)
    lib.repeat_load.argtypes, lib.repeat_load.restype = [ctypes.c_void_p], ctypes.c_uint64
    for value in (0, 1, 0xfedcba9876543210):
        memory = (ctypes.c_uint64 * 65)(value, *range(1, 65))
        assert lib.repeat_load(memory) == value
        assert list(memory)[1:] == list(range(1, 65))


@pytest.mark.parametrize("sorting", ["false", "true"])
def test_illegal_memory_types_in_truncating_vector_stores(run_cli, sorting):
    definitions = []
    for n in (2, 4, 8, 16):
        for sb in (32, 64):
            for mb in (1, 8, 16):
                for lb in (8, 32, 64):
                    if lb < mb:
                        continue
                    name = f"vector_trunc_{len(definitions)}"
                    st, mt, lt = f"<{n} x i{sb}>", f"<{n} x i{mb}>", f"<{n} x i{lb}>"
                    body = [f"%v = load {st}, ptr %src, align 1",
                            f"%t = trunc {st} %v to {mt}", f"store {mt} %t, ptr %mem, align 1",
                            f"%l = load {mt}, ptr %mem, align 1"]
                    if lb != mb:
                        body += [f"%r = sext {mt} %l to {lt}"]
                    body += [f"store {lt} {'%r' if lb != mb else '%l'}, ptr %out, align 1", "ret void"]
                    definitions.append(f"define void @{name}(ptr %src, ptr %mem, ptr %out) {{\n" + "\n".join(body) + "\n}")
    result = run_cli("-mtriple=x86_64-unknown-linux-gnu", "-mcpu=skylake-avx512", "-O2",
                     "-disable-cgp", "-fast-isel=false", "-verify-machineinstrs",
                     "-combiner-topological-sorting=" + sorting, "-o", "-",
                     stdin="\n".join(definitions), timeout=90)
    assert result.exit_code == 0, result.stderr
    assert result.stdout.count("\tretq") == len(definitions)
    assert re.findall(r"^(vector_trunc_\d+):", result.stdout, re.M) == [f"vector_trunc_{j}" for j in range(len(definitions))]
    assert "vpmov" in result.stdout

# ---- targeted: DAGCombiner__anonymous_namespace_DAGCombiner_visitEXTRACT_VECTOR_ELT_llvm_SDNode_and4 ----
# CLI and execution regressions for extraction combines in SelectionDAG.
def extraction_module():
    definitions, cases = [], []

    def add(body, bits, oracle, name=None):
        name = name or f"extract_{len(cases)}"
        body += [f"%result = zext i{bits} %r to i64" if bits < 64 else "%result = add i64 %r, 0", "ret i64 %result"]
        definitions.append(f"define i64 @{name}(ptr %p, ptr %q, ptr %extra, i32 %index, i64 %x) {{\n" + "\n".join(body) + "\n}")
        cases.append((name, oracle))

    for n, bits in ((16, 8), (8, 16), (4, 32), (2, 64), (8, 32), (4, 64), (3, 32), (2, 16)):
        vt = f"<{n} x i{bits}>"
        for source in ("load", "volatile", "dependent", "build", "insert", "shuffle", "shuffle_build", "freeze", "concat"):
            for index in (0, n-1, "dynamic"):
                vt = f"<{n} x i{bits}>"
                if source == "dependent" and index != "dynamic":
                    continue
                body = [f"%a = load {'volatile ' if source == 'volatile' else ''}{vt}, ptr %p, align 1", f"%b = load {vt}, ptr %q, align 1"]
                vec = "%a"
                idx = "%index" if index == "dynamic" else str(index)
                oracle = lambda p,q,i,x,b=bits,j=index: int.from_bytes(p[(i if j == 'dynamic' else j)*b//8:((i if j == 'dynamic' else j)+1)*b//8], 'little')
                if source in ("build", "shuffle_build", "insert"):
                    body.append(f"%scalar = trunc i64 %x to i{bits}" if bits < 64 else "%scalar = add i64 %x, 0")
                    if source == "insert":
                        body.append(f"%built = insertelement {vt} %a, i{bits} %scalar, i32 {idx}")
                        oracle = lambda p,q,i,x,b=bits:x & ((1<<b)-1)
                    else:
                        for lane in range(n):
                            value = "%scalar" if lane % 2 == 0 else str(lane)
                            body.append(f"%built{lane} = insertelement {vt} " + ("poison" if lane == 0 else f"%built{lane-1}") + f", i{bits} {value}, i32 {lane}")
                        body.append(f"%built = freeze {vt} %built{n-1}")
                        oracle = lambda p,q,i,x,b=bits,j=index: (x & ((1<<b)-1)) if (i if j=='dynamic' else j)%2==0 else (i if j=='dynamic' else j)
                    vec = "%built"
                    body.append(f"store volatile {vt} %built, ptr %extra, align 1")
                if source in ("shuffle", "shuffle_build"):
                    mask = '<' + ', '.join(f'i32 {n+j if j%2 else n-1-j}' for j in range(n)) + '>'
                    lhs, rhs = (vec, "%a") if source == 'shuffle_build' else ("%a", "%b")
                    body.append(f"%sh = shufflevector {vt} {lhs}, {vt} {rhs}, <{n} x i32> {mask}")
                    vec = "%sh"
                    body.append(f"store volatile {vt} %sh, ptr %extra, align 1")
                    if source == 'shuffle':
                        oracle = lambda p,q,i,x,b=bits,n=n,j=index: int.from_bytes((q if (i if j=='dynamic' else j)%2 else p)[((i if j=='dynamic' else j) if (i if j=='dynamic' else j)%2 else n-1-(i if j=='dynamic' else j))*b//8:(((i if j=='dynamic' else j) if (i if j=='dynamic' else j)%2 else n-1-(i if j=='dynamic' else j))+1)*b//8], 'little')
                    else:
                        oracle = lambda p,q,i,x,b=bits,n=n,j=index: int.from_bytes(p[(i if j=='dynamic' else j)*b//8:((i if j=='dynamic' else j)+1)*b//8], 'little') if (i if j=='dynamic' else j)%2 else ((x & ((1<<b)-1)) if (n-1-(i if j=='dynamic' else j))%2==0 else n-1-(i if j=='dynamic' else j))
                elif source == 'freeze':
                    body.append(f"%f = freeze {vt} %a")
                    vec = "%f"
                elif source == 'concat':
                    mask = '<' + ', '.join(f'i32 {j}' for j in range(n*2)) + '>'
                    body.append(f"%cat = shufflevector {vt} %a, {vt} %b, <{n*2} x i32> {mask}")
                    vec = '%cat'
                    vt = f'<{n*2} x i{bits}>'
                    idx = '%index' if index=='dynamic' else str(n+index)
                    if index!='dynamic':
                        oracle = lambda p,q,i,x,b=bits,j=index:int.from_bytes(q[j*b//8:(j+1)*b//8], 'little')
                elif source == 'dependent':
                    body += [f"%first = extractelement {vt} %a, i32 0", f"%low = trunc i{bits} %first to i32" if bits>32 else (f"%low = zext i{bits} %first to i32" if bits<32 else '%low = add i32 %first, 0'), f"%di = urem i32 %low, {n}"]
                    idx = '%di'
                    oracle = lambda p,q,i,x,b=bits,n=n: int.from_bytes(p[(int.from_bytes(p[:b//8],'little')%n)*b//8:(int.from_bytes(p[:b//8],'little')%n+1)*b//8], 'little')
                body.append(f"%r = extractelement {vt} {vec}, i32 {idx}")
                add(body, bits, oracle)
        # Scalar and scalar-to-vector bitcasts, including extracts outside the
        # original defined scalar's lane (those are compiled separately).
        for index in range(n):
            body = ["%one = insertelement <2 x i64> poison, i64 %x, i32 0", "%cast = bitcast <2 x i64> %one to <4 x i32>", f"%r = extractelement <4 x i32> %cast, i32 {index%2}"]
            add(body, 32, lambda p,q,i,x,j=index%2:(x>>(j*32))&0xffffffff)
    return '\n'.join(definitions), cases


def refinement_module(force_vector_legalization=False):
    defs, cases = [], []
    for n, wide in ((2,64),(4,32),(4,64),(8,16),(8,32),(16,8)):
        src = f'<{n} x i{wide}>'
        for small in (1,8,16,32):
            if small >= wide:
                continue
            for shift_kind in ('lshr','ashr','variable','overshift'):
                count = 128//small
                dst = f'<{count} x i{small}>'
                name = f'refine_{len(cases)}'
                body = [f'%v = load {src}, ptr %p, align 1',f'store volatile {src} %v, ptr %extra, align 1']
                if force_vector_legalization:
                    body += vector_legalization_trigger()
                for lane in range(count):
                    root = lane % n
                    shift = (lane//n*small) % wide
                    body.append(f'%e{lane} = extractelement {src} %v, i32 {root}')
                    operand = f'%e{lane}'
                    if shift_kind == 'variable':
                        body += [f'%si{lane} = and i64 %x, {wide-1}', f'%sc{lane} = trunc i64 %si{lane} to i{wide}' if wide<64 else f'%sc{lane} = add i64 %si{lane}, 0',f'%s{lane} = lshr i{wide} {operand}, %sc{lane}']
                        operand = f'%s{lane}'
                    elif shift:
                        body.append(f'%s{lane} = {"ashr" if shift_kind=="ashr" else "lshr"} i{wide} {operand}, {shift}')
                        operand = f'%s{lane}'
                    body.append(f'%t{lane} = trunc i{wide} {operand} to i{small}')
                    if shift_kind == 'overshift':
                        body += [f'%s2_{lane} = lshr i{small} %t{lane}, {small-1}']
                        operand = f'%s2_{lane}'
                    else:
                        operand = f'%t{lane}'
                    body.append(f'%b{lane} = insertelement {dst} '+('poison' if lane==0 else f'%b{lane-1}')+f', i{small} {operand}, i32 {lane}')
                body += [f'store {dst} %b{count-1}, ptr %out, align 1','ret void']
                defs.append(f'define void @{name}(ptr %p, ptr %out, ptr %extra, i64 %x) {{\n'+'\n'.join(body)+'\n}')
                cases.append((name,n,wide,small,shift_kind,count))
    return '\n'.join(defs), cases


@pytest.mark.parametrize('cpu',['x86-64','haswell'])
@pytest.mark.parametrize('sorting',['true','false'])
def test_extracted_values(run_cli,tmp_path,cpu,sorting):
    ir,cases = extraction_module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu='+cpu,'-verify-machineinstrs','-combiner-topological-sorting='+sorting)
    for name,oracle in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*3+[ctypes.c_uint32,ctypes.c_uint64],ctypes.c_uint64
        for index,x in ((0,0x8877665544332211),(1,0xfedcba9876543210)):
            p,q = bytes((j*19+7)&255 for j in range(128)),bytes((j*37+11)&255 for j in range(128))
            pa,qa,extra = (ctypes.c_ubyte*128)(*p),(ctypes.c_ubyte*128)(*q),(ctypes.c_ubyte*128)()
            assert fn(pa,qa,extra,index,x) == oracle(p,q,index,x), name
            assert bytes(pa)==p and bytes(qa)==q, name


@pytest.mark.parametrize('cpu',['x86-64','haswell'])
@pytest.mark.parametrize('vector_legalization',[False,True])
def test_refined_extractions(run_cli,tmp_path,cpu,vector_legalization):
    ir,cases = refinement_module(vector_legalization)
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu='+cpu,'-verify-machineinstrs')
    p = bytes((j*73+131)&255 for j in range(128))
    for name,n,wide,small,kind,count in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*3+[ctypes.c_uint64],None
        pa,out,extra = (ctypes.c_ubyte*128)(*p),(ctypes.c_ubyte*32)(*([0xcc]*32)),(ctypes.c_ubyte*128)()
        fn(pa,out,extra,3)
        values = []
        for lane in range(count):
            value = int.from_bytes(p[(lane%n)*wide//8:(lane%n+1)*wide//8],'little')
            shift = 3 if kind=='variable' else (lane//n*small)%wide
            if kind=='ashr' and value>>(wide-1):
                value -= 1<<wide
            value = (value>>shift)&((1<<small)-1)
            if kind=='overshift':
                value >>= small-1
            values.append(value)
        packed = sum(value<<(lane*small) for lane,value in enumerate(values)).to_bytes(16,'little')
        assert bytes(out)==packed+bytes([0xcc]*16),name
        assert bytes(extra)[:n*wide//8]==p[:n*wide//8],name


def late_shuffle_module():
    defs,cases = [],[]
    for n,bits,fp in ((4,32,'float'),(2,64,'double'),(8,32,'float'),(4,64,'double')):
        src,dst = f'<{n} x {fp}>',f'<{n} x i{bits}>'
        for index in (0,n-1):
            for side in (0,1):
                for frozen in (False,True,'before_bitcast','poison_mask'):
                    if frozen=='poison_mask' and n==2:
                        continue
                    for shared in (False,True):
                        name = f'late_shuffle_{len(cases)}'
                        mask = '<'+', '.join(f'i32 {(n if side else 0)+(n-1-j)}' if j%2==0 else f'i32 {(0 if side else n)+j}' for j in range(n))+'>'
                        if frozen=='poison_mask':
                            entries=mask[1:-1].split(', ')
                            entries[1]='i32 poison'
                            mask='<'+', '.join(entries)+'>'
                        body = vector_legalization_trigger() + [f'%a = load {src}, ptr %p, align 1',f'%b = load {src}, ptr %q, align 1',f'%s = shufflevector {src} %a, {src} %b, <{n} x i32> {mask}',f'%bc = bitcast {src} %s to {dst}']
                        if frozen in ('before_bitcast','poison_mask'):
                            body[-1:] = [f'%fsource = freeze {src} %s',f'%bc = bitcast {src} %fsource to {dst}']
                        if shared:
                            body += [f'store volatile {src} %a, ptr %extra, align 1']
                        operand = '%bc'
                        if frozen is True:
                            body += [f'%f = freeze {dst} %bc']
                            operand = '%f'
                        body += [f'%r = extractelement {dst} {operand}, i32 {index}']
                        if bits<64:
                            body += ['%r64 = zext i32 %r to i64']
                            operand = '%r64'
                        else:
                            operand = '%r'
                        body += [f'ret i64 {operand}']
                        defs += [f'define i64 @{name}(ptr %p,ptr %q,ptr %extra) {{\n'+'\n'.join(body)+'\n}']
                        origin = (n if side else 0)+(n-1-index) if index%2==0 else (0 if side else n)+index
                        cases.append((name,bits,origin,n))
    return '\n'.join(defs),cases


@pytest.mark.parametrize('cpu',['x86-64','haswell'])
def test_shuffle_bitcast_load_values(run_cli,tmp_path,cpu):
    ir,cases = late_shuffle_module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu='+cpu,'-verify-machineinstrs')
    p,q = bytes((j*19+7)&255 for j in range(128)),bytes((j*37+11)&255 for j in range(128))
    for name,bits,origin,n in cases:
        fn=getattr(lib,name)
        fn.argtypes,fn.restype=[ctypes.c_void_p]*3,ctypes.c_uint64
        pa,qa,extra=(ctypes.c_ubyte*128)(*p),(ctypes.c_ubyte*128)(*q),(ctypes.c_ubyte*128)()
        data = p if origin<n else q
        lane = origin%n
        assert fn(pa,qa,extra)==int.from_bytes(data[lane*bits//8:(lane+1)*bits//8],'little'),name


def legalization_module():
    defs=[]
    for n,bits in ((2,8),(4,8),(2,16),(8,8),(16,8),(32,8),(64,8),(4,16),(8,16),(16,16),(32,16),(2,32),(4,32),(8,32),(16,32),(2,64),(4,64),(8,64)):
        vt=f'<{n} x i{bits}>'
        for shape in ('splat','scalar','varying','zero','shift_count','bitcast_wide','bitcast_same'):
            for index in (0,n-1,'dynamic'):
                name=f'legal_{len(defs)}'
                idx='%index' if index=='dynamic' else str(index)
                body=[f'%v = load {vt}, ptr %p, align 1']
                if shape in ('splat','scalar','varying','zero'):
                    for j in range(n):
                        val='%x' if shape=='splat' or j==0 else ('0' if shape=='zero' else (str(j) if shape=='varying' else 'poison'))
                        body += [f'%b{j} = insertelement {vt} '+('poison' if j==0 else f'%b{j-1}')+f', i{bits} {val}, i32 {j}']
                    body += [f'store volatile {vt} %b{n-1}, ptr %extra, align 1', f'%r = extractelement {vt} %b{n-1}, i32 {idx}']
                elif shape=='shift_count':
                    body += [f'%r0 = extractelement {vt} %v, i32 {idx}',f'%amt = and i{bits} %r0, {bits-1}',f'%r = lshr i{bits} %x, %amt']
                else:
                    # A differently typed scalar source becomes SCALAR_TO_VECTOR
                    # only during lowering; retain its vector use as well.
                    sb=bits*2 if shape=='bitcast_wide' else bits
                    nn=max(2,n*bits//sb)
                    st=f'<{nn} x i{sb}>'
                    dt=f'<{nn*sb//bits} x i{bits}>'
                    body += [f'%xx = zext i{bits} %x to i{sb}' if sb>bits else f'%xx = add i{sb} %x, 0',f'%one = insertelement {st} poison, i{sb} %xx, i32 0',f'%cast = bitcast {st} %one to {dt}',f'%r = extractelement {dt} %cast, i32 {idx}']
                defs += [f'define i{bits} @{name}(ptr %p,ptr %extra,i{bits} %x,i32 %index) {{\n'+'\n'.join(body)+f'\nret i{bits} %r\n}}']
    # These vector truncations are expanded after type legalization, giving
    # refinement a second opportunity at the operation-legalization stage.
    for n,wide,small in ((2,64,8),(4,64,8),(8,64,8),(8,64,16),(16,32,8),(16,32,16),(4,32,8),(8,16,8)):
        for op in ('lshr','ashr','udiv','urem','mul'):
            for narrow in ('trunc','bitcast'):
                name=f'legal_{len(defs)}'
                src,dst=f'<{n} x i{wide}>',f'<{n} x i{small}>'
                c='<'+', '.join(f'i{wide} {small if op in ("lshr","ashr") else 3}' for _ in range(n))+'>'
                body=[f'%v = load {src}, ptr %p, align 1',f'%w = {op} {src} %v, {c}',f'store volatile {src} %w, ptr %extra, align 1',f'%r = trunc {src} %w to {dst}',f'store {dst} %r, ptr %out, align 1','ret void']
                defs += [f'define void @{name}(ptr %p,ptr %out,ptr %extra) {{\n'+'\n'.join(body)+'\n}']
    return '\n'.join(defs)


@pytest.mark.parametrize('triple,cpu,features',[
    ('x86_64-unknown-linux-gnu','x86-64',''),
    ('i386-unknown-linux-gnu','pentium4',''),
    ('x86_64-unknown-linux-gnu','haswell',''),
    ('x86_64-unknown-linux-gnu','skylake-avx512','-avx512bw'),
])
def test_extraction_legalization_assembly(run_cli,triple,cpu,features):
    ir=legalization_module()
    result=run_cli('-mtriple='+triple,'-mcpu='+cpu,'-mattr='+features,'-O2','-fast-isel=false','-disable-cgp','-verify-machineinstrs','-o','-','-',stdin=ir,timeout=90)
    assert result.exit_code==0,result.stderr
    names=re.findall(r'define .*?@(\w+)\(',ir)
    for name in names:
        assert re.search(rf'^{name}:',result.stdout,re.MULTILINE),name
    assert re.search(r'\bret[lq]?\b',result.stdout),result.stdout


def scalar_bitcast_module():
    defs,cases=[],[]
    for small in (8,16,32,64):
        n=128//small
        st=f'<{n} x i{small}>'
        for dstbits in (8,16,32,64):
            dt=f'<{128//dstbits} x i{dstbits}>'
            for idx in range(128//dstbits):
                name=f'scalar_bits_{len(cases)}'
                body=[f'%xsmall = trunc i64 %x to i{small}' if small<64 else '%xsmall = add i64 %x, 0',f'%v = insertelement {st} zeroinitializer, i{small} %xsmall, i32 0',f'%bc = bitcast {st} %v to {dt}',f'%r = extractelement {dt} %bc, i32 {idx}']
                if dstbits<64:
                    body += [f'%result = zext i{dstbits} %r to i64']
                else:
                    body += ['%result = add i64 %r, 0']
                body += ['ret i64 %result']
                defs += [f'define i64 @{name}(i64 %x) {{\n'+'\n'.join(body)+'\n}']
                cases.append((name,small,dstbits,idx))
    return '\n'.join(defs),cases


@pytest.mark.parametrize('cpu',['x86-64','haswell'])
def test_scalar_bits_in_vector_lanes(run_cli,tmp_path,cpu):
    ir,cases=scalar_bitcast_module()
    lib=compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu='+cpu,'-verify-machineinstrs')
    for name,small,dstbits,idx in cases:
        fn=getattr(lib,name)
        fn.argtypes,fn.restype=[ctypes.c_uint64],ctypes.c_uint64
        for x in (0,0xfedcba9876543210):
            assert fn(x)==((x&((1<<small)-1))>>(idx*dstbits))&((1<<dstbits)-1),name


@pytest.mark.parametrize('volatile',[False,True])
def test_extract_index_memory_dependency(run_cli,tmp_path,volatile):
    ir=f'''
define i32 @index_after_vector_load(ptr %p,ptr %q) {{
 %v = load {'volatile ' if volatile else ''}<4 x i32>, ptr %p, align 1
 %idx = load volatile i32, ptr %q, align 1
 %i = and i32 %idx, 3
 %r = extractelement <4 x i32> %v, i32 %i
 ret i32 %r
}}
'''
    lib=compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-verify-machineinstrs')
    fn=lib.index_after_vector_load
    fn.argtypes,fn.restype=[ctypes.c_void_p]*2,ctypes.c_uint32
    values=(ctypes.c_uint32*4)(0x87654321,0x12345678,0xdeadbeef,0xabcdef01)
    for i in range(8):
        index=ctypes.c_uint32(i)
        assert fn(values,ctypes.byref(index))==values[i%4]


def concat_bitcast_module():
    defs,cases=[],[]
    for n,bits,small in ((4,32,8),(2,64,8),(4,64,16),(8,32,16),(16,8,8)):
        src,cat,dst=f'<{n} x i{bits}>',f'<{2*n} x i{bits}>',f'<{2*n*bits//small} x i{small}>'
        mask='<'+', '.join(f'i32 {j}' for j in range(2*n))+'>'
        for j in (0,n*bits//small,2*n*bits//small-1):
            name=f'cat_bits_{len(cases)}'
            body=[f'%a = load {src}, ptr %p, align 1',f'%b = load {src}, ptr %q, align 1',f'%c = shufflevector {src} %a, {src} %b, <{2*n} x i32> {mask}',f'%bc = bitcast {cat} %c to {dst}',f'%r = extractelement {dst} %bc, i32 {j}',f'%r64 = zext i{small} %r to i64','ret i64 %r64']
            defs += [f'define i64 @{name}(ptr %p,ptr %q) {{\n'+'\n'.join(body)+'\n}']
            cases.append((name,n,bits,small,j))
    return '\n'.join(defs),cases


@pytest.mark.parametrize('cpu',['x86-64','haswell'])
def test_concat_bitcast_extraction(run_cli,tmp_path,cpu):
    ir,cases=concat_bitcast_module()
    lib=compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu='+cpu,'-verify-machineinstrs')
    p,q=bytes(range(128)),bytes(range(128,256))
    for name,n,bits,small,j in cases:
        fn=getattr(lib,name)
        fn.argtypes,fn.restype=[ctypes.c_void_p]*2,ctypes.c_uint64
        data=p[:n*bits//8]+q[:n*bits//8]
        assert fn((ctypes.c_ubyte*128)(*p),(ctypes.c_ubyte*128)(*q))==int.from_bytes(data[j*small//8:(j+1)*small//8],'little'),name


def boundary_shift_module(force_vector_legalization=False):
    defs,cases=[],[]
    for wide in (16,32,64):
        n=128//wide
        src=f'<{n} x i{wide}>'
        for small in (8,16,32):
            if small>=wide:
                continue
            for first in (wide-1,wide-small+1,wide-small//2):
                for second in (1,small-1):
                    for root in (0,n-1):
                        name=f'boundary_{len(cases)}'
                        dst=f'<{128//small} x i{small}>'
                        body=[f'%v = load {src}, ptr %p, align 1',f'store volatile {src} %v, ptr %extra, align 1',f'%e = extractelement {src} %v, i32 {root}',f'%s1 = lshr i{wide} %e, {first}',f'%t = trunc i{wide} %s1 to i{small}',f'%s2 = lshr i{small} %t, {second}',f'%b0 = insertelement {dst} poison, i{small} %s2, i32 0',f'%b1 = insertelement {dst} %b0, i{small} %t, i32 1',f'store {dst} %b1, ptr %out, align 1','ret void']
                        if force_vector_legalization:
                            body = vector_legalization_trigger() + body
                        defs += [f'define void @{name}(ptr %p,ptr %out,ptr %extra) {{\n'+'\n'.join(body)+'\n}']
                        cases.append((name,wide,small,first,second,root))
    return '\n'.join(defs),cases


@pytest.mark.parametrize('cpu',['x86-64','haswell'])
@pytest.mark.parametrize('sorting',['true','false'])
@pytest.mark.parametrize('vector_legalization',[False,True])
def test_boundary_shift_extractions(run_cli,tmp_path,cpu,sorting,vector_legalization):
    ir,cases=boundary_shift_module(vector_legalization)
    lib=compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu='+cpu,'-verify-machineinstrs','-combiner-topological-sorting='+sorting)
    p=bytes((j*17+127)&255 for j in range(128))
    for name,wide,small,first,second,root in cases:
        fn=getattr(lib,name)
        fn.argtypes,fn.restype=[ctypes.c_void_p]*3,None
        pa,out,extra=(ctypes.c_ubyte*128)(*p),(ctypes.c_ubyte*32)(*([0xcc]*32)),(ctypes.c_ubyte*128)()
        fn(pa,out,extra)
        value=int.from_bytes(p[root*wide//8:(root+1)*wide//8],'little')
        truncated=(value>>first)&((1<<small)-1)
        assert bytes(out)[:2*small//8]==(truncated>>second).to_bytes(small//8,'little')+truncated.to_bytes(small//8,'little'),name
        assert bytes(out)[16:]==bytes([0xcc]*16),name


def delayed_index_module():
    defs,cases=[],[]
    decls=['declare i32 @llvm.umin.i32(i32,i32)','declare i32 @llvm.smax.i32(i32,i32)']
    for n,bits in ((16,8),(8,16),(4,32),(2,64),(32,8),(16,16),(8,32),(4,64),(16,1)):
        vt=f'<{n} x i{bits}>'
        for source in ('build','scalar','shuffle_build','load','shared_load','out_of_bounds'):
            for idxkind in ('umin','smax'):
                name=f'delayed_{len(defs)}'
                body=[f'%v = load {vt}, ptr %p, align 1', '%xsmall = trunc i64 %x to i'+str(bits) if bits<64 else '%xsmall = add i64 %x, 0']
                if idxkind=='umin':
                    body += ['%idx = call i32 @llvm.umin.i32(i32 %input_index,i32 0)']
                else:
                    body += ['%neg = or i32 %input_index, -2147483648','%idx = call i32 @llvm.smax.i32(i32 %neg,i32 0)']
                vec='%v'
                if source in ('build','scalar','shuffle_build'):
                    for j in range(n):
                        val='%xsmall' if j==0 or source=='build' else ('0' if source=='shuffle_build' else 'poison')
                        body += [f'%b{j} = insertelement {vt} '+('poison' if j==0 else f'%b{j-1}')+f', i{bits} {val}, i32 {j}']
                    vec=f'%b{n-1}'
                    if source=='shuffle_build':
                        mask='<'+', '.join(f'i32 {j if j%2==0 else n+j}' for j in range(n))+'>'
                        body += [f'%sh = shufflevector {vt} {vec}, {vt} %v, <{n} x i32> {mask}',f'store volatile {vt} %sh, ptr %extra, align 1']
                        vec='%sh'
                elif source=='shared_load':
                    body += [f'store volatile {vt} %v, ptr %extra, align 1']
                elif source=='out_of_bounds':
                    body += [f'%badidx = add i32 %idx, {n}',f'%bad = extractelement {vt} %v, i32 %badidx',f'%good = extractelement {vt} %v, i32 0',f'store volatile i{bits} %bad, ptr %extra, align 1']
                body += [f'%r = extractelement {vt} {vec}, i32 %idx']
                body += [f'%r64 = zext i{bits} %r to i64' if bits<64 else '%r64 = add i64 %r, 0','ret i64 %r64']
                defs += [f'define i64 @{name}(ptr %p,ptr %extra,i64 %x,i32 %input_index) {{\n'+'\n'.join(body)+'\n}']
                if source!='out_of_bounds':
                    cases.append((name,bits,source))
    return '\n'.join(decls+defs),cases


@pytest.mark.parametrize('cpu',['x86-64','haswell'])
@pytest.mark.parametrize('sorting',['true','false'])
def test_indices_become_constant_during_combining(run_cli,tmp_path,cpu,sorting):
    ir,cases=delayed_index_module()
    # Poison-producing functions are code-generation probes only. All executed
    # functions below extract the valid zeroth lane.
    lib=compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu='+cpu,'-verify-machineinstrs','-combiner-topological-sorting='+sorting)
    p=bytes((j*17+7)&255 for j in range(128))
    for name,bits,source in cases:
        fn=getattr(lib,name)
        fn.argtypes,fn.restype=[ctypes.c_void_p]*2+[ctypes.c_uint64,ctypes.c_uint32],ctypes.c_uint64
        for index in (0,0xffffffff,0x87654321):
            x=0xfedcba9876543210
            value=x if source in ('build','scalar','shuffle_build') else int.from_bytes(p[:max(1,bits//8)],'little')
            assert fn((ctypes.c_ubyte*128)(*p),(ctypes.c_ubyte*128)(),x,index)==value&((1<<bits)-1),name


def mixed_width_insert_module():
    defs,cases=[],[]
    for bits in (1,8,16,32):
        for n in (2,4,8,16,32,64):
            for wide in (32,64):
                if wide<=bits:
                    continue
                vt=f'<{n} x i{bits}>'
                for base in ('poison','zero','load'):
                    for index in (0,'dynamic'):
                        name=f'mixed_insert_{len(cases)}'
                        body=[f'%input = load {vt}, ptr %p, align 1',f'%small = trunc i{wide} %x to i{bits}']
                        vec={'poison':'poison','zero':'zeroinitializer','load':'%input'}[base]
                        idx='%idx' if index=='dynamic' else '0'
                        body += [f'%v = insertelement {vt} {vec}, i{bits} %small, i32 0',f'store volatile {vt} %v, ptr %extra, align 1',f'%r = extractelement {vt} %v, i32 {idx}',f'%r64 = zext i{bits} %r to i64','ret i64 %r64']
                        defs += [f'define i64 @{name}(ptr %p,ptr %extra,i{wide} %x,i32 %idx) {{\n'+'\n'.join(body)+'\n}']
                        cases.append((name,bits,wide))
    return '\n'.join(defs),cases


@pytest.mark.parametrize('cpu',['x86-64','haswell'])
def test_mixed_scalar_vector_widths(run_cli,tmp_path,cpu):
    ir,cases=mixed_width_insert_module()
    lib=compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu='+cpu,'-verify-machineinstrs')
    for name,bits,wide in cases:
        fn=getattr(lib,name)
        fn.argtypes,fn.restype=[ctypes.c_void_p]*2+[{32:ctypes.c_uint32,64:ctypes.c_uint64}[wide],ctypes.c_uint32],ctypes.c_uint64
        x=0xfedcba9876543210&((1<<wide)-1)
        assert fn((ctypes.c_ubyte*256)(),(ctypes.c_ubyte*256)(),x,0)==x&((1<<bits)-1),name


def vector_legalization_trigger():
    # UDIV on a legal vector type forces vector operation legalization without
    # requiring any earlier type legalization in this function.
    return ['%divide_input = load <2 x i64>, ptr %p, align 1',
            '%divide = udiv <2 x i64> %divide_input, <i64 3,i64 3>',
            '%divide_out = getelementptr i8,ptr %extra,i64 64',
            'store volatile <2 x i64> %divide,ptr %divide_out,align 1']


def shift_amount_extract_module():
    defs=[]
    for bits,n in ((8,16),(16,8),(32,4),(64,2)):
        vt=f'<{n} x i{bits}>'
        body=vector_legalization_trigger()+[f'%v = load {vt},ptr %p,align 1',f'store volatile {vt} %v,ptr %extra,align 1',f'%amt = extractelement {vt} %v,i32 0']
        if bits<64:
            body += [f'%amt64 = zext i{bits} %amt to i64']
            amount='%amt64'
        else:
            amount='%amt'
        body += [f'%r = lshr i64 %x,{amount}','ret i64 %r']
        defs += [f'define i64 @extract_as_shift_{bits}(ptr %p,ptr %extra,i64 %x) {{\n'+'\n'.join(body)+'\n}']
    return '\n'.join(defs)


@pytest.mark.parametrize('sorting',['true','false'])
def test_extracted_lane_used_as_shift_amount(run_cli,tmp_path,sorting):
    ir=shift_amount_extract_module()
    lib=compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-verify-machineinstrs','-combiner-topological-sorting='+sorting)
    for bits in (8,16,32,64):
        fn=getattr(lib,f'extract_as_shift_{bits}')
        fn.argtypes,fn.restype=[ctypes.c_void_p]*2+[ctypes.c_uint64],ctypes.c_uint64
        for shift in (0,1,7,31,63):
            p=(ctypes.c_ubyte*128)()
            raw=shift.to_bytes(bits//8,'little')
            p[:len(raw)]=raw
            x=0xfedcba9876543210
            assert fn(p,(ctypes.c_ubyte*128)(),x)==x>>shift


def selected_build_module():
    defs=[]
    for bits,n in ((8,16),(16,8),(32,4),(64,2),(8,32),(16,16),(32,8),(64,4)):
        vt=f'<{n} x i{bits}>'
        for choose in ('argument','constant_later'):
            for base in ('poison','zero'):
                name=f'select_build_{len(defs)}'
                body=vector_legalization_trigger()+[f'%small = trunc i64 %x to i{bits}' if bits<64 else '%small = add i64 %x,0']
                for j in range(n):
                    for letter in ('a','b'):
                        value='%small' if letter=='a' else '0'
                        body += [f'%{letter}{j} = insertelement {vt} '+(('poison' if base=='poison' else 'zeroinitializer') if j==0 else f'%{letter}{j-1}')+f',i{bits} {value},i32 {j}']
                cond='%condition'
                if choose=='constant_later':
                    body += ['%min = call i32 @llvm.umin.i32(i32 %index,i32 0)','%constant_cond = icmp eq i32 %min,0']
                    cond='%constant_cond'
                body += [f'%vec = select i1 {cond},{vt} %a{n-1},{vt} %b{n-1}',f'store volatile {vt} %vec,ptr %out,align 1',f'%r = extractelement {vt} %vec,i32 0',f'%r64 = zext i{bits} %r to i64' if bits<64 else '%r64 = add i64 %r,0','ret i64 %r64']
                defs += [f'define i64 @{name}(ptr %p,ptr %extra,ptr %out,i64 %x,i32 %index,i1 %condition) {{\n'+'\n'.join(body)+'\n}']
    return 'declare i32 @llvm.umin.i32(i32,i32)\n'+'\n'.join(defs)


@pytest.mark.parametrize('sorting',['true','false'])
def test_select_of_scalar_built_vectors(run_cli,tmp_path,sorting):
    ir=selected_build_module()
    lib=compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-verify-machineinstrs','-combiner-topological-sorting='+sorting)
    cases=re.findall(r'define i64 @(\w+)\(',ir)
    for j,name in enumerate(cases):
        bits=(8,16,32,64,8,16,32,64)[j//4]
        forced=(j%4)//2==1
        fn=getattr(lib,name)
        fn.argtypes,fn.restype=[ctypes.c_void_p]*3+[ctypes.c_uint64,ctypes.c_uint32,ctypes.c_bool],ctypes.c_uint64
        for condition in (False,True):
            x=0xfedcba9876543210
            assert fn((ctypes.c_ubyte*128)(),(ctypes.c_ubyte*128)(),(ctypes.c_ubyte*128)(),x,77,condition)==(x&((1<<bits)-1) if forced or condition else 0),name


def frozen_poison_lane_module():
    defs=[]
    for n,bits,fp in ((4,32,'float'),(2,64,'double'),(8,32,'float'),(4,64,'double')):
        src,dst=f'<{n} x {fp}>',f'<{n} x i{bits}>'
        name=f'frozen_poison_lane_{bits}_{n}'
        mask='<'+', '.join('i32 poison' if j==0 else f'i32 {n+j}' for j in range(n))+'>'
        body=vector_legalization_trigger()+[f'%a = load {src},ptr %p,align 1',f'%b = load {src},ptr %q,align 1',f'%s = shufflevector {src} %a,{src} %b,<{n} x i32> {mask}',f'%f = freeze {src} %s',f'%bc = bitcast {src} %f to {dst}',f'%r = extractelement {dst} %bc,i32 0',f'store volatile i{bits} %r,ptr %out,align 1',f'ret i{bits} %r']
        defs += [f'define i{bits} @{name}(ptr %p,ptr %q,ptr %extra,ptr %out) {{\n'+'\n'.join(body)+'\n}']
    return '\n'.join(defs)


def test_frozen_poison_lane_is_consistent(run_cli,tmp_path):
    ir=frozen_poison_lane_module()
    lib=compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-verify-machineinstrs')
    for n,bits in ((4,32),(2,64),(8,32),(4,64)):
        fn=getattr(lib,f'frozen_poison_lane_{bits}_{n}')
        fn.argtypes,fn.restype=[ctypes.c_void_p]*4,{32:ctypes.c_uint32,64:ctypes.c_uint64}[bits]
        p,q,extra,out=(ctypes.c_ubyte*128)(),(ctypes.c_ubyte*128)(),(ctypes.c_ubyte*128)(),(ctypes.c_ubyte*16)(*([0xcc]*16))
        result=fn(p,q,extra,out)
        assert int.from_bytes(bytes(out)[:bits//8],'little')==result
        assert bytes(out)[bits//8:]==bytes([0xcc]*(16-bits//8))


def frozen_concat_module():
    defs,cases=[],[]
    for n,bits,small in ((4,32,8),(2,64,8),(4,64,16),(8,32,16),(16,8,8)):
        src,cat,dst=f'<{n} x i{bits}>',f'<{2*n} x i{bits}>',f'<{2*n*bits//small} x i{small}>'
        mask='<'+', '.join(f'i32 {j}' for j in range(2*n))+'>'
        for j in (0,n*bits//small-1):
            name=f'frozen_cat_{len(cases)}'
            body=vector_legalization_trigger()+[f'%a = load {src},ptr %p,align 1',f'%c = shufflevector {src} %a,{src} poison,<{2*n} x i32> {mask}',f'%f = freeze {cat} %c',f'%bc = bitcast {cat} %f to {dst}',f'%r = extractelement {dst} %bc,i32 {j}',f'%r64 = zext i{small} %r to i64','ret i64 %r64']
            defs += [f'define i64 @{name}(ptr %p,ptr %extra) {{\n'+'\n'.join(body)+'\n}']
            cases.append((name,small,j))
    return '\n'.join(defs),cases


@pytest.mark.parametrize('cpu',['x86-64','haswell'])
def test_frozen_concat_bitcast(run_cli,tmp_path,cpu):
    ir,cases=frozen_concat_module()
    lib=compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu='+cpu,'-verify-machineinstrs')
    p=bytes((j*13+7)&255 for j in range(128))
    for name,small,j in cases:
        fn=getattr(lib,name)
        fn.argtypes,fn.restype=[ctypes.c_void_p]*2,ctypes.c_uint64
        assert fn((ctypes.c_ubyte*128)(*p),(ctypes.c_ubyte*128)())==int.from_bytes(p[j*small//8:(j+1)*small//8],'little'),name


def shared_concat_module():
    defs,cases=[],[]
    for n,bits,small in ((4,32,8),(2,64,8),(4,64,16),(8,32,16),(16,8,8)):
        src,cat,dst=f'<{n} x i{bits}>',f'<{2*n} x i{bits}>',f'<{2*n*bits//small} x i{small}>'
        mask='<'+', '.join(f'i32 {j}' for j in range(2*n))+'>'
        for j in (0,n*bits//small,2*n*bits//small-1):
            name=f'shared_cat_{len(cases)}'
            body=vector_legalization_trigger()+[f'%a = load {src},ptr %p,align 1',f'%b = load {src},ptr %q,align 1',f'%cat = shufflevector {src} %a,{src} %b,<{2*n} x i32> {mask}',f'store volatile {cat} %cat,ptr %out,align 1',f'%bc = bitcast {cat} %cat to {dst}',f'%r = extractelement {dst} %bc,i32 {j}',f'%r64 = zext i{small} %r to i64','ret i64 %r64']
            defs += [f'define i64 @{name}(ptr %p,ptr %q,ptr %extra,ptr %out) {{\n'+'\n'.join(body)+'\n}']
            cases.append((name,n,bits,small,j))
    return '\n'.join(defs),cases


@pytest.mark.parametrize('cpu',['x86-64','haswell'])
def test_shared_concat_bitcast(run_cli,tmp_path,cpu):
    ir,cases=shared_concat_module()
    lib=compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu='+cpu,'-verify-machineinstrs')
    p,q=bytes(range(128)),bytes(range(128,256))
    for name,n,bits,small,j in cases:
        fn=getattr(lib,name)
        fn.argtypes,fn.restype=[ctypes.c_void_p]*4,ctypes.c_uint64
        out=(ctypes.c_ubyte*128)(*([0xcc]*128))
        data=p[:n*bits//8]+q[:n*bits//8]
        assert fn((ctypes.c_ubyte*128)(*p),(ctypes.c_ubyte*128)(*q),(ctypes.c_ubyte*128)(),out)==int.from_bytes(data[j*small//8:(j+1)*small//8],'little'),name
        assert bytes(out)==data+bytes([0xcc]*(128-len(data))),name


@pytest.mark.parametrize('triple,cpu',[('x86_64-unknown-linux-gnu','haswell'),('i386-unknown-linux-gnu','pentium4')])
def test_extractions_without_codegen_optimization(run_cli,triple,cpu):
    ir='\n'.join((legalization_module(),refinement_module(True)[0],delayed_index_module()[0],late_shuffle_module()[0],mixed_width_insert_module()[0],shift_amount_extract_module(),shared_concat_module()[0]))
    result=run_cli('-mtriple='+triple,'-mcpu='+cpu,'-O0','-fast-isel=false','-disable-cgp','-verify-machineinstrs','-o','-','-',stdin=ir,timeout=90)
    assert result.exit_code==0,result.stderr
    for name in re.findall(r'define .*?@(\w+)\(',ir):
        assert re.search(rf'^{name}:',result.stdout,re.MULTILINE),name
    assert re.search(r'\bret[lq]?\b',result.stdout),result.stdout


def half_concat_module():
    defs,cases=[],[]
    for n in (8,16):
        for shared in (False,True):
            for small in (8,16):
                for index in (0,n*16//small,2*n*16//small-1):
                    name=f'half_cat_{len(cases)}'
                    src,cat,dst=f'<{n} x half>',f'<{2*n} x half>',f'<{2*n*16//small} x i{small}>'
                    mask='<'+', '.join(f'i32 {j}' for j in range(2*n))+'>'
                    body=vector_legalization_trigger()+[f'%a = load {src},ptr %p,align 1',f'%b = load {src},ptr %q,align 1',f'%c = shufflevector {src} %a,{src} %b,<{2*n} x i32> {mask}']
                    if shared:
                        body += [f'store volatile {cat} %c,ptr %out,align 1']
                    body += [f'%bc = bitcast {cat} %c to {dst}',f'%r = extractelement {dst} %bc,i32 {index}',f'%r64 = zext i{small} %r to i64','ret i64 %r64']
                    defs += [f'define i64 @{name}(ptr %p,ptr %q,ptr %extra,ptr %out) {{\n'+'\n'.join(body)+'\n}']
                    cases.append((name,n,small,index,shared))
    return '\n'.join(defs),cases


@pytest.mark.parametrize('cpu',['x86-64','haswell'])
def test_half_concat_integer_bitcast(run_cli,tmp_path,cpu):
    ir,cases=half_concat_module()
    lib=compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu='+cpu,'-verify-machineinstrs')
    p,q=bytes(range(128)),bytes(range(128,256))
    for name,n,small,index,shared in cases:
        fn=getattr(lib,name)
        fn.argtypes,fn.restype=[ctypes.c_void_p]*4,ctypes.c_uint64
        out=(ctypes.c_ubyte*128)(*([0xcc]*128))
        data=p[:n*2]+q[:n*2]
        assert fn((ctypes.c_ubyte*128)(*p),(ctypes.c_ubyte*128)(*q),(ctypes.c_ubyte*128)(),out)==int.from_bytes(data[index*small//8:(index+1)*small//8],'little'),name
        assert bytes(out)==(data+bytes([0xcc]*(128-len(data))) if shared else bytes([0xcc]*128)),name

# ---- targeted: DAGCombiner__anonymous_namespace_DAGCombiner_SimplifySelectCC_llvm_SDLoc_const_llvm_SDValue_llvm_SDValue_llvm_SDValue_llvm_SDValue_llvm_ISD_CondCode_bool_and9 ----
# User-facing llc regression cases for select and integer DAG combines.
def scalar_cases():
    decls, definitions, cases = set(), [], []
    def add(bits, body, oracle, attrs=""):
        name = f"dag_case_{len(cases)}"
        t = f"i{bits}"
        definitions.append(f"define {t} @{name}({t} %a, {t} %b, {t} %c) {attrs} {{\n{body}\nret {t} %r\n}}")
        cases.append((name, bits, oracle))
    for bits in (8, 16, 32, 64):
        t = f"i{bits}"
        for mask in (1, 8, 15, 1 << (bits-1)):
            add(bits, f"%m = and {t} %a, {mask}\n%p = icmp eq {t} %m, 0\n%r = select i1 %p, {t} 0, {t} %b", lambda a,b,c,m=mask: b if a&m else 0)
        add(bits, f"%m = and {t} %a, %c\n%p = icmp eq {t} %m, 0\n%r = select i1 %p, {t} 0, {t} %b", lambda a,b,c: b if a&c else 0)
        add(bits, f"%p = icmp sgt {t} %a, 0\n%r = select i1 %p, {t} %a, {t} 0", lambda a,b,c,bits=bits:a if signed(a,bits)>0 else 0)
        for pred, rhs in (("slt",0), ("sgt",-1), ("sgt",0), ("sgt",7), ("eq",0), ("ult",31)):
            for yes,no in ((8,0),(0,8),(1,0),(7,-8),(1,-1)):
                add(bits, f"%p = icmp {pred} {t} %a, {rhs}\n%r = select i1 %p, {t} {yes}, {t} {no}", lambda a,b,c,p=pred,rhs=rhs,y=yes,n=no,bits=bits:y if compare(a,rhs,p,bits) else n)
            add(bits, f"%p = icmp {pred} {t} %a, {rhs}\n%r = select i1 %p, {t} %b, {t} 0", lambda a,b,c,p=pred,rhs=rhs,bits=bits:b if compare(a,rhs,p,bits) else 0)
        add(bits, f"%p = icmp eq {t} %a, 0\n%r = select i1 %p, {t} {bits}, {t} %b", lambda a,b,c,bits=bits: bits if a==0 else b)
        for op in ("cttz", "ctlz"):
            decls.add(f"declare {t} @llvm.{op}.i{bits}({t}, i1 immarg)")
            add(bits, f"%count = call {t} @llvm.{op}.i{bits}({t} %b, i1 false)\n%p = icmp eq {t} %a, 0\n%r = select i1 %p, {t} {bits}, {t} %count", lambda a,b,c,op=op,bits=bits: bits if a==0 or b==0 else ((b&-b).bit_length()-1 if op=="cttz" else bits-b.bit_length()))
            for poison in (False, True):
                for pred in ("eq", "ne"):
                    y,n = (str(bits),"%count") if pred == "eq" else ("%count",str(bits))
                    add(bits, f"%count = call {t} @llvm.{op}.i{bits}({t} %a, i1 {str(poison).lower()})\n%p = icmp {pred} {t} %a, 0\n%r = select i1 %p, {t} {y}, {t} {n}", lambda a,b,c,op=op,bits=bits: bits if a == 0 else ((a&-a).bit_length()-1 if op=="cttz" else bits-a.bit_length()))
        for op in ("sdiv", "srem"):
            for k in (2, 8, -8):
                for attrs in ("", "minsize"):
                    def oracle(a,b,c,bits=bits,k=k,op=op):
                        x = signed(a,bits)
                        q = (abs(x)//abs(k))*(-1 if (x<0)!=(k<0) else 1)
                        return q if op=="sdiv" else x-q*k
                    add(bits, f"%r = {op} {t} %a, {k}", oracle, attrs)
        for op in ("add", "sub", "mul", "xor", "shl", "lshr"):
            a,b = "%a","%b"
            if op in ("shl", "lshr"):
                prefix = f"%bs = and {t} %b, {bits-1}\n%cs = and {t} %c, {bits-1}\n"
                b,c = "%bs","%cs"
                oracle = lambda a,b,c,bits=bits,op=op: (a << (b&(bits-1)) if op=="shl" else a >> (b&(bits-1))) if a&1 else (a << (c&(bits-1)) if op=="shl" else a >> (c&(bits-1)))
            else:
                prefix,c = "","%c"
                def oracle(a,b,c,op=op):
                    r = b if a&1 else c
                    return {"add": lambda:a+r,"sub":lambda:a-r,"mul":lambda:a*r,"xor":lambda:a^r}[op]()
            add(bits, prefix+f"%p0 = and {t} %a, 1\n%p = icmp ne {t} %p0, 0\n%x = {op} {t} %a, {b}\n%y = {op} {t} %a, {c}\n%r = select i1 %p, {t} %x, {t} %y", oracle)
        for shifts in ((1,3), (2,4), (1,bits-1)):
            s0,s1 = shifts
            add(bits, f"%x = lshr {t} %a, {s0}\n%y = lshr {t} %a, {s1}\n%z = or {t} %x, %y\n%v = or {t} %z, %a\n%m = and {t} %v, 3\n%p = icmp eq {t} %m, 0\n%r = zext i1 %p to {t}", lambda a,b,c,s0=s0,s1=s1:int(((a>>s0)|(a>>s1)|a)&3==0))
        for pred in ("sgt","ult"):
            add(bits, f"%p = icmp {pred} {t} %a, %b\n%x = sub {t} %a, %b\n%y = sub {t} %b, %a\n%r = select i1 %p, {t} %x, {t} %y", lambda a,b,c,p=pred,bits=bits:(a-b) if compare(a,b,p,bits) else (b-a))
    return "\n".join(sorted(decls)+definitions), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp"), ("-O2", "-disable-cgp", "-mcpu=haswell")])
def test_scalar_selects_counts_and_remainders(run_cli, tmp_path, options):
    ir, cases = scalar_cases()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    for name,bits,oracle in cases:
        fn = getattr(lib,name)
        ty = getattr(ctypes,f"c_uint{bits}")
        fn.argtypes, fn.restype = [ty]*3, ty
        mask = (1<<bits)-1
        for a,b,c in ((0,5,7),(1,0,3),(8,19,3),(127,255,7),(128,129,2),(-1,31,9),(-(1<<(bits-1)),17,2)):
            aa,bb,cc = a&mask,b&mask,c&mask
            assert fn(aa,bb,cc) == oracle(aa,bb,cc)&mask, (name,a,b,c)


FP_IR = """
declare float @llvm.fabs.f32(float)
define float @fp_true_immediate(i32 %a) {
  %p = icmp eq i32 %a, 7
  %r = select i1 %p, float 0.0, float 3.25
  ret float %r
}
define float @fp_false_immediate(i32 %a) {
  %p = icmp eq i32 %a, 7
  %r = select i1 %p, float 3.25, float 0.0
  ret float %r
}
define float @fp_pool(i32 %a) {
  %p = icmp eq i32 %a, 7
  %r = select i1 %p, float 3.25, float 9.5
  ret float %r
}
define i32 @neg_bitcast(i32 %a) {
  %f = bitcast i32 %a to float
  %g = fneg float %f
  %r = bitcast float %g to i32
  ret i32 %r
}
define i32 @abs_bitcast(i32 %a) {
  %f = bitcast i32 %a to float
  %g = call float @llvm.fabs.f32(float %f)
  %r = bitcast float %g to i32
  ret i32 %r
}
define float @neg_plain(float %a) {
  %r = fneg float %a
  ret float %r
}
"""


def test_float_constants_and_bitcast_signs(run_cli, tmp_path):
    lib = compile_library(run_cli,tmp_path,FP_IR,"-O2","-disable-cgp")
    for name,y,n in (("fp_true_immediate",0.0,3.25),("fp_false_immediate",3.25,0.0),("fp_pool",3.25,9.5)):
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_int32],ctypes.c_float
        for a in (0,7,-1):
            assert fn(a) == (y if a==7 else n), (name,a)
    for name,oracle in (("neg_bitcast",lambda x:x^0x80000000),("abs_bitcast",lambda x:x&0x7fffffff)):
        fn=getattr(lib,name)
        fn.argtypes,fn.restype=[ctypes.c_uint32],ctypes.c_uint32
        for a in (0,0x80000000,0x3f800000,0xbf800000,0x7f800000,0xff800000,0x7fc01234):
            assert fn(a) == oracle(a), (name,a)
    fn=lib.neg_plain
    fn.argtypes,fn.restype=[ctypes.c_float],ctypes.c_float
    for x in (0.0,1.5,-4.0):
        assert struct.pack('f',fn(x)) == struct.pack('f',-x)


def test_x87_immediate_selections(run_cli):
    ir = """
    define double @x87_one(i32 %a) {
      %p = icmp eq i32 %a, 7
      %r = select i1 %p, double 1.0, double 3.25
      ret double %r
    }
    define float @x87_minusone(i32 %a) {
      %p = icmp eq i32 %a, 7
      %r = select i1 %p, float -1.0, float 9.5
      ret float %r
    }
    """
    result = run_cli("-mtriple=i386-unknown-linux-gnu", "-mattr=-sse,-sse2,+x87", "-O2", "-fast-isel=false", "-disable-cgp", "-o", "-", stdin=ir)
    assert result.exit_code == 0, result.stderr
    assert "fld1" in result.stdout
    assert "x87_one:" in result.stdout and "x87_minusone:" in result.stdout


def vector_cases():
    definitions,cases=[],[]
    for bits,n in ((8,16),(16,8),(32,4),(64,2),(32,8),(32,16)):
        t,bt=f"<{n} x i{bits}>",f"<{n} x i1>"
        c=lambda x: "<"+", ".join(f"i{bits} {x}" for _ in range(n))+">"
        for ext in ("zext","sext"):
            name=f"vector_cmp_{bits}_{n}_{ext}"
            definitions.append(f"define void @{name}(ptr %pa, ptr %pb, ptr %out) {{\n%a=load {t}, ptr %pa, align 1\n%b=load {t}, ptr %pb, align 1\n%m=and {t} %a, %b\n%p=icmp eq {t} %m, zeroinitializer\n%r={ext} {bt} %p to {t}\nstore {t} %r, ptr %out, align 1\nret void\n}}")
            cases.append((name,bits,n,lambda a,b,ext=ext:int(a&b==0)*(-1 if ext=="sext" else 1)))
        for yes,no in ((8,0),(0,8),(1,0),(7,-8),(1,-1)):
            name=f"vector_select_{len(cases)}"
            definitions.append(f"define void @{name}(ptr %pa, ptr %pb, ptr %out) {{\n%a=load {t}, ptr %pa, align 1\n%p=icmp sgt {t} %a, {c(-1)}\n%r=select {bt} %p, {t} {c(yes)}, {t} {c(no)}\nstore {t} %r, ptr %out, align 1\nret void\n}}")
            cases.append((name,bits,n,lambda a,b,bits=bits,y=yes,z=no:y if signed(a,bits)>=0 else z))
    return "\n".join(definitions),cases


@pytest.mark.parametrize("options",[("-O2","-disable-cgp"),("-O0",)])
def test_vector_compare_and_select_legality(run_cli,tmp_path,options):
    ir,cases=vector_cases()
    lib=compile_library(run_cli,tmp_path,ir,*options)
    buf=ctypes.c_ubyte*128
    for name,bits,n,oracle in cases:
        fn=getattr(lib,name)
        fn.argtypes,fn.restype=[ctypes.c_void_p]*3,None
        for seed in (0,1,127,128,255):
            aa=[(seed+j*37)&((1<<bits)-1) for j in range(n)]
            bb=[(seed+j*19)&((1<<bits)-1) for j in range(n)]
            def pack(xs):
                return b"".join((x&((1<<bits)-1)).to_bytes(bits//8,"little") for x in xs)
            p,q,out=buf(*pack(aa)),buf(*pack(bb)),buf(*([0xcd]*128))
            fn(p,q,out)
            expected=pack([oracle(a,b) for a,b in zip(aa,bb)])
            assert bytes(out)==expected+bytes([0xcd])*(128-len(expected)),(name,seed)


@pytest.mark.parametrize("op",["cttz","ctlz"])
@pytest.mark.parametrize("cpu",["x86-64","haswell"])
@pytest.mark.parametrize("first_combine",[24,32])
def test_bit_counts_after_vector_legalization(run_cli,tmp_path,op,cpu,first_combine):
    ir=f"""
    declare i32 @llvm.{op}.i32(i32,i1 immarg)
    define i32 @late_vector_count(i32 %x, ptr %in, ptr %out) {{
      %v=load <4 x i32>,ptr %in,align 1
      %d=udiv <4 x i32> %v,<i32 3,i32 3,i32 3,i32 3>
      store <4 x i32> %d,ptr %out,align 1
      %c=call i32 @llvm.{op}.i32(i32 %x,i1 true)
      %p=icmp eq i32 %x,0
      %r=select i1 %p,i32 32,i32 %c
      ret i32 %r
    }}
    """
    lib=compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp","-mcpu="+cpu,f"-debug-counter=dagcombine={first_combine}-10000")
    fn=lib.late_vector_count
    fn.argtypes,fn.restype=[ctypes.c_uint32,ctypes.c_void_p,ctypes.c_void_p],ctypes.c_uint32
    vec=ctypes.c_uint32*4
    data=vec(0,7,12345,0xffffffff)
    for x in (0,1,256,0x80000000,0xffffffff):
        out=vec()
        expected=32 if x==0 else ((x&-x).bit_length()-1 if op=="cttz" else 32-x.bit_length())
        assert fn(x,data,out)==expected,(op,cpu,first_combine,x)
        assert list(out)==[v//3 for v in data]


def test_vector_merged_bit_fields(run_cli,tmp_path):
    ir="""
    define void @vector_fields(ptr %in,ptr %out) {
      %v=load <4 x i32>,ptr %in,align 1
      %s0=lshr <4 x i32> %v,<i32 3,i32 3,i32 3,i32 3>
      %s1=lshr <4 x i32> %v,<i32 5,i32 5,i32 5,i32 5>
      %o=or <4 x i32> %s0,%s1
      %m=and <4 x i32> %o,<i32 7,i32 7,i32 7,i32 7>
      %p=icmp eq <4 x i32> %m,zeroinitializer
      %r=zext <4 x i1> %p to <4 x i32>
      store <4 x i32> %r,ptr %out,align 1
      ret void
    }
    """
    lib=compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp")
    vec=ctypes.c_uint32*4
    fn=lib.vector_fields
    fn.argtypes,fn.restype=[ctypes.c_void_p]*2,None
    for xs in ((0,1,8,32),(127,128,0xffffffff,0x80000000)):
        data,out=vec(*xs),vec()
        fn(data,out)
        assert list(out)==[int(((x>>3)|(x>>5))&7==0) for x in xs]


def test_select_different_overflow_results(run_cli,tmp_path):
    first_combine = 0
    ir="""
    declare {i8,i1} @llvm.uadd.with.overflow.i8(i8,i8)
    define void @overflow_select(i8 %a,i8 %b,i8 %c,ptr %out) {
      %sum=call {i8,i1} @llvm.uadd.with.overflow.i8(i8 %a,i8 %b)
      %value=extractvalue {i8,i1} %sum,0
      %low=trunc i8 %value to i1
      %flag=extractvalue {i8,i1} %sum,1
      %p=icmp eq i8 %c,7
      %r=select i1 %p,i1 %low,i1 %flag
      store i1 %r,ptr %out,align 1
      ret void
    }
    """
    lib=compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp",f"-debug-counter=dagcombine={first_combine}-10000")
    fn=lib.overflow_select
    fn.argtypes,fn.restype=[ctypes.c_uint8]*3+[ctypes.c_void_p],None
    for a,b in ((0,0),(1,2),(127,128),(255,1),(255,255)):
        for c in (0,7):
            out=ctypes.c_uint8(0xcd)
            fn(a,b,c,ctypes.byref(out))
            assert out.value&1==((a+b)&1 if c==7 else int(a+b>255)),(first_combine,a,b,c)


def test_signed_float_conversion_clamp(run_cli,tmp_path):
    ir="""
    define i32 @signed_clamp(double %x) {
      %a=fptosi double %x to i32
      %p=icmp slt i32 %a,127
      %lo=select i1 %p,i32 %a,i32 127
      %q=icmp sgt i32 %lo,-128
      %r=select i1 %q,i32 %lo,i32 -128
      ret i32 %r
    }
    """
    lib=compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp")
    fn=lib.signed_clamp
    fn.argtypes,fn.restype=[ctypes.c_double],ctypes.c_int32
    for x in (-1024.5,-128.5,-127.5,-0.5,0.5,126.5,127.5,1024.5):
        assert fn(x)==max(-128,min(127,int(x)))


@pytest.mark.parametrize("bits",[16,32,64])
def test_select_scalar_and_single_lane_shifts(run_cli,tmp_path,bits):
    first_combine = 0
    t,vt=f"i{bits}",f"<1 x i{bits}>"
    ir=f"""
    define {t} @mixed_shifts({t} %x,{t} %count,i32 %c) {{
      %v=bitcast {t} %x to {vt}
      %left=shl {vt} %v,<i{bits} 3>
      %a=bitcast {vt} %left to {t}
      %amount=and {t} %count,{bits-1}
      %b=shl {t} %x,%amount
      %p=icmp eq i32 %c,7
      %r=select i1 %p,{t} %a,{t} %b
      ret {t} %r
    }}
    """
    lib=compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp",f"-debug-counter=dagcombine={first_combine}-10000")
    fn=lib.mixed_shifts
    ty=getattr(ctypes,f"c_uint{bits}")
    fn.argtypes,fn.restype=[ty,ty,ctypes.c_int32],ty
    for x in (0,1,255,(1<<bits)-1):
        for count in (0,1,3,bits-1):
            for c in (0,7):
                assert fn(x,count,c)==(x<<(3 if c==7 else count))&((1<<bits)-1),(bits,first_combine,x,count,c)

# ---- targeted: DAGCombiner__getPostIndexedLoadStoreOp_llvm_SDNode_bool_bool_llvm_SDValue_llvm_SDValue_llvm_SDValue_llvm_ISD_MemIndexedMode_llvm_SelectionDAG_llvm_TargetLowering_const_and3 ----
# Post-indexing candidates through llc's public IR input interface.
def scalar_ir(offset):
    return f"""
define ptr @load_update(ptr %base, ptr %out) {{
  %value = load volatile i64, ptr %base, align 8
  %updated = getelementptr i8, ptr %base, i64 {offset}
  store i64 %value, ptr %out, align 8
  ret ptr %updated
}}
define ptr @store_update(ptr %base, i64 %value) {{
  store volatile i64 %value, ptr %base, align 8
  %updated = getelementptr i8, ptr %base, i64 {offset}
  ret ptr %updated
}}
define ptr @dynamic_load_update(ptr %base, i64 %offset, ptr %out) {{
  %value = load volatile i64, ptr %base, align 8
  %updated = getelementptr i8, ptr %base, i64 %offset
  store i64 %value, ptr %out, align 8
  ret ptr %updated
}}
define i64 @load_only(ptr %base) {{
  %value = load volatile i64, ptr %base, align 8
  ret i64 %value
}}
define void @store_only(ptr %base, i64 %value) {{
  store volatile i64 %value, ptr %base, align 8
  ret void
}}
"""


@pytest.mark.parametrize("offset", [8, -8], ids=["increment", "decrement"])
@pytest.mark.parametrize("options", [(), ("-force-legal-indexing",)],
                         ids=["default", "force-globalisel-indexing"])
def test_scalar_postindex_candidates(run_cli, tmp_path, offset, options):
    lib = compile_library(run_cli, tmp_path, scalar_ir(offset), "-O2",
                          "-disable-cgp", "-verify-machineinstrs", *options)
    memory = (ctypes.c_uint64 * 9)(*[0x1234567800000000 + i for i in range(9)])
    original = list(memory)
    base = ctypes.addressof(memory) + 4 * 8
    out = ctypes.c_uint64()

    load = lib.load_update
    load.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    load.restype = ctypes.c_void_p
    assert load(base, ctypes.byref(out)) == base + offset
    assert out.value == original[4]
    assert list(memory) == original

    store = lib.store_update
    store.argtypes = [ctypes.c_void_p, ctypes.c_uint64]
    store.restype = ctypes.c_void_p
    replacement = 0xFEDCBA9876543210
    assert store(base, replacement) == base + offset
    expected = original.copy()
    expected[4] = replacement
    assert list(memory) == expected

    dynamic = lib.dynamic_load_update
    dynamic.argtypes = [ctypes.c_void_p, ctypes.c_int64, ctypes.c_void_p]
    dynamic.restype = ctypes.c_void_p
    for delta in (-16, 0, 16):
        assert dynamic(base, delta, ctypes.byref(out)) == base + delta
        assert out.value == replacement
        assert list(memory) == expected

    load_only = lib.load_only
    load_only.argtypes = [ctypes.c_void_p]
    load_only.restype = ctypes.c_uint64
    assert load_only(base) == replacement
    store_only = lib.store_only
    store_only.argtypes = [ctypes.c_void_p, ctypes.c_uint64]
    store_only.restype = None
    store_only(base, 42)
    expected[4] = 42
    assert list(memory) == expected


def masked_ir(offset):
    # Pointer arguments avoid imposing a vector calling convention on ctypes.
    return f"""
declare <4 x i32> @llvm.masked.load.v4i32.p0(ptr, i32 immarg, <4 x i1>, <4 x i32>)
declare void @llvm.masked.store.v4i32.p0(<4 x i32>, ptr, i32 immarg, <4 x i1>)
define ptr @masked_load_update(ptr %base, ptr %maskp, ptr %out) {{
  %maskbits = load <4 x i32>, ptr %maskp, align 4
  %mask = icmp ne <4 x i32> %maskbits, zeroinitializer
  %value = call <4 x i32> @llvm.masked.load.v4i32.p0(
      ptr %base, i32 4, <4 x i1> %mask, <4 x i32> zeroinitializer)
  %updated = getelementptr i8, ptr %base, i64 {offset}
  store <4 x i32> %value, ptr %out, align 4
  ret ptr %updated
}}
define ptr @masked_store_update(ptr %base, ptr %maskp, ptr %values) {{
  %maskbits = load <4 x i32>, ptr %maskp, align 4
  %mask = icmp ne <4 x i32> %maskbits, zeroinitializer
  %value = load <4 x i32>, ptr %values, align 4
  call void @llvm.masked.store.v4i32.p0(
      <4 x i32> %value, ptr %base, i32 4, <4 x i1> %mask)
  %updated = getelementptr i8, ptr %base, i64 {offset}
  ret ptr %updated
}}
"""


@pytest.mark.parametrize("offset", [16, -16], ids=["increment", "decrement"])
def test_masked_postindex_values(run_cli, tmp_path, offset):
    lib = compile_library(run_cli, tmp_path, masked_ir(offset), "-O2",
                          "-mcpu=haswell", "-disable-cgp", "-verify-machineinstrs")
    load = lib.masked_load_update
    store = lib.masked_store_update
    for fn in (load, store):
        fn.argtypes = [ctypes.c_void_p] * 3
        fn.restype = ctypes.c_void_p

    vector = ctypes.c_uint32 * 4
    values = vector(0, 0x80000000, 0xFFFFFFFF, 0x12345678)
    for active in ((0, 0, 0, 0), (1, 1, 1, 1), (0, 1, 0, 1),
                   (1, 0, 1, 0), (7, 0x80000000, 0, 0xFFFFFFFF)):
        memory = (ctypes.c_uint32 * 16)(*[100 + i for i in range(16)])
        original = list(memory)
        base = ctypes.addressof(memory) + 16
        mask = vector(*active)
        out = vector(*([0xDEADBEEF] * 4))
        assert load(base, mask, out) == base + offset
        assert list(out) == [original[4 + i] if active[i] else 0 for i in range(4)]
        assert list(memory) == original
        assert store(base, mask, values) == base + offset
        expected = original.copy()
        for i in range(4):
            if active[i]:
                expected[4 + i] = values[i]
        assert list(memory) == expected


@pytest.mark.parametrize("cpu", ["haswell", "skylake-avx512"])
def test_masked_postindex_assembly(run_cli, cpu):
    result = run_cli("-mtriple=x86_64-unknown-linux-gnu", f"-mcpu={cpu}",
                     "-O2", "-fast-isel=false", "-disable-cgp",
                     "-verify-machineinstrs", "-o", "-", "-",
                     stdin=masked_ir(16))
    assert result.exit_code == 0, result.stderr
    for name in ("masked_load_update", "masked_store_update"):
        match = re.search(rf"^{name}:.*?^\s*\.Lfunc_end\d+:", result.stdout,
                          re.MULTILINE | re.DOTALL)
        assert match is not None, result.stdout
        assembly = match.group(0)
        assert re.search(r"\bretq\b", assembly), assembly
        if cpu == "haswell":
            assert "vpmaskmovd" in assembly, assembly
        else:
            assert re.search(r"\{%k[1-7]\}", assembly), assembly
        assert re.search(r"\bleaq\s+16\(%rdi\),\s*%rax", assembly), assembly


@pytest.mark.parametrize("triple", ["aarch64-unknown-linux-gnu",
                                    "armv7-unknown-linux-gnueabihf",
                                    "powerpc64le-unknown-linux-gnu",
                                    "hexagon-unknown-linux-gnu"])
def test_indexed_targets_unavailable(run_cli, triple):
    result = run_cli(f"-mtriple={triple}", "-O2", "-o", "-", "-",
                     stdin=scalar_ir(8))
    assert result.exit_code != 0
    assert "unable to get target for" in result.stderr, result.stderr
    assert triple in result.stderr, result.stderr

# ---- targeted: DAGCombiner__anonymous_namespace_DAGCombiner_tryStoreMergeOfConstants_llvm_SmallVectorImpl_anonymous_namespace_DAGCombiner_MemOpLink_unsigned_int_llvm_EVT_llvm_SDNode_bool_and5 ----
# Store merging exercised through llc's public LLVM IR interface.
def constant_module():
    definitions, cases = [], []
    for bits in (8, 16, 32, 64):
        for count in (2, 3, 4, 8, 16):
            for alignment in (1, bits // 8):
                for zero in (False, True):
                    for nofloat in (False, True):
                        name = f"constants_{len(cases)}"
                        body, expected = [], b""
                        for i in range(count):
                            value = 0 if zero else i * 13 + 7
                            body += [f"%p{i} = getelementptr i{bits}, ptr %out, i64 {i}",
                                     f"store i{bits} {value}, ptr %p{i}, align {alignment}"]
                            expected += value.to_bytes(bits // 8, "little")
                        attr = " noimplicitfloat" if nofloat else ""
                        definitions.append(f"define void @{name}(ptr %out){attr} {{\n"
                                           + "\n".join(body) + "\nret void\n}")
                        cases.append((name, expected))
    return "\n".join(definitions), cases


@pytest.mark.parametrize("cpu", ["x86-64", "btver2", "haswell"])
def test_constant_store_bytes(run_cli, tmp_path, cpu):
    ir, cases = constant_module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp",
                          f"-mcpu={cpu}", "-verify-machineinstrs")
    for name, expected in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p], None
        out = (ctypes.c_ubyte * 256)(*([0xCC] * 256))
        fn(out)
        assert bytes(out) == expected + bytes([0xCC]) * (256 - len(expected)), name


def test_streaming_constant_store_alignment(run_cli, tmp_path):
    ir, cases = constant_module()
    ir = re.sub(r"(store i\d+ .*?, align \d+)", r"\1, !nontemporal !0", ir)
    ir = ir.replace("ret void", 'call void asm sideeffect "sfence", "~{memory}"()\nret void')
    ir += "\n!0 = !{i32 1}\n"
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp",
                          "-mcpu=haswell", "-verify-machineinstrs")
    for name, expected in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p], None
        out = (ctypes.c_ubyte * 256)(*([0xCC] * 256))
        fn(out)
        assert bytes(out) == expected + bytes([0xCC]) * (256 - len(expected)), name


@pytest.mark.parametrize("triple", ["x86_64-unknown-linux-gnu", "i386-unknown-linux-gnu"])
@pytest.mark.parametrize("width", [16, 32, 64, 128])
def test_preferred_width_limits(run_cli, triple, width):
    ir, cases = constant_module()
    ir = ir.replace("(ptr %out)", f'(ptr %out) "prefer-vector-width"="{width}"')
    result = run_cli(f"-mtriple={triple}", "-mcpu=haswell", "-O2",
                     "-fast-isel=false", "-disable-cgp",
                     "-verify-machineinstrs", "-o", "-", "-", stdin=ir, timeout=90)
    assert result.exit_code == 0, result.stderr
    for name, _ in cases:
        assert re.search(rf"^{name}:", result.stdout, re.MULTILINE), name
    assert len(re.findall(r"\bret[ql]?\b", result.stdout)) == len(cases)


def deep_address_module(depth=700, shape="plain"):
    definitions = []
    for extracts in (False, True):
        body = []
        value = "%seed"
        for i in range(depth):
            body += [f"%m{i} = mul i64 {value}, 6364136223846793005",
                     f"%x{i} = xor i64 %m{i}, {i * 17 + 1}"]
            value = f"%x{i}"
        if shape == "rotate":
            body += [f"%left = shl i64 {value}, 3", f"%right = lshr i64 {value}, 61",
                     "%shaped = or i64 %left, %right"]
        elif shape == "factor":
            body += [f"%left = shl i64 {value}, 1", "%right = shl i64 %seed, 1",
                     "%shaped = add i64 %left, %right"]
        elif shape == "select":
            body += [f"%left = add i64 {value}, 3", f"%right = add i64 {value}, 5",
                     "%condition = icmp eq i64 %seed, 0",
                     "%shaped = select i1 %condition, i64 %left, i64 %right"]
        elif shape == "mask":
            body += [f"%masked = and i64 {value}, 255", "%flipped = xor i64 %masked, 255",
                     "%shaped = or i64 %flipped, 256"]
        if shape != "plain":
            value = "%shaped"
        body += [f"%index = and i64 {value}, 15",
                 "%base = getelementptr i8, ptr %out, i64 %index"]
        if extracts:
            body.append("%v = load <4 x i32>, ptr %in, align 1")
        for i in range(4):
            body.append(f"%p{i} = getelementptr i32, ptr %base, i64 {i}")
            if extracts:
                body.append(f"%e{i} = extractelement <4 x i32> %v, i32 {i}")
            stored = f"%e{i}" if extracts else str(i * 13 + 7)
            body.append(f"store i32 {stored}, ptr %p{i}, align 1")
        definitions.append(f"define void @deep_{int(extracts)}(ptr noalias %out, "
                           "ptr noalias %in, i64 %seed) {\n" + "\n".join(body) + "\nret void\n}")
    return "\n".join(definitions)


@pytest.mark.parametrize("sorting", ["false"])
@pytest.mark.parametrize("shape", ["plain", "rotate", "factor", "select", "mask"])
@pytest.mark.parametrize("limit", [0, 10])
def test_store_dependency_budget(run_cli, tmp_path, sorting, shape, limit):
    lib = compile_library(run_cli, tmp_path, deep_address_module(shape=shape), "-O2", "-disable-cgp",
                          "-mcpu=haswell", "-verify-machineinstrs",
                          f"-combiner-topological-sorting={sorting}",
                          f"-combiner-store-merge-dependence-limit={limit}")
    source = (ctypes.c_uint32 * 4)(1, 0x80000000, 0xFFFFFFFF, 0x12345678)
    for seed in (0, 173):
        index = seed
        for i in range(700):
            index = ((index * 6364136223846793005) & ((1 << 64) - 1)) ^ (i * 17 + 1)
        if shape == "rotate":
            index = (index << 3) | (index >> 61)
        elif shape == "factor":
            index = (index + seed) << 1
        elif shape == "select":
            index += 3 if seed == 0 else 5
        elif shape == "mask":
            index = (index & 255) ^ 255 | 256
        index &= 15
        for extracts in (False, True):
            fn = getattr(lib, f"deep_{int(extracts)}")
            fn.argtypes, fn.restype = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint64], None
            out = (ctypes.c_ubyte * 64)(*([0xCC] * 64))
            fn(out, source, seed)
            expected = bytearray([0xCC] * 64)
            values = bytes(source) if extracts else b"".join((i * 13 + 7).to_bytes(4, "little") for i in range(4))
            expected[index:index + 16] = values
            assert bytes(out) == expected, (seed, extracts)


def large_store_module(count=1100, loads=False):
    body = []
    for i in range(count):
        body.append(f"%p{i} = getelementptr i8, ptr %out, i64 {i}")
        if loads:
            body += [f"%q{i} = getelementptr i8, ptr %in, i64 {i}",
                     f"%v{i} = load i8, ptr %q{i}, align 1"]
        value = f"%v{i}" if loads else str(i % 127)
        body.append(f"store i8 {value}, ptr %p{i}, align 1")
    return "define void @large_stores(ptr noalias %out, ptr noalias %in) {\n" + "\n".join(body) + "\nret void\n}"


@pytest.mark.parametrize("loads", [False, True], ids=["constants", "copy"])
def test_store_candidate_search_budget(run_cli, tmp_path, loads):
    lib = compile_library(run_cli, tmp_path, large_store_module(loads=loads), "-O2",
                          "-disable-cgp", "-mcpu=haswell", "-verify-machineinstrs")
    source = (ctypes.c_ubyte * 1100)(*((i * 37 + 19) % 256 for i in range(1100)))
    out = (ctypes.c_ubyte * 1120)(*([0xCC] * 1120))
    fn = lib.large_stores
    fn.argtypes, fn.restype = [ctypes.c_void_p] * 2, None
    fn(out, source)
    expected = bytes(source) if loads else bytes(i % 127 for i in range(1100))
    assert bytes(out) == expected + bytes([0xCC] * 20)


def test_load_root_candidate_search_budget(run_cli):
    # Constant-memory loads all use the entry chain and remain live through
    # the returned reduction. They put the two copy stores past the search cap.
    count = 1200
    body = []
    for i in range(count):
        body += [f"%q{i} = getelementptr [2400 x i8], ptr @external_bytes, i64 0, i64 {2 * i}",
                 f"%v{i} = load i8, ptr %q{i}, align 1"]
    body += ["%a = load i32, ptr %in, align 4", "store i32 %a, ptr %out, align 4",
             "%ip = getelementptr i32, ptr %in, i64 1",
             "%op = getelementptr i32, ptr %out, i64 1",
             "%b = load i32, ptr %ip, align 4", "store i32 %b, ptr %op, align 4"]
    value = "%v0"
    for i in range(1, count):
        body.append(f"%r{i} = xor i8 {value}, %v{i}")
        value = f"%r{i}"
    body.append(f"ret i8 {value}")
    ir = ("@external_bytes = external constant [2400 x i8]\n"
          "define i8 @entryloads(ptr noalias %in, ptr noalias %out) {\n"
          + "\n".join(body) + "\n}")
    result = run_cli("-mtriple=x86_64-unknown-linux-gnu", "-O2", "-fast-isel=false",
                     "-disable-cgp", "-verify-machineinstrs", "-o", "-", "-",
                     stdin=ir, timeout=90)
    assert result.exit_code == 0, result.stderr
    assert "external_bytes@GOTPCREL" in result.stdout
    assert len(re.findall(r"\bxorb\b", result.stdout)) == count - 1
    assert re.search(r"\bmovl\s+\(%rdi\),", result.stdout), result.stdout
    assert re.search(r"\bmovl\s+4\(%rdi\),", result.stdout), result.stdout
    assert re.search(r"\bmovl\s+%\w+,\s*4\(%rsi\)", result.stdout), result.stdout
    assert re.search(r"\bretq\b", result.stdout), result.stdout


def cycle_module():
    # The vector load overlaps the first store but ends before the second.
    # Shortening the second store's chain must retain its value dependency.
    return """
define void @cycle(ptr %out, <4 x i32> %v, i32 %idx) {
  %e0 = extractelement <4 x i32> %v, i32 0
  store i32 %e0, ptr %out, align 16
  %lp = getelementptr i8, ptr %out, i64 -12
  %next = load <4 x i32>, ptr %lp, align 4
  %i = and i32 %idx, 3
  %e1 = extractelement <4 x i32> %next, i32 %i
  %p1 = getelementptr i32, ptr %out, i64 1
  store i32 %e1, ptr %p1, align 4
  %p2 = getelementptr i32, ptr %out, i64 2
  %e2 = extractelement <4 x i32> %v, i32 2
  store i32 %e2, ptr %p2, align 8
  %p3 = getelementptr i32, ptr %out, i64 3
  %e3 = extractelement <4 x i32> %v, i32 3
  store i32 %e3, ptr %p3, align 4
  ret void
}
define void @run_cycle(ptr %out, ptr %in, i32 %idx) {
  %v = load <4 x i32>, ptr %in, align 1
  call void @cycle(ptr %out, <4 x i32> %v, i32 %idx)
  ret void
}
"""


def test_extract_store_dependency_cycle(run_cli, tmp_path):
    lib = compile_library(run_cli, tmp_path, cycle_module(), "-O2", "-disable-cgp",
                          "-mcpu=haswell", "-verify-machineinstrs")
    fn = lib.run_cycle
    fn.argtypes, fn.restype = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32], None
    source = (ctypes.c_uint32 * 4)(0xFEDCBA98, 42, 0x80000000, 0x12345678)
    for index in range(4):
        # Align the output pointer to the IR's promised 16-byte boundary.
        owner = ctypes.create_string_buffer(64)
        address = (ctypes.addressof(owner) + 15) & ~15
        memory = (ctypes.c_uint32 * 12).from_address(address)
        memory[:] = [100 + i for i in range(12)]
        expected = list(memory)
        expected[4] = source[0]
        expected[5] = expected[1 + index]
        expected[6:8] = list(source)[2:4]
        fn(address + 16, source, index)
        assert list(memory) == expected, index

from test_r7_concat_load_shuffles import test_concat_shuffles_of_paired_loads as check_concat
from test_r2_interleave import test_interleave_and_deinterleave_semantics as check_interleave


# ---- targeted: DAGCombiner__anonymous_namespace_DAGCombiner_visitCONCAT_VECTORS_llvm_SDNode_lambda_llvm_SDValue_const_1_operator_llvm_SDValue_const_const_and8 ----
# CLI regressions for concatenation and interleave DAG combines.
@pytest.mark.parametrize('cpu', ['x86-64', 'haswell'])
def test_concat_loads(run_cli, tmp_path, cpu):
    check_concat(run_cli, tmp_path,
                 ('-O2', '-disable-cgp', '-mcpu=' + cpu))


def test_interleave_builds(run_cli, tmp_path):
    check_interleave(run_cli, tmp_path, ('-O2', '-disable-cgp'))



def mask(indices):
    return '<' + ', '.join('i32 ' + str(i) for i in indices) + '>'


def padded_module():
    definitions, cases = [], []
    def add(body, expected):
        name = f'padding_{len(cases)}'
        definitions.append(f'define void @{name}(ptr %p, ptr %q, ptr %out) {{\n' + '\n'.join(body) + '\nret void\n}')
        cases.append((name, expected))
    for bits in (8, 16, 32, 64):
        for n in (1, 2, 4, 8, 16):
            vt, cat, wide = (f'<{k*n} x i{bits}>' for k in (1, 2, 4))
            for keep in (False, True):
                body = [f'%a = load {vt}, ptr %p, align 1',
                        f'%b = load {vt}, ptr %q, align 1',
                        f'%c = shufflevector {vt} %a, {vt} %b, <{2*n} x i32> {mask(range(2*n))}',
                        f'%r = shufflevector {cat} %c, {cat} poison, <{4*n} x i32> {mask(list(range(2*n))+["poison"]*(2*n))}',
                        f'store {wide} %r, ptr %out, align 1']
                if keep:
                    body += ['%extra = getelementptr i8, ptr %out, i64 256', f'store {cat} %c, ptr %extra, align 1']
                size = n*bits//8
                add(body, lambda a,b,size=size: a[:size]+b[:size])
            for reverse in (False, True):
                body = [f'%a = load {vt}, ptr %p, align 1',
                        f'%s = shufflevector {vt} %a, {vt} poison, <{n} x i32> {mask(reversed(range(n)))}']
                lhs,rhs = ('%s','%a') if reverse else ('%a','%s')
                body += [f'%r = shufflevector {vt} {lhs}, {vt} {rhs}, <{2*n} x i32> {mask(range(2*n))}', f'store {cat} %r, ptr %out, align 1']
                size = n*bits//8
                def expected(a,b,size=size,width=bits//8,reverse=reverse):
                    x = a[:size]
                    y = b''.join(x[i:i+width] for i in reversed(range(0,size,width)))
                    return y+x if reverse else x+y
                add(body,expected)
    for scalar in ('i8','i16','i32','i64','i128','half','float','double'):
        size = {'i8':1,'i16':2,'i32':4,'i64':8,'i128':16,'half':2,'float':4,'double':8}[scalar]
        for lanes in (2,4,8):
            vt,wide = f'<{size} x i8>',f'<{lanes*size} x i8>'
            body = [f'%x = load {scalar}, ptr %p, align 1', f'%v = bitcast {scalar} %x to {vt}',
                    f'%r = shufflevector {vt} %v, {vt} poison, <{lanes*size} x i32> {mask(list(range(size))+["poison"]*((lanes-1)*size))}', f'store {wide} %r, ptr %out, align 1']
            add(body,lambda a,b,size=size:a[:size])
    for src,dst in ((64,32),(32,16),(64,16),(64,8),(128,48),(128,24),(128,64),(256,48)):
        for lanes in (2,4):
            size = dst//8
            vt,wide = f'<{size} x i8>',f'<{size*lanes} x i8>'
            add([f'%x = load i{src}, ptr %p, align 1',f'%t = trunc i{src} %x to i{dst}', f'%v = bitcast i{dst} %t to {vt}',
                 f'%r = shufflevector {vt} %v, {vt} poison, <{lanes*size} x i32> {mask(list(range(size))+["poison"]*((lanes-1)*size))}', f'store {wide} %r, ptr %out, align 1'],lambda a,b,size=size:a[:size])
    return '\n'.join(definitions),cases


@pytest.mark.parametrize('cpu', ['x86-64', 'haswell'])
def test_nested_and_scalar_padding(run_cli, tmp_path, cpu):
    ir,cases = padded_module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu='+cpu)
    raw = ctypes.c_ubyte*512
    a = bytes((i*31+7)&255 for i in range(512))
    b = bytes((i*37+101)&255 for i in range(512))
    for name,expected in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*3,None
        out = raw(*([0xcc]*512))
        fn(raw(*a),raw(*b),out)
        value = expected(a,b)
        assert bytes(out)[:len(value)] == value, name


def guarded_load_module():
    definitions,cases = [],[]
    for bits,n in ((8,8),(8,16),(16,8),(32,4),(32,8),(64,2),(64,4)):
        for mode in ('spaces','extend_a','extend_b','nontemporal','normal'):
            for align in (1,16,32):
                if n*bits//8 % align:
                    continue
                vt,rt = f'<{n} x i{bits}>',f'<{2*n} x i{bits}>'
                name = f'guarded_{len(cases)}'
                body = [f'%bp = getelementptr i8, ptr %p, i64 {n*bits//8}']
                for var,ptr in (('a','%p'),('b','%bp')):
                    space = ''
                    if mode == 'spaces' and var == 'b':
                        body += [f'%as = addrspacecast ptr {ptr} to ptr addrspace(1)']
                        ptr,space = '%as',' addrspace(1)'
                    nt = ', !nontemporal !0' if mode == 'nontemporal' else ''
                    if mode == 'extend_'+var and bits > 8:
                        body += [f'%{var}n = load <{n} x i{bits//2}>, ptr{space} {ptr}, align {align}', f'%{var} = zext <{n} x i{bits//2}> %{var}n to {vt}']
                    else:
                        body += [f'%{var} = load {vt}, ptr{space} {ptr}, align {align}{nt}']
                lo = [v for i in range(n//2) for v in (i,i+n)]
                hi = [v for i in range(n//2,n) for v in (i,i+n)]
                body += [f'%lo = shufflevector {vt} %a, {vt} %b, <{n} x i32> {mask(lo)}', f'%hi = shufflevector {vt} %a, {vt} %b, <{n} x i32> {mask(hi)}', f'%r = shufflevector {vt} %lo, {vt} %hi, <{2*n} x i32> {mask(range(2*n))}', f'store {rt} %r, ptr %out, align 1']
                definitions.append(f'define void @{name}(ptr %p, ptr %out) {{\n'+'\n'.join(body)+'\nret void\n}')
                cases.append((name,bits,n,mode))
    return '\n'.join(definitions)+'\n!0 = !{i32 1}',cases


@pytest.mark.parametrize('cpu', ['core2', 'sandybridge', 'haswell'])
def test_load_guards(run_cli,tmp_path,cpu):
    from test_r2_memory_chains import aligned_bytes
    ir,cases = guarded_load_module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu='+cpu)
    raw = ctypes.c_ubyte*256
    data = bytes((i*13+53)&255 for i in range(256))
    backing,inp = aligned_bytes(data)
    for name,bits,n,mode in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*2,None
        out = raw(*([0xcc]*256))
        fn(inp,out)
        width = bits//8
        vectors = []
        for var,offset in (('a',0),('b',n*width)):
            w = width//2 if mode == 'extend_'+var and bits>8 else width
            vectors.append([int.from_bytes(data[offset+i*w:offset+(i+1)*w],'little') for i in range(n)])
        expected = b''.join(x.to_bytes(width,'little') for pair in zip(*vectors) for x in pair)
        assert bytes(out) == expected+bytes([0xcc])*(256-len(expected)),name


def rejected_interleave_module():
    declarations,definitions,cases = set(),[],[]
    for bits in (8,16,32,64):
        for n in (2,4,8):
            for factor in (3,4):
                for mode in ('mixed','nonsplat','sources','indices'):
                    name = f'interguard_{len(cases)}'
                    vt,rt = f'<{n} x i{bits}>',f'<{n*factor} x i{bits}>'
                    intrinsic = f'llvm.vector.interleave{factor}.v{n*factor}i{bits}'
                    declarations.add(f'declare {rt} @{intrinsic}('+', '.join([vt]*factor)+')')
                    body = [f'%a = load {vt}, ptr %p, align 1',f'%b = load {vt}, ptr %q, align 1']
                    operands,indexes = [],[]
                    for k in range(factor):
                        source = 'b' if mode=='sources' and k else 'a'
                        idx = [0]*n if mode in ('sources','indices') else list(reversed(range(n)))
                        if mode=='indices':
                            idx = [k % n]*n
                        if k==0 and mode == 'mixed':
                            value = 'poison'
                            for j in range(n):
                                body += [f'%x{j} = extractelement {vt} %a, i32 {j}',f'%e{j} = add i{bits} %x{j}, 7', f'%v{j} = insertelement {vt} {value}, i{bits} %e{j}, i32 {j}']
                                value = f'%v{j}'
                            operands.append(f'{vt} {value}')
                            indexes.append(('a',list(range(n)),True))
                        else:
                            body += [f'%s{k} = shufflevector {vt} %{source}, {vt} poison, <{n} x i32> {mask(idx)}']
                            operands.append(f'{vt} %s{k}')
                            indexes.append((source,idx,False))
                    body += [f'%r = call {rt} @{intrinsic}('+', '.join(operands)+')', f'store {rt} %r, ptr %out, align 1']
                    definitions.append(f'define void @{name}(ptr %p,ptr %q,ptr %out) {{\n'+'\n'.join(body)+'\nret void\n}')
                    cases.append((name,bits,n,indexes))
    return '\n'.join(sorted(declarations)+definitions),cases


def test_interleave_rejected_folds(run_cli,tmp_path):
    ir,cases = rejected_interleave_module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mattr=-sse,-sse2,-mmx')
    raw = ctypes.c_ubyte*512
    a = bytes((i*17+3)&255 for i in range(512))
    b = bytes((i*11+103)&255 for i in range(512))
    for name,bits,n,indexes in cases:
        width = bits//8
        vals = {key:[int.from_bytes(data[i*width:(i+1)*width],'little') for i in range(n)] for key,data in (('a',a),('b',b))}
        expected = b''.join(((vals[src][idx[j]]+(7 if add else 0))% (1<<bits)).to_bytes(width,'little') for j in range(n) for src,idx,add in indexes)
        out = raw(*([0xcc]*512))
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*3,None
        fn(raw(*a),raw(*b),out)
        assert bytes(out) == expected+bytes([0xcc])*(512-len(expected)),name


@pytest.mark.parametrize('endian', ['e','E'])
def test_truncated_scalar_padding_layout(run_cli,endian):
    # Keep the odd-sized truncation visible as the input to the bitcast.
    ir = f'''target datalayout = "{endian}-p:64:64-i64:64-n8:16:32:64-S128"
define void @truncate_padding(ptr %p,ptr %out) {{
%x = load i64, ptr %p, align 8
%t = trunc i64 %x to i24
%v = bitcast i24 %t to <3 x i8>
%r = shufflevector <3 x i8> %v, <3 x i8> poison, <12 x i32> <i32 0,i32 1,i32 2,i32 poison,i32 poison,i32 poison,i32 poison,i32 poison,i32 poison,i32 poison,i32 poison,i32 poison>
store <12 x i8> %r, ptr %out, align 1
ret void
}}'''
    result = run_cli('-mtriple=x86_64','-O2','-disable-cgp','-o','-',stdin=ir)
    assert result.exit_code == 0,result.stderr
    assert 'truncate_padding:' in result.stdout
    assert 'retq' in result.stdout



@pytest.mark.parametrize('cpu', ['x86-64', 'sandybridge', 'haswell', 'skylake-avx512', 'sapphirerapids'])
@pytest.mark.parametrize('order', ['true','false'])
def test_concat_feature_legality(run_cli,cpu,order):
    ir,cases = guarded_load_module()
    result = run_cli('-mtriple=x86_64','-O2','-disable-cgp','-mcpu='+cpu,
                     '-combiner-topological-sorting='+order,'-o','-',stdin=ir)
    assert result.exit_code == 0,result.stderr
    assert all(name+':' in result.stdout for name,*_ in cases)
    assert 'retq' in result.stdout


@pytest.mark.parametrize('level', ['0','1','2'])
@pytest.mark.parametrize('cpu', ['x86-64','sandybridge','skylake-avx512'])
def test_padding_legalization_levels(run_cli,level,cpu):
    ir,cases = padded_module()
    result = run_cli('-mtriple=x86_64','-O'+level,'-disable-cgp',
                     '-mcpu='+cpu,'-o','-',stdin=ir)
    assert result.exit_code == 0,result.stderr
    assert all(name+':' in result.stdout for name,*_ in cases)


def mixed_build_module():
    declarations,definitions,cases = set(),[],[]
    for bits in (8,16,32):
        for n in (2,4,8):
            for srcbits in (32,64):
                if srcbits<=bits:
                    continue
                vt,wide,rt = f'<{n} x i{bits}>',f'<{n} x i{srcbits}>',f'<{4*n} x i{bits}>'
                intrinsic=f'llvm.vector.interleave4.v{4*n}i{bits}'
                declarations.add(f'declare {rt} @{intrinsic}({vt},{vt},{vt},{vt})')
                name=f'mixedbuild_{len(cases)}'
                body=[]
                for k in range(4):
                    prev='poison'
                    ty=wide if k%2 else vt
                    scalar=srcbits if k%2 else bits
                    for j in range(n):
                        body += [f'%p{k}_{j} = getelementptr i8,ptr %p,i64 {k*64+j*8}',f'%x{k}_{j} = load i{scalar},ptr %p{k}_{j},align 1',f'%v{k}_{j} = insertelement {ty} {prev},i{scalar} %x{k}_{j},i32 {j}']
                        prev=f'%v{k}_{j}'
                    if k%2:
                        body.append(f'%t{k} = trunc {wide} {prev} to {vt}')
                    else:
                        body.append(f'%t{k} = add {vt} {prev},zeroinitializer')
                body += [f'%r = call {rt} @{intrinsic}('+','.join(f'{vt} %t{k}' for k in range(4))+')',f'store {rt} %r,ptr %out,align 1']
                definitions.append(f'define void @{name}(ptr %p,ptr %out) {{\n'+'\n'.join(body)+'\nret void\n}')
                cases.append((name,bits,n))
    return '\n'.join(sorted(declarations)+definitions),cases


def test_interleave_build_element_widths(run_cli,tmp_path):
    ir,cases=mixed_build_module()
    lib=compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mattr=-sse,-sse2,-mmx')
    raw=ctypes.c_ubyte*512
    data=bytes((i*23+19)&255 for i in range(512))
    for name,bits,n in cases:
        fn=getattr(lib,name)
        fn.argtypes,fn.restype=[ctypes.c_void_p]*2,None
        out=raw(*([0xcc]*512))
        fn(raw(*data),out)
        expected=b''.join(data[k*64+j*8:k*64+j*8+bits//8] for j in range(n) for k in range(4))
        assert bytes(out)==expected+bytes([0xcc])*(512-len(expected)),name


def scalable_interleave_module():
    declarations,definitions,cases = set(),[],[]
    for bits in (8,16,32,64):
        for n in (2,4):
            for factor in (2,4,8):
                vt,rt,ft = f'<vscale x {n} x i{bits}>',f'<vscale x {n*factor} x i{bits}>',f'<{n} x i{bits}>'
                intrinsic = f'llvm.vector.interleave{factor}.nxv{n*factor}i{bits}'
                extract = f'llvm.vector.extract.v{n}i{bits}.nxv{n*factor}i{bits}'
                declarations.add(f'declare {rt} @{intrinsic}('+', '.join([vt]*factor)+')')
                declarations.add(f'declare {ft} @{extract}({rt},i64 immarg)')
                name = f'scalable_splat_{len(cases)}'
                body = [f'%x = load i{bits}, ptr %p, align 1',f'%v = insertelement {vt} poison,i{bits} %x,i32 0',f'%s = shufflevector {vt} %v,{vt} poison,<vscale x {n} x i32> zeroinitializer', f'%r = call {rt} @{intrinsic}('+', '.join([vt+' %s']*factor)+')',f'%f = call {ft} @{extract}({rt} %r,i64 0)',f'store {ft} %f, ptr %out, align 1']
                definitions.append(f'define void @{name}(ptr %p,ptr %out) {{\n'+'\n'.join(body)+'\nret void\n}')
                cases.append((name,bits,n))
    return '\n'.join(sorted(declarations)+definitions),cases


def test_scalable_splat_concatenation(run_cli,tmp_path):
    ir,cases = scalable_interleave_module()
    # Visit the interleave operands before processing the fixed extraction.
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp',
                          '-combiner-topological-sorting=true')
    raw = ctypes.c_ubyte*128
    for seed in (11,193):
        data = bytes((i*37+seed)&255 for i in range(128))
        for name,bits,n in cases:
            fn = getattr(lib,name)
            fn.argtypes,fn.restype = [ctypes.c_void_p]*2,None
            out = raw(*([0xcc]*128))
            fn(raw(*data),out)
            expected = data[:bits//8]*n
            assert bytes(out) == expected+bytes([0xcc])*(128-len(expected)),name


def late_concat_module():
    return '''declare <8 x i32> @llvm.ctpop.v8i32(<8 x i32>)
define void @late_concat(ptr %p,ptr %out) {
%bp = getelementptr i8,ptr %p,i64 16
%a = load <4 x i32>,ptr %p,align 16
%b = load <4 x i32>,ptr %bp,align 16
%lo = shufflevector <4 x i32> %a,<4 x i32> %b,<4 x i32> <i32 0,i32 4,i32 1,i32 5>
%hi = shufflevector <4 x i32> %a,<4 x i32> %b,<4 x i32> <i32 2,i32 6,i32 3,i32 7>
%cat = shufflevector <4 x i32> %lo,<4 x i32> %hi,<8 x i32> <i32 0,i32 1,i32 2,i32 3,i32 4,i32 5,i32 6,i32 7>
store <8 x i32> %cat,ptr %out,align 1
%v = load <8 x i32>,ptr %p,align 16
%pop = call <8 x i32> @llvm.ctpop.v8i32(<8 x i32> %v)
%extra = getelementptr i8,ptr %out,i64 64
store <8 x i32> %pop,ptr %extra,align 1
ret void
}'''


@pytest.mark.parametrize('skip', range(0,121,10))
def test_concat_after_vector_legalization(run_cli,tmp_path,skip):
    # Delay early combines so the same IR pattern also reaches the combine
    # after vector legalization; native execution checks both stored results.
    from test_r2_memory_chains import aligned_bytes
    lib=compile_library(run_cli,tmp_path,late_concat_module(),'-O2','-disable-cgp',
                        '-mcpu=haswell',f'-debug-counter=dagcombine={skip}-100000')
    fn=lib.late_concat
    fn.argtypes,fn.restype=[ctypes.c_void_p]*2,None
    raw=ctypes.c_ubyte*128
    for seed in (7,137):
        data=bytes((i*29+seed)&255 for i in range(128))
        backing,inp=aligned_bytes(data)
        out=raw(*([0xcc]*128))
        fn(inp,out)
        expected=bytearray([0xcc]*128)
        words=[data[i*4:(i+1)*4] for i in range(8)]
        expected[:32]=b''.join(x for pair in zip(words[:4],words[4:]) for x in pair)
        expected[64:96]=b''.join(int.from_bytes(x,'little').bit_count().to_bytes(4,'little') for x in words)
        assert bytes(out)==expected,skip


@pytest.mark.parametrize('n,cpu', [(4,'knl'),(8,'knl'),(16,'skylake-avx512')])
@pytest.mark.parametrize('skip', [10,20,30,40,50,60])
def test_mask_concat_legality(run_cli,n,cpu,skip):
    vt,rt=f'<{n} x i1>',f'<{2*n} x i1>'
    lo=[v for i in range(n//2) for v in (i,i+n)]
    hi=[v for i in range(n//2,n) for v in (i,i+n)]
    ir=f'''declare <8 x i32> @llvm.ctpop.v8i32(<8 x i32>)
define void @mask_concat(ptr %p,ptr %out) {{
%bp = getelementptr i8,ptr %p,i64 {max(n//8,1)}
%a = load {vt},ptr %p,align 1
%b = load {vt},ptr %bp,align 1
%lo = shufflevector {vt} %a,{vt} %b,<{n} x i32> {mask(lo)}
%hi = shufflevector {vt} %a,{vt} %b,<{n} x i32> {mask(hi)}
%cat = shufflevector {vt} %lo,{vt} %hi,<{2*n} x i32> {mask(range(2*n))}
store {rt} %cat,ptr %out,align 1
%v = load <8 x i32>,ptr %p,align 1
%pop = call <8 x i32> @llvm.ctpop.v8i32(<8 x i32> %v)
%extra = getelementptr i8,ptr %out,i64 64
store <8 x i32> %pop,ptr %extra,align 1
ret void
}}'''
    result=run_cli('-mtriple=x86_64','-O2','-disable-cgp','-mcpu='+cpu,
                   f'-debug-counter=dagcombine={skip}-100000','-o','-',stdin=ir)
    assert result.exit_code==0,result.stderr
    assert 'mask_concat:' in result.stdout
    assert 'retq' in result.stdout


@pytest.mark.parametrize('skip', [4,5])
def test_scalable_concat_before_interleave_fold(run_cli,tmp_path,skip):
    import re
    module,cases=scalable_interleave_module()
    name='scalable_splat_12'
    ir='\n'.join(line for line in module.splitlines() if line.startswith('declare'))
    ir+='\n'+re.search(r'define void @'+name+r'\(.*?\n}',module,re.S).group()
    lib=compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp',
                        f'-debug-counter=dagcombine={skip}-100000')
    fn=getattr(lib,name)
    fn.argtypes,fn.restype=[ctypes.c_void_p]*2,None
    inp=(ctypes.c_uint32*4)(0x12345678,0xabcdef,71,89)
    out=(ctypes.c_uint32*4)(0,0,113,117)
    fn(inp,out)
    assert list(out)==[0x12345678,0x12345678,113,117]

# ---- targeted: DAGCombiner__anonymous_namespace_DAGCombiner_ReduceLoadOpStoreWidth_llvm_SDNode_and2 ----
# User-visible load/modify/store lowering and byte-replacement regressions.
def replacements_module():
    definitions, cases = [], []
    for bits in (8, 16, 32, 64, 128):
        full = (1 << bits) - 1
        fields = [(0, 8), (8, 8), (0, 16), (8, 16), (16, 16),
                  (0, 24), (0, 32), (32, 32), (0, 40), (1, 8),
                  (8, 7), (0, 7), (0, 0)]
        for shift, width in fields:
            if shift + width >= bits:
                continue
            cleared = ((1 << width) - 1) << shift
            for kind in ("field", "raw", "constant", "holes"):
                for chain in ("direct", "loads", "volatile", "call", "fanout", "fanoutloads"):
                    name = f"replace_{len(cases)}"
                    keep = full ^ cleared
                    if kind == "holes":
                        keep ^= 1
                    lines = [f"%v = load i{bits}, ptr %p, align 1",
                             f"%old = and i{bits} %v, {keep}"]
                    if chain in ("loads", "fanoutloads"):
                        lines.append(f"%b = load i{bits}, ptr %q, align 1")
                        incoming = "%b"
                    else:
                        incoming = "%arg"
                    if kind in ("field", "holes"):
                        lines += [f"%low = and i{bits} {incoming}, {(1 << width) - 1}",
                                  f"%insert = shl i{bits} %low, {shift}"]
                        rhs = "%insert"
                    elif kind == "constant":
                        rhs = str(cleared & 0x123456789abcdef123456789abcdef)
                    else:
                        rhs = incoming
                    if chain == "volatile":
                        lines.append("store volatile i8 77, ptr %p, align 1")
                    elif chain == "call":
                        lines.append("call void @touch(ptr %p)")
                    elif chain in ("fanout", "fanoutloads"):
                        volatility = "volatile " if chain == "fanout" else ""
                        lines.append(f"store {volatility}i{bits} %v, ptr %out, align 1")
                    lines += [f"%r = or i{bits} {rhs}, %old",
                              f"store i{bits} %r, ptr %p, align 1", "ret void"]
                    definitions.append(f"define void @{name}(ptr %p, ptr noalias %q, ptr noalias %out, i{bits} %arg) {{\n" + "\n".join(lines) + "\n}")
                    cases.append((name, bits, shift, width, keep, kind, chain))
    touch = "define void @touch(ptr %p) noinline optnone {\nstore volatile i8 77, ptr %p, align 1\nret void\n}\n"
    return touch + "\n".join(definitions), cases


@pytest.mark.parametrize("options", [
    ("-O2", "-disable-cgp"),
    ("-O2", "-disable-cgp", "-combiner-topological-sorting=true", "-combiner-tokenfactor-inline-limit=2"),
])
def test_masked_byte_replacements(run_cli, tmp_path, options):
    ir, cases = replacements_module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    for name, bits, shift, width, keep, kind, chain in cases:
        # i128 definitions exercise legalization during object generation;
        # ctypes does not expose the ABI for an i128 argument.
        if bits == 128:
            continue
        ty = {8: ctypes.c_uint8, 16: ctypes.c_uint16,
              32: ctypes.c_uint32, 64: ctypes.c_uint64}[bits]
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p] * 3 + [ty]
        fn.restype = None
        size, full = bits // 8, (1 << bits) - 1
        for seed in (0, 0x123456789abcdef, full):
            original = (seed ^ 0xa5a5a5a5a5a5a5a5) & full
            incoming = (seed * 37 + 0x7521) & full
            p = (ctypes.c_ubyte * (size + 2)).from_buffer_copy(
                b"\xcc" + original.to_bytes(size, "little") + b"\xdd")
            q, out = ty(incoming), ty(0)
            fn(ctypes.byref(p, 1), ctypes.byref(q), ctypes.byref(out), incoming)
            if kind in ("field", "holes"):
                rhs = (incoming & ((1 << width) - 1)) << shift
            elif kind == "constant":
                rhs = (((1 << width) - 1) << shift) & 0x123456789abcdef123456789abcdef
            else:
                rhs = incoming
            expected = (original & keep) | rhs
            assert bytes(p) == b"\xcc" + expected.to_bytes(size, "little") + b"\xdd", name
            assert out.value == (original if chain in ("fanout", "fanoutloads") else 0), name
            assert q.value == incoming, name


def immediate_module():
    definitions, cases = [], []
    for bits in (8, 16, 32, 64, 128):
        full = (1 << bits) - 1
        masks = {0, full, 1, 0xff, 0xffff, 0xffffff, full ^ 1}
        masks.update(((1 << w) - 1) << s
                     for w in (1, 7, 8, 9, 15, 16, 17, 24, 31, 32)
                     for s in range(0, bits, 8) if s + w <= bits)
        for mask in sorted(m & full for m in masks):
            for op in ("and", "or", "xor"):
                for align in (1, bits // 8):
                    name = f"update_{len(cases)}"
                    imm = full ^ mask if op == "and" else mask
                    definitions.append(f"define void @{name}(ptr %p) {{\n"
                        f"%v = load i{bits}, ptr %p, align {align}\n"
                        f"%r = {op} i{bits} %v, {imm}\n"
                        f"store i{bits} %r, ptr %p, align {align}\nret void\n}}")
                    cases.append((name, bits, imm, op))
    return "\n".join(definitions), cases


@pytest.mark.parametrize("options", [
    ("-O2", "-disable-cgp"),
    ("-O2", "-disable-cgp", "-combiner-reduce-load-op-store-width-force-narrowing-profitable"),
])
def test_immediate_memory_updates(run_cli, tmp_path, options):
    ir, cases = immediate_module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    for name, bits, imm, op in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p], None
        size, full = bits // 8, (1 << bits) - 1
        for seed in (0, full, full // 3):
            # Keep enough space to align the operand and check its neighbours.
            allocation = (ctypes.c_ubyte * 80)(*([0xcc] * 80))
            offset = 16 - (ctypes.addressof(allocation) % 16)
            initial = seed.to_bytes(size, "little")
            ctypes.memmove(ctypes.byref(allocation, offset), initial, size)
            fn(ctypes.byref(allocation, offset))
            expected = seed & imm if op == "and" else seed | imm if op == "or" else seed ^ imm
            assert bytes(allocation) == b"\xcc" * offset + expected.to_bytes(size, "little") + b"\xcc" * (80 - offset - size), name


def test_noop_address_space_cast_preserves_update(run_cli, tmp_path):
    ir = """
define void @different_spaces(ptr %p) {
  %q = addrspacecast ptr %p to ptr addrspace(1)
  %v = load i64, ptr %p, align 1
  %r = xor i64 %v, 65280
  store i64 %r, ptr addrspace(1) %q, align 1
  ret void
}
"""
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp")
    fn = lib.different_spaces
    fn.argtypes, fn.restype = [ctypes.c_void_p], None
    for value in (0, 0xffffffffffffffff, 0x123456789abcdef0):
        cell = ctypes.c_uint64(value)
        fn(ctypes.byref(cell))
        assert cell.value == value ^ 65280


def wide_updates_module():
    definitions, cases = [], []
    for bits in (128, 256, 512):
        full = (1 << bits) - 1
        for width in (9, 17, 33, 65, 80, 127, 128, 129, 192, 255):
            for shift in (0, 8, 16, 32, 64, 80, 112, 120, 128, 240, 256):
                if shift + width > bits:
                    continue
                for align in (1, 8, 16, 32):
                    for op in ("xor", "or", "and"):
                        name = f"wide_{len(cases)}"
                        touched = ((1 << width) - 1) << shift
                        imm = full ^ touched if op == "and" else touched
                        definitions.append(f"define void @{name}(ptr %p) {{\n"
                            f"%v = load i{bits}, ptr %p, align {align}\n"
                            f"%r = {op} i{bits} %v, {imm}\n"
                            f"store i{bits} %r, ptr %p, align {align}\nret void\n}}")
                        cases.append((name, bits, imm, op))
    return "\n".join(definitions), cases


@pytest.mark.parametrize("features", [
    "+sse2,+slow-unaligned-mem-16,+slow-unaligned-mem-32",
    "-sse2",
])
def test_wide_unaligned_memory_updates(run_cli, tmp_path, features):
    ir, cases = wide_updates_module()
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp",
                          "-combiner-reduce-load-op-store-width-force-narrowing-profitable",
                          "-mattr=" + features)
    for name, bits, imm, op in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p], None
        size, full = bits // 8, (1 << bits) - 1
        for seed in (full // 3, full):
            allocation = (ctypes.c_ubyte * 160)(*([0xcc] * 160))
            offset = 32 - ctypes.addressof(allocation) % 32
            ctypes.memmove(ctypes.byref(allocation, offset), seed.to_bytes(size, "little"), size)
            fn(ctypes.byref(allocation, offset))
            expected = seed & imm if op == "and" else seed | imm if op == "or" else seed ^ imm
            assert bytes(allocation) == b"\xcc" * offset + expected.to_bytes(size, "little") + b"\xcc" * (160 - offset - size), name


def test_replacement_with_shared_load_chain(run_cli, tmp_path):
    definitions, names = [], []
    for bits in (16, 32, 64):
        for order in (0, 1, 2):
            for extra_use in ("store", "load", "volatile"):
                name = f"shared_{bits}_{order}_{extra_use}"
                names.append((name, bits, extra_use))
                read = f"%v = load i{bits}, ptr %p, align 1"
                rhs = f"%b = load i{bits}, ptr %input, align 1"
                if extra_use == "load":
                    side = f"%unused = load volatile i{bits}, ptr %q, align 1, !alias.scope !2\nstore i{bits} %unused, ptr %out, align 1"
                else:
                    volatility = "volatile " if extra_use == "volatile" else ""
                    side = f"store {volatility}i{bits} 123, ptr %q, align 1, !alias.scope !2"
                prefix = ((read, side, rhs), (read, rhs, side), (rhs, read, side))[order]
                definitions.append(f"define void @{name}(ptr %p, ptr %q, ptr %input, ptr noalias %out, ptr %input2) {{\n"
                    + "\n".join(prefix) + f"\n%c = load i{bits}, ptr %input2, align 1, !noalias !2\n"
                    f"%both = xor i{bits} %b, %c\n%old = and i{bits} %v, -256\n"
                    f"%insert = and i{bits} %both, 255\n%r = or i{bits} %insert, %old\n"
                    f"store i{bits} %r, ptr %p, align 1, !noalias !2\nret void\n}}")
    ir = "\n".join(definitions) + '\n!0 = distinct !{!0, i1 false}\n!1 = distinct !{!1, !0, !"side"}\n!2 = !{!1}\n'
    lib = compile_library(run_cli, tmp_path, ir, "-O2", "-disable-cgp", "-combiner-topological-sorting=true", "-combiner-global-alias-analysis")
    for name, bits, extra_use in names:
        ty = {16: ctypes.c_uint16, 32: ctypes.c_uint32, 64: ctypes.c_uint64}[bits]
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p] * 5, None
        p, q, incoming, out, incoming2 = ty(0xabcd), ty(77), ty(0x4321), ty(0), ty(0x1234)
        fn(ctypes.byref(p), ctypes.byref(q), ctypes.byref(incoming), ctypes.byref(out), ctypes.byref(incoming2))
        assert p.value == 0xab15, name
        assert q.value == (77 if extra_use == "load" else 123), name
        assert out.value == (77 if extra_use == "load" else 0), name

import random


# ---- targeted: DAGCombiner__anonymous_namespace_DAGCombiner_visitVECTOR_SHUFFLE_llvm_SDNode_lambda_llvm_SDValue_llvm_SDValue_llvm_ArrayRef_int_1_operator_llvm_SDValue_llvm_SDValue_llvm_ArrayRef_int_const_lambda_int_1_operator_int_const_and7 ----
# CLI regressions for SelectionDAG vector-shuffle combinations.
def mask_DAGCombiner__anonymous_namespace_DAGCombiner_visitVECTOR_SHUFFLE_llvm_SDNode_lambda_llvm_SDValue_llvm_SDValue_llvm_ArrayRef_int_1_operator_llvm_SDValue_llvm_SDValue_llvm_ArrayRef_int_const_lambda_int_1_operator_int_const_and7(values):
    return '<' + ', '.join('i32 poison' if x < 0 else f'i32 {x}' for x in values) + '>'


def shuffle(ty, a, b, values):
    return f'shufflevector {ty} {a}, {ty} {b}, <{len(values)} x i32> {mask_DAGCombiner__anonymous_namespace_DAGCombiner_visitVECTOR_SHUFFLE_llvm_SDNode_lambda_llvm_SDValue_llvm_SDValue_llvm_ArrayRef_int_1_operator_llvm_SDValue_llvm_SDValue_llvm_ArrayRef_int_const_lambda_int_1_operator_int_const_and7(values)}'


def permute(a, b, indices):
    ab = a + b
    return [None if i < 0 else ab[i] for i in indices]


def unpack(data, bits):
    size = bits // 8
    return [int.from_bytes(data[i:i+size], 'little') for i in range(0, len(data), size)]


def pack(values, bits):
    size = bits // 8
    result = []
    for x in values:
        result.extend([None] * size if x is None else (x & ((1 << bits)-1)).to_bytes(size, 'little'))
    return result


class Module:
    def __init__(self):
        self.definitions = []
        self.cases = []

    def add(self, body, bits, n, oracle):
        name = f'shuffle_case_{len(self.cases)}'
        self.definitions.append(f'''define void @{name}(ptr %p, ptr %q, ptr %s, ptr %out, i32 %index) {{
{body}
store <{n} x i{bits}> %result, ptr %out, align 1
ret void
}}''')
        self.cases.append((name, n * bits // 8, oracle))

    def ir(self):
        return '\n'.join(self.definitions)


def nested_module_DAGCombiner__anonymous_namespace_DAGCombiner_visitVECTOR_SHUFFLE_llvm_SDNode_lambda_llvm_SDValue_llvm_SDValue_llvm_ArrayRef_int_1_operator_llvm_SDValue_llvm_SDValue_llvm_ArrayRef_int_const_lambda_int_1_operator_int_const_and7():
    m = Module()
    rng = random.Random(29414)
    for n, bits in ((4, 32), (8, 16), (16, 8), (2, 64), (8, 32), (4, 64), (3, 32), (6, 16)):
        ty = f'<{n} x i{bits}>'
        loads = f'%a = load {ty}, ptr %p, align 1\n%b = load {ty}, ptr %q, align 1\n%c = load {ty}, ptr %s, align 1'
        masks = [list(reversed(range(n))), [(i * 3 + 1) % (2*n) for i in range(n)],
                 [i//2 + (n if i%2 else 0) for i in range(n)],
                 [n-1 if i%2 else i for i in range(n)]]
        masks += [[rng.randrange(2*n) for _ in range(n)] for _ in range(6)]
        for j, inner in enumerate(masks):
            outer = masks[(j+3) % len(masks)]
            for form in ('nested', 'unary', 'left', 'right', 'both', 'shared'):
                b = loads + '\n%x = ' + shuffle(ty, '%a', '%b', inner)
                if form in ('nested', 'unary', 'shared'):
                    other = 'poison' if form == 'unary' else '%c'
                    usemask = [x % n for x in outer] if form == 'unary' else outer
                    b += '\n%result = ' + shuffle(ty, '%x', other, usemask)
                    if form == 'shared':
                        b += f'\nstore volatile {ty} %x, ptr %s, align 1'
                    def oracle(p, q, s, idx, inner=inner, outer=usemask, unary=form=='unary', bits=bits, n=n):
                        a,b,c = (unpack(x[:n*bits//8], bits) for x in (p,q,s))
                        return pack(permute(permute(a,b,inner), [None]*n if unary else c, outer), bits)
                else:
                    # Keep non-splat arithmetic around each input so the shuffle
                    # can distribute through an actual pair of binary nodes.
                    left = '%x' if form != 'right' else '%a'
                    right = '%x' if form == 'right' else '%b'
                    b += f'\n%u = add {ty} {left}, {right}'
                    if form == 'both':
                        b += '\n%y = ' + shuffle(ty, '%b', '%c', list(reversed(inner)))
                        b += f'\n%v = add {ty} %y, %c'
                        other = '%v'
                    else:
                        other = 'poison'
                    usemask = outer if form == 'both' else [x % n for x in outer]
                    b += '\n%result = ' + shuffle(ty, '%u', other, usemask)
                    def oracle(p,q,s,idx,inner=inner,outer=usemask,form=form,bits=bits,n=n):
                        a,b,c = (unpack(x[:n*bits//8], bits) for x in (p,q,s))
                        x = permute(a,b,inner)
                        u = [v+w for v,w in zip(a,x)] if form=='right' else [v+w for v,w in zip(x,b)]
                        v = [z+w for z,w in zip(permute(b,c,list(reversed(inner))),c)] if form=='both' else [None]*n
                        return pack(permute(u,v,outer),bits)
                m.add(b,bits,n,oracle)
    return m


def bitcast_module():
    m = Module()
    rng = random.Random(29753)
    for total in (64, 128, 256):
        for innerbits in (8, 16, 32, 64):
            for bits in (8, 16, 32, 64):
                if bits == innerbits:
                    continue
                ni,n = total//innerbits,total//bits
                if ni < 2 or n < 2:
                    continue
                it,ty = f'<{ni} x i{innerbits}>',f'<{n} x i{bits}>'
                for shared in (False,True):
                    im = [rng.randrange(2*ni) for _ in range(ni)]
                    om = [rng.randrange(n) for _ in range(n)]
                    b = f'%a = load {it}, ptr %p, align 1\n%b = load {it}, ptr %q, align 1'
                    b += '\n%x = ' + shuffle(it,'%a','%b',im)
                    b += f'\n%cast = bitcast {it} %x to {ty}'
                    b += '\n%result = ' + shuffle(ty,'%cast','poison',om)
                    if shared:
                        b += f'\nstore volatile {it} %x, ptr %s, align 1'
                    def oracle(p,q,s,idx,im=im,om=om,ib=innerbits,bits=bits,total=total,n=n):
                        raw = pack(permute(unpack(p[:total//8],ib),unpack(q[:total//8],ib),im),ib)
                        return pack(permute(unpack(bytes(raw),bits),[None]*n,om),bits)
                    m.add(b,bits,n,oracle)
                # Shuffle two bitcast operands directly.
                om = [(i ^ 1) % n + (n if i%3==0 else 0) for i in range(n)]
                b = f'%a = load {it}, ptr %p, align 1\n%b = load {it}, ptr %q, align 1\n%aa = bitcast {it} %a to {ty}\n%bb = bitcast {it} %b to {ty}\n%result = ' + shuffle(ty,'%aa','%bb',om)
                def direct(p,q,s,idx,om=om,bits=bits,total=total):
                    return pack(permute(unpack(p[:total//8],bits),unpack(q[:total//8],bits),om),bits)
                m.add(b,bits,n,direct)
    return m


def splat_module():
    m = Module()
    for n,bits in ((4,32),(8,16),(16,8),(2,64),(8,32),(3,32)):
        ty = f'<{n} x i{bits}>'
        loads = f'%a = load {ty}, ptr %p, align 1\n%b = load {ty}, ptr %q, align 1\n%scalar = load i{bits}, ptr %s, align 1'
        for src in ('insert','variable','binop','shared','scalar','constant'):
            for lane in range(n):
                if src in ('insert','variable','scalar'):
                    idx = '%index' if src=='variable' else str(lane if src=='insert' else 0)
                    b = f'%v = insertelement {ty} '+('poison' if src=='scalar' else '%a')+f', i{bits} %scalar, i32 {idx}'
                elif src=='constant':
                    b = f'%v = insertelement {ty} '+ '<'+', '.join(f'i{bits} {j+7}' for j in range(n))+f'>, i{bits} %scalar, i32 0'
                else:
                    b = f'%v = add {ty} %a, %b'
                b = loads+'\n'+b+'\n%result = '+shuffle(ty,'%v','poison',[lane]*n)
                if src=='shared':
                    b += f'\nstore volatile {ty} %v, ptr %s, align 1'
                def oracle(p,q,s,idx,src=src,lane=lane,bits=bits,n=n):
                    a,b = (unpack(x[:n*bits//8],bits) for x in (p,q))
                    scalar = unpack(s[:bits//8],bits)[0]
                    if src in ('insert','variable'): value=scalar if src=='insert' or lane==idx else a[lane]
                    elif src=='scalar': value=scalar if lane==0 else None
                    elif src=='constant': value=scalar if lane==0 else lane+7
                    else: value=a[lane]+b[lane]
                    return pack([value]*n,bits)
                m.add(b,bits,n,oracle)
    return m


BUILDERS = {'nested': nested_module_DAGCombiner__anonymous_namespace_DAGCombiner_visitVECTOR_SHUFFLE_llvm_SDNode_lambda_llvm_SDValue_llvm_SDValue_llvm_ArrayRef_int_1_operator_llvm_SDValue_llvm_SDValue_llvm_ArrayRef_int_const_lambda_int_1_operator_int_const_and7, 'bitcast': bitcast_module, 'splat': splat_module}


@pytest.mark.parametrize('family', BUILDERS)
@pytest.mark.parametrize('cpu', ['x86-64','haswell'])
def test_shuffle_values(run_cli, tmp_path, family, cpu):
    m = BUILDERS[family]()
    lib = compile_library(run_cli,tmp_path,m.ir(),'-O2','-disable-cgp', '-mcpu='+cpu,'-verify-machineinstrs')
    array = ctypes.c_ubyte * 128
    for name,size,oracle in m.cases:
        fn = getattr(lib,name)
        fn.argtypes = [ctypes.c_void_p]*4 + [ctypes.c_uint32]
        fn.restype = None
        for seed,idx in ((0,0),(197,1)):
            p,q,s = (bytes((j*k+seed+d)&255 for j in range(128)) for k,d in ((19,3),(37,11),(53,17)))
            pp,qq,ss,out = array(*p),array(*q),array(*s),array(*([0xcc]*128))
            fn(pp,qq,ss,out,idx)
            expected = oracle(p,q,s,idx)
            assert len(expected)==size
            assert all(v is None or out[i]==v for i,v in enumerate(expected)), (name,family,cpu,idx)
            assert bytes(out)[size:]==bytes([0xcc]*(128-size)),name
            assert bytes(pp)==p and bytes(qq)==q,name


@pytest.mark.parametrize('cpu', ['pentium4','core2','skylake-avx512'])
@pytest.mark.parametrize('family', BUILDERS)
def test_shuffle_assembly(run_cli, cpu, family):
    m = BUILDERS[family]()
    triple = 'i386-unknown-linux-gnu' if cpu == 'pentium4' else 'x86_64-unknown-linux-gnu'
    result = run_cli('-mtriple='+triple,'-mcpu='+cpu,'-O2','-fast-isel=false','-disable-cgp','-verify-machineinstrs','-o','-','-',stdin=m.ir(),timeout=90)
    assert result.exit_code==0,result.stderr
    for name,_,_ in m.cases:
        assert re.search(r'^'+name+r':',result.stdout,re.MULTILINE),name
    assert re.search(r'\bret[ql]\b',result.stdout)


def overflow_module():
    declarations, definitions, names = set(), [], []
    for n in (2,4,8,16,32,64):
        flag = f'<{n} x i1>'
        for bits0,bits1 in ((32,32),(1,32),(32,1),(8,16),(1,1)):
            for form in ('splat','flags','mixed','right_splat'):
                name = f'overflow_shuffle_{len(names)}'
                names.append(name)
                b = []
                for j,bits in enumerate((bits0,bits1)):
                    ty = f'<{n} x i{bits}>'
                    intrinsic = f'llvm.uadd.with.overflow.v{n}i{bits}'
                    declarations.add(f'declare {{ {ty}, {flag} }} @{intrinsic}({ty}, {ty})')
                    p = '%p' if j==0 else '%q'
                    b += [f'%a{j} = load {ty}, ptr {p}, align 1',
                          f'%b{j} = load {ty}, ptr %s, align 1',
                          f'%ov{j} = call {{ {ty}, {flag} }} @{intrinsic}({ty} %a{j}, {ty} %b{j})',
                          f'%sum{j} = extractvalue {{ {ty}, {flag} }} %ov{j}, 0',
                          f'%flag{j} = extractvalue {{ {ty}, {flag} }} %ov{j}, 1',
                          f'store volatile {ty} %sum{j}, ptr %s, align 1']
                left,right = '%flag0','%flag1'
                indices = [i//2 + (n if i%2 else 0) for i in range(n)]
                if form=='splat':
                    indices = [n-1]*n
                    right = 'poison'
                elif form=='right_splat':
                    indices = [n-1]*n
                    left,right = '%flag1','poison'
                elif form=='mixed' and bits0==1:
                    left = '%sum0'
                b += ['%shuf = '+shuffle(flag,left,right,indices),
                      f'%ext = sext {flag} %shuf to <{n} x i8>',
                      f'store <{n} x i8> %ext, ptr %out, align 1','ret void']
                definitions.append(f'define void @{name}(ptr %p, ptr %q, ptr %s, ptr %out) {{\n'+'\n'.join(b)+'\n}')
    return '\n'.join(sorted(declarations)+definitions),names


@pytest.mark.parametrize('cpu', ['x86-64','haswell','skylake-avx512','knl'])
def test_overflow_result_shuffle_assembly(run_cli,cpu):
    ir,names = overflow_module()
    result = run_cli('-mtriple=x86_64-unknown-linux-gnu','-mcpu='+cpu,'-O2','-fast-isel=false','-disable-cgp','-verify-machineinstrs','-o','-','-',stdin=ir,timeout=90)
    assert result.exit_code==0,result.stderr
    for name in names:
        assert re.search(r'^'+name+r':',result.stdout,re.MULTILINE),name
    assert re.search(r'\b(?:v?padd\w*|kadd\w*|add\w*)\b',result.stdout)


def boundary_module():
    """Preserve unusual use counts, undef lanes, and extension/truncation pairs."""
    declarations,defs,names = set(),[],[]
    def add(body):
        name=f'boundary_shuffle_{len(names)}'
        names.append(name)
        defs.append(f'define void @{name}(ptr %p, ptr %q, ptr %s, ptr %out) {{\n{body}\nret void\n}}')
    for n,bits in ((4,32),(8,16),(16,8),(8,32),(4,64),(16,32),(64,1)):
        ty=f'<{n} x i{bits}>'
        loads=f'%a = load {ty}, ptr %p, align 1\n%b = load {ty}, ptr %q, align 1\n%c = load {ty}, ptr %s, align 1'
        # A shared right-hand binop makes N->isOnlyUserOf(N1) fail.
        outer=[i//2+(n if i%2 else 0) for i in range(n)]
        body=loads+f'\n%x = add {ty} %a, %b\n%y = add {ty} %b, %c\n%r = '+shuffle(ty,'%x','%y',outer)
        add(body+f'\nstore volatile {ty} %y, ptr %s, align 1\nstore {ty} %r, ptr %out, align 1')
        for undef in ('undef','poison'):
            for op in ('add','sub','and','mul'):
                for mode in range(4):
                    im=[i if i%2==0 else -1 for i in range(n)]
                    if mode==1: im=[n-1 if i%2==0 else -1 for i in range(n)]
                    if mode==2: im=[-1 if i<n//2 else i for i in range(n)]
                    if mode==3: im=[-1 if i<n//2 else i+n for i in range(n)]
                    om=[(2*i+1)%n for i in range(n)]
                    body=loads+'\n%x = '+shuffle(ty,'%a','%b',im)
                    body+=f'\n%y = {op} {ty} %x, %c\n%r = '+shuffle(ty,'%y',undef,om)
                    add(body+f'\nstore {ty} %r, ptr %out, align 1')
        if bits==1: continue
        for scale in (2,4):
            if n%scale or n//scale<2: continue
            wide=f'<{n//scale} x i{bits*scale}>'
            # These two unary masks first create an extend-in-register, then
            # pack its low pieces back into the original vector type.
            em=[i//scale if i%scale==0 else -1 for i in range(n)]
            tm=[i*scale if i<n//scale else -1 for i in range(n)]
            for shared in (False,True):
                body=loads+'\n%e = '+shuffle(ty,'%a','poison',em)
                body+='\n%r = '+shuffle(ty,'%e','poison',tm)
                if shared: body+=f'\nstore volatile {ty} %e, ptr %s, align 1'
                add(body+f'\nstore {ty} %r, ptr %out, align 1')
            narrow=f'<{n//scale} x i{bits}>'
            for ext in ('zext','sext'):
                body=f'%a = load {narrow}, ptr %p, align 1\n%e = {ext} {narrow} %a to {wide}\n%bc = bitcast {wide} %e to {ty}\n%r = '+shuffle(ty,'%bc','poison',tm)
                add(body+f'\nstore {ty} %r, ptr %out, align 1')
    # Match a flag result without another user of the multi-result node.
    for n in (4,8,16,32,64):
        flag=f'<{n} x i1>'
        for bits0,bits1 in ((1,32),(32,1),(32,32),(1,1)):
            for mixed in (False,True):
                b=[]
                for j,bits in enumerate((bits0,bits1)):
                    ty=f'<{n} x i{bits}>'
                    intrinsic=f'llvm.uadd.with.overflow.v{n}i{bits}'
                    declarations.add(f'declare {{ {ty}, {flag} }} @{intrinsic}({ty}, {ty})')
                    b += [f'%a{j} = load {ty}, ptr '+('%p' if j==0 else '%q')+', align 1',
                          f'%b{j} = load {ty}, ptr %s, align 1',
                          f'%ov{j} = call {{ {ty}, {flag} }} @{intrinsic}({ty} %a{j}, {ty} %b{j})',
                          f'%f{j} = extractvalue {{ {ty}, {flag} }} %ov{j}, '+('0' if mixed and bits==1 else '1')]
                b+=['%r = '+shuffle(flag,'%f0','%f1',[i//2+(n if i%2 else 0) for i in range(n)]),f'store {flag} %r, ptr %out, align 1']
                add('\n'.join(b))
    return '\n'.join(sorted(declarations)+defs),names


@pytest.mark.parametrize('cpu', ['x86-64','haswell','skylake-avx512'])
@pytest.mark.parametrize('sorting', ['true','false'])
def test_shuffle_combiner_boundaries(run_cli,cpu,sorting):
    ir,names=boundary_module()
    result=run_cli('-mtriple=x86_64-unknown-linux-gnu','-mcpu='+cpu,'-O2','-fast-isel=false','-disable-cgp','-verify-machineinstrs','-combiner-topological-sorting='+sorting,'-o','-','-',stdin=ir,timeout=90)
    assert result.exit_code==0,result.stderr
    for name in names:
        assert re.search(r'^'+name+r':',result.stdout,re.MULTILINE),name
    assert 'retq' in result.stdout


def odd_lane_module():
    defs,names=[],[]
    for ni,ib,bits in ((4,24,16),(4,48,32),(8,24,16),(4,40,16),(6,16,8),(3,32,16),(4,80,32)):
        n=ni*ib//bits
        it,ty=f'<{ni} x i{ib}>',f'<{n} x i{bits}>'
        for variant in range(4):
            name=f'odd_lane_shuffle_{len(names)}'
            names.append(name)
            indices=[(i*3+1)%(2*n) for i in range(n)]
            b=f'%a = load {it}, ptr %p, align 1\n%b = load {it}, ptr %q, align 1'
            if variant in (1,3):
                b+='\n%inner = '+shuffle(it,'%a','%b',[(i+1)%ni for i in range(ni)])
                a='%inner'
            else: a='%a'
            b+=f'\n%aa = bitcast {it} {a} to {ty}\n%bb = bitcast {it} %b to {ty}'
            right='poison' if variant>1 else '%bb'
            if variant>1: indices=[i%n for i in indices]
            b+='\n%r = '+shuffle(ty,'%aa',right,indices)
            b+=f'\nstore {ty} %r, ptr %out, align 1\nret void'
            defs.append(f'define void @{name}(ptr %p, ptr %q, ptr %out) {{\n{b}\n}}')
    return '\n'.join(defs),names


@pytest.mark.parametrize('sorting', ['true','false'])
def test_non_power_of_two_bitcast_lanes(run_cli,sorting):
    ir,names=odd_lane_module()
    result=run_cli('-mtriple=x86_64-unknown-linux-gnu','-mcpu=haswell','-O2','-fast-isel=false','-disable-cgp','-verify-machineinstrs','-combiner-topological-sorting='+sorting,'-o','-','-',stdin=ir,timeout=90)
    assert result.exit_code==0,result.stderr
    for name in names:
        assert re.search(r'^'+name+r':',result.stdout,re.MULTILINE),name
    assert 'retq' in result.stdout


def shift_pair_module():
    defs,names=[],[]
    for n,bits in ((4,32),(2,64),(8,16),(16,8),(8,32),(16,32),(4,64)):
        ty=f'<{n} x i{bits}>'
        loads=f'%a = load {ty}, ptr %p, align 1\n%b = load {ty}, ptr %q, align 1\n%c = load {ty}, ptr %s, align 1'
        splat=lambda x:'<'+', '.join(f'i{bits} {x}' for _ in range(n))+'>'
        for op in ('shl','lshr','ashr','sub','xor','add'):
            for form in ('shared_right','shared_left','multiply_right','multiply_left','constant_right','constant_left'):
                if form.startswith('multiply') and op!='shl': continue
                for shape in (0,1,2):
                    name=f'shift_pair_{len(names)}'
                    names.append(name)
                    b=loads+f'\n%amt = and {ty} %c, {splat(bits-1)}'
                    rhs='%amt' if op in ('shl','lshr','ashr') else '%c'
                    b+=f'\n%x = {op} {ty} %a, {rhs}'
                    if form.startswith('multiply'):
                        b+=f'\n%y = mul {ty} %b, {splat(4)}'
                    elif form.startswith('constant'):
                        b+=f'\n%y = {op} {ty} %b, {splat(2)}'
                    else:
                        b+=f'\n%y = {op} {ty} %b, {rhs}'
                    a,c=('%y','%x') if form.endswith('left') else ('%x','%y')
                    indices=([i//2+(n if i%2 else 0) for i in range(n)] if shape==0 else
                             [i if i%2 else (i+n+1)%(2*n) for i in range(n)] if shape==1 else
                             [(i+1)%n if i<n//2 else (i+n-1) for i in range(n)])
                    b+='\n%r = '+shuffle(ty,a,c,indices)
                    if form.startswith('shared'): b+=f'\nstore volatile {ty} %y, ptr %s, align 1'
                    b+=f'\nstore {ty} %r, ptr %out, align 1\nret void'
                    defs.append(f'define void @{name}(ptr %p, ptr %q, ptr %s, ptr %out) {{\n{b}\n}}')
    return '\n'.join(defs),names


@pytest.mark.parametrize('cpu', ['x86-64','haswell','skylake-avx512'])
@pytest.mark.parametrize('sorting', ['true','false'])
def test_shift_amount_and_shared_binop_types(run_cli,cpu,sorting):
    ir,names=shift_pair_module()
    result=run_cli('-mtriple=x86_64-unknown-linux-gnu','-mcpu='+cpu,'-O2','-fast-isel=false','-disable-cgp','-verify-machineinstrs','-combiner-topological-sorting='+sorting,'-o','-','-',stdin=ir,timeout=90)
    assert result.exit_code==0,result.stderr
    for name in names:
        assert re.search(r'^'+name+r':',result.stdout,re.MULTILINE),name
    assert 'retq' in result.stdout


def mask_register_bitcasts():
    defs,names=[],[]
    rng=random.Random(29784)
    for n in (4,8,16,32,64):
        ty=f'<{n} x i1>'
        for ib in (2,4,8,16,32):
            if n%ib or n//ib<2: continue
            ni=n//ib
            it=f'<{ni} x i{ib}>'
            for shape in range(5):
                name=f'mask_register_cast_{len(names)}'
                names.append(name)
                im=[rng.randrange(2*ni) for _ in range(ni)]
                if shape==1: im=list(reversed(range(ni)))
                om=[rng.randrange(n) for _ in range(n)]
                if shape==2: om=[(i+1)%n for i in range(n)]
                if shape==3: om=[n-1-i if i%2 else -1 for i in range(n)]
                if shape==4: om=[(i*3+1)%n for i in range(n)]
                body=f'%a = load {it}, ptr %p, align 1\n%b = load {it}, ptr %q, align 1\n%inner = '+shuffle(it,'%a','%b',im)
                body+=f'\n%bc = bitcast {it} %inner to {ty}\n%r = '+shuffle(ty,'%bc','poison',om)
                body+=f'\nstore {ty} %r, ptr %out, align 1\nret void'
                defs.append(f'define void @{name}(ptr %p, ptr %q, ptr %out) {{\n{body}\n}}')
    return '\n'.join(defs),names


@pytest.mark.parametrize('cpu', ['skylake-avx512','knl'])
@pytest.mark.parametrize('sorting', ['true','false'])
def test_bitcast_shuffles_on_legal_mask_registers(run_cli,cpu,sorting):
    ir,names=mask_register_bitcasts()
    result=run_cli('-mtriple=x86_64-unknown-linux-gnu','-mcpu='+cpu,'-O2','-fast-isel=false','-disable-cgp','-verify-machineinstrs','-combiner-topological-sorting='+sorting,'-o','-','-',stdin=ir,timeout=90)
    assert result.exit_code==0,result.stderr
    for name in names:
        assert re.search(r'^'+name+r':',result.stdout,re.MULTILINE),name
    assert 'retq' in result.stdout


def scalar_source_module():
    defs,names=[],[]
    for n,bits,elem in ((4,32,'i32'),(4,32,'float'),(2,64,'double'),(8,16,'i16'),(8,32,'i32'),(16,32,'float')):
        ty=f'<{n} x {elem}>'
        for construction in ('insert','smallvector','subvector','splat_binop'):
            for lane in range(n):
                name=f'scalar_source_{len(names)}'
                names.append(name)
                b=f'%a = load {ty}, ptr %p, align 1\n%s = load {elem}, ptr %q, align 1'
                if construction=='insert':
                    b+=f'\n%x = insertelement {ty} poison, {elem} %s, i32 0'
                elif construction=='smallvector':
                    st=f'<1 x {elem}>'
                    b+=f'\n%small = load {st}, ptr %q, align 1\n%x = shufflevector {st} %small, {st} poison, <{n} x i32> '+mask_DAGCombiner__anonymous_namespace_DAGCombiner_visitVECTOR_SHUFFLE_llvm_SDNode_lambda_llvm_SDValue_llvm_SDValue_llvm_ArrayRef_int_1_operator_llvm_SDValue_llvm_SDValue_llvm_ArrayRef_int_const_lambda_int_1_operator_int_const_and7([0]+[-1]*(n-1))
                elif construction=='subvector':
                    st=f'<{n//2} x {elem}>'
                    b+=f'\n%small = load {st}, ptr %q, align 1\n%x = shufflevector {st} %small, {st} poison, <{n} x i32> '+mask_DAGCombiner__anonymous_namespace_DAGCombiner_visitVECTOR_SHUFFLE_llvm_SDNode_lambda_llvm_SDValue_llvm_SDValue_llvm_ArrayRef_int_1_operator_llvm_SDValue_llvm_SDValue_llvm_ArrayRef_int_const_lambda_int_1_operator_int_const_and7(list(range(n//2))+[-1]*(n//2))
                else:
                    op='fadd' if elem in ('float','double') else 'add'
                    b+=f'\n%x = {op} {ty} %a, %a'
                # Single-lane insertion with a nonzero source lane.
                indices=list(range(n,2*n))
                indices[0]=lane
                b+='\n%ins = '+shuffle(ty,'%x','%a',indices)
                b+='\n%splat = '+shuffle(ty,'%x','poison',[lane]*n)
                b+=f'\nstore {ty} %ins, ptr %out, align 1\nstore volatile {ty} %splat, ptr %p, align 1\nret void'
                defs.append(f'define void @{name}(ptr %p, ptr %q, ptr %out) {{\n{b}\n}}')
    return '\n'.join(defs),names


@pytest.mark.parametrize('cpu', ['x86-64','haswell','skylake-avx512'])
@pytest.mark.parametrize('sorting', ['true','false'])
def test_scalar_sources_and_undefined_upper_lanes(run_cli,cpu,sorting):
    ir,names=scalar_source_module()
    result=run_cli('-mtriple=x86_64-unknown-linux-gnu','-mcpu='+cpu,'-O2','-fast-isel=false','-disable-cgp','-verify-machineinstrs','-combiner-topological-sorting='+sorting,'-o','-','-',stdin=ir,timeout=90)
    assert result.exit_code==0,result.stderr
    for name in names:
        assert re.search(r'^'+name+r':',result.stdout,re.MULTILINE),name
    assert 'retq' in result.stdout


@pytest.mark.parametrize('sorting', ['true','false'])
def test_scalar_bitcasts_padded_to_vector(run_cli,sorting):
    defs,names=[],[]
    for n,elem in ((4,'i32'),(4,'float'),(2,'i64'),(2,'double'),(8,'i16'),(16,'i8'),(8,'i32'),(16,'i32')):
        ty=f'<{n} x {elem}>'
        st=f'<1 x {elem}>'
        for lane in range(n):
            for mode in ('splat','insert','shared_insert','extract_splat_first','extract_splat_late'):
                name=f'padded_scalar_{len(names)}'
                names.append(name)
                b=f'%s = load {elem}, ptr %q, align 1\n%small = bitcast {elem} %s to {st}\n%padded = shufflevector {st} %small, {st} poison, <{n} x i32> '+mask_DAGCombiner__anonymous_namespace_DAGCombiner_visitVECTOR_SHUFFLE_llvm_SDNode_lambda_llvm_SDValue_llvm_SDValue_llvm_ArrayRef_int_1_operator_llvm_SDValue_llvm_SDValue_llvm_ArrayRef_int_const_lambda_int_1_operator_int_const_and7([0]+[-1]*(n-1))
                if mode=='extract_splat_first':
                    b+=f'\n%e = extractelement {ty} %padded, i32 0\nstore volatile {elem} %e, ptr %p, align 1'
                if mode=='splat' or mode.startswith('extract_splat'):
                    b+='\n%r = '+shuffle(ty,'%padded','poison',[lane]*n)
                else:
                    b+=f'\n%a = load {ty}, ptr %p, align 1'
                    indices=list(range(n,2*n));indices[0]=lane
                    b+='\n%r = '+shuffle(ty,'%padded','%a',indices)
                if mode=='extract_splat_late':
                    b+=f'\n%e = extractelement {ty} %padded, i32 0\nstore volatile {elem} %e, ptr %p, align 1'
                if mode=='shared_insert':
                    b+=f'\nstore volatile {ty} %padded, ptr %q, align 1'
                b+=f'\nstore {ty} %r, ptr %out, align 1\nret void'
                defs.append(f'define void @{name}(ptr %p, ptr %q, ptr %out) {{\n{b}\n}}')
    result=run_cli('-mtriple=x86_64-unknown-linux-gnu','-mcpu=haswell','-O2','-fast-isel=false','-disable-cgp','-verify-machineinstrs','-combiner-topological-sorting='+sorting,'-o','-','-',stdin='\n'.join(defs),timeout=90)
    assert result.exit_code==0,result.stderr
    for name in names:
        assert re.search(r'^'+name+r':',result.stdout,re.MULTILINE),name
    assert 'retq' in result.stdout

# ---- targeted: DAGCombiner__anonymous_namespace_LoadedSlice_canMergeExpensiveCrossRegisterBankCopy_const_and8 ----
# Load slices and adjacent memory operations through llc's public IR input.
def scalar_slices():
    functions = []
    for bits in (16, 32, 64):
        small = bits // 2
        for multiple in (False, True):
            name = f"split_{bits}_{int(multiple)}"
            extra = f"%m = mul i{small} %lo, 7\n" if multiple else ""
            result = f"%r = add i{small} %sum, %m" if multiple else f"%r = add i{small} %sum, 3"
            functions.append(f"""
define i{small} @{name}(ptr %p) {{
  %v = load i{bits}, ptr %p, align 1
  %lo = trunc i{bits} %v to i{small}
  %s = lshr i{bits} %v, {small}
  %hi = trunc i{bits} %s to i{small}
  {extra}
  %sum = add i{small} %lo, %hi
  {result}
  ret i{small} %r
}}
""")
    functions.append("""
define float @float_halves(ptr %p) {
  %v = load i64, ptr %p, align 1
  %lo = trunc i64 %v to i32
  %s = lshr i64 %v, 32
  %hi = trunc i64 %s to i32
  %a = bitcast i32 %lo to float
  %b = bitcast i32 %hi to float
  %r = fadd float %a, %b
  ret float %r
}
define float @float_quarters(ptr %p) {
  %v = load i64, ptr %p, align 1
  %s0 = lshr i64 %v, 8
  %s1 = lshr i64 %v, 40
  %lo = trunc i64 %s0 to i16
  %hi = trunc i64 %s1 to i16
  %a = uitofp i16 %lo to float
  %b = uitofp i16 %hi to float
  %r = fadd float %a, %b
  ret float %r
}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("stress", [False, True])
def test_scalar_load_slices(run_cli, tmp_path, stress):
    options = ["-O2", "-disable-cgp"]
    if stress:
        options.append("-combiner-stress-load-slicing")
    lib = compile_library(run_cli, tmp_path, scalar_slices(), *options)
    for bits in (16, 32, 64):
        small = bits // 2
        mask = (1 << small) - 1
        for multiple in (False, True):
            fn = getattr(lib, f"split_{bits}_{int(multiple)}")
            fn.argtypes = [ctypes.c_void_p]
            fn.restype = {8: ctypes.c_uint8, 16: ctypes.c_uint16, 32: ctypes.c_uint32}[small]
            for value in (0, (1 << bits) - 1, 0x123456789ABCDEF0 & ((1 << bits) - 1)):
                data = ctypes.create_string_buffer(value.to_bytes(bits // 8, "little"))
                lo, hi = value & mask, value >> small
                expected = lo + hi + (lo * 7 if multiple else 3)
                assert fn(data) == expected & mask
    fn = lib.float_halves
    fn.argtypes = [ctypes.c_void_p]
    fn.restype = ctypes.c_float
    for a, b in ((1.25, 2.5), (-7.0, 3.0), (0.0, -0.5)):
        data = ctypes.create_string_buffer(struct.pack("<ff", a, b))
        assert fn(data) == a + b
    fn = lib.float_quarters
    fn.argtypes = [ctypes.c_void_p]
    fn.restype = ctypes.c_float
    data = ctypes.create_string_buffer(bytes(range(8)))
    assert fn(data) == float(0x0201 + 0x0605)


def copy_pairs():
    functions = []
    for nt in (0, 1, 2, 3):
        for volatile in (False, True):
            v = "volatile " if volatile else ""
            functions.append(f"""
define void @copy_{nt}_{int(volatile)}(ptr noalias %p, ptr noalias %q) {{
  %p1 = getelementptr i32, ptr %p, i64 1
  %q1 = getelementptr i32, ptr %q, i64 1
  %a = load {v}i32, ptr %p, align 4{', !nontemporal !0' if nt & 1 else ''}
  %b = load {v}i32, ptr %p1, align 4{', !nontemporal !0' if nt & 2 else ''}
  store i32 %a, ptr %q, align 4
  store i32 %b, ptr %q1, align 4
  ret void
}}
""")
    return "\n".join(functions) + "\n!0 = !{i32 1}\n"


def test_store_merging_load_flags(run_cli, tmp_path):
    lib = compile_library(run_cli, tmp_path, copy_pairs(), "-O2", "-disable-cgp")
    for nt in range(4):
        for volatile in (False, True):
            fn = getattr(lib, f"copy_{nt}_{int(volatile)}")
            fn.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            fn.restype = None
            src = (ctypes.c_uint32 * 2)(0xDEADBEEF, 0x12345678)
            dst = (ctypes.c_uint32 * 4)(3, 5, 7, 11)
            fn(src, dst)
            assert list(dst) == [0xDEADBEEF, 0x12345678, 7, 11]


@pytest.mark.parametrize("cpu", ["x86-64", "skylake-avx512", "sapphirerapids"])
@pytest.mark.parametrize("topological", [False, True])
def test_vector_truncation_loads(run_cli, cpu, topological):
    functions = []
    for lanes in (2, 4, 8, 16):
        for wide, narrow in ((64, 32), (32, 16), (16, 8), (32, 1)):
            src, dst = f"<{lanes} x i{wide}>", f"<{lanes} x i{narrow}>"
            functions.append(f"""
define void @vector_{lanes}_{wide}_{narrow}(ptr %p, ptr %out) {{
  %v = load {src}, ptr %p, align 1
  %t = trunc {src} %v to {dst}
  store volatile {dst} %t, ptr %out, align 1
  ret void
}}
""")
    result = run_cli("-mtriple=x86_64", f"-mcpu={cpu}", "-O2", "-disable-cgp",
                     f"-combiner-topological-sorting={str(topological).lower()}",
                     "-o", "-", stdin="\n".join(functions), timeout=90)
    assert result.exit_code == 0, result.stderr
    for lanes in (2, 4, 8, 16):
        assert f"vector_{lanes}_64_32:" in result.stdout
    assert "retq" in result.stdout


@pytest.mark.parametrize("cpu", ["knl", "skylake-avx512"])
@pytest.mark.parametrize("topological", [False, True])
@pytest.mark.parametrize("nontemporal", [False, True])
def test_sliced_mask_register_copies(run_cli, cpu, topological, nontemporal):
    functions = []
    for width in (8, 16, 32):
        vector = f"<{width} x i1>"
        functions.append(f"""
declare x86_regcallcc void @consume_{width}({vector}, {vector})
define void @mask_pair_{width}(ptr %p) {{
  %v = load i{width * 2}, ptr %p, align 16{', !nontemporal !0' if nontemporal else ''}
  %lo = trunc i{width * 2} %v to i{width}
  %s = lshr i{width * 2} %v, {width}
  %hi = trunc i{width * 2} %s to i{width}
  %a = bitcast i{width} %lo to {vector}
  %b = bitcast i{width} %hi to {vector}
  call x86_regcallcc void @consume_{width}({vector} %a, {vector} %b)
  ret void
}}
""")
        if width <= 16:
            lanes = width
            element = 512 // lanes
            ty = f"<{lanes} x i{element}>"
            functions.append(f"""
define {ty} @select_pair_{width}(ptr %p, {ty} %x, {ty} %y, {ty} %z) {{
  %v = load i{width * 2}, ptr %p, align 16{', !nontemporal !0' if nontemporal else ''}
  %lo = trunc i{width * 2} %v to i{width}
  %s = lshr i{width * 2} %v, {width}
  %hi = trunc i{width * 2} %s to i{width}
  %a = bitcast i{width} %lo to {vector}
  %b = bitcast i{width} %hi to {vector}
  %sel0 = select {vector} %a, {ty} %x, {ty} %y
  %sel1 = select {vector} %b, {ty} %sel0, {ty} %z
  ret {ty} %sel1
}}
""")
    result = run_cli("-mtriple=x86_64", f"-mcpu={cpu}", "-O2", "-disable-cgp",
                     f"-combiner-topological-sorting={str(topological).lower()}",
                     "-o", "-", stdin="\n".join(functions) + "\n!0 = !{i32 1}\n", timeout=90)
    assert result.exit_code == 0, result.stderr
    assert "consume_8" in result.stdout
    assert "select_pair_8:" in result.stdout
    assert "kmov" in result.stdout

# ---- targeted: DAGCombiner__scalarizeExtractedBinOp_llvm_SDNode_llvm_SelectionDAG_llvm_SDLoc_const_bool_lambda_llvm_SDValue_1_operator_llvm_SDValue_const_and6 ----
# User-facing llc regressions for insert/extract SelectionDAG combines.
def insert_module():
    defs, cases = [], []
    for bits, n in ((8, 16), (16, 8), (32, 4), (64, 2), (32, 8), (1, 16), (3, 8), (7, 4)):
        t, vt = f'i{bits}', f'<{n} x i{bits}>'
        for base in ('load', 'zero', 'freeze', 'sharedfreeze', 'build', 'sharedbuild'):
            for dynamic in (False, True):
                name = f'insert_{len(cases)}'
                body = [f'%a = load {vt}, ptr %p, align 1']
                if base == 'load':
                    old = '%a'
                elif base == 'zero':
                    old = 'zeroinitializer'
                elif 'freeze' in base:
                    body += [f'%f = freeze {vt} undef']
                    old = '%f'
                    if base == 'sharedfreeze':
                        body += [f'store volatile {vt} %f, ptr %extra, align 1']
                else:
                    old = 'poison'
                    for j in range(n):
                        body += [f'%e{j} = extractelement {vt} %a, i32 {n-1-j}', f'%b{j} = insertelement {vt} {old}, {t} %e{j}, i32 {j}']
                        old = f'%b{j}'
                    if base == 'sharedbuild':
                        body += [f'store volatile {vt} {old}, ptr %extra, align 1']
                indexes = ['%i', '%j', str(n-1)] if dynamic else [str(n-1), '0', str(n//2)]
                for k, idx in enumerate(indexes):
                    body += [f'%v{k} = insertelement {vt} {old}, {t} %x, i32 {idx}']
                    old = f'%v{k}'
                body += [f'store {vt} {old}, ptr %out, align 1', 'ret void']
                defs += [f'define void @{name}(ptr %p, ptr %out, ptr %extra, {t} %x, i32 %i, i32 %j) {{\n'+'\n'.join(body)+'\n}']
                cases += [(name, bits, n, base, dynamic)]
    return '\n'.join(defs), cases


@pytest.mark.parametrize('cpu', ['x86-64', 'haswell'])
@pytest.mark.parametrize('topological', ['false', 'true'])
def test_insert_chains(run_cli, tmp_path, cpu, topological):
    ir, cases = insert_module()
    lib = compile_library(run_cli, tmp_path, ir, '-O2', '-disable-cgp', '-mcpu='+cpu,
                          '-combiner-topological-sorting='+topological, '-verify-machineinstrs')
    for name, bits, n, base, dynamic in cases:
        if bits not in (8, 16, 32, 64) or 'freeze' in base:
            continue
        ty = {8:ctypes.c_uint8, 16:ctypes.c_uint16, 32:ctypes.c_uint32, 64:ctypes.c_uint64}[bits]
        arr = ty*n
        data = [(j*31+5)&((1<<bits)-1) for j in range(n)]
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p]*3+[ty, ctypes.c_uint32, ctypes.c_uint32]
        fn.restype = None
        for x in (0, 97, (1<<bits)-1):
            out, extra = arr(), arr()
            fn(arr(*data), out, extra, x, 1, n-2)
            expected = data[:] if base == 'load' else [0]*n if base == 'zero' else data[::-1]
            for j in ([1, n-2, n-1] if dynamic else [n-1, 0, n//2]):
                expected[j] = x
            assert list(out) == expected, (name, x)
            if base == 'sharedbuild':
                assert list(extra) == data[::-1]


def load_module_DAGCombiner__scalarizeExtractedBinOp_llvm_SDNode_llvm_SelectionDAG_llvm_SDLoc_const_bool_lambda_llvm_SDValue_1_operator_llvm_SDValue_const_and6():
    defs, cases = [], []
    for bits, n in ((8,16), (16,8), (32,4), (64,2), (32,8), (1,16)):
        for extension in ('none', 'zext', 'sext', 'mixed', 'scalaronly'):
            for vol in ('none', 'scalar', 'vector'):
                for end in (False, True):
                    name = f'load_insert_{len(cases)}'
                    t, vt = f'i{bits}', f'<{n} x i{bits}>'
                    wide = bits*2 if extension != 'none' else bits
                    rt = f'<{n} x i{wide}>'
                    # Front insertion loads p+1..p+n and p. Back insertion
                    # loads p..p+n-1 and p+n; both form adjacent windows.
                    scalaroff, vectoroff = (n,0) if end else (0,1)
                    body = [f'%sp = getelementptr {t}, ptr %p, i64 {scalaroff}', f'%vp = getelementptr {t}, ptr %p, i64 {vectoroff}',
                            f'%s = load {"volatile " if vol == "scalar" else ""}{t}, ptr %sp, align 1',
                            f'%v = load {"volatile " if vol == "vector" else ""}{vt}, ptr %vp, align 1']
                    s, v = '%s', '%v'
                    if extension != 'none':
                        body += [f'%sx = {"sext" if extension == "sext" else "zext"} {t} %s to i{wide}',
                                 f'%vx = {"sext" if extension in ("sext", "mixed") else "zext"} {vt} %v to {rt}']
                        s, v = '%sx', '%vx'
                        if extension == 'scalaronly':
                            body += [f'%other = load {rt}, ptr %q, align 1']
                            v = '%other'
                    mask = list(range(1,n))+['poison'] if end else ['poison']+list(range(n-1))
                    mm = '<'+', '.join(f'i32 {j}' for j in mask)+'>'
                    body += [f'%shift = shufflevector {rt} {v}, {rt} poison, <{n} x i32> {mm}',
                             f'%r = insertelement {rt} %shift, i{wide} {s}, i32 {n-1 if end else 0}',
                             f'store {rt} %r, ptr %out, align 1', 'ret void']
                    defs += [f'define void @{name}(ptr %p, ptr %q, ptr %out) {{\n'+'\n'.join(body)+'\n}']
                    cases += [(name, bits, n, extension, end)]
    return '\n'.join(defs), cases


@pytest.mark.parametrize('cpu', ['x86-64', 'haswell'])
@pytest.mark.parametrize('topological', ['false', 'true'])
def test_adjacent_load_insertions(run_cli, tmp_path, cpu, topological):
    ir, cases = load_module_DAGCombiner__scalarizeExtractedBinOp_llvm_SDNode_llvm_SelectionDAG_llvm_SDLoc_const_bool_lambda_llvm_SDValue_1_operator_llvm_SDValue_const_and6()
    lib = compile_library(run_cli, tmp_path, ir, '-O2', '-disable-cgp', '-mcpu='+cpu,
                          '-combiner-topological-sorting='+topological, '-verify-machineinstrs')
    for name, bits, n, extension, end in cases:
        if bits == 1:
            continue
        wide = bits*2 if extension != 'none' else bits
        data = bytes((j*37+131)&255 for j in range(256))
        other = bytes((j*17+97)&255 for j in range(256))
        out = (ctypes.c_ubyte*256)(*([0xcc]*256))
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p]*3, None
        fn(ctypes.create_string_buffer(data), ctypes.create_string_buffer(other), out)
        vals = [int.from_bytes(data[j*bits//8:(j+1)*bits//8], 'little') for j in range(n+1)]
        if extension == 'scalaronly':
            vv = [int.from_bytes(other[j*wide//8:(j+1)*wide//8], 'little') for j in range(n)]
            result = vv[1:]+[vals[n]] if end else [vals[0]]+vv[:-1]
        else:
            result = vals[1:n+1] if end else vals[:n]
            if extension in ('sext', 'mixed'):
                for j, val in enumerate(result):
                    scalar = j == (n-1 if end else 0)
                    if val >> (bits-1) and (extension == 'sext' or not scalar):
                        result[j] = val+((1<<wide)-(1<<bits))
        expected = b''.join(x.to_bytes(wide//8, 'little') for x in result)
        assert bytes(out) == expected+bytes([0xcc]*(256-len(expected))), name


def extract_module():
    definitions, cases = [], []
    for bits, n in ((8,16), (16,8), (32,4), (64,2), (32,8)):
        t, vt = f'i{bits}', f'<{n} x i{bits}>'
        for op in ('add', 'sub', 'mul', 'xor', 'sdiv', 'lshr'):
            for source in ('constant', 'variable', 'build'):
                for index in (0, n-1):
                    name = f'extract_{len(cases)}'
                    const = '<'+', '.join(f'{t} {j%3+1}' for j in range(n))+'>'
                    body = [f'%a = load {vt}, ptr %p, align 1', f'%b = load {vt}, ptr %q, align 1']
                    rhs = const if source == 'constant' else '%b'
                    if source == 'build':
                        old = 'poison'
                        for j in range(n):
                            body += [f'%b{j} = insertelement {vt} {old}, {t} %x, i32 {j}']
                            old = f'%b{j}'
                        rhs = old
                    body += [f'%op = {op} {vt} %a, {rhs}', f'%r = extractelement {vt} %op, i32 {index}', f'ret {t} %r']
                    definitions += [f'define {t} @{name}(ptr %p, ptr %q, {t} %x) {{\n'+'\n'.join(body)+'\n}']
                    cases += [(name,bits,n,op,source,index)]
        # Compare extracts exercise the target's shouldScalarizeBinop gate.
        for ext in ('zext', 'sext'):
            definitions += [f'''define i32 @compare_{bits}_{n}_{ext}(ptr %p) {{
%v = load {vt}, ptr %p, align 1
%c = icmp eq {vt} %v, zeroinitializer
%e = extractelement <{n} x i1> %c, i32 {n-1}
%r = {ext} i1 %e to i32
ret i32 %r
}}''']
    return '\n'.join(definitions), cases


@pytest.mark.parametrize('cpu', ['x86-64', 'haswell'])
@pytest.mark.parametrize('topological', ['false', 'true'])
def test_scalarized_extracts(run_cli, tmp_path, cpu, topological):
    ir, cases = extract_module()
    lib = compile_library(run_cli, tmp_path, ir, '-O2', '-disable-cgp', '-mcpu='+cpu, '-combiner-topological-sorting='+topological, '-verify-machineinstrs')
    for name,bits,n,op,source,index in cases:
        ty = {8:ctypes.c_uint8,16:ctypes.c_uint16,32:ctypes.c_uint32,64:ctypes.c_uint64}[bits]
        data = [47+j for j in range(n)]
        rhs = [j%3+1 for j in range(n)]
        fn = getattr(lib,name)
        fn.argtypes, fn.restype = [ctypes.c_void_p,ctypes.c_void_p,ty],ty
        a, b = data[index], (index%3+1 if source != 'build' else 3)
        expected = {'add':lambda:a+b, 'sub':lambda:a-b, 'mul':lambda:a*b,
                    'xor':lambda:a^b, 'sdiv':lambda:a//b, 'lshr':lambda:a>>b}[op]()
        assert fn((ty*n)(*data),(ty*n)(*rhs),3) == expected&((1<<bits)-1), name


def corner_module():
    defs = []
    for n in (1,2,4,8,16):
        for bits in (1,8,16,32,64):
            vt, t = f'<{n} x i{bits}>', f'i{bits}'
            # Computed indices become constants only during DAG combining.
            for shape in ('sub', 'xor', 'rem', 'select'):
                expr = {'sub':f'%u = add i32 %i, {n}\n%idx = sub i32 %u, %i',
                        'xor':f'%u = xor i32 %i, {n}\n%idx = xor i32 %u, %i',
                        'rem':f'%u = urem i32 %i, 1\n%idx = add i32 %u, {n}',
                        'select':f'%u = icmp eq i32 %i, %i\n%idx = select i1 %u, i32 {n}, i32 0'}[shape]
                defs += [f'''define {vt} @out_of_range_{n}_{bits}_{shape}({vt} %v, {t} %x, i32 %i) {{
{expr}
%r = insertelement {vt} %v, {t} %x, i32 %idx
ret {vt} %r
}}''']
            for value in ('undef', 'poison'):
                defs += [f'''define {vt} @undef_insert_{n}_{bits}_{value}({vt} %v) {{
%r = insertelement {vt} %v, {t} {value}, i32 0
ret {vt} %r
}}''']
            # A scalar extract from a different one-lane vector type.
            defs += [f'''define <1 x {t}> @one_lane_{n}_{bits}({vt} %v, <1 x {t}> %base) {{
%e = extractelement {vt} %v, i32 {n-1}
%r = insertelement <1 x {t}> %base, {t} %e, i32 0
ret <1 x {t}> %r
}}''']
    # Address spaces are preserved in memory operands on X86.
    for scalar_as, vector_as in ((1,0),(0,1),(256,0)):
        for ext in ('none','zext','sext'):
            ty = 'i8' if ext != 'none' else 'i32'
            cv = 'i32' if ext == 'none' else 'i8'
            body = f'%s = load {ty}, ptr addrspace({scalar_as}) %p, align 1\n'
            if ext != 'none':
                body += f'%sx = {ext} i8 %s to i32\n'
            body += f'''%v = load <4 x i32>, ptr addrspace({vector_as}) %q, align 1
%sh = shufflevector <4 x i32> %v, <4 x i32> poison, <4 x i32> <i32 poison, i32 0, i32 1, i32 2>
%r = insertelement <4 x i32> %sh, i32 {"%s" if ext == "none" else "%sx"}, i32 0
ret <4 x i32> %r'''
            defs += [f'define <4 x i32> @spaces_{scalar_as}_{vector_as}_{ext}(ptr addrspace({scalar_as}) %p, ptr addrspace({vector_as}) %q) {{\n{body}\n}}']
    return '\n'.join(defs)


@pytest.mark.parametrize('cpu', ['x86-64','haswell','skylake-avx512'])
@pytest.mark.parametrize('topological', ['false','true'])
def test_insert_corner_cases(run_cli, cpu, topological):
    result = run_cli('-mtriple=x86_64', '-mcpu='+cpu, '-O2', '-disable-cgp',
                     '-combiner-topological-sorting='+topological, '-fast-isel=false',
                     '-verify-machineinstrs', '-o','-', '-', stdin=corner_module(), timeout=90)
    assert result.exit_code == 0, result.stderr
    for name in ('one_lane_4_32','out_of_range_4_32_sub','spaces_1_0_none','undef_insert_4_32_undef'):
        assert name+':' in result.stdout
    assert 'retq' in result.stdout


def additional_module():
    definitions = []
    for vt, t, n in (('<4 x i32>','i32',4), ('<8 x i16>','i16',8), ('<16 x i8>','i8',16),
                     ('<4 x float>','float',4), ('<2 x double>','double',2),
                     ('<16 x i1>','i1',16), ('<8 x i3>','i3',8)):
        tag = t.replace('i','int')
        for shared in (False, True):
            for k in sorted({0,1,n-1}):
                body, old = [], 'poison'
                for j in range(n):
                    body += [f'%b{j} = insertelement {vt} {old}, {t} %x{j}, i32 {j}']
                    old = f'%b{j}'
                if shared:
                    body += [f'store volatile {vt} {old}, ptr %extra, align 1']
                body += [f'%r = insertelement {vt} {old}, {t} %val, i32 {k}', f'ret {vt} %r']
                args = ', '.join(f'{t} %x{j}' for j in range(n))
                definitions += [f'define {vt} @scalar_build_{tag}_{int(shared)}_{k}({args}, {t} %val, ptr %extra) {{\n'+'\n'.join(body)+'\n}']
        definitions += [f'''define <1 x {t}> @kept_extract_{tag}({vt} %src, <1 x {t}> %dst, ptr %extra) {{
store volatile {vt} %src, ptr %extra, align 1
%v = extractelement {vt} %src, i32 {n-1}
%r = insertelement <1 x {t}> %dst, {t} %v, i32 0
ret <1 x {t}> %r
}}''']
        const = '1.0' if t in ('float','double') else '1'
        definitions += [f'''define {vt} @lowered_build_{tag}({t} %x) {{
%r = insertelement {vt} <{', '.join(f'{t} {const}' for _ in range(n))}>, {t} %x, i32 1
ret {vt} %r
}}''']
    for bits,n in ((128,2),(128,4),(256,2)):
        vt,t = f'<{n} x i{bits}>',f'i{bits}'
        for nt in (False,True):
            definitions += [f'''define {vt} @wide_nt_{bits}_{n}_{int(nt)}(ptr %p) {{
%vp = getelementptr {t}, ptr %p, i64 1
%s = load {t}, ptr %p, align 16
%v = load {vt}, ptr %vp, align 32{', !nontemporal !0' if nt else ''}
%sh = shufflevector {vt} %v, {vt} poison, <{n} x i32> <{', '.join('i32 '+str(j-1) if j else 'i32 poison' for j in range(n))}>
%r = insertelement {vt} %sh, {t} %s, i32 0
ret {vt} %r
}}''']
    return '\n'.join(definitions)+'\n!0 = !{i32 1}\n'


@pytest.mark.parametrize('cpu', ['x86-64','haswell','skylake-avx512'])
@pytest.mark.parametrize('topological', ['false','true'])
def test_scalar_build_sources_and_wide_loads(run_cli,cpu,topological):
    result = run_cli('-mtriple=x86_64', '-mcpu='+cpu, '-O2', '-disable-cgp',
                     '-combiner-topological-sorting='+topological, '-fast-isel=false',
                     '-verify-machineinstrs', '-o','-', '-', stdin=additional_module(), timeout=90)
    assert result.exit_code == 0, result.stderr
    for name in ('scalar_build_int32_1_1','kept_extract_int32','wide_nt_128_2_1','lowered_build_float'):
        assert name+':' in result.stdout
    assert 'retq' in result.stdout


@pytest.mark.parametrize('optimization', ['-O0','-O1','-O2'])
@pytest.mark.parametrize('topological', ['false','true'])
def test_avx512_mask_and_promoted_insertions(run_cli, optimization, topological):
    inserts, _ = insert_module()
    loads, _ = load_module_DAGCombiner__scalarizeExtractedBinOp_llvm_SDNode_llvm_SelectionDAG_llvm_SDLoc_const_bool_lambda_llvm_SDValue_1_operator_llvm_SDValue_const_and6()
    extracts, _ = extract_module()
    result = run_cli('-mtriple=x86_64', '-mcpu=skylake-avx512', optimization,
                     '-disable-cgp', '-combiner-topological-sorting='+topological,
                     '-fast-isel=false', '-verify-machineinstrs', '-o','-', '-',
                     stdin=inserts+'\n'+loads+'\n'+extracts, timeout=90)
    assert result.exit_code == 0, result.stderr
    assert 'load_insert_150:' in result.stdout
    assert 'insert_60:' in result.stdout
    assert 'kmov' in result.stdout


def promoted_load_module_DAGCombiner__scalarizeExtractedBinOp_llvm_SDNode_llvm_SelectionDAG_llvm_SDLoc_const_bool_lambda_llvm_SDValue_1_operator_llvm_SDValue_const_and6():
    definitions, cases = [], []
    for srcbits,dstbits,n in ((1,8,16),(1,32,4),(3,8,16),(7,16,8),(8,32,4),(8,64,2),
                              (16,32,4),(16,64,2),(24,32,4),(32,64,2),(64,128,2)):
        for scalar_ext in ('zext','sext'):
            for vector_ext in ('none','zext','sext'):
                for keep in (False,True):
                    name = f'promoted_load_{len(cases)}'
                    st,dt,rt = f'i{srcbits}',f'i{dstbits}',f'<{n} x i{dstbits}>'
                    vt = rt if vector_ext == 'none' else f'<{n} x i{srcbits}>'
                    body = [f'%s = load {st}, ptr %p, align 1', f'%v = load {vt}, ptr %q, align 1',
                            f'%sx = {scalar_ext} {st} %s to {dt}']
                    v = '%v'
                    if vector_ext != 'none':
                        body += [f'%vx = {vector_ext} {vt} %v to {rt}']
                        v = '%vx'
                    if keep:
                        body += [f'store volatile {dt} %sx, ptr %extra, align 1']
                    body += [f'%sh = shufflevector {rt} {v}, {rt} poison, <{n} x i32> <'+', '.join('i32 poison' if j==0 else f'i32 {j-1}' for j in range(n))+'>',
                             f'%r = insertelement {rt} %sh, {dt} %sx, i32 0',f'store {rt} %r, ptr %out, align 1','ret void']
                    definitions += [f'define void @{name}(ptr %p, ptr %q, ptr %out, ptr %extra) {{\n'+'\n'.join(body)+'\n}']
                    cases += [(name,srcbits,dstbits,n,scalar_ext,vector_ext,keep)]
    return '\n'.join(definitions), cases


@pytest.mark.parametrize('cpu',['x86-64','haswell'])
@pytest.mark.parametrize('topological',['false','true'])
def test_promoted_scalar_and_vector_loads(run_cli,tmp_path,cpu,topological):
    ir,cases = promoted_load_module_DAGCombiner__scalarizeExtractedBinOp_llvm_SDNode_llvm_SelectionDAG_llvm_SDLoc_const_bool_lambda_llvm_SDValue_1_operator_llvm_SDValue_const_and6()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu='+cpu,
                          '-combiner-topological-sorting='+topological,'-verify-machineinstrs')
    for name,sb,db,n,se,ve,keep in cases:
        if sb not in (8,16,32) or db > 64:
            continue
        data = bytes((j*13+151)&255 for j in range(128))
        other = bytes((j*39+181)&255 for j in range(128))
        def read(raw,bits,index,extension):
            v = int.from_bytes(raw[index*bits//8:(index+1)*bits//8],'little')
            if extension == 'sext' and v >> (bits-1):
                v += (1<<db)-(1<<bits)
            return v
        s = read(data,sb,0,se)
        width = db if ve == 'none' else sb
        vals = [s]+[read(other,width,j,ve) for j in range(n-1)]
        out = (ctypes.c_ubyte*128)(*([0xcc]*128))
        extra = (ctypes.c_ubyte*128)(*([0xcc]*128))
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*4,None
        fn(ctypes.create_string_buffer(data),ctypes.create_string_buffer(other),out,extra)
        expected = b''.join(v.to_bytes(db//8,'little') for v in vals)
        assert bytes(out) == expected+bytes([0xcc]*(128-len(expected))),name
        es = s.to_bytes(db//8,'little') if keep else b''
        assert bytes(extra) == es+bytes([0xcc]*(128-len(es))),name


def late_fold_module():
    definitions = []
    for n in (2,4,8,16):
        vt = f'<{n} x i32>'
        for shape in ('sub','xor'):
            expr = (f'%u = add i32 %i, {n+1}\n%badidx = sub i32 %u, %i' if shape == 'sub'
                    else f'%u = xor i32 %i, {n+1}\n%badidx = xor i32 %u, %i')
            for order in (False,True):
                body = [expr]
                if order:
                    body += [f'%goodidx = sub i32 %badidx, {n}']
                body += [f'%inner = insertelement {vt} %v, i32 %x, i32 %badidx']
                if not order:
                    body += [f'%goodidx = sub i32 %badidx, {n}']
                body += [f'%r = insertelement {vt} %inner, i32 %y, i32 %goodidx',f'ret {vt} %r']
                definitions += [f'define {vt} @late_index_{n}_{shape}_{int(order)}({vt} %v, i32 %x, i32 %y, i32 %i) {{\n'+'\n'.join(body)+'\n}']
        definitions += [f'''define {vt} @late_undef_{n}({vt} %v, i32 %i) {{
%u = add i32 %i, 32
%shift = sub i32 %u, %i
%s0 = insertelement {vt} poison, i32 %shift, i32 0
%s = shufflevector {vt} %s0, {vt} poison, <{n} x i32> zeroinitializer
%bad = shl {vt} %v, %s
%r = insertelement {vt} %bad, i32 undef, i32 0
%f = freeze {vt} %r
ret {vt} %f
}}''']
    definitions += ['''define <1 x i32> @dynamic_single_lane(<1 x i32> %src, <1 x i32> %dst, i32 %idx, ptr %extra) {
store volatile <1 x i32> %src, ptr %extra, align 4
%x = extractelement <1 x i32> %src, i32 %idx
%r = insertelement <1 x i32> %dst, i32 %x, i32 0
ret <1 x i32> %r
}''']
    for bits,n in ((32,4),(64,2),(16,8)):
        vt,t = f'<{n} x i{bits}>',f'i{bits}'
        definitions += [f'''define {vt} @masked_scalar_load_{bits}(ptr %p, ptr %q) {{
%s = load {t}, ptr %p, align 1
%sx = and {t} %s, 255
%v = load {vt}, ptr %q, align 1
%sh = shufflevector {vt} %v, {vt} poison, <{n} x i32> <{', '.join('i32 poison' if j==0 else f'i32 {j-1}' for j in range(n))}>
%r = insertelement {vt} %sh, {t} %sx, i32 0
ret {vt} %r
}}''']
    return '\n'.join(definitions)


@pytest.mark.parametrize('cpu',['x86-64','haswell','skylake-avx512'])
@pytest.mark.parametrize('topological',['false','true'])
def test_late_folded_indices_and_scalar_masks(run_cli,cpu,topological):
    result = run_cli('-mtriple=x86_64','-mcpu='+cpu,'-O2','-disable-cgp',
                     '-combiner-topological-sorting='+topological,'-fast-isel=false',
                     '-verify-machineinstrs','-o','-','-',stdin=late_fold_module(),timeout=90)
    assert result.exit_code == 0,result.stderr
    assert 'dynamic_single_lane:' in result.stdout
    assert 'masked_scalar_load_32:' in result.stdout
    assert 'late_undef_4:' in result.stdout
    assert 'movzbl' in result.stdout


def delayed_extract_module():
    definitions,cases = [],[]
    for t,n in (('i8',16),('i16',8),('i32',4),('i64',2),('float',4),('double',2)):
        vt = f'<{n} x {t}>'
        floating = t in ('float','double')
        constants = [float(j+2) if floating else j+2 for j in range(n)]
        literal = '<'+', '.join(f'{t} {x}' for x in constants)+'>'
        for op in (('fadd','fsub','fmul','fdiv') if floating else ('add','sub','mul','xor','udiv')):
            for left in (False,True):
                name = f'delayed_extract_{len(cases)}'
                a,b = (literal,'%v') if left else ('%v',literal)
                definitions += [f'''define {t} @{name}(ptr %p, ptr %extra, i32 %i) {{
%v = load {vt}, ptr %p, align 1
store volatile {vt} %v, ptr %extra, align 1
%u = add i32 %i, {n-1}
%idx = sub i32 %u, %i
%op = {op} {vt} {a}, {b}
%r = extractelement {vt} %op, i32 %idx
ret {t} %r
}}''']
                cases += [(name,t,n,op,left)]
    return '\n'.join(definitions),cases


@pytest.mark.parametrize('topological',['false','true'])
def test_delayed_constant_extracts(run_cli,tmp_path,topological):
    ir,cases = delayed_extract_module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp',
                          '-combiner-topological-sorting='+topological,'-verify-machineinstrs')
    for name,t,n,op,left in cases:
        ty = {'i8':ctypes.c_uint8,'i16':ctypes.c_uint16,'i32':ctypes.c_uint32,
              'i64':ctypes.c_uint64,'float':ctypes.c_float,'double':ctypes.c_double}[t]
        data = (ty*n)(*[8]*n)
        extra = (ty*n)()
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p,ctypes.c_void_p,ctypes.c_uint32],ty
        a,b = (n+1,8) if left else (8,n+1)
        operation = op[1:] if op.startswith('f') else op
        expected = {'add':lambda:a+b,'sub':lambda:a-b,'mul':lambda:a*b,
                    'xor':lambda:a^b,'udiv':lambda:a//b,'div':lambda:a/b}[operation]()
        assert fn(data,extra,71) == ty(expected).value,name
        assert list(extra) == list(data),name


def fp_extload_module():
    definitions,cases = [],[]
    for small,wide,n in (('half','float',4),('float','double',2),('half','double',2)):
        vt = f'<{n} x {wide}>'
        for shared in (False,True):
            name = f'fp_extload_{len(cases)}'
            body = [f'%x = load {small}, ptr %p, align 1', f'%sx = fpext {small} %x to {wide}',
                    f'%v = load {vt}, ptr %q, align 1']
            if shared:
                body += [f'store volatile {wide} %sx, ptr %extra, align 1']
            body += [f'%sh = shufflevector {vt} %v, {vt} poison, <{n} x i32> <'+', '.join('i32 poison' if j==0 else f'i32 {j-1}' for j in range(n))+'>',
                     f'%r = insertelement {vt} %sh, {wide} %sx, i32 0', f'store {vt} %r, ptr %out, align 1','ret void']
            definitions += [f'define void @{name}(ptr %p, ptr %q, ptr %out, ptr %extra) {{\n'+'\n'.join(body)+'\n}']
            cases += [(name,small,wide,n,shared)]
    return '\n'.join(definitions),cases


@pytest.mark.parametrize('topological',['false','true'])
def test_fp_extending_scalar_loads(run_cli,tmp_path,topological):
    import struct
    ir,cases = fp_extload_module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu=haswell',
                          '-combiner-topological-sorting='+topological,'-verify-machineinstrs')
    for name,small,wide,n,shared in cases:
        ty = ctypes.c_float if wide == 'float' else ctypes.c_double
        scalar = ctypes.create_string_buffer(struct.pack({'half':'e','float':'f'}[small],-3.5))
        vec = (ty*n)(*[float(j+7) for j in range(n)])
        out = (ty*(n+1))(*([99]*(n+1)))
        extra = ty(99)
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*4,None
        fn(scalar,vec,out,ctypes.byref(extra))
        assert list(out) == [-3.5]+list(vec)[:-1]+[99],name
        assert extra.value == (-3.5 if shared else 99),name

from test_r4_fp_environment import environment_module


# ---- targeted: DAGCombiner__scalarizeBinOpOfSplats_llvm_SDNode_llvm_SelectionDAG_llvm_SDLoc_const_bool_and5 ----
# CLI regressions for splats, predication, reductions and FP-state copies.
def assembly(run_cli, ir, *options):
    result = run_cli('-mtriple=x86_64-unknown-linux-gnu', '-fast-isel=false',
                     '-O2', '-disable-cgp', *options, '-o', '-', stdin=ir, timeout=90)
    assert result.exit_code == 0, result.stderr
    return result.stdout


def test_environment_copy_guards(run_cli):
    ir, names = environment_module()
    out = assembly(run_cli, ir)
    for name in names:
        body = out.split(name + ':', 1)[1].split('.Lfunc_end', 1)[0]
        assert 'retq' in body
        assert len(re.findall(r'\bfnstenv\b', body)) == int(name.startswith('save'))
        assert len(re.findall(r'\bfldenv\b', body)) == int(name.startswith('save')) + int(name.startswith('restore') or name == 'save_restore')


def environment_alias_module():
    decls = 'declare i256 @llvm.get.fpenv.i256()\ndeclare void @llvm.set.fpenv.i256(i256)\ndeclare void @barrier()\n'
    get = '%e = call i256 @llvm.get.fpenv.i256()\nstore i256 %e, ptr %p, align 1\n'
    setenv = '%e = load i256, ptr %p, align 1\ncall void @llvm.set.fpenv.i256(i256 %e)\n'
    bodies = {
        'get_two_loads': get + '%a = load volatile i256, ptr %p, align 1\n%b = load volatile i256, ptr %p, align 1\n%c = xor i256 %a, %b\nstore i256 %c, ptr %q, align 1',
        'get_volatile_load': get + '%a = load volatile i256, ptr %p, align 1\nstore i256 %a, ptr %q, align 1',
        'get_small_load': get + '%a = load i32, ptr %p, align 1\nstore i32 %a, ptr %q, align 1',
        'get_earlier_load': '%a = load i256, ptr %p, align 1\n' + get + 'store i256 %a, ptr %q, align 1',
        'get_earlier_store': '%a = load i256, ptr %p, align 1\nstore i256 %a, ptr %q, align 1\n' + get,
        'get_interrupted_load': get + 'call void @barrier()\n%a = load i256, ptr %p, align 1\nstore i256 %a, ptr %q, align 1',
        'get_truncated_store': get + '%a = load i256, ptr %p, align 1\n%b = trunc i256 %a to i128\nstore i128 %b, ptr %q, align 1',
        'get_plain_copy': get + '%a = load i256, ptr %p, align 1\nstore i256 %a, ptr %q, align 1',
        'set_two_stores': 'store volatile i256 1, ptr %p, align 1\nstore volatile i256 2, ptr %p, align 1\n' + setenv,
        'set_volatile_store': 'store volatile i256 1, ptr %p, align 1\n' + setenv,
        'set_small_store': 'store i32 1, ptr %p, align 1\n' + setenv,
        'set_later_store': setenv + 'store i256 1, ptr %p, align 1',
        'set_other_chain': 'store i256 1, ptr %p, align 1\ncall void @barrier()\n' + setenv,
        'set_load_copy': '%a = load i256, ptr %q, align 1\nstore i256 %a, ptr %p, align 1\n' + setenv,
        'set_volatile_copy': '%a = load volatile i256, ptr %q, align 1\nstore i256 %a, ptr %p, align 1\n' + setenv,
        'set_extended_copy': '%a = load i128, ptr %q, align 1\n%b = zext i128 %a to i256\nstore i256 %b, ptr %p, align 1\n' + setenv,
    }
    return decls + '\n'.join(f'define i32 @{name}(ptr %p, ptr %q) strictfp {{\n{body}\nret i32 42\n}}' for name, body in bodies.items()), bodies


def test_environment_alias_guards(run_cli):
    ir, names = environment_alias_module()
    out = assembly(run_cli, ir)
    for name in names:
        body = out.split(name + ':', 1)[1].split('.Lfunc_end', 1)[0]
        assert 'retq' in body
        assert len(re.findall(r'\bfnstenv\b', body)) == int(name.startswith('get_'))
        assert len(re.findall(r'\bfldenv\b', body)) == 1


def vp_module():
    return '''
declare <4 x i32> @llvm.vp.udiv.v4i32(<4 x i32>, <4 x i32>, <4 x i1>, i32)
declare <4 x i32> @llvm.vp.merge.v4i32(<4 x i1>, <4 x i32>, <4 x i32>, i32)
define i32 @disabled_binary(<4 x i32> %a, <4 x i32> %b) {
 %v = call <4 x i32> @llvm.vp.udiv.v4i32(<4 x i32> %a, <4 x i32> %b, <4 x i1> zeroinitializer, i32 0)
 %r = freeze <4 x i32> %v
 %s = extractelement <4 x i32> %r, i32 0
 ret i32 %s
}
define <4 x i32> @merge_disabled(<4 x i32> %a, <4 x i32> %b, <4 x i1> %m) {
 %r = call <4 x i32> @llvm.vp.merge.v4i32(<4 x i1> %m, <4 x i32> %a, <4 x i32> %b, i32 0)
 ret <4 x i32> %r
}
'''


@pytest.mark.parametrize('pivot', [0, 4])
def test_vp_zero_length_and_masks(run_cli, pivot):
    ir = vp_module().replace('<4 x i32> %b, i32 0)', f'<4 x i32> %b, i32 {pivot})')
    out = assembly(run_cli, ir, '-mcpu=skylake-avx512', '-expandvp-override-evl-transform=Legal', '-expandvp-override-mask-transform=Legal')
    if pivot == 0:
        assert re.search(r'vmovaps\s+%xmm1, %xmm0', out), out
    else:
        assert 'vblendvps' in out, out
    for name in ['disabled_binary', 'merge_disabled']:
        body = out.split(name + ':', 1)[1].split('.Lfunc_end', 1)[0]
        assert 'retq' in body
        assert not re.search(r'\bcallq?\b', body)


def test_environment_pointer_as_stored_value(run_cli):
    ir = '''
declare void @llvm.set.fpenv.i256(i256)
define void @self_pointer(ptr %p) strictfp {
 store ptr %p, ptr %p, align 1
 %e = load i256, ptr %p, align 1
 call void @llvm.set.fpenv.i256(i256 %e)
 ret void
}
'''
    out = assembly(run_cli, ir)
    assert 'fldenv' in out and 'ldmxcsr' in out
    assert re.search(r'movq\s+%rdi, \(%rdi\)', out), out


def vector_environment_module():
    defs, decls, names = [], set(), []
    for n, b in [(32, 8), (16, 16), (8, 32), (4, 64)]:
        vt, small = f'<{n} x i{b}>', f'<{n} x i{b//2}>'
        suffix = f'v{n}i{b}'
        decls.update([f'declare {vt} @llvm.get.fpenv.{suffix}()', f'declare void @llvm.set.fpenv.{suffix}({vt})'])
        for op in ['get_trunc', 'set_zext', 'set_sext', 'get_small_load']:
            name = f'vecenv_{suffix}_{op}'
            if op == 'get_trunc':
                body = f'%e = call {vt} @llvm.get.fpenv.{suffix}()\n%v = trunc {vt} %e to {small}\nstore {small} %v, ptr %p, align 1'
            elif op == 'get_small_load':
                body = f'%e = call {vt} @llvm.get.fpenv.{suffix}()\nstore {vt} %e, ptr %p, align 1\n%v = load {small}, ptr %p, align 1\nstore {small} %v, ptr %q, align 1'
            else:
                body = f'%a = load {small}, ptr %p, align 1\n%e = {op[4:]} {small} %a to {vt}\ncall void @llvm.set.fpenv.{suffix}({vt} %e)'
            defs.append(f'define void @{name}(ptr %p, ptr %q) strictfp {{\n{body}\nret void\n}}')
            names.append(name)
    return '\n'.join(sorted(decls) + defs), names


def test_vector_environment_memory_sizes(run_cli):
    ir, names = vector_environment_module()
    out = assembly(run_cli, ir, '-mcpu=haswell')
    for name in names:
        body = out.split(name + ':', 1)[1].split('.Lfunc_end', 1)[0]
        assert 'retq' in body
        assert len(re.findall(r'\bfldenv\b', body)) == 1, name
        assert len(re.findall(r'\bfnstenv\b', body)) == int('_get_' in name), name


def scalable_boundary_module():
    # Extracting a fixed vector lets x86 eliminate the scalable splats before
    # type legalization. Mixed forms also exercise a single SPLAT_VECTOR input.
    decls, defs, cases = set(), [], []
    for ty, suffix in [('float', 'f32'), ('i32', 'i32')]:
        sv, fv = f'<vscale x 4 x {ty}>', f'<4 x {ty}>'
        extract = f'llvm.vector.extract.v4{suffix}.nxv4{suffix}'
        decls.add(f'declare {fv} @{extract}({sv}, i64 immarg)')
        for op in (['fadd', 'fsub', 'fmul', 'fdiv'] if ty == 'float' else ['add', 'sub', 'mul', 'sdiv', 'udiv', 'and', 'or', 'xor']):
            for form in ['scalable', 'fixed', 'mixed']:
                if form == 'scalable' and op in ['sdiv', 'udiv']:
                    continue
                name = f'boundary_{len(cases)}'
                lines = [f'%ia = insertelement {sv} poison, {ty} %a, i32 0',
                         f'%ib = insertelement {sv} poison, {ty} %b, i32 0',
                         f'%x = shufflevector {sv} %ia, {sv} poison, <vscale x 4 x i32> zeroinitializer',
                         f'%y = shufflevector {sv} %ib, {sv} poison, <vscale x 4 x i32> zeroinitializer']
                if form == 'scalable':
                    lines += [f'%r = {op} {sv} %x, %y', f'%result = call {fv} @{extract}({sv} %r, i64 0)']
                else:
                    lines += [f'%fx = call {fv} @{extract}({sv} %x, i64 0)']
                    if form == 'fixed':
                        lines += [f'%fy = call {fv} @{extract}({sv} %y, i64 0)']
                    else:
                        lines += [f'%bi = insertelement {fv} poison, {ty} %b, i32 0', f'%fy = shufflevector {fv} %bi, {fv} poison, <4 x i32> zeroinitializer']
                    lines += [f'%result = {op} {fv} %fx, %fy']
                lines += [f'store {fv} %result, ptr %out, align 1', 'ret void']
                defs.append(f'define void @{name}({ty} %a, {ty} %b, ptr %out) {{\n' + '\n'.join(lines) + '\n}')
                cases.append((name, ty, op))
    return '\n'.join(sorted(decls) + defs), cases


def test_scalable_splats_at_fixed_vector_boundary(run_cli, tmp_path):
    ir, cases = scalable_boundary_module()
    lib = compile_library(run_cli, tmp_path, ir, '-O2', '-disable-cgp', '-combiner-topological-sorting=true')
    for name, ty, op in cases:
        elem = ctypes.c_float if ty == 'float' else ctypes.c_int32
        fn = getattr(lib, name)
        fn.argtypes = [elem, elem, ctypes.c_void_p]
        fn.restype = None
        for a, b in [(27, 3), (-28, 7)]:
            if ty == 'i32' and op == 'udiv' and a < 0:
                continue
            expected = {'fadd': a+b, 'add': a+b, 'fsub': a-b, 'sub': a-b,
                        'fmul': a*b, 'mul': a*b, 'fdiv': a/b,
                        'sdiv': int(a/b), 'udiv': a//b,
                        'and': a&b, 'or': a|b, 'xor': a^b}[op]
            out = (elem * 4)()
            fn(a, b, out)
            assert list(out) == [elem(expected).value] * 4, name


def test_environment_save_with_no_value_user(run_cli):
    out = assembly(run_cli, '''
declare i256 @llvm.get.fpenv.i256()
define i32 @unused_environment() strictfp {
 %unused = call i256 @llvm.get.fpenv.i256()
 ret i32 42
}
''', '-combiner-topological-sorting=true')
    assert len(re.findall(r'\bfnstenv\b', out)) == 1
    assert len(re.findall(r'\bfldenv\b', out)) == 1
    assert re.search(r'movl\s+\$42, %eax', out)

from test_r8_power_divisors import module as power_divisor_module


# ---- targeted: DAGCombiner__anonymous_namespace_DAGCombiner_parallelizeChainedStores_llvm_StoreSDNode_and11 ----
# CLI regression tests for DAG store chains, estimates, log2 and narrow FP.
def assembly_DAGCombiner__anonymous_namespace_DAGCombiner_parallelizeChainedStores_llvm_StoreSDNode_and11(run_cli, ir, *options):
    result = run_cli('-mtriple=x86_64-unknown-linux-gnu', '-O2',
                     '-fast-isel=false', '-disable-cgp', '-verify-machineinstrs',
                     *options, '-o', '-', '-', stdin=ir, timeout=90)
    assert result.exit_code == 0, result.stderr
    for name in re.findall(r'define [^@]*@(\w+)\(', ir):
        assert re.search(r'^' + name + ':', result.stdout, re.M), name
    return result.stdout


@pytest.mark.parametrize('steps', [0, 2, 3])
def test_configurable_estimate_refinement(run_cli, tmp_path, steps):
    ir = f'''
declare float @llvm.sqrt.f32(float)
define float @square_root(float %x) #0 {{
  %r = call fast float @llvm.sqrt.f32(float %x)
  ret float %r
}}
define float @inverse_root(float %x) #0 {{
  %s = call fast float @llvm.sqrt.f32(float %x)
  %r = fdiv fast float 1.0, %s
  ret float %r
}}
define float @divide(float %x, float %y) #0 {{
  %r = fdiv fast float %x, %y
  ret float %r
}}
attributes #0 = {{ "reciprocal-estimates"="sqrtf:{steps},divf:{steps}" }}
'''
    asm = assembly_DAGCombiner__anonymous_namespace_DAGCombiner_parallelizeChainedStores_llvm_StoreSDNode_and11(run_cli, ir, '-mcpu=haswell', '-mattr=-fast-scalar-fsqrt')
    assert 'vrsqrtss' in asm
    assert 'vrcpss' in asm
    assert 'vdivss' not in asm
    lib = compile_library(run_cli, tmp_path, ir, '-O2', '-mcpu=haswell', '-mattr=-fast-scalar-fsqrt', '-disable-cgp')
    lib.square_root.argtypes = lib.inverse_root.argtypes = [ctypes.c_float]
    lib.square_root.restype = lib.inverse_root.restype = ctypes.c_float
    lib.divide.argtypes, lib.divide.restype = [ctypes.c_float]*2, ctypes.c_float
    tolerance = 0.001 if steps == 0 else 2e-6
    for x in (0.25, 1.0, 2.0, 4.0, 25.0, 100.0):
        assert math.isclose(lib.square_root(x), math.sqrt(x), rel_tol=tolerance)
        assert math.isclose(lib.inverse_root(x), 1/math.sqrt(x), rel_tol=tolerance)
        assert math.isclose(lib.divide(7.0, x), 7/x, rel_tol=tolerance)


def test_power_of_two_divisor_shapes(run_cli, tmp_path):
    ir, _ = power_divisor_module()
    asm = assembly_DAGCombiner__anonymous_namespace_DAGCombiner_parallelizeChainedStores_llvm_StoreSDNode_and11(run_cli, ir, '-mcpu=haswell')
    assert 'vpsrl' in asm


def conversion_module():
    defs = ['declare float @llvm.convert.from.fp16.f32(i16)',
            'declare double @llvm.convert.from.fp16.f64(i16)',
            'declare i16 @llvm.convert.to.fp16.f32(float)']
    for bits in (16, 32, 64):
        for mode in ('none', 'mask', 'variable', 'wrong_mask'):
            for dest, suffix in (('float', 'f32'), ('double', 'f64')):
                name = f'half_{bits}_{mode}_{suffix}'
                t = f'i{bits}'
                body = []
                if mode == 'none':
                    operand = '%x'
                else:
                    mask = '%y' if mode == 'variable' else '65535' if mode == 'mask' else '32767'
                    body += [f'%a = and {t} %x, {mask}']
                    operand = '%a'
                if bits != 16:
                    body += [f'%small = trunc {t} {operand} to i16']
                    operand = '%small'
                body += [f'%r = call {dest} @llvm.convert.from.fp16.{suffix}(i16 {operand})', f'ret {dest} %r']
                defs += [f'define {dest} @{name}({t} %x, {t} %y) {{\n'+'\n'.join(body)+'\n}']
    defs += ['''define i16 @half_roundtrip(i16 %x) {
 %f = call float @llvm.convert.from.fp16.f32(i16 %x)
 %r = call i16 @llvm.convert.to.fp16.f32(float %f)
 ret i16 %r
}''', '''define i16 @bfloat_roundtrip(i16 %x) {
 %b = bitcast i16 %x to bfloat
 %f = fpext bfloat %b to float
 %s = fptrunc float %f to bfloat
 %r = bitcast bfloat %s to i16
 ret i16 %r
}''', '''define i16 @narrow_half(float %x) {
 %r = call i16 @llvm.convert.to.fp16.f32(float %x)
 ret i16 %r
}''', '''define bfloat @narrow_bfloat(float %x) {
 %r = fptrunc float %x to bfloat
 ret bfloat %r
}''']
    for mode in ('plain', 'variable', 'mask'):
        body = []
        op = '%x'
        if mode != 'plain':
            body += ['%a = and i16 %x, '+('%y' if mode == 'variable' else '32767')]
            op = '%a'
        body += [f'%b = bitcast i16 {op} to bfloat', '%r = fpext bfloat %b to float', 'ret float %r']
        defs += [f'define float @bfloat_widen_{mode}(i16 %x, i16 %y) {{\n'+'\n'.join(body)+'\n}']
    return '\n'.join(defs)


@pytest.mark.parametrize('cpu', ['x86-64', 'haswell'])
def test_half_and_bfloat_conversion_shapes(run_cli, cpu):
    asm = assembly_DAGCombiner__anonymous_namespace_DAGCombiner_parallelizeChainedStores_llvm_StoreSDNode_and11(run_cli, conversion_module(), '-mcpu='+cpu)
    if cpu == 'haswell':
        assert 'vcvtph2ps' in asm
        assert 'vcvtps2ph' in asm
    else:
        assert '__extendhfsf2' in asm
        assert '__truncsfhf2' in asm


def stores_module_DAGCombiner__anonymous_namespace_DAGCombiner_parallelizeChainedStores_llvm_StoreSDNode_and11():
    defs, cases = [], []
    for offsets in ((0, 4, 8), (8, 4, 0), (0, 16, 8), (8, 0, 16),
                    (0, 2, 4), (0, 8, 2), (0, 16, 4, 24, 8)):
        for mode in ('normal', 'volatile', 'atomic'):
            name = f'stores_{len(cases)}'
            body = []
            for j, off in enumerate(offsets):
                body += [f'%p{j} = getelementptr i8, ptr %p, i64 {off}']
                prefix = 'volatile ' if mode == 'volatile' and j == 0 else 'atomic ' if mode == 'atomic' and j == 0 else ''
                order = ' unordered' if prefix == 'atomic ' else ''
                alignment = 4 if prefix == 'atomic ' else 1
                body += [f'store {prefix}i32 {0x11223300+j}, ptr %p{j}{order}, align {alignment}']
            defs += [f'define void @{name}(ptr %p) {{\n'+'\n'.join(body)+'\nret void\n}']
            cases += [(name, offsets)]
    return '\n'.join(defs), cases


@pytest.mark.parametrize('aa', ['true', 'false'])
def test_chained_store_order_and_overlap(run_cli, tmp_path, aa):
    ir, cases = stores_module_DAGCombiner__anonymous_namespace_DAGCombiner_parallelizeChainedStores_llvm_StoreSDNode_and11()
    lib = compile_library(run_cli, tmp_path, ir, '-O2', '-disable-cgp',
                          '-combiner-global-alias-analysis='+aa,
                          '-combiner-store-merging=false')
    for name, offsets in cases:
        expected = bytearray([0xa5]*64)
        for j, off in enumerate(offsets):
            expected[off:off+4] = (0x11223300+j).to_bytes(4, 'little')
        data = (ctypes.c_ubyte*64)(*([0xa5]*64))
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p], None
        fn(data)
        assert bytes(data) == expected, name


def log_shapes_module():
    defs, decls = [], set()
    for bits, n, dest in ((32, 1, 'float'), (64, 1, 'double'), (16, 1, 'float'),
                           (64, 1, 'float'), (32, 4, 'float'), (64, 2, 'double')):
        vt = f'i{bits}' if n == 1 else f'<{n} x i{bits}>'
        ft = dest if n == 1 else f'<{n} x {dest}>'
        bt = 'i1' if n == 1 else f'<{n} x i1>'
        suffix = ('' if n == 1 else f'v{n}')+f'i{bits}'
        def c(x):
            return str(x) if n == 1 else '<'+', '.join(f'i{bits} {x}' for _ in range(n))+'>'
        fc = '1.5' if n == 1 else '<'+', '.join(f'{dest} 1.5' for _ in range(n))+'>'
        for k in ('umin', 'umax'):
            decls.add(f'declare {vt} @llvm.{k}.{suffix}({vt}, {vt})')
        for shape in ('one', 'two', 'variable', 'nuw_variable', 'nsw_variable',
                      'select', 'bad_select', 'min', 'bad_min', 'max', 'bad_max', 'shared_min',
                      'deep', 'cast_shift', 'opaque'):
            name = f'log_shape_{len(defs)}'
            body = [f'%s = and {vt} %y, {c(7)}', f'%p = shl {vt} {c(1)}, %s']
            if shape == 'one':
                op = '%p'
            elif shape == 'two':
                body += [f'%d = shl {vt} {c(2)}, %s']
                op = '%d'
            elif shape in ('variable', 'nuw_variable', 'nsw_variable'):
                flags = 'nuw ' if shape.startswith('nuw') else 'nsw ' if shape.startswith('nsw') else ''
                body += [f'%d = shl {flags}{vt} %x, %s']
                op = '%d'
            elif shape in ('select', 'bad_select'):
                body += [f'%d = select {bt} %cond, {vt} '+('%p' if shape=='select' else '%x')+f', {vt} {c(4)}']
                op = '%d'
            elif 'min' in shape or 'max' in shape:
                kind = 'umax' if 'max' in shape else 'umin'
                lhs = '%x' if shape.startswith('bad') else '%p'
                body += [f'%d = call {vt} @llvm.{kind}.{suffix}({vt} {lhs}, {vt} {c(4)})']
                if shape == 'shared_min':
                    body += [f'store volatile {vt} %d, ptr %out, align 1']
                op = '%d'
            elif shape == 'opaque':
                body += [f'%opaque = bitcast {vt} {c(4)} to {vt}',
                         f'%d = select {bt} %cond, {vt} %opaque, {vt} %p']
                op = '%d'
            elif shape == 'deep':
                op = '%p'
                for j in range(9):
                    body += [f'%d{j} = select {bt} %c{j}, {vt} {op}, {vt} {c(1 << (j%5))}']
                    op = f'%d{j}'
            else:
                small = f'i8' if n == 1 else f'<{n} x i8>'
                body += [f'%tr = trunc {vt} %s to {small}',
                         f'%ext = zext {small} %tr to {vt}',
                         f'%d = shl {vt} {c(1)}, %ext']
                op = '%d'
            body += [f'%f = uitofp {vt} {op} to {ft}', f'%r = fdiv {ft} {fc}, %f', f'ret {ft} %r']
            extra = ', '.join(f'{bt} %c{j}' for j in range(9))
            defs += [f'define {ft} @{name}({vt} %x, {vt} %y, {bt} %cond, ptr %out, {extra}) {{\n'+'\n'.join(body)+'\n}']
    return '\n'.join(sorted(decls)+defs)


def test_float_scaling_by_integer_powers(run_cli):
    asm = assembly_DAGCombiner__anonymous_namespace_DAGCombiner_parallelizeChainedStores_llvm_StoreSDNode_and11(run_cli, log_shapes_module(), '-mcpu=haswell')
    assert 'vdivss' in asm
    assert 'vdivsd' in asm
    assert 'vpsll' in asm


def test_soft_half_conversion_masks(run_cli):
    # Disabling SSE2 makes half illegal and exposes integer-backed conversions.
    asm = assembly_DAGCombiner__anonymous_namespace_DAGCombiner_parallelizeChainedStores_llvm_StoreSDNode_and11(run_cli, conversion_module(), '-mtriple=i386-unknown-linux-gnu', '-mcpu=pentium3', '-mattr=-sse2')
    assert '__extendhfsf2' in asm
    assert '__truncsfhf2' in asm


def test_non_power_multipliers_and_undefined_lanes(run_cli):
    defs = []
    for j, values in enumerate(('i32 2, i32 3, i32 4, i32 8',
                                'i32 2, i32 poison, i32 4, i32 8',
                                'i32 2, i32 undef, i32 4, i32 8',
                                'i32 2, i32 0, i32 4, i32 8')):
        for op in ('mul', 'udiv'):
            defs += [f'''define <4 x i32> @{op}_constants_{j}(<4 x i32> %x) {{
%r = {op} <4 x i32> %x, <{values}>
ret <4 x i32> %r
}}''']
    asm = assembly_DAGCombiner__anonymous_namespace_DAGCombiner_parallelizeChainedStores_llvm_StoreSDNode_and11(run_cli, '\n'.join(defs), '-mcpu=haswell')
    assert 'vpsrl' in asm
    assert 'vpmul' in asm


def test_promoted_negative_power_vector_constants(run_cli):
    defs = []
    for n, bits in ((16, 8), (8, 16), (4, 32), (2, 64), (4, 8), (4, 16)):
        vt = f'<{n} x i{bits}>'
        for mode in ('all', 'mixed', 'truncated'):
            vals = [-(1 << (bits-1)) if mode == 'all' or j%2==0 else 2 for j in range(n)]
            constants = '<'+', '.join(f'i{bits} {x}' for x in vals)+'>'
            name = f'negative_pow_{n}_{bits}_{mode}'
            body = []
            if mode == 'truncated':
                wt = f'<{n} x i{bits*2}>'
                wide = '<'+', '.join(f'i{bits*2} {x+(1 << bits)}' for x in vals)+'>'
                body += [f'%c = trunc {wt} {wide} to {vt}']
                constants = '%c'
            body += [f'%r = udiv {vt} %x, {constants}', f'ret {vt} %r']
            defs += [f'define {vt} @{name}({vt} %x) {{\n'+'\n'.join(body)+'\n}']
    asm = assembly_DAGCombiner__anonymous_namespace_DAGCombiner_parallelizeChainedStores_llvm_StoreSDNode_and11(run_cli, '\n'.join(defs), '-mcpu=haswell')
    assert 'vpsrl' in asm


def late_narrow_identity_module():
    defs, declarations = [], set()
    for ty, suffix in (('half', 'f16'), ('bfloat', 'bf16')):
        for intrinsic in ('minimum', 'maximum', 'minnum', 'maxnum', 'fabs', 'floor', 'ceil', 'trunc', 'nearbyint', 'roundeven', 'sqrt', 'canonicalize'):
            binary = intrinsic in ('minimum', 'maximum', 'minnum', 'maxnum')
            args = f'{ty}, {ty}' if binary else ty
            declarations.add(f'declare {ty} @llvm.{intrinsic}.{suffix}({args})')
            for flags in ('', 'nnan ninf nsz '):
                name = f'late_identity_{len(defs)}'
                callargs = f'{ty} %x, {ty} %x' if binary else f'{ty} %x'
                # Same operands in min/max retain quieting semantics before
                # legalization, then become a wider min/max on promoted bits.
                body = [f'%r = call {flags}{ty} @llvm.{intrinsic}.{suffix}({callargs})',
                        f'%i = bitcast {ty} %r to i16', 'ret i16 %i']
                defs += [f'define i16 @{name}({ty} %x) {{\n'+'\n'.join(body)+'\n}']
    return '\n'.join(sorted(declarations)+defs)


@pytest.mark.parametrize('options', [('-mcpu=haswell',),
                                     ('-mtriple=i386-unknown-linux-gnu', '-mcpu=pentium3')])
def test_late_narrow_math_identity_shapes(run_cli, options):
    asm = assembly_DAGCombiner__anonymous_namespace_DAGCombiner_parallelizeChainedStores_llvm_StoreSDNode_and11(run_cli, late_narrow_identity_module(), *options)
    assert '__truncsfbf2' in asm
    assert re.search(r'\bret[lq]?\b', asm)


def test_scalar_log_scaling_values(run_cli, tmp_path):
    lib = compile_library(run_cli, tmp_path, log_shapes_module(), '-O2', '-disable-cgp', '-mcpu=haswell')
    shapes = ('one', 'two', 'variable', 'nuw_variable', 'nsw_variable', 'select',
              'bad_select', 'min', 'bad_min', 'max', 'bad_max', 'shared_min',
              'deep', 'cast_shift', 'opaque')
    for group, (bits, fp) in enumerate(((32, ctypes.c_float), (64, ctypes.c_double),
                                       (16, ctypes.c_float), (64, ctypes.c_float))):
        integer = {16: ctypes.c_uint16, 32: ctypes.c_uint32, 64: ctypes.c_uint64}[bits]
        for index, shape in enumerate(shapes):
            fn = getattr(lib, f'log_shape_{group*len(shapes)+index}')
            fn.argtypes = [integer, integer, ctypes.c_bool, ctypes.c_void_p]+[ctypes.c_bool]*9
            fn.restype = fp
            for condition in (False, True):
                x, y = 3, 2
                power = 1 << y
                denominator = {'one': power, 'two': 2*power, 'variable': x << y,
                               'nuw_variable': x << y, 'nsw_variable': x << y,
                               'select': power if condition else 4,
                               'bad_select': x if condition else 4,
                               'min': min(power, 4), 'bad_min': min(x, 4),
                               'max': max(power, 4), 'bad_max': max(x, 4),
                               'shared_min': min(power, 4),
                               'deep': power if condition else 8,
                               'cast_shift': power, 'opaque': 4 if condition else power}[shape]
                out = ctypes.c_uint64(0)
                result = fn(x, y, condition, ctypes.byref(out), *([condition]*9))
                assert math.isclose(result, 1.5/denominator, rel_tol=1e-6), (group, shape, condition)
                if shape == 'shared_min':
                    assert out.value == min(power, 4)


def test_one_lane_integer_scaling(run_cli):
    defs = []
    for ibits, fp in ((16, 'float'), (32, 'float'), (64, 'double'), (64, 'float')):
        vt, ft = f'<1 x i{ibits}>', f'<1 x {fp}>'
        for share in (False, True):
            name = f'one_lane_{ibits}_{fp}_{int(share)}'
            body = [f'%m = and i{ibits} %s, 7',
                    f'%v = insertelement {vt} poison, i{ibits} %m, i32 0',
                    f'%p = shl {vt} <i{ibits} 1>, %v',
                    f'%f = uitofp {vt} %p to {ft}',
                    f'%r = fdiv {ft} <{fp} 1.5>, %f']
            if share:
                body += [f'store volatile {vt} %p, ptr %out, align 1']
            body += [f'ret {ft} %r']
            defs += [f'define {ft} @{name}(i{ibits} %s, ptr %out) {{\n'+'\n'.join(body)+'\n}']
    asm = assembly_DAGCombiner__anonymous_namespace_DAGCombiner_parallelizeChainedStores_llvm_StoreSDNode_and11(run_cli, '\n'.join(defs), '-mcpu=haswell')
    assert 'shl' in asm


def shuffled_roundtrip_module():
    defs = []
    for ty in ('half', 'bfloat'):
        for n in (1, 2, 3, 4, 8, 16):
            small, wide = f'<{n} x {ty}>', f'<{n} x float>'
            mask = '<'+', '.join(f'i32 {n-j-1}' for j in range(n))+'>'
            for shared in (False, True):
                name = f'shuffled_{ty}_{n}_{int(shared)}'
                body = [f'%x = load {small}, ptr %p, align 1',
                        f'%f = fpext {small} %x to {wide}',
                        f'%s = shufflevector {wide} %f, {wide} poison, <{n} x i32> {mask}',
                        f'%r = fptrunc {wide} %s to {small}',
                        f'store {small} %r, ptr %out, align 1']
                if shared:
                    body += [f'store volatile {wide} %f, ptr %extra, align 1']
                defs += [f'define void @{name}(ptr %p, ptr %out, ptr %extra) {{\n'+'\n'.join(body)+'\nret void\n}']
            for mode in ('extract', 'dynamic_extract', 'insert'):
                name = f'shuffled_{ty}_{n}_{mode}'
                body = [f'%x = load {small}, ptr %p, align 1', f'%f = fpext {small} %x to {wide}']
                if mode == 'insert':
                    body += [f'%w = insertelement {wide} %f, float %val, i32 %index',
                             f'%r = fptrunc {wide} %w to {small}', f'store {small} %r, ptr %out, align 1']
                else:
                    idx = '%index' if mode == 'dynamic_extract' else str(n-1)
                    body += [f'%e = extractelement {wide} %f, i32 {idx}',
                             f'%r = fptrunc float %e to {ty}', f'store {ty} %r, ptr %out, align 1']
                body += [f'store volatile {wide} %f, ptr %extra, align 1']
                defs += [f'define void @{name}(ptr %p, ptr %out, ptr %extra, i32 %index, float %val) {{\n'+'\n'.join(body)+'\nret void\n}']
    return '\n'.join(defs)


@pytest.mark.parametrize('options', [('-mcpu=haswell',),
                                     ('-mtriple=i386-unknown-linux-gnu', '-mcpu=pentium3')])
def test_shuffled_narrow_float_roundtrips(run_cli, options):
    asm = assembly_DAGCombiner__anonymous_namespace_DAGCombiner_parallelizeChainedStores_llvm_StoreSDNode_and11(run_cli, shuffled_roundtrip_module(), *options)
    assert re.search(r'\b(?:v?mov\w*|fld\w*)\b', asm)


def scalar_built_roundtrip_module():
    defs = []
    for n in (2, 3, 4, 8, 16):
        vt = f'<{n} x bfloat>'
        ft = f'<{n} x float>'
        for shared in (False, True):
            name = f'built_bfloat_{n}_{int(shared)}'
            body = ['%a = bitcast i16 %x to bfloat', '%b = bitcast i16 %y to bfloat',
                    '%af = fpext bfloat %a to float', '%bf = fpext bfloat %b to float']
            previous = 'poison'
            for j in range(n):
                body += [f'%v{j} = insertelement {ft} {previous}, float '+('%af' if j%2==0 else '%bf')+f', i32 {j}']
                previous = f'%v{j}'
            body += [f'%r = fptrunc {ft} {previous} to {vt}', f'store {vt} %r, ptr %out, align 1']
            if shared:
                body += ['store volatile float %af, ptr %extra, align 1']
            defs += [f'define void @{name}(i16 %x, i16 %y, ptr %out, ptr %extra) {{\n'+'\n'.join(body)+'\nret void\n}']
    return '\n'.join(defs)


@pytest.mark.parametrize('cpu', ['x86-64', 'haswell'])
def test_scalar_built_bfloat_roundtrip(run_cli, tmp_path, cpu):
    ir = scalar_built_roundtrip_module()
    # Provide the conversion runtime used on targets without BF16 instructions.
    ir += '''\ndefine bfloat @__truncsfbf2(float %f) {
%b = bitcast float %f to i32
%upper = lshr i32 %b, 16
%lsb = and i32 %upper, 1
%bias = add i32 %lsb, 32767
%rounded = add i32 %b, %bias
%r = lshr i32 %rounded, 16
%small = trunc i32 %r to i16
%out = bitcast i16 %small to bfloat
ret bfloat %out
}\n'''
    lib = compile_library(run_cli, tmp_path, ir, '-O2', '-disable-cgp', '-mcpu='+cpu)
    for n in (2, 3, 4, 8, 16):
        for shared in (False, True):
            fn = getattr(lib, f'built_bfloat_{n}_{int(shared)}')
            fn.argtypes = [ctypes.c_uint16, ctypes.c_uint16, ctypes.c_void_p, ctypes.c_void_p]
            fn.restype = None
            for a, b in ((0, 0x8000), (0x3f80, 0xc020), (0x3fc0, 0x4080)):
                out = (ctypes.c_uint16*32)(*([0xa5a5]*32))
                extra = ctypes.c_float()
                fn(a, b, out, ctypes.byref(extra))
                assert list(out) == [a if j%2==0 else b for j in range(n)]+[0xa5a5]*(32-n)


def test_shuffled_half_roundtrip_values(run_cli, tmp_path):
    # The 32-bit target soft-promotes half through FP16_TO_FP/FP_TO_FP16.
    # Check the same IR on the host target as well, without requiring 32-bit libc.
    ir = shuffled_roundtrip_module()
    # Limit this executable module to the half functions, which use F16C.
    functions = re.findall(r'define void @shuffled_half_.*?\n}', ir, re.S)
    lib = compile_library(run_cli, tmp_path, '\n'.join(functions), '-O2', '-disable-cgp', '-mcpu=haswell')
    for n in (1, 2, 3, 4, 8, 16):
        for shared in (False, True):
            fn = getattr(lib, f'shuffled_half_{n}_{int(shared)}')
            fn.argtypes, fn.restype = [ctypes.c_void_p]*3, None
            for sign in (0, 0x8000):
                values = [sign ^ (0x3c00+j*19) for j in range(n)]
                source = (ctypes.c_uint16*n)(*values)
                out = (ctypes.c_uint16*32)(*([0xa5a5]*32))
                extra = (ctypes.c_float*32)()
                fn(source, out, extra)
                assert list(out) == values[::-1]+[0xa5a5]*(32-n), (n, shared, sign)
                assert list(source) == values


def test_empty_aggregate_store_has_no_memory_operation(run_cli):
    asm = assembly_DAGCombiner__anonymous_namespace_DAGCombiner_parallelizeChainedStores_llvm_StoreSDNode_and11(run_cli, '''
define void @empty_store(ptr %p) {
  store {} zeroinitializer, ptr %p
  store [0 x i32] zeroinitializer, ptr %p
  ret void
}
''')
    body = re.search(r'^empty_store:.*?^\s*\.Lfunc_end\d+:', asm, re.M | re.S).group(0)
    assert 'retq' in body
    assert not re.search(r'\b(?:mov|stos|call)\w*\b', body), body

# ---- targeted: DAGCombiner__anonymous_namespace_DAGCombiner_replaceStoreOfFPConstant_llvm_StoreSDNode_and11 ----
# SelectionDAG store and vector combines through llc's public IR interface.
def assembly_DAGCombiner__anonymous_namespace_DAGCombiner_replaceStoreOfFPConstant_llvm_StoreSDNode_and11(run_cli, ir, *options):
    result = run_cli('-mtriple=x86_64-unknown-linux-gnu', '-O2',
                     '-fast-isel=false', '-disable-cgp', '-verify-machineinstrs',
                     *options, '-o', '-', '-', stdin=ir, timeout=90)
    assert result.exit_code == 0, result.stderr
    names = re.findall(r'define [^@]*@([\w]+)\(', ir)
    for name in names:
        assert re.search(r'^' + name + r':', result.stdout, re.M), name
    assert re.search(r'\bret[lq]?\b', result.stdout), result.stdout
    return result.stdout


def fp_module():
    defs = []
    for ty, values in [('float', ['0.0', '1.0', '-2.0', '0x400921FB60000000']),
                       ('double', ['0.0', '1.0', '-2.0', '0x400921FB54442D18']),
                       ('half', ['0xH3C00']), ('bfloat', ['0xR3F80']),
                       ('x86_fp80', ['0xK3FFF8000000000000000']),
                       ('fp128', ['0xL00000000000000003FFF000000000000'])]:
        for value in values:
            for volatile in ('', 'volatile '):
                name = f'fp_{len(defs)}'
                defs.append(f'define void @{name}(ptr %p) {{\nstore {volatile}{ty} {value}, ptr %p, align 1\nret void\n}}')
    # Stack arguments also expose stores introduced after type legalization.
    defs += ['declare void @sink(float, float, float, float, float, float, float, float, float, double, double)',
             'define void @fp_call() {\ncall void @sink(float 1.0, float 2.0, float 3.0, float 4.0, float 5.0, float 6.0, float 7.0, float 8.0, float 9.0, double 1.0, double 0x400921FB54442D18)\nret void\n}']
    return '\n'.join(defs)


@pytest.mark.parametrize('options', [('-mcpu=x86-64',),
    ('-mtriple=i386-unknown-linux-gnu', '-mcpu=pentium3'),
    ('-mtriple=i386-unknown-linux-gnu', '-mcpu=i386', '-mattr=-sse,-sse2'),
    ('-mcpu=haswell',)])
def test_floating_constant_stores(run_cli, options):
    asm = assembly_DAGCombiner__anonymous_namespace_DAGCombiner_replaceStoreOfFPConstant_llvm_StoreSDNode_and11(run_cli, fp_module(), *options)
    assert 'sink' in asm
    assert re.search(r'\b(?:mov|fst|fld|vmov)\w*\b', asm)


def update_module():
    defs, cases = [], []
    for bits, n in ((8,16), (16,8), (32,4), (64,2), (32,8)):
        vt = f'<{n} x i{bits}>'
        for align in (1, bits//8, 16):
            for index in ('0', str(n//2), '%idx'):
                for mode in ('plain', 'volatile', 'intervening', 'different', 'loadvolatile'):
                    name = f'update_{len(cases)}'
                    ldvol = 'volatile ' if mode == 'loadvolatile' else ''
                    stvol = 'volatile ' if mode == 'volatile' else ''
                    body = [f'%v = load {ldvol}{vt}, ptr %p, align {align}',
                            f'%r = insertelement {vt} %v, i{bits} %x, i32 {index}']
                    if mode == 'intervening':
                        body += ['store volatile i8 42, ptr %side, align 1']
                    dst = '%side' if mode == 'different' else '%p'
                    body += [f'store {stvol}{vt} %r, ptr {dst}, align {align}', 'ret void']
                    defs.append(f'define void @{name}(ptr %p, ptr %side, i{bits} %x, i32 %idx) {{\n'+'\n'.join(body)+'\n}')
                    cases.append((name,bits,n,index,mode))
    return '\n'.join(defs), cases


@pytest.mark.parametrize('cpu', ['x86-64', 'haswell'])
def test_insert_load_store_values(run_cli, tmp_path, cpu):
    ir, cases = update_module()
    lib = compile_library(run_cli, tmp_path, ir, '-O2', '-disable-cgp', '-mcpu='+cpu)
    for name,bits,n,index,mode in cases:
        ty = {8:ctypes.c_uint8,16:ctypes.c_uint16,32:ctypes.c_uint32,64:ctypes.c_uint64}[bits]
        array = ty * (n+16)
        original = [i+17 for i in range(n+16)]
        a, side = array(*original), array(*([91]*(n+16)))
        x = (1 << (bits-1)) + 3
        fn = getattr(lib,name)
        fn.argtypes, fn.restype = [ctypes.c_void_p,ctypes.c_void_p,ty,ctypes.c_uint32],None
        fn(a,side,x,1)
        wanted = original[:n]
        wanted[1 if index == '%idx' else int(index)] = x
        assert list(a) == (original if mode == 'different' else wanted+original[n:]), name
        if mode == 'different':
            assert list(side) == wanted+[91]*16, name
        elif mode == 'intervening':
            assert bytes(side)[0] == 42, name
        else:
            assert list(side) == [91]*(n+16), name


def packing_module():
    defs, cases = [], []
    for wide in (16,32,64,128):
        half = wide//2
        for lb,hb in ((half,half), (half+1,half), (half,half+1), (half//2,half)):
            for shared in ('none','low','high'):
                name=f'pack_{len(cases)}'
                body=[f'%l = zext i{lb} %a to i{wide}',f'%h = zext i{hb} %b to i{wide}',
                      f'%s = shl i{wide} %h, {half}',f'%v = or i{wide} %l, %s',
                      f'store i{wide} %v, ptr %p, align 1']
                if shared != 'none':
                    body += [f'store volatile i{wide} '+('%l' if shared=='low' else '%h')+', ptr %side, align 1']
                defs.append(f'define void @{name}(i{lb} %a, i{hb} %b, ptr %p, ptr %side) {{\n'+'\n'.join(body)+'\nret void\n}')
                cases.append((name,wide,lb,hb,shared))
    return '\n'.join(defs),cases


def test_packed_integer_store_guards(run_cli):
    ir,_ = packing_module()
    asm=assembly_DAGCombiner__anonymous_namespace_DAGCombiner_replaceStoreOfFPConstant_llvm_StoreSDNode_and11(run_cli,ir,'-mcpu=haswell')
    assert re.search(r'\b(?:shl|sal)[lq]?\b',asm)


def vector_module():
    defs=[]
    # Scalar promoted lane types and disguised subvector inserts.
    for sb in (8,16,32,64):
        for sn in (1,2,4,8):
            for dn in (2,4,8):
                width=sb*sn
                if width not in (16,32,64,128):
                    continue
                sv,dv=f'<{sn} x i{sb}>',f'<{dn} x i{width}>'
                name=f'insert_{len(defs)}'
                defs.append(f'''define void @{name}(ptr %p, ptr %q, ptr %out) {{
%a = load {dv}, ptr %p, align 1
%b = load {sv}, ptr %q, align 1
%x = bitcast {sv} %b to i{width}
%r = insertelement {dv} %a, i{width} %x, i32 1
store {dv} %r, ptr %out, align 1
ret void
}}''')
    for bits in (8,16,32,64):
        for n in (2,4,8,16):
            vt=f'<{n} x i{bits}>'
            mask='<'+', '.join(f'i32 {(i+1)%n}' for i in range(n))+'>'
            name=f'dynamic_extract_{len(defs)}'
            defs.append(f'''define void @{name}({vt} %a, {vt} %b, i32 %idx, ptr %out) {{
%s = shufflevector {vt} %a, {vt} poison, <{n} x i32> {mask}
%x = extractelement {vt} %b, i32 %idx
%r = insertelement {vt} %s, i{bits} %x, i32 0
store {vt} %r, ptr %out, align 1
ret void
}}''')
    # BUILD_VECTOR of zero extensions, including odd source widths.
    for small in (1,3,7,8,16,24,32):
        for wide in (16,32,64):
            if small>=wide:
                continue
            for n in (2,4,8):
                name=f'buildext_{len(defs)}'; vt=f'<{n} x i{wide}>'
                body=[]
                for i in range(n):
                    body += [f'%x{i} = zext i{small} %a{i} to i{wide}',
                             f'%v{i} = insertelement {vt} '+('poison' if i==0 else f'%v{i-1}')+f', i{wide} %x{i}, i32 {i}']
                body += [f'store {vt} %v{n-1}, ptr %out, align 1','ret void']
                args=', '.join(f'i{small} %a{i}' for i in range(n))
                defs.append(f'define void @{name}({args}, ptr %out) {{\n'+'\n'.join(body)+'\n}')
    return '\n'.join(defs)


@pytest.mark.parametrize('options',[('-mcpu=x86-64',),('-mcpu=haswell',),
    ('-mtriple=i386-unknown-linux-gnu','-mcpu=pentium3'),
    ('-mcpu=x86-64','-mattr=-sse,-sse2,-mmx'),
    ('-mcpu=skylake-avx512',)])
def test_vector_insert_and_extended_builds(run_cli,options):
    asm=assembly_DAGCombiner__anonymous_namespace_DAGCombiner_replaceStoreOfFPConstant_llvm_StoreSDNode_and11(run_cli,vector_module(),*options)
    assert re.search(r'\b(?:mov|vmov|pinsr|vpinsr)\w*\b',asm)


def awkward_vectors_module():
    defs=[]
    for sb,sn,destbits,dn in ((8,4,8,16),(16,2,16,8),(32,2,32,4),(8,8,16,8),
                              (16,4,8,16),(32,4,32,4),(16,8,64,2)):
        width=sb*sn
        sv,dv=f'<{sn} x i{sb}>',f'<{dn} x i{destbits}>'
        for share in (False,True):
            name=f'trunc_insert_{len(defs)}'
            extra=f'store volatile i{width} %x, ptr %side, align 1' if share else ''
            defs.append(f'''define void @{name}(ptr %p, ptr %q, ptr %out, ptr %side) {{
%a = load {dv}, ptr %p, align 1
%b = load {sv}, ptr %q, align 1
%x = bitcast {sv} %b to i{width}
%y = trunc i{width} %x to i{destbits}
%r = insertelement {dv} %a, i{destbits} %y, i32 1
store {dv} %r, ptr %out, align 1
{extra}
ret void
}}''')
    for bits in (8,16,32,64,128,256):
        for n in (2,4):
            vt=f'<{n} x i{bits}>'
            for mode in ('plain','different','addressspace','wide','volatile'):
                name=f'guard_update_{len(defs)}'
                stype='ptr addrspace(1)' if mode=='addressspace' else 'ptr'
                dst='%q' if mode in ('different','addressspace') else '%p'
                args='ptr addrspace(1) %q' if mode=='addressspace' else 'ptr %q'
                body=[f'%a = load {vt}, ptr %p, align 1',
                      f'%r = insertelement {vt} %a, i{bits} %x, i32 %idx']
                if mode=='addressspace':
                    args='ptr %unused'
                    body.insert(0,'%q = addrspacecast ptr %p to ptr addrspace(1)')
                if mode=='wide':
                    stvt=f'<{n} x i{bits//2}>'
                    body += [f'%tr = trunc {vt} %r to {stvt}']
                    value='%tr'
                else:
                    stvt,value=vt,'%r'
                body += [f'store '+('volatile ' if mode in ('different','volatile') else '')+f'{stvt} {value}, {stype} {dst}, align 1','ret void']
                defs.append(f'define void @{name}(ptr %p, {args}, i{bits} %x, i32 %idx) {{\n'+'\n'.join(body)+'\n}')
    for wide in (16,32,64):
        for n in (2,4,8,16):
            vt=f'<{n} x i{wide}>'
            for mode in ('mixedwidth','mixedop','plain','odd','sext','undef'):
                name=f'mixed_build_{len(defs)}'; body=[]; args=[]
                for i in range(n):
                    small=8 if mode!='odd' else 7
                    if mode=='mixedwidth' and i%2:
                        small=wide//2
                    if mode=='plain':
                        small=wide
                    args.append(f'i{small} %a{i}')
                    if small==wide:
                        value=f'%a{i}'
                    else:
                        op='sext' if mode=='sext' or mode=='mixedop' and i%2 else 'zext'
                        body += [f'%e{i} = {op} i{small} %a{i} to i{wide}']
                        value=f'%e{i}'
                    if mode=='undef' and i==n-1:
                        value='undef'
                    body += [f'%v{i} = insertelement {vt} '+('poison' if i==0 else f'%v{i-1}')+f', i{wide} {value}, i32 {i}']
                body += [f'store {vt} %v{n-1}, ptr %out, align 1','ret void']
                defs.append(f'define void @{name}('+', '.join(args)+', ptr %out) {\n'+'\n'.join(body)+'\n}')
    return '\n'.join(defs)


@pytest.mark.parametrize('options',[('-mcpu=x86-64',),
    ('-mcpu=haswell',),('-mcpu=skylake-avx512',),
    ('-mcpu=x86-64','-mattr=+slow-unaligned-mem-16,+slow-unaligned-mem-32'),
    ('-mtriple=i386-unknown-linux-gnu','-mcpu=pentium3'),
    ('-mcpu=x86-64','-combiner-topological-sorting=false')])
def test_vector_type_and_memory_guards(run_cli,options):
    asm=assembly_DAGCombiner__anonymous_namespace_DAGCombiner_replaceStoreOfFPConstant_llvm_StoreSDNode_and11(run_cli,awkward_vectors_module(),*options)
    assert re.search(r'\b(?:mov|vmov|pinsr|vpinsr)\w*\b',asm)


def predicate_insert_module():
    defs=[]
    for sb,sn in ((1,8),(1,16),(1,32),(1,64),(2,8),(4,4),(8,2)):
        width=sb*sn
        for db in (8,16,32,64):
            if width<db:
                continue
            for total in (128,256,512):
                dn=total//db
                sv,dv=f'<{sn} x i{sb}>',f'<{dn} x i{db}>'
                name=f'predicate_insert_{len(defs)}'
                body=[f'%a = load {dv}, ptr %p, align 1',f'%b = load {sv}, ptr %q, align 1',
                      f'%x = bitcast {sv} %b to i{width}']
                value='%x'
                if width!=db:
                    body += [f'%t = trunc i{width} %x to i{db}']; value='%t'
                body += [f'%r = insertelement {dv} %a, i{db} {value}, i32 1',
                         f'store {dv} %r, ptr %out, align 1','ret void']
                defs.append(f'define void @{name}(ptr %p, ptr %q, ptr %out) {{\n'+'\n'.join(body)+'\n}')
    for small,wide,n in ((8,16,8),(8,32,4),(16,32,4),(16,64,2),(32,64,2),(8,64,2)):
        for index in ('1','%idx'):
            for volatile in ('','volatile '):
                name=f'extload_update_{len(defs)}'
                sv,wv=f'<{n} x i{small}>',f'<{n} x i{wide}>'
                defs.append(f'''define void @{name}(ptr %p, i{wide} %x, i32 %idx) {{
%a = load {sv}, ptr %p, align 1
%b = zext {sv} %a to {wv}
%c = insertelement {wv} %b, i{wide} %x, i32 {index}
%d = trunc {wv} %c to {sv}
store {volatile}{sv} %d, ptr %p, align 1
ret void
}}''')
    return '\n'.join(defs)


@pytest.mark.parametrize('cpu',['x86-64','haswell','skylake-avx512','knl'])
def test_predicate_bitcasts_and_truncating_updates(run_cli,cpu):
    asm=assembly_DAGCombiner__anonymous_namespace_DAGCombiner_replaceStoreOfFPConstant_llvm_StoreSDNode_and11(run_cli,predicate_insert_module(),'-mcpu='+cpu)
    assert re.search(r'\b(?:mov|vmov|kmov)\w*\b',asm)


def register_vectors_module():
    defs=[]
    for sb,sn in ((1,8),(1,16),(1,32),(1,64),(8,2),(16,2),(32,2)):
        width=sb*sn
        for db in (1,8,16,32,64):
            if width<db:
                continue
            dn=16 if db==1 else 128//db
            sv,dv=f'<{sn} x i{sb}>',f'<{dn} x i{db}>'
            for source in ('arg','xor'):
                name=f'reg_insert_{len(defs)}'
                body=[]
                value='%b'
                if source=='xor':
                    body += [f'%c = xor {sv} %b, %c0']; value='%c'
                body += [f'%x = bitcast {sv} {value} to i{width}']
                value='%x'
                if width!=db:
                    body += [f'%y = trunc i{width} %x to i{db}']; value='%y'
                body += [f'%r = insertelement {dv} %a, i{db} {value}, i32 1',f'ret {dv} %r']
                defs.append(f'define {dv} @{name}({dv} %a, {sv} %b, {sv} %c0) {{\n'+'\n'.join(body)+'\n}')
    return '\n'.join(defs)


@pytest.mark.parametrize('options',[('-mcpu=skylake-avx512',),('-mcpu=knl',),
                                    ('-mcpu=skylake-avx512','-combiner-topological-sorting=false')])
def test_register_vector_bitcasts(run_cli,options):
    asm=assembly_DAGCombiner__anonymous_namespace_DAGCombiner_replaceStoreOfFPConstant_llvm_StoreSDNode_and11(run_cli,register_vectors_module(),*options)
    assert re.search(r'\b(?:mov|vmov|kmov|kshift|kand|kor)\w*\b',asm)


def dependency_module():
    defs=[]
    for mode in ('address','extract','loads','mixed'):
        body=[]
        for i in range(560):
            previous='%seed' if i==0 else f'%v{i-1}'
            body += [f'%m{i} = mul i64 {previous}, %factor',
                     f'%v{i} = xor i64 %m{i}, {1234567+i*331}']
        if mode=='address':
            body += ['%base = getelementptr i8, ptr %p, i64 %v559']
        else:
            body += ['%base = getelementptr i8, ptr %p, i64 0']
        if mode in ('extract','mixed'):
            body += ['%v0a = insertelement <4 x i64> %vec, i64 %v559, i32 0']
        for i in range(8):
            body += [f'%dst{i} = getelementptr i64, ptr %base, i64 {i}']
            if mode=='loads':
                body += [f'%src{i} = getelementptr i64, ptr %q, i64 {i}',
                         f'%lp{i} = getelementptr i8, ptr %src{i}, i64 %v559',
                         f'%data{i} = load i64, ptr %lp{i}, align 8']
                value=f'%data{i}'
            elif mode in ('extract','mixed'):
                body += [f'%data{i} = extractelement <4 x i64> %v0a, i32 {i%4}']
                value=f'%data{i}'
            else:
                value=str(19+i)
            body += [f'store i64 {value}, ptr %dst{i}, align 8']
        body += ['store volatile i64 %v559, ptr %q, align 8','ret void']
        defs.append(f'define void @depend_{mode}(ptr %p, ptr %q, i64 %seed, i64 %factor, <4 x i64> %vec) {{\n'+'\n'.join(body)+'\n}')
    return '\n'.join(defs)


@pytest.mark.parametrize('options',[
    ('-combiner-tokenfactor-inline-limit=0','-combiner-store-merge-dependence-limit=0'),
    ('-combiner-topological-sorting=false','-combiner-store-merge-dependence-limit=0'),
])
def test_large_store_dependency_graphs(run_cli,options):
    asm=assembly_DAGCombiner__anonymous_namespace_DAGCombiner_replaceStoreOfFPConstant_llvm_StoreSDNode_and11(run_cli,dependency_module(),'-mcpu=haswell',*options)
    assert 'imulq' in asm
    assert 'xorq' in asm


def partial_merge_module():
    defs=[]
    for shared in (False,True):
        for order in (False,True):
            body=[]
            for i in range(550):
                prev='%a' if i==0 else f'%v{i-1}'
                c='<'+', '.join(f'i64 {1234567+i*331+j}' for j in range(4))+'>'
                body += [f'%m{i} = mul <4 x i64> {prev}, %b',f'%v{i} = xor <4 x i64> %m{i}, {c}']
            for i in (list(range(8))[::-1] if order else range(8)):
                val='%a' if i<4 else '%v549'
                body += [f'%e{i} = extractelement <4 x i64> {val}, i32 {i%4}',
                         f'%p{i} = getelementptr i64, ptr %out, i64 {i if i<4 else i+4}',
                         f'store i64 %e{i}, ptr %p{i}, align 8']
            if shared:
                body += ['store volatile <4 x i64> %v549, ptr %extra, align 1']
            body += ['ret void']
            defs.append(f'define void @partial_{int(shared)}_{int(order)}(<4 x i64> %a, <4 x i64> %b, ptr %out, ptr %extra) {{\n'+'\n'.join(body)+'\n}')
    return '\n'.join(defs)


def test_partial_store_merges_with_expensive_extracts(run_cli):
    asm=assembly_DAGCombiner__anonymous_namespace_DAGCombiner_replaceStoreOfFPConstant_llvm_StoreSDNode_and11(run_cli,partial_merge_module(),'-mcpu=haswell',
                 '-combiner-store-merge-dependence-limit=0','-combiner-tokenfactor-inline-limit=0')
    assert 'vpmul' in asm
    assert 'vpxor' in asm


def test_promoted_predicate_insert_with_delayed_combining(run_cli):
    # llc's debug counter delays combines until scalar type promotion has run.
    # The inserted i8 bitcast can then be implicitly truncated to an i1 lane.
    ir='''define <4 x i32> @maskinsert(<4 x i32> %a, <32 x i1> %b) {
%x = bitcast <32 x i1> %b to i32
%r = insertelement <4 x i32> %a, i32 %x, i32 1
ret <4 x i32> %r
}
define <16 x i1> @truncinsert(<16 x i1> %a, <8 x i1> %b) {
%x = bitcast <8 x i1> %b to i8
%y = trunc i8 %x to i1
%r = insertelement <16 x i1> %a, i1 %y, i32 1
ret <16 x i1> %r
}'''
    asm=assembly_DAGCombiner__anonymous_namespace_DAGCombiner_replaceStoreOfFPConstant_llvm_StoreSDNode_and11(run_cli,ir,'-mcpu=skylake-avx512','-debug-counter=dagcombine=65-10000')
    assert re.search(r'\b(?:kmov|kand|kor|kshift)\w*\b',asm)


def test_lifetime_end_preserves_volatile_store(run_cli):
    ir='''declare void @observe(ptr)
declare void @llvm.lifetime.end.p0(i64 immarg, ptr nocapture)
define void @dead_store() {
%p = alloca i32, align 4
call void @observe(ptr %p)
store i32 1234567, ptr %p, align 4
call void @llvm.lifetime.end.p0(i64 4, ptr %p)
ret void
}
define void @volatile_store() {
%p = alloca i32, align 4
call void @observe(ptr %p)
store volatile i32 1234567, ptr %p, align 4
call void @llvm.lifetime.end.p0(i64 4, ptr %p)
ret void
}'''
    asm=assembly_DAGCombiner__anonymous_namespace_DAGCombiner_replaceStoreOfFPConstant_llvm_StoreSDNode_and11(run_cli,ir)
    dead=re.search(r'^dead_store:.*?^\s*\.Lfunc_end\d+:',asm,re.M|re.S).group()
    live=re.search(r'^volatile_store:.*?^\s*\.Lfunc_end\d+:',asm,re.M|re.S).group()
    assert 'observe' in dead and 'observe' in live
    assert '$1234567' not in dead
    assert '$1234567' in live


def test_packed_integer_store_bytes(run_cli,tmp_path):
    ir,cases=packing_module()
    lib=compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu=haswell')
    buffer=ctypes.c_ubyte*32
    ctypes_for={8:ctypes.c_uint8,16:ctypes.c_uint16,32:ctypes.c_uint32}
    for name,wide,lb,hb,shared in cases:
        if lb not in ctypes_for or hb not in ctypes_for or wide>64:
            continue
        fn=getattr(lib,name)
        fn.argtypes,fn.restype=[ctypes_for[lb],ctypes_for[hb],ctypes.c_void_p,ctypes.c_void_p],None
        for a,b in ((0,0),((1<<lb)-1,1<< (hb-1)),(37,91)):
            out,side=buffer(*([0xcc]*32)),buffer(*([0xa5]*32))
            fn(a,b,out,side)
            result=(a | (b << (wide//2))) & ((1<<wide)-1)
            assert bytes(out)==result.to_bytes(wide//8,'little')+bytes([0xcc])*(32-wide//8),name
            if shared=='none':
                assert bytes(side)==bytes([0xa5])*32,name
            else:
                kept=a if shared=='low' else b
                assert bytes(side)==kept.to_bytes(wide//8,'little')+bytes([0xa5])*(32-wide//8),name

# ---- targeted: DAGCombiner__anonymous_namespace_DAGCombiner_rebuildSetCC_llvm_SDValue_and11 ----
# SelectionDAG branch and FP-cast regression tests through the llc CLI.
def branch_cases():
    definitions, cases = [], []

    def add(body, oracle):
        name = f"branch_{len(cases)}"
        definitions.append(f"""define i32 @{name}(i32 %a, i32 %b, i32 %c, ptr %out) {{
entry:
{body}
  br i1 %cond, label %yes, label %no
yes:
  store volatile i32 111, ptr %out
  ret i32 111
no:
  store volatile i32 222, ptr %out
  ret i32 222
}}""")
        cases.append((name, oracle))

    for inv in (False, True):
        add(f"%x = trunc i32 %a to i1\n%y = trunc i32 %b to i1\n"
            f"%v = xor i1 %x, %y\n%cond = xor i1 %v, {str(inv).lower()}",
            lambda a,b,c,inv=inv: bool((a ^ b) & 1) != inv)
    for shift in (1, 3, 7, 15):
        for mask in (1 << shift, (1 << shift) | 1, (1 << shift) | (1 << (shift + 1))):
            add(f"%m = and i32 %a, {mask}\n%s = lshr i32 %m, {shift}\n%cond = trunc i32 %s to i1",
                lambda a,b,c,shift=shift: bool((a >> shift) & 1))
        add(f"%m = and i32 %a, %b\n%s = lshr i32 %m, {shift}\n%cond = trunc i32 %s to i1",
            lambda a,b,c,shift=shift: bool(((a & b) >> shift) & 1))
    add("%m = and i32 %a, 128\n%k = and i32 %b, 31\n%s = lshr i32 %m, %k\n%cond = trunc i32 %s to i1",
        lambda a,b,c: bool(((a & 128) >> (b & 31)) & 1))
    for multi in (False, True):
        extra = "store volatile i1 %fr, ptr %out\n" if multi else ""
        add("%p = add nsw i32 %a, 1\n%cmp = icmp slt i32 %p, %b\n"
            "%fr = freeze i1 %cmp\n" + extra + "%cond = xor i1 %fr, false",
            lambda a,b,c: ctypes.c_int32(a+1).value < ctypes.c_int32(b).value)
        for swapped in (False, True):
            lhs, rhs = ("%b", "%fr") if swapped else ("%fr", "%b")
            extra = "store volatile i32 %fr, ptr %out\n" if multi else ""
            add(f"%p = add nsw i32 %a, 1\n%fr = freeze i32 %p\n{extra}%cond = icmp ult i32 {lhs}, {rhs}",
                lambda a,b,c,swapped=swapped: b < ((a+1)&0xffffffff) if swapped else ((a+1)&0xffffffff) < b)
    for pred, fn in (("eq", lambda a,b:a==b), ("ult", lambda a,b:a<b)):
        add(f"%cond = icmp {pred} i32 %a, %b", lambda a,b,c,fn=fn:fn(a,b))
    return "\n".join(definitions), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp"),
                                    ("-O3", "-disable-cgp", "-combiner-topological-sorting=false")])
@pytest.mark.parametrize("reverse", [False,True])
def test_branch_conditions(run_cli, tmp_path, options, reverse):
    ir, cases = branch_cases()
    if reverse:
        ir = ir.replace("yes:\n  store volatile i32 111, ptr %out\n  ret i32 111\nno:\n  store volatile i32 222, ptr %out\n  ret i32 222",
                        "no:\n  store volatile i32 222, ptr %out\n  ret i32 222\nyes:\n  store volatile i32 111, ptr %out\n  ret i32 111")
    lib = compile_library(run_cli, tmp_path, ir, *options)
    for name, oracle in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_uint32]*3 + [ctypes.c_void_p]
        fn.restype = ctypes.c_int32
        for a,b,c in ((0,0,0),(1,0,1),(128,7,3),(0xfffffffe,31,7),
                      (0x80000000,0xffffffff,31),(0x55555555,0xaaaaaaaa,1)):
            out = ctypes.c_uint32()
            expected = 111 if oracle(a,b,c) else 222
            assert fn(a,b,c,ctypes.byref(out)) == expected, (name,a,b,c)
            assert out.value == expected, (name,a,b,c)


def cast_cases():
    definitions, cases = [], []
    widths = {"half":16, "float":32, "double":64, "x86_fp80":80, "fp128":128}
    for chain in (("double","float","half"), ("fp128","double","float"),
                  ("x86_fp80","double","float"), ("float","half","double"),
                  ("double","float","x86_fp80"), ("float","half","float")):
        for flags in ("", "contract ", "fast "):
            name = f"cast_{len(cases)}"
            body = ["%x = load double, ptr %p, align 1"]
            prev, pt = "%x", "double"
            for i, ty in enumerate(chain + ("double",)):
                if ty == pt:
                    continue
                op = "fpext" if widths[ty] > widths[pt] else "fptrunc"
                body.append(f"%c{i} = {op} {flags}{pt} {prev} to {ty}")
                prev, pt = f"%c{i}", ty
            body.append(f"store double {prev}, ptr %out, align 1")
            definitions.append(f"define void @{name}(ptr %p, ptr %out) {{\n" + "\n".join(body) + "\nret void\n}")
            cases.append((name, chain))
    # Reusing the load makes the extload fold produce value-preserving rounds.
    for narrow, wide in (("float","double"), ("float","x86_fp80"), ("double","x86_fp80")):
        name = f"cast_{len(cases)}"
        definitions.append(f"""define void @{name}(ptr %p, ptr %out) {{
%x = load {narrow}, ptr %p, align 1
%w = fpext {narrow} %x to {wide}
%r = fptrunc {wide} %w to half
%d = fpext half %r to double
store {wide} %w, ptr %p, align 1
store double %d, ptr %out, align 1
ret void
}}""")
        cases.append((name, (narrow,"half","double")))
    return "\n".join(definitions), cases


@pytest.mark.parametrize("options", [("-O2","-disable-cgp"),
                                    ("-O3","-disable-cgp","-mcpu=haswell")])
def test_fp_cast_chains(run_cli, tmp_path, options):
    ir, cases = cast_cases()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    for name, chain in cases:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_void_p]*2, None
        for value in (0., -0., 1., -2., 0.5, 128., 1.125):
            # All inputs are exactly representable at every intermediate width.
            fmt = "f" if chain[0] == "float" and int(name.split('_')[1]) >= 18 else "d"
            source = (ctypes.c_ubyte*32)(*struct.pack("<"+fmt,value))
            out = ctypes.c_double()
            fn(source,ctypes.byref(out))
            assert struct.pack("<d",out.value) == struct.pack("<d",value), (name,value)


def vector_cast_cases():
    definitions, cases = [], []
    for n in (2,4,8):
        for src,dst,cbits in (("float","double",64), ("double","float",32),
                              ("half","float",32), ("half","double",64)):
            st,dt,ct = f"<{n} x {src}>",f"<{n} x {dst}>",f"<{n} x i{cbits}>"
            op = "fptrunc" if src == "double" and dst == "float" else "fpext"
            name = f"vector_cast_{len(cases)}"
            definitions.append(f"""define void @{name}(ptr %p, ptr %q, ptr %cond, ptr %out) {{
%a = load {st}, ptr %p, align 1
%b = load {st}, ptr %q, align 1
%c = load {ct}, ptr %cond, align 1
%cmp = icmp slt {ct} %c, zeroinitializer
%sel = select <{n} x i1> %cmp, {st} %a, {st} %b
%r = {op} {st} %sel to {dt}
store {dt} %r, ptr %out, align 1
ret void
}}""")
            cases.append((name,n,src,dst,cbits))
    return "\n".join(definitions), cases


@pytest.mark.parametrize("cpu", ["x86-64", "haswell", "skylake-avx512"])
def test_vector_select_casts(run_cli, tmp_path, cpu):
    ir,cases = vector_cast_cases()
    # AVX512 output is checked as assembly on hosts without that instruction set.
    if cpu == "skylake-avx512":
        result = run_cli("-mtriple=x86_64", "-mcpu="+cpu, "-O2", "-disable-cgp", "-verify-machineinstrs", "-o","-","-",stdin=ir)
        assert result.exit_code == 0, result.stderr
        assert "vcvtpd2ps" in result.stdout
        assert "vcvtps2pd" in result.stdout
        return
    lib = compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp","-mcpu="+cpu)
    fmt = {"half":"e","float":"f","double":"d"}
    buf = ctypes.c_ubyte*128
    for name,n,src,dst,cbits in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*4,None
        a = [float(i+1) for i in range(n)]
        b = [-float(i+1) for i in range(n)]
        p,q = buf(*struct.pack("<"+fmt[src]*n,*a)),buf(*struct.pack("<"+fmt[src]*n,*b))
        cond = buf(*b"".join((-1 if i%2 else 0).to_bytes(cbits//8,"little",signed=True) for i in range(n)))
        out = buf(*([0xcc]*128))
        fn(p,q,cond,out)
        expected = struct.pack("<"+fmt[dst]*n,*(a[i] if i%2 else b[i] for i in range(n)))
        assert bytes(out) == expected+bytes([0xcc])*(128-len(expected)),name


def test_uint_conversion_and_nuw_truncations(run_cli,tmp_path):
    definitions = []
    cases = []
    for bits in (1,8,16,32):
        for flags in ("", "nuw "):
            name = f"uint_{bits}_{bool(flags)}"
            definitions.append(f"define double @{name}(i64 %a) {{\n%x = trunc {flags}i64 %a to i{bits}\n%r = uitofp i{bits} %x to double\nret double %r\n}}")
            cases.append((name,bits,bool(flags)))
    for pred in ("eq","ult","slt"):
        definitions.append(f"define double @cmp_{pred}(i64 %a) {{\n%c = icmp {pred} i64 %a, 42\n%r = uitofp i1 %c to double\nret double %r\n}}")
    lib = compile_library(run_cli,tmp_path,"\n".join(definitions),"-O2","-disable-cgp")
    for name,bits,nuw in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_uint64],ctypes.c_double
        mask = (1<<bits)-1
        for value in (0,1,mask,mask//2):
            assert fn(value) == float(value & mask),(name,value)
        if not nuw:
            assert fn(mask+1) == 0.,name
    for pred in ("eq","ult","slt"):
        fn = getattr(lib,"cmp_"+pred)
        fn.argtypes,fn.restype = [ctypes.c_uint64],ctypes.c_double
        for value in (0,41,42,43,0xffffffffffffffff):
            expected = value == 42 if pred == "eq" else (ctypes.c_int64(value).value < 42 if pred == "slt" else value < 42)
            assert fn(value) == float(expected),(pred,value)


def late_branch_module(reverse=False):
    definitions = []
    def add(args, body):
        name = f"late_branch_{len(definitions)}"
        definitions.append(f"""define i32 @{name}({args}, ptr %out) {{
entry:
{body}
br i1 %cond, label %yes, label %no
yes:
store volatile i32 111, ptr %out
ret i32 111
no:
store volatile i32 222, ptr %out
ret i32 222
}}""")
    for bits in (1,8,16,32,64,128):
        t = f"i{bits}"
        if bits == 1:
            for invert in (False, True):
                add("i1 %a, i1 %b", "%fr = freeze i1 %a\nstore volatile i1 %fr, ptr %out\n"
                    f"%cond = xor i1 %fr, {str(invert).lower()}")
                add("i1 %a, i1 %b", f"%v = xor i1 %a, %b\n%cond = xor i1 %v, {str(invert).lower()}")
            continue
        for shift in (1,bits-1):
            for variable in (False,True):
                k = "%k" if variable else str(shift)
                for mask in (1<<shift, (1<<shift)|1):
                    add(f"{t} %a, {t} %b", f"%k = and {t} %b, {bits-1}\n%m = and {t} %a, {mask}\n%s = lshr {t} %m, {k}\n%cond = icmp ne {t} %s, 0")
                    add(f"{t} %a, {t} %b", f"%k = and {t} %b, {bits-1}\n%m = and {t} %a, {mask}\n%s = lshr {t} %m, {k}\n%cond = trunc {t} %s to i1")
                add(f"{t} %a, {t} %b", f"%k = and {t} %b, {bits-1}\n%m = and {t} %a, %b\n%s = lshr {t} %m, {k}\n%cond = icmp ne {t} %s, 0")
        for invert in (False,True):
            test = "eq" if invert else "ne"
            add(f"{t} %a, {t} %b",f"%v = xor {t} %a, %b\n%cond = icmp {test} {t} %v, 0")
            add(f"{t} %a, {t} %b",f"%v = xor {t} %a, %b\n%cond = trunc {t} %v to i1")
        add(f"{t} %a, {t} %b", f"%k = and {t} %b, {bits-1}\n%m = and {t} %a, 1\n%s = lshr {t} %m, %k\n%cond = icmp ne {t} %s, 0")
    ir = "\n".join(definitions)
    if reverse:
        ir = ir.replace("yes:\nstore volatile i32 111, ptr %out\nret i32 111\nno:\nstore volatile i32 222, ptr %out\nret i32 222",
                        "no:\nstore volatile i32 222, ptr %out\nret i32 222\nyes:\nstore volatile i32 111, ptr %out\nret i32 111")
    return ir


@pytest.mark.parametrize("options", [("-O0","-fast-isel=false"),
                                    ("-O2","-disable-cgp"),
                                    ("-O3","-disable-cgp","-combiner-topological-sorting=false")])
@pytest.mark.parametrize("reverse", [False,True])
def test_legalized_branch_shapes(run_cli, options, reverse):
    result = run_cli("-mtriple=x86_64", *options, "-verify-machineinstrs", "-o","-","-",stdin=late_branch_module(reverse))
    assert result.exit_code == 0,result.stderr
    assert "late_branch_0:" in result.stdout
    assert "late_branch_128:" in result.stdout
    assert "retq" in result.stdout


def direct_round_module():
    definitions, cases = [], []
    for src,mid,dst in (("double","float","half"), ("fp128","double","float"),
                         ("x86_fp80","double","float"), ("fp128","float","half")):
        for f0,f1 in (("",""),("contract ","contract "),("fast ","fast "),("","contract "),("contract ","")):
            name = f"direct_round_{len(cases)}"
            definitions.append(f"""define void @{name}(ptr %p, ptr %out) {{
%x = load {src}, ptr %p, align 1
%m = fptrunc {f0}{src} %x to {mid}
%r = fptrunc {f1}{mid} %m to {dst}
store {dst} %r, ptr %out, align 1
ret void
}}""")
            cases.append((name,src,dst))
    return "\n".join(definitions), cases


@pytest.mark.parametrize("cpu", ["x86-64", "haswell"])
def test_direct_double_rounds(run_cli,tmp_path,cpu):
    from test_r5_extended_fp import encode_extended
    ir,cases = direct_round_module()
    lib = compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp","-mcpu="+cpu)
    buf = ctypes.c_ubyte*32
    for name,src,dst in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*2,None
        for value in (0.,-0.,1.,-2.,0.5,1.125,128.):
            raw = struct.pack("<d",value) if src == "double" else encode_extended(value,80 if src == "x86_fp80" else 128)
            p,out = buf(*raw),buf(*([0xcc]*32))
            fn(p,out)
            expected = struct.pack("<"+("e" if dst=="half" else "f"),value)
            assert bytes(out)==expected+bytes([0xcc])*(32-len(expected)),(name,value)


def test_constant_frexp_and_integer_rounding(run_cli,tmp_path):
    definitions, checks = [], []
    for op in ("lrint","llrint","lround","llround"):
        definitions.append(f"declare i64 @llvm.{op}.i64.f64(double)")
        for k in (0.,1.5,-2.5,8.):
            name = f"{op}_{len(checks)}"
            definitions.append(f"define i64 @{name}() {{\n%r = call i64 @llvm.{op}.i64.f64(double {k})\nret i64 %r\n}}")
            expected = round(k) if op in ("lrint","llrint") else math.copysign(math.floor(abs(k)+0.5),k)
            checks.append((name,int(expected)))
    definitions.append("declare {<4 x double>, <4 x i32>} @llvm.frexp.v4f64.v4i32(<4 x double>)")
    definitions.append("""define void @constant_frexp(ptr %p, ptr %e) {
%r = call {<4 x double>, <4 x i32>} @llvm.frexp.v4f64.v4i32(<4 x double> <double 1.0, double 2.0, double -8.0, double 0.0>)
%f = extractvalue {<4 x double>, <4 x i32>} %r, 0
%x = extractvalue {<4 x double>, <4 x i32>} %r, 1
store <4 x double> %f, ptr %p, align 1
store <4 x i32> %x, ptr %e, align 1
ret void
}""")
    lib = compile_library(run_cli,tmp_path,"\n".join(definitions),"-O2","-disable-cgp")
    for name,expected in checks:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [],ctypes.c_int64
        assert fn()==expected,name
    fn = lib.constant_frexp
    fn.argtypes,fn.restype = [ctypes.c_void_p]*2,None
    fractions,exponents = (ctypes.c_double*4)(),(ctypes.c_int32*4)()
    fn(fractions,exponents)
    assert list(fractions)==[0.5,0.5,-0.5,0.]
    assert list(exponents)==[1,2,4,0]


def test_nuw_wide_conversion(run_cli,tmp_path):
    ir = """define double @nuw_wide(ptr %p) {
%x = load i128, ptr %p, align 1
%t = trunc nuw i128 %x to i32
%r = uitofp i32 %t to double
ret double %r
}"""
    lib = compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp")
    fn = lib.nuw_wide
    fn.argtypes,fn.restype = [ctypes.c_void_p],ctypes.c_double
    for value in (0,1,65535,0xffffffff):
        p = (ctypes.c_uint64*2)(value,0)
        assert fn(p)==float(value)


def x87_return_module():
    definitions = ["declare double @returned_double()", "declare float @returned_float()"]
    for src in ("double","float"):
        for dst in ("half","float","double","x86_fp80","fp128"):
            if src == dst:
                continue
            op = "fptrunc" if dst == "half" or (src=="double" and dst=="float") else "fpext"
            name = f"returned_{src}_to_{dst}"
            definitions.append(f"""define void @{name}(ptr %out) {{
%x = call {src} @returned_{src}()
%r = {op} {src} %x to {dst}
store {dst} %r, ptr %out, align 1
ret void
}}""")
    return "\n".join(definitions)


@pytest.mark.parametrize("options", [("-mtriple=i386-linux-gnu","-mcpu=pentium4"),
                                    ("-mtriple=i386-linux-gnu","-mcpu=pentium3"),
                                    ("-mtriple=x86_64-linux-gnu","-mcpu=x86-64")])
def test_x87_return_casts(run_cli,options):
    result = run_cli(*options,"-O2","-disable-cgp","-verify-machineinstrs","-o","-","-",stdin=x87_return_module())
    assert result.exit_code==0,result.stderr
    assert "returned_double_to_float:" in result.stdout
    assert "returned_float_to_fp128:" in result.stdout
    assert "call" in result.stdout


def test_mismatched_single_bit_shift(run_cli,tmp_path):
    # Branch placement preserves the original condition instead of its inverse.
    ir = """define i32 @mismatched_bit(i32 %a, ptr %p) {
%m = and i32 %a, 128
%s = lshr i32 %m, 3
%cond = trunc i32 %s to i1
br i1 %cond, label %yes, label %no
no:
store volatile i32 222, ptr %p
ret i32 222
yes:
store volatile i32 111, ptr %p
ret i32 111
}"""
    lib=compile_library(run_cli,tmp_path,ir,"-O2","-disable-cgp","-combiner-topological-sorting=false")
    fn=lib.mismatched_bit
    fn.argtypes,fn.restype=[ctypes.c_uint32,ctypes.c_void_p],ctypes.c_int32
    for value in (0,8,128,0xffffffff):
        out=ctypes.c_int32()
        assert fn(value,ctypes.byref(out))==222
        assert out.value==222


def delayed_combine_module(kind):
    if kind in ("xor","not"):
        args="i8 %a,i8 %b,ptr %p,ptr %q"
        extra="%nv=xor i8 %v,-1\n" if kind=="not" else ""
        value="%nv" if kind=="not" else "%v"
        body=f"%a1=lshr i8 %a,7\n%b1=lshr i8 %b,7\n%v=xor i8 %a1,%b1\n{extra}%cond=trunc i8 {value} to i1"
        tail="br i1 %cond,label %yes,label %no\nno:\nstore volatile i32 222,ptr %p\nret void\nyes:\nstore volatile i32 111,ptr %p\nret void"
    else:
        args="i64 %a,i64 %b,ptr %p,ptr %q"
        body="%cond=icmp ult i64 %a,%b\n%r=uitofp i1 %cond to double"
        tail="store double %r,ptr %p,align 1\nret void"
    # Vector division expands during vector operation legalization. The debug
    # counter is llc's CLI facility for isolating a problematic DAG combine.
    vector="""%x=load <4 x i32>,ptr %p,align 1
%y=load <4 x i32>,ptr %q,align 1
%d=udiv <4 x i32> %x,%y
store volatile <4 x i32> %d,ptr %q,align 1
"""
    return f"define void @delayed_{kind}({args}) {{\n{body}\n{vector}{tail}\n}}"


@pytest.mark.parametrize("kind,skip,topological", [
    *(('not',skip,order) for order in (False,True) for skip in range(0,129,8)),
    ('uint',48,True),
])
def test_debug_counter_delayed_combines(run_cli,kind,skip,topological):
    result=run_cli("-mtriple=x86_64","-mcpu=skylake-avx512","-O2","-disable-cgp",
                   "-combiner-topological-sorting="+str(topological).lower(),
                   f"-debug-counter=dagcombine={skip}-1000000","-verify-machineinstrs","-o","-","-",
                   stdin=delayed_combine_module(kind))
    assert result.exit_code==0,result.stderr
    assert f"delayed_{kind}:" in result.stdout
    assert "divl" in result.stdout or "vdivpd" in result.stdout
    assert "retq" in result.stdout

from test_r7_mixed_buildvectors import test_vectors_built_from_mixed_sizes as check_mixed
from test_r7_sparse_zero_vectors import test_zero_filled_vectors as check_sparse


# ---- targeted: DAGCombiner__anonymous_namespace_DAGCombiner_createBuildVecShuffle_llvm_SDLoc_const_llvm_SDNode_llvm_ArrayRef_int_llvm_SDValue_llvm_SDValue_unsigned_int_bool_and7 ----
# User-facing llc regressions for BUILD_VECTOR DAG combines.
@pytest.mark.parametrize('options', [('-O2', '-disable-cgp'),
                                    ('-O2', '-disable-cgp', '-combiner-topological-sorting=false')])
def test_mixed_source_sizes(run_cli, tmp_path, options):
    check_mixed(run_cli, tmp_path, options)


def test_sparse_zero_extensions(run_cli, tmp_path):
    check_sparse(run_cli, tmp_path, ('-O2', '-disable-cgp'))


def extension_module_DAGCombiner__anonymous_namespace_DAGCombiner_createBuildVecShuffle_llvm_SDLoc_const_llvm_SDNode_llvm_ArrayRef_int_llvm_SDValue_llvm_SDValue_unsigned_int_bool_and7():
    defs, cases = [], []
    for small, wide, n, srcn in ((8,32,4,16),(16,32,4,8),(32,64,2,4),
                                  (8,16,8,16),(8,32,4,4),(16,64,2,8)):
        for kinds in ('zero','sign','mixed','reverse'):
            for offset in (0,n):
                if offset+n > srcn:
                    continue
                name = f'extend_{len(cases)}'
                st, vt = f'<{srcn} x i{small}>', f'<{n} x i{wide}>'
                body = [f'%a = load {st}, ptr %p, align 1']
                for i in range(n):
                    ext = 'sext' if kinds == 'sign' or (kinds == 'mixed' and i%2) or (kinds=='reverse' and not i%2) else 'zext'
                    body += [f'%x{i} = extractelement {st} %a, i32 {offset+i}',
                             f'%e{i} = {ext} i{small} %x{i} to i{wide}',
                             f'%v{i} = insertelement {vt} '+('poison' if i==0 else f'%v{i-1}')+f', i{wide} %e{i}, i32 {i}']
                body += [f'store {vt} %v{n-1}, ptr %out, align 1', 'ret void']
                defs.append(f'define void @{name}(ptr %p, ptr %out) {{\n'+'\n'.join(body)+'\n}')
                cases.append((name,small,wide,n,srcn,kinds,offset))
    return '\n'.join(defs), cases


@pytest.mark.parametrize('sorting', ['true','false'])
def test_adjacent_mixed_extensions(run_cli, tmp_path, sorting):
    ir, cases = extension_module_DAGCombiner__anonymous_namespace_DAGCombiner_createBuildVecShuffle_llvm_SDLoc_const_llvm_SDNode_llvm_ArrayRef_int_llvm_SDValue_llvm_SDValue_unsigned_int_bool_and7()
    lib = compile_library(run_cli, tmp_path, ir, '-O2', '-disable-cgp',
                          '-combiner-topological-sorting='+sorting)
    for name,small,wide,n,srcn,kinds,offset in cases:
        ty = {8:ctypes.c_uint8,16:ctypes.c_uint16,32:ctypes.c_uint32}[small]
        ot = {16:ctypes.c_uint16,32:ctypes.c_uint32,64:ctypes.c_uint64}[wide]
        fn = getattr(lib,name)
        fn.argtypes, fn.restype = [ctypes.c_void_p]*2, None
        values = [((1<<(small-1)) + 17*i) & ((1<<small)-1) for i in range(srcn)]
        out = (ot*(n+1))(*([79]*(n+1)))
        fn((ty*srcn)(*values),out)
        expected = []
        for i,v in enumerate(values[offset:offset+n]):
            signed = kinds == 'sign' or (kinds=='mixed' and i%2) or (kinds=='reverse' and not i%2)
            if signed and v & (1<<(small-1)):
                v -= 1<<small
            expected.append(v & ((1<<wide)-1))
        assert list(out) == expected+[79], name


def bitcast_splat_module():
    defs, cases = [], []
    for small, srcn, n in ((8,2,8),(8,4,4),(16,2,4),(32,2,2),
                            (8,8,2),(16,4,4),(8,4,8),(8,2,3)):
        wide = small*srcn
        st, vt = f'<{srcn} x i{small}>', f'<{n} x i{wide}>'
        name = f'bitcast_splat_{len(cases)}'
        body = [f'%a = load {st}, ptr %p, align 1', f'%x = bitcast {st} %a to i{wide}']
        for i in range(n):
            body.append(f'%v{i} = insertelement {vt} '+('poison' if i==0 else f'%v{i-1}')+f', i{wide} %x, i32 {i}')
        body += [f'store {vt} %v{n-1}, ptr %out, align 1','ret void']
        defs.append(f'define void @{name}(ptr %p, ptr %out) {{\n'+'\n'.join(body)+'\n}')
        cases.append((name,wide,n))
    return '\n'.join(defs),cases


def test_bitcast_splat_to_concat(run_cli, tmp_path):
    ir,cases = bitcast_splat_module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp')
    data = bytes([0x81,0xfe,0x73,0x42,0x35,0xab,0xcd,0x10])
    for name,wide,n in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*2,None
        out = ctypes.create_string_buffer(b'\xcc'*(wide*n//8+1),wide*n//8+1)
        fn(ctypes.create_string_buffer(data),out)
        assert out.raw == data[:wide//8]*n+b'\xcc',name


def test_different_extension_sources(run_cli, tmp_path):
    ir = '''define void @different_sources(ptr %p, ptr %q, ptr %out) {
%a = load <8 x i16>, ptr %p, align 1
%b = load <8 x i16>, ptr %q, align 1
%x = extractelement <8 x i16> %a, i32 0
%y = extractelement <8 x i16> %b, i32 1
%xx = zext i16 %x to i32
%yy = sext i16 %y to i32
%v0 = insertelement <4 x i32> zeroinitializer, i32 %xx, i32 0
%v1 = insertelement <4 x i32> %v0, i32 %yy, i32 1
store <4 x i32> %v1, ptr %out, align 1
ret void
}'''
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp')
    fn = lib.different_sources
    fn.argtypes,fn.restype = [ctypes.c_void_p]*3,None
    a = (ctypes.c_uint16*8)(65535,1,2,3,4,5,6,7)
    b = (ctypes.c_uint16*8)(0,32769,2,3,4,5,6,7)
    out = (ctypes.c_int32*4)()
    fn(a,b,out)
    assert list(out) == [65535,-32767,0,0]


def single_extension_module():
    defs, cases = [], []
    for small, wide, srcn, n in ((24,32,4,4),(7,16,8,8),(9,32,8,4),
                                  (8,32,16,4),(16,64,8,2),(8,16,16,8),
                                  (8,32,8,4),(1,32,16,4),(1,8,16,16),(7,8,16,16),(9,16,8,8)):
        for dynamic in (False,True):
            for lane in (0,n-1):
                name = f'single_{len(cases)}'
                st,vt = f'<{srcn} x i{small}>',f'<{n} x i{wide}>'
                idx = '%idx' if dynamic else str(srcn-1)
                body = [f'%a = load {st}, ptr %p, align 1',
                        f'%x = extractelement {st} %a, i32 {idx}',
                        f'%e = zext i{small} %x to i{wide}',
                        f'%v = insertelement {vt} poison, i{wide} %e, i32 {lane}',
                        f'store {vt} %v, ptr %out, align 1','ret void']
                defs.append(f'define void @{name}(ptr %p, ptr %out, i32 %idx) {{\n'+'\n'.join(body)+'\n}')
                cases.append((name,small,wide,srcn,n,dynamic,lane))
    return '\n'.join(defs),cases


@pytest.mark.parametrize('sorting',['true','false'])
def test_single_defined_lane(run_cli,tmp_path,sorting):
    ir,cases = single_extension_module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp',
                          '-combiner-topological-sorting='+sorting)
    for name,small,wide,srcn,n,dynamic,lane in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p,ctypes.c_void_p,ctypes.c_uint32],None
        data = bytes((29*i+0x87)&255 for i in range((small*srcn+7)//8))
        for idx in (0,srcn-1):
            out = ctypes.create_string_buffer(n*wide//8)
            fn(ctypes.create_string_buffer(data),out,idx)
            selected = idx if dynamic else srcn-1
            expected = (int.from_bytes(data,'little') >> (small*selected)) & ((1<<small)-1)
            assert int.from_bytes(out.raw[lane*wide//8:(lane+1)*wide//8],'little') == expected,name


@pytest.mark.parametrize('cpu',['haswell','skylake-avx512'])
def test_wider_source_shuffle_legality(run_cli,cpu):
    from test_r7_mixed_buildvectors import module
    ir,cases = module()
    result = run_cli('-mtriple=x86_64','-mcpu='+cpu,'-O2','-disable-cgp',
                     '-verify-machineinstrs','-o','-',stdin=ir,timeout=90)
    assert result.exit_code == 0,result.stderr
    for name,*_ in cases:
        assert name+':' in result.stdout,name
    assert 'retq' in result.stdout
    assert '%ymm' in result.stdout or '%zmm' in result.stdout


def test_late_zero_filled_build(run_cli,tmp_path):
    # Enable the initial insertion combine, then postpone the resulting
    # BUILD_VECTOR until vector division has forced vector legalization.
    ir = '''define void @late_zero(i8 %x, ptr %out) {
%a = load <4 x i32>, ptr %out, align 1
%b = add <4 x i32> %a, <i32 1,i32 1,i32 1,i32 1>
%d = udiv <4 x i32> %a, %b
store volatile <4 x i32> %d, ptr %out, align 1
%e = zext i8 %x to i32
%v = insertelement <4 x i32> zeroinitializer, i32 %e, i32 0
store <4 x i32> %v, ptr %out, align 1
ret void
}'''
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp',
                          '-debug-counter=dagcombine=0-3:24-100000',
                          '-combiner-topological-sorting=false')
    fn = lib.late_zero
    fn.argtypes,fn.restype = [ctypes.c_uint8,ctypes.c_void_p],None
    for value in (0,1,128,255):
        out = (ctypes.c_uint32*4)(17,17,17,17)
        fn(value,out)
        assert list(out) == [value,0,0,0]


@pytest.mark.parametrize('bits',[8,16,32,64])
@pytest.mark.parametrize('skip',[0,16,32,48,64,80,96,112,128])
def test_predicate_bitcast_splats(run_cli,bits,skip):
    n=128//bits
    st,vt=f'<{bits} x i1>',f'<{n} x i{bits}>'
    body=[f'%a = load {st},ptr %p,align 1',f'%x = bitcast {st} %a to i{bits}']
    for i in range(n):
        body.append(f'%v{i} = insertelement {vt} '+('poison' if i==0 else f'%v{i-1}')+f',i{bits} %x,i32 {i}')
    body += [f'store {vt} %v{n-1},ptr %out,align 1','ret void']
    ir='define void @mask_splat(ptr %p,ptr %out) {\n'+'\n'.join(body)+'\n}'
    result=run_cli('-mtriple=x86_64','-mcpu=skylake-avx512','-O2','-disable-cgp',
                   f'-debug-counter=dagcombine={skip}-100000',
                   '-verify-machineinstrs','-o','-',stdin=ir)
    assert result.exit_code==0,result.stderr
    assert 'mask_splat:' in result.stdout
    assert 'retq' in result.stdout
    assert 'mov' in result.stdout


@pytest.mark.parametrize('small,wide,n',[(1,8,16),(8,16,8),(8,32,4),(16,32,4),(32,64,2)])
@pytest.mark.parametrize('form',['truncate','shift','mask'])
@pytest.mark.parametrize('sorting',['true','false'])
def test_only_low_extension_bits_observed(run_cli,tmp_path,small,wide,n,form,sorting):
    st,vt=f'<{n} x i{small}>',f'<{n} x i{wide}>'
    body=[f'%a=load {st},ptr %p,align 1']
    for i in range(n):
        body += [f'%x{i}=extractelement {st} %a,i32 {i}',
                 f'%e{i}=zext i{small} %x{i} to i{wide}',
                 f'%v{i}=insertelement {vt} '+('poison' if i==0 else f'%v{i-1}')+f',i{wide} %e{i},i32 {i}']
    if form=='truncate':
        body += [f'%r=trunc {vt} %v{n-1} to {st}',f'store {st} %r,ptr %out,align 1']
    elif form=='shift':
        mask='<'+','.join(f'i{wide} {wide-small}' for _ in range(n))+'>'
        body += [f'%r=shl {vt} %v{n-1},{mask}',f'store {vt} %r,ptr %out,align 1']
    else:
        mask='<'+','.join(f'i{wide} {(1<<small)-1}' for _ in range(n))+'>'
        body += [f'%r=and {vt} %v{n-1},{mask}',f'store {vt} %r,ptr %out,align 1']
    ir='define void @low_bits(ptr %p,ptr %out) {\n'+'\n'.join(body)+'\nret void\n}'
    lib=compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-combiner-topological-sorting='+sorting)
    fn=lib.low_bits
    fn.argtypes,fn.restype=[ctypes.c_void_p]*2,None
    data=bytes((0x87+29*i)&255 for i in range((n*small+7)//8))
    out=ctypes.create_string_buffer(n*wide//8)
    fn(ctypes.create_string_buffer(data),out)
    if form=='truncate':
        assert out.raw[:len(data)]==data
    else:
        packed=int.from_bytes(data,'little')
        expected=[]
        for i in range(n):
            x=(packed>>(i*small))&((1<<small)-1)
            expected.append(x<<(wide-small) if form=='shift' else x)
        assert out.raw==b''.join(v.to_bytes(wide//8,'little') for v in expected)


@pytest.mark.parametrize('first,skip',[(3,32)])
def test_single_bit_vector_shuffle_legality(run_cli,first,skip):
    # v1i1 has a different shuffle action from the wider predicate vectors.
    ir='''define void @one_bit(ptr %p,ptr %out,ptr %q) {
%a=load <4 x i1>,ptr %p,align 1
%x=extractelement <4 x i1> %a,i32 3
%r=insertelement <1 x i1> poison,i1 %x,i32 0
%u=load <4 x i32>,ptr %q,align 1
%den=add <4 x i32> %u,<i32 1,i32 1,i32 1,i32 1>
%d=udiv <4 x i32> %u,%den
store volatile <4 x i32> %d,ptr %q,align 1
store <1 x i1> %r,ptr %out,align 1
ret void
}'''
    result=run_cli('-mtriple=x86_64','-mcpu=skylake-avx512','-O2','-disable-cgp',
                   '-combiner-topological-sorting=false',
                   f'-debug-counter=dagcombine=0-{first}:{skip}-100000',
                   '-verify-machineinstrs','-o','-',stdin=ir)
    assert result.exit_code==0,result.stderr
    assert 'one_bit:' in result.stdout
    assert 'retq' in result.stdout
    assert 'mov' in result.stdout

# ---- targeted: DAGCombiner__narrowExtractedVectorLoad_llvm_EVT_llvm_SDValue_unsigned_int_llvm_SDLoc_const_llvm_SelectionDAG_and11 ----
# SelectionDAG vector combines exercised through llc's public IR interface.
def focused_module():
    decls, defs = set(), []
    def add(body):
        name = 'focus_' + str(len(defs))
        defs.append(f'define void @{name}(ptr %p, ptr %q, ptr %out, ptr %extra) {{\n{body}\nret void\n}}')
    def mask(xs):
        return '<' + ', '.join('i32 '+str(x) for x in xs) + '>'
    # Extract a fraction of an operation whose lanes are wider than the result.
    for bits,n in ((64,2),(128,2),(128,4),(256,2),(96,4)):
        for subbits,k in ((8,4),(8,8),(16,4),(32,2)):
            total = bits*n
            if total % subbits or total <= subbits*k:
                continue
            t,b,s = f'<{n} x i{bits}>', f'<{total//subbits} x i{subbits}>', f'<{k} x i{subbits}>'
            ext = f'llvm.vector.extract.v{k}i{subbits}.v{total//subbits}i{subbits}'
            decls.add(f'declare {s} @{ext}({b},i64 immarg)')
            for op in ('add','xor','mul'):
                add(f'%a = load {t},ptr %p,align 1\n%b = load {t},ptr %q,align 1\n%v = {op} {t} %a,%b\n%c = bitcast {t} %v to {b}\n%e = call {s} @{ext}({b} %c,i64 0)\nstore {s} %e,ptr %out,align 1')
    # Shared binary operations must not be duplicated to narrow an extract.
    for bits,n,k in ((8,32,16),(16,16,8),(32,8,4),(64,4,2)):
        t,s=f'<{n} x i{bits}>',f'<{k} x i{bits}>'
        ext=f'llvm.vector.extract.v{k}i{bits}.v{n}i{bits}'
        decls.add(f'declare {s} @{ext}({t},i64 immarg)')
        for op in ('add','mul','xor','shl'):
            for idx in (0,k):
                add(f'%a = load {t},ptr %p,align 1\n%b = load {t},ptr %q,align 1\n%v = {op} {t} %a,%b\n%e = call {s} @{ext}({t} %v,i64 {idx})\nstore {s} %e,ptr %out,align 1\nstore {t} %v,ptr %extra,align 1')
    # Different FP widths make the concat result illegal even when its integer
    # source and the integer-to-FP conversion are supported.
    for ib in (8,16,32,64):
        for fp in ('half','float','double'):
            for n in (2,4,8):
                it,ft,rt=f'<{n} x i{ib}>',f'<{n} x {fp}>',f'<{2*n} x {fp}>'
                for cast in ('sitofp','uitofp'):
                    add(f'%a = load {it},ptr %p,align 1\n%b = load {it},ptr %q,align 1\n%x = {cast} {it} %a to {ft}\n%y = {cast} {it} %b to {ft}\n%r = shufflevector {ft} %x,{ft} %y,<{2*n} x i32> {mask(range(2*n))}\nstore {rt} %r,ptr %out,align 1')
    # A shuffle of scalar-built inputs with repeated nonconstant operands.
    for bits,n in ((8,16),(16,8),(32,4),(64,2)):
        t=f'<{n} x i{bits}>'
        for form in ('dup','splat','undef'):
            body=f'%a = load i{bits},ptr %p,align 1\n%b = load i{bits},ptr %q,align 1\n'
            old='poison'
            for j in range(n):
                val='%a' if form=='splat' or j%2==0 else '%b'
                body+=f'%v{j} = insertelement {t} {old},i{bits} {val},i32 {j}\n'
                old=f'%v{j}'
            mm=[0,0]+list(range(2,n)) if form=='dup' else list(reversed(range(n)))
            if form=='undef':
                mm=[0,'poison']+list(range(2,n))
            body+=f'%r = shufflevector {t} {old},{t} zeroinitializer,<{n} x i32> {mask(mm)}\nstore {t} %r,ptr %out,align 1'
            add(body)
    return '\n'.join(sorted(decls)+defs)


@pytest.mark.parametrize('cpu',['x86-64','haswell','skylake-avx512'])
@pytest.mark.parametrize('sorting',['false','true'])
def test_focused_vector_combines(run_cli,tmp_path,cpu,sorting):
    ir=focused_module()
    result=run_cli('-mtriple=x86_64','-mcpu='+cpu,'-O2','-disable-cgp',
                   '-fast-isel=false','-verify-machineinstrs',
                   '-combiner-topological-sorting='+sorting,'-o','-',stdin=ir,timeout=120)
    assert result.exit_code == 0,result.stderr
    names=re.findall(r'^define void @(\w+)',ir,re.M)
    assert set(names) <= set(re.findall(r'^(\w+):',result.stdout,re.M))
    assert len(re.findall(r'^\s*retq\s*$',result.stdout,re.M)) == len(names)


def shuffle_module():
    defs,decls=[],set()
    def mask(xs): return '<'+', '.join('i32 '+str(x) for x in xs)+'>'
    def add(body):
        defs.append(f'define void @shuffle_{len(defs)}(ptr %p,ptr %q,ptr %out) {{\n{body}\nret void\n}}')
    for bits,n in ((8,16),(16,8),(32,4),(64,2),(1,8),(1,16),(1,32),(1,64)):
        t=f'<{n} x i{bits}>'
        for phase in (0,1,2):
            for base in ('undef','poison'):
                body=f'%a = load i{bits},ptr %p,align 1\n%b = load i{bits},ptr %q,align 1\n'
                operands=[]
                for label in ('x','y'):
                    prev=base
                    for j in range(n):
                        if (j+int(label=='y'))%3==phase:
                            continue
                        val='%a' if phase!=2 or label=='x' else '%b'
                        body+=f'%{label}{j} = insertelement {t} {prev},i{bits} {val},i32 {j}\n'
                        prev=f'%{label}{j}'
                    operands.append(prev)
                mm=[(n if j%2 else 0)+(j*3+1)%n for j in range(n)]
                body+=f'%r = shufflevector {t} {operands[0]},{t} {operands[1]},<{n} x i32> {mask(mm)}\nstore {t} %r,ptr %out,align 1'
                add(body)
    # More than two concat operands, with the second source reused.
    for bits,n in ((8,64),(16,32),(32,16),(64,8)):
        k=n//4
        t,s,h=f'<{n} x i{bits}>',f'<{k} x i{bits}>',f'<{2*k} x i{bits}>'
        ext=f'llvm.vector.extract.v{k}i{bits}.v{n}i{bits}'
        decls.add(f'declare {s} @{ext}({t},i64 immarg)')
        for kind in ('repeat','third','undef'):
            body=f'%a = load volatile {t},ptr %p,align 1\n%b = load volatile {t},ptr %q,align 1\n%c = load volatile {t},ptr %out,align 1\n'
            for j in range(4):
                vec='%a' if j==0 else '%c' if kind=='third' and j==3 else '%b'
                body+=f'%e{j} = call {s} @{ext}({t} {vec},i64 {j*k})\n'
            body+=f'%lo = shufflevector {s} %e0,{s} %e1,<{2*k} x i32> {mask(range(2*k))}\n%hi = shufflevector {s} %e2,{s} %e3,<{2*k} x i32> {mask(range(2*k))}\n%r = shufflevector {h} %lo,{h} %hi,<{n} x i32> {mask(range(n))}\nstore {t} %r,ptr %out,align 1'
            add(body)
    # Arithmetic and overflow vectors are different results of one DAG node.
    for n,k in ((8,4),(16,8),(32,16)):
        t,s=f'<{n} x i32>',f'<{k} x i32>'
        ov=f'llvm.uadd.with.overflow.v{n}i32'
        ext=f'llvm.vector.extract.v{k}i32.v{n}i32'
        extm=f'llvm.vector.extract.v{k}i1.v{n}i1'
        decls.update((f'declare {{{t},<{n} x i1>}} @{ov}({t},{t})',f'declare {s} @{ext}({t},i64 immarg)',f'declare <{k} x i1> @{extm}(<{n} x i1>,i64 immarg)'))
        add(f'%a = load {t},ptr %p,align 1\n%b = load {t},ptr %q,align 1\n%v = call {{{t},<{n} x i1>}} @{ov}({t} %a,{t} %b)\n%x = extractvalue {{{t},<{n} x i1>}} %v,0\n%y = extractvalue {{{t},<{n} x i1>}} %v,1\n%lo = call {s} @{ext}({t} %x,i64 0)\n%hi = call <{k} x i1> @{extm}(<{n} x i1> %y,i64 {k})\nstore {s} %lo,ptr %out,align 1\nstore <{k} x i1> %hi,ptr %q,align 1')
    return '\n'.join(sorted(decls)+defs)


@pytest.mark.parametrize('cpu',['x86-64','haswell','skylake-avx512'])
@pytest.mark.parametrize('sorting',['false','true'])
def test_scalar_splats_concat_sources_and_overflow(run_cli,cpu,sorting):
    ir=shuffle_module()
    r=run_cli('-mtriple=x86_64','-mcpu='+cpu,'-O2','-disable-cgp','-fast-isel=false',
              '-verify-machineinstrs','-combiner-topological-sorting='+sorting,'-o','-',stdin=ir,timeout=120)
    assert r.exit_code==0,r.stderr
    names=re.findall(r'^define void @(\w+)',ir,re.M)
    assert set(names)<=set(re.findall(r'^(\w+):',r.stdout,re.M))
    assert len(re.findall(r'^\s*retq\s*$',r.stdout,re.M))==len(names)



def extension_module_DAGCombiner__narrowExtractedVectorLoad_llvm_EVT_llvm_SDValue_unsigned_int_llvm_SDLoc_const_llvm_SelectionDAG_and11():
    defs=[]
    def mask(xs):return '<'+', '.join('i32 '+str(x) for x in xs)+'>'
    for bits,n in ((8,16),(16,8),(32,4),(64,4),(8,32),(16,16),(32,8),(64,8),(32,16)):
        t=f'<{n} x i{bits}>'
        for scale in (2,4,8):
            if scale>=n:continue
            for fill in ('zero','undef'):
                for skew in (0,1):
                    mm=[(j//scale+skew)%(n//scale) if j%scale==0 else (n if fill=='zero' else 'poison') for j in range(n)]
                    name=f'extend_{len(defs)}'
                    defs.append(f'''define void @{name}(ptr %p,ptr %out) {{
%a = load volatile {t},ptr %p,align 1
%r = shufflevector {t} %a,{t} zeroinitializer,<{n} x i32> {mask(mm)}
store {t} %r,ptr %out,align 1
ret void
}}''')
    # Scalar i64 lanes are promoted on 32-bit targets. Partial scalar vectors
    # keep undef operands alive while the legalizer widens their scalar inputs.
    for bits,n in ((8,16),(16,8),(32,4),(64,2),(1,16)):
        t=f'<{n} x i{bits}>'
        for width in (32,64):
            if width<bits:continue
            name=f'extend_{len(defs)}'
            body=f'%a = load i{width},ptr %p,align 1\n%b = load i{width},ptr %q,align 1\n'
            if width>bits:
                body+=f'%x = trunc i{width} %a to i{bits}\n%y = trunc i{width} %b to i{bits}\n'
            else:body+=f'%x = or i{bits} %a,0\n%y = or i{bits} %b,0\n'
            body+=f'%v0 = insertelement {t} poison,i{bits} %x,i32 0\n%v1 = insertelement {t} %v0,i{bits} %y,i32 1\n'
            mm=[1,0]+['poison']*(n-2)
            body+=f'%r = shufflevector {t} %v1,{t} poison,<{n} x i32> {mask(mm)}\nstore {t} %r,ptr %out,align 1'
            defs.append(f'define void @{name}(ptr %p,ptr %q,ptr %out) {{\n{body}\nret void\n}}')
    return '\n'.join(defs)


@pytest.mark.parametrize('triple,cpu',[('x86_64','x86-64'),('x86_64','haswell'),('x86_64','skylake-avx512'),('i386','pentium4')])
@pytest.mark.parametrize('opt',['-O0','-O2'])
def test_inregister_extensions(run_cli,triple,cpu,opt):
    ir=extension_module_DAGCombiner__narrowExtractedVectorLoad_llvm_EVT_llvm_SDValue_unsigned_int_llvm_SDLoc_const_llvm_SelectionDAG_and11()
    r=run_cli('-mtriple='+triple,'-mcpu='+cpu,opt,'-disable-cgp','-fast-isel=false',
              '-verify-machineinstrs','-o','-',stdin=ir,timeout=120)
    assert r.exit_code==0,r.stderr
    names=re.findall(r'^define void @(\w+)',ir,re.M)
    assert set(names)<=set(re.findall(r'^(\w+):',r.stdout,re.M))
    assert len(re.findall(r'^\s*ret[lq]?\s*$',r.stdout,re.M))==len(names)


def padded_module_DAGCombiner__narrowExtractedVectorLoad_llvm_EVT_llvm_SDValue_unsigned_int_llvm_SDLoc_const_llvm_SelectionDAG_and11():
    defs,decls=[],set()
    def mask(xs):return '<'+', '.join('i32 '+str(x) for x in xs)+'>'
    for bits in (8,16,32,64):
        for half in (2,4,8,16):
            n=2*half
            t,s=f'<{n} x i{bits}>',f'<{half} x i{bits}>'
            ins=f'llvm.vector.insert.v{n}i{bits}.v{half}i{bits}'
            decls.add(f'declare {t} @{ins}({t},{s},i64 immarg)')
            for refs in ('upper','lower','identity'):
                for keep in (False,True):
                    name=f'pad_{len(defs)}'
                    mm=[(j*3+1)%n+(n if j%3 else 0) for j in range(n)] if refs=='upper' else [(j*3+1)%half+(n if j%3 else 0) for j in range(n)] if refs=='lower' else [j if j%2 else n+(j%half) for j in range(n)]
                    body=f'%a = load volatile {s},ptr %p,align 1\n%b = load volatile {s},ptr %q,align 1\n%x = shufflevector {s} %a,{s} poison,<{n} x i32> {mask(list(range(half))+['poison']*half)}\n%y = shufflevector {s} %b,{s} poison,<{n} x i32> {mask(list(range(half))+['poison']*half)}\n%r = shufflevector {t} %x,{t} %y,<{n} x i32> {mask(mm)}\nstore {t} %r,ptr %out,align 1\n'
                    if keep:
                        body+=f'store {t} %x,ptr %p,align 1\nstore {t} %y,ptr %q,align 1\n'
                    defs.append(f'define void @{name}(ptr %p,ptr %q,ptr %out) {{\n{body}ret void\n}}')
    return '\n'.join(sorted(decls)+defs)


@pytest.mark.parametrize('cpu',['x86-64','haswell','skylake-avx512'])
@pytest.mark.parametrize('sorting',['false','true'])
def test_shuffle_padded_vectors(run_cli,cpu,sorting):
    ir=padded_module_DAGCombiner__narrowExtractedVectorLoad_llvm_EVT_llvm_SDValue_unsigned_int_llvm_SDLoc_const_llvm_SelectionDAG_and11()
    r=run_cli('-mtriple=x86_64','-mcpu='+cpu,'-O2','-disable-cgp','-fast-isel=false',
              '-verify-machineinstrs','-combiner-topological-sorting='+sorting,'-o','-',stdin=ir,timeout=120)
    assert r.exit_code==0,r.stderr
    names=re.findall(r'^define void @(\w+)',ir,re.M)
    assert set(names)<=set(re.findall(r'^(\w+):',r.stdout,re.M))
    assert len(re.findall(r'^\s*retq\s*$',r.stdout,re.M))==len(names)

# ---- targeted: DAGCombiner__combineConcatVectorOfScalars_llvm_SDNode_llvm_SelectionDAG_and3 ----
# Exercise concat and shuffle combines through llc's public IR interface.
def mask_DAGCombiner__combineConcatVectorOfScalars_llvm_SDNode_llvm_SelectionDAG_and3(indices):
    return '<' + ', '.join('i32 undef' if i is None else f'i32 {i}' for i in indices) + '>'


def test_mixed_float_integer_concat_preserves_bits(run_cli, tmp_path):
    # The illegal v2i32 operands become f64/i64 scalars. The integer needs
    # the non-undef bitcast in combineConcatVectorOfScalars (27310#1).
    ir = '''define void @mixed_concat(ptr %p, ptr %q, ptr %out) {
 %a = load volatile double, ptr %p, align 1
 %b = load volatile i64, ptr %q, align 1
 %x = bitcast double %a to <2 x i32>
 %y = bitcast i64 %b to <2 x i32>
 %r = shufflevector <2 x i32> %x, <2 x i32> %y, <4 x i32> <i32 0, i32 1, i32 2, i32 3>
 store <4 x i32> %r, ptr %out, align 1
 ret void
}'''
    lib = compile_library(run_cli, tmp_path, ir, '-O2', '-disable-cgp', '-mcpu=x86-64', '-verify-machineinstrs')
    fn = lib.mixed_concat
    fn.argtypes, fn.restype = [ctypes.c_void_p] * 3, None
    for a, b in [(0x3ff123456789abcd, 0xfedcba9876543210), (0x8000000000000000, 1), (0x7ff8000000004321, 0)]:
        p, q = ctypes.c_uint64(a), ctypes.c_uint64(b)
        out = (ctypes.c_uint64 * 3)(0, 0, 0xa5a5a5a5a5a5a5a5)
        fn(ctypes.byref(p), ctypes.byref(q), out)
        assert list(out) == [a, b, 0xa5a5a5a5a5a5a5a5]


def test_mmx_concat_preserves_both_sums(run_cli, tmp_path):
    # MMX intrinsic fixup exposes scalar x86mmx under the bitcasts, taking
    # the neither-integer-nor-floating-point guard (27298#0).
    ir = '''declare <1 x i64> @llvm.x86.mmx.padd.q(<1 x i64>, <1 x i64>)
declare void @llvm.x86.mmx.emms()
define void @mmx_concat(ptr %p, ptr %q, ptr %out) {
 %u = load volatile <1 x i64>, ptr %p, align 1
 %v = load volatile <1 x i64>, ptr %q, align 1
 %a = call <1 x i64> @llvm.x86.mmx.padd.q(<1 x i64> %u, <1 x i64> %v)
 %b = call <1 x i64> @llvm.x86.mmx.padd.q(<1 x i64> %v, <1 x i64> %v)
 %x = bitcast <1 x i64> %a to <2 x i32>
 %y = bitcast <1 x i64> %b to <2 x i32>
 %r = shufflevector <2 x i32> %x, <2 x i32> %y, <4 x i32> <i32 0, i32 1, i32 2, i32 3>
 store <4 x i32> %r, ptr %out, align 1
 call void @llvm.x86.mmx.emms()
 ret void
}'''
    lib = compile_library(run_cli, tmp_path, ir, '-O2', '-disable-cgp', '-mattr=+mmx', '-verify-machineinstrs')
    fn = lib.mmx_concat
    fn.argtypes, fn.restype = [ctypes.c_void_p] * 3, None
    for a, b in [(1, 2), (0xffffffffffffffff, 3), (0x123456789abcdef0, 0x9876543210fedcba)]:
        p, q = ctypes.c_uint64(a), ctypes.c_uint64(b)
        out = (ctypes.c_uint64 * 3)(0, 0, 0xabababababababab)
        fn(ctypes.byref(p), ctypes.byref(q), out)
        assert list(out) == [(a+b) & ((1 << 64)-1), (2*b) & ((1 << 64)-1), 0xabababababababab]


def nested_concat_module():
    defs = []
    for n in (4, 8, 16):
        for keep in (False, True):
            t, h, small, out = (f'<{k} x i1>' for k in (n, 2*n, n//2, 4*n))
            body = [f'%a = load volatile {t}, ptr %p0, align 1', f'%b = load volatile {t}, ptr %p1, align 1']
            body += [f'%s{k} = load volatile {small}, ptr %p{k+2}, align 1' for k in range(4)]
            body += [f'%ab = shufflevector {t} %a, {t} %b, <{2*n} x i32> {mask_DAGCombiner__combineConcatVectorOfScalars_llvm_SDNode_llvm_SelectionDAG_and3(range(2*n))}',
                     f'%cd = shufflevector {small} %s0, {small} %s1, <{n} x i32> {mask_DAGCombiner__combineConcatVectorOfScalars_llvm_SDNode_llvm_SelectionDAG_and3(range(n))}',
                     f'%ef = shufflevector {small} %s2, {small} %s3, <{n} x i32> {mask_DAGCombiner__combineConcatVectorOfScalars_llvm_SDNode_llvm_SelectionDAG_and3(range(n))}',
                     f'%cdef = shufflevector {t} %cd, {t} %ef, <{2*n} x i32> {mask_DAGCombiner__combineConcatVectorOfScalars_llvm_SDNode_llvm_SelectionDAG_and3(range(2*n))}',
                     f'%r = shufflevector {h} %ab, {h} %cdef, <{4*n} x i32> {mask_DAGCombiner__combineConcatVectorOfScalars_llvm_SDNode_llvm_SelectionDAG_and3(range(4*n))}']
            if keep:
                body += [f'store volatile {h} %ab, ptr %keep0, align 1', f'store volatile {h} %cdef, ptr %keep1, align 1']
            body += [f'store {out} %r, ptr %out, align 1', 'ret void']
            args = ', '.join(f'ptr %p{i}' for i in range(6)) + ', ptr %out, ptr %keep0, ptr %keep1'
            defs.append(f'define void @nested_{len(defs)}({args}) {{\n'+'\n'.join(body)+'\n}')
    return '\n'.join(defs), len(defs)


@pytest.mark.parametrize('sorting', ['true', 'false'])
def test_nested_mask_concats_with_different_leaf_widths(run_cli, sorting):
    # Mask subvectors of both widths are legal on AVX-512. One operand
    # flattens further than its sibling, reaching the mismatch at 27344#0.
    ir, count = nested_concat_module()
    result = run_cli('-mtriple=x86_64-unknown-linux-gnu', '-mcpu=skylake-avx512',
                     '-O2', '-disable-cgp', '-fast-isel=false', '-verify-machineinstrs',
                     '-combiner-topological-sorting='+sorting, '-o', '-', '-', stdin=ir)
    assert result.exit_code == 0, result.stderr
    assert re.findall(r'^nested_\d+:', result.stdout, re.M) == [f'nested_{i}:' for i in range(count)]
    assert len(re.findall(r'\bretq\b', result.stdout)) == count
    assert re.search(r'\b(?:kmov|kunpck)\w*\b', result.stdout), result.stdout


@pytest.mark.parametrize('signed', [False, True], ids=['zero', 'sign'])
@pytest.mark.parametrize('sorting', ['true', 'false'])
def test_shuffle_after_extending_inreg_to_i40(run_cli, tmp_path, signed, sorting):
    # Widen i16 lanes to i32 in-register, then to i40. Combining the
    # extensions exposes 40 % 16 != 0 at the truncation guard (29063#0).
    indices = [i//2 if i%2 == 0 else (None if signed else 8) for i in range(8)]
    extra = ''
    operand = '%bc'
    if signed:
        extra = '''%left = shl <4 x i32> %bc, <i32 16, i32 16, i32 16, i32 16>
 %right = ashr <4 x i32> %left, <i32 16, i32 16, i32 16, i32 16>'''
        operand = '%right'
    op = 'sext' if signed else 'zext'
    ir = f'''define void @extend_and_reverse(ptr %p, ptr %out, ptr %keep) {{
 %a = load volatile <8 x i16>, ptr %p, align 1
 %unpack = shufflevector <8 x i16> %a, <8 x i16> zeroinitializer, <8 x i32> {mask_DAGCombiner__combineConcatVectorOfScalars_llvm_SDNode_llvm_SelectionDAG_and3(indices)}
 %bc = bitcast <8 x i16> %unpack to <4 x i32>
 {extra}
 %extended = {op} <4 x i32> {operand} to <4 x i40>
 store volatile <4 x i40> %extended, ptr %keep, align 1
 %r = shufflevector <4 x i40> %extended, <4 x i40> poison, <4 x i32> <i32 3, i32 2, i32 1, i32 0>
 store <4 x i40> %r, ptr %out, align 1
 ret void
}}'''
    lib = compile_library(run_cli, tmp_path, ir, '-O2', '-disable-cgp', '-mcpu=haswell',
                          '-combiner-topological-sorting='+sorting, '-verify-machineinstrs')
    fn = lib.extend_and_reverse
    fn.argtypes, fn.restype = [ctypes.c_void_p] * 3, None
    for values in [(0, 1, 0x7fff, 0x8000, 0xffff, 9, 17, 23), (0xffff, 0xabcd, 0x8001, 0x1234, 1, 2, 3, 4)]:
        source = (ctypes.c_uint16 * 8)(*values)
        out, keep = (ctypes.c_ubyte * 24)(*([0xa5]*24)), (ctypes.c_ubyte * 24)(*([0xcd]*24))
        expected = [v-0x10000 if signed and v & 0x8000 else v for v in values[:4]]
        def pack(xs):
            return b''.join((v & ((1 << 40)-1)).to_bytes(5, 'little') for v in xs)
        fn(source, out, keep)
        assert bytes(out) == pack(reversed(expected)) + bytes([0xa5])*4
        assert bytes(keep) == pack(expected) + bytes([0xcd])*4


@pytest.mark.parametrize('layout', ['e', 'E'])
def test_x86_shuffle_uses_target_endianness(run_cli, layout):
    # llc overrides even an explicitly big-endian input layout with X86's
    # layout, so IsBigEndian cannot hold at 29047#2 in this build.
    ir = f'''target datalayout = "{layout}-p:64:64-i64:64-n8:16:32:64-S128"
define <4 x i32> @rotate(<4 x i32> %a) {{
 %r = shufflevector <4 x i32> %a, <4 x i32> poison, <4 x i32> <i32 3, i32 0, i32 2, i32 1>
 ret <4 x i32> %r
}}'''
    result = run_cli('-mtriple=x86_64-unknown-linux-gnu', '-mcpu=x86-64', '-O2',
                     '-disable-cgp', '-fast-isel=false', '-verify-machineinstrs',
                     '-o', '-', '-', stdin=ir)
    assert result.exit_code == 0, result.stderr
    assert re.search(r'pshufd\s+\$99,', result.stdout), result.stdout
    assert 'rotate:' in result.stdout and 'retq' in result.stdout


def test_big_endian_backend_is_unavailable(run_cli):
    result = run_cli('-mtriple=powerpc64-unknown-linux-gnu', '-o', '-', '-',
                     stdin='define i32 @identity(i32 %x) { ret i32 %x }')
    assert result.exit_code != 0
    assert "unable to get target for 'powerpc64-unknown-linux-gnu'" in result.stderr

# ---- targeted: DAGCombiner__anonymous_namespace_DAGCombiner_CombineToPreIndexedLoadStore_llvm_SDNode_p2of2 ----
# Pre-index candidates through llc's IR interface (see unreachable.md).
def scalar_ir_DAGCombiner__anonymous_namespace_DAGCombiner_CombineToPreIndexedLoadStore_llvm_SDNode_p2of2(bits, offset):
    ty = f"i{bits}"
    definitions = []
    for name, amount in (("constant", str(offset)), ("dynamic", "%offset")):
        for operation in ("load", "store"):
            access = (f"%loaded = load {ty}, ptr %updated, align 1\n"
                      f"store {ty} %loaded, ptr %out, align 1" if operation == "load"
                      else f"store {ty} %value, ptr %updated, align 1")
            definitions.append(f"""
define ptr @{name}_{operation}(ptr %base, i64 %offset, {ty} %value, ptr %out, ptr %other) {{
  %updated = getelementptr i8, ptr %base, i64 {amount}
  %sibling = getelementptr i8, ptr %base, i64 24
  {access}
  store ptr %sibling, ptr %other, align 1
  ret ptr %updated
}}
""")
    return "\n".join(definitions)


@pytest.mark.parametrize("bits", [8, 64])
@pytest.mark.parametrize("offset", [-8, 8], ids=["decrement", "increment"])
def test_preindexed_scalar_candidates(run_cli, tmp_path, bits, offset):
    lib = compile_library(run_cli, tmp_path, scalar_ir_DAGCombiner__anonymous_namespace_DAGCombiner_CombineToPreIndexedLoadStore_llvm_SDNode_p2of2(bits, offset),
                          "-O2", "-disable-cgp", "-verify-machineinstrs")
    ty = getattr(ctypes, f"c_uint{bits}")
    size = bits // 8
    for name in ("constant", "dynamic"):
        for operation in ("load", "store"):
            fn = getattr(lib, f"{name}_{operation}")
            fn.argtypes = [ctypes.c_void_p, ctypes.c_int64, ty,
                           ctypes.c_void_p, ctypes.c_void_p]
            fn.restype = ctypes.c_void_p
            for delta in (-16, 0, 16):
                memory = (ctypes.c_uint8 * 96)(*[(i * 37 + 11) & 255 for i in range(96)])
                original = bytes(memory)
                base = ctypes.addressof(memory) + 40
                effective = offset if name == "constant" else delta
                index = 40 + effective
                out = ty(0xCD)
                sibling = ctypes.c_void_p()
                value = ((1 << bits) - 1) ^ 0x55
                assert fn(base, delta, value, ctypes.byref(out),
                          ctypes.byref(sibling)) == base + effective
                assert sibling.value == base + 24
                if operation == "load":
                    assert out.value == int.from_bytes(original[index:index + size], "little")
                    assert bytes(memory) == original
                else:
                    expected = bytearray(original)
                    expected[index:index + size] = value.to_bytes(size, "little")
                    assert bytes(memory) == expected
                    assert out.value == 0xCD


def masked_ir_DAGCombiner__anonymous_namespace_DAGCombiner_CombineToPreIndexedLoadStore_llvm_SDNode_p2of2(offset):
    return f"""
declare <4 x i32> @llvm.masked.load.v4i32.p0(ptr, <4 x i1>, <4 x i32>)
declare void @llvm.masked.store.v4i32.p0(<4 x i32>, ptr, <4 x i1>)
define ptr @pre_masked_load(ptr %base, <4 x i1> %mask, ptr %out) {{
  %updated = getelementptr i8, ptr %base, i64 {offset}
  %value = call <4 x i32> @llvm.masked.load.v4i32.p0(
      ptr %updated, <4 x i1> %mask, <4 x i32> zeroinitializer)
  store <4 x i32> %value, ptr %out, align 4
  ret ptr %updated
}}
define ptr @pre_masked_store(ptr %base, <4 x i1> %mask, <4 x i32> %value) {{
  %updated = getelementptr i8, ptr %base, i64 {offset}
  call void @llvm.masked.store.v4i32.p0(
      <4 x i32> %value, ptr %updated, <4 x i1> %mask)
  ret ptr %updated
}}
"""


@pytest.mark.parametrize("offset", [-16, 16])
def test_preindexed_masked_candidates(run_cli, offset):
    result = run_cli("-mtriple=x86_64-unknown-linux-gnu", "-mcpu=haswell",
                     "-O2", "-fast-isel=false", "-disable-cgp",
                     "-verify-machineinstrs", "-o", "-", "-", stdin=masked_ir_DAGCombiner__anonymous_namespace_DAGCombiner_CombineToPreIndexedLoadStore_llvm_SDNode_p2of2(offset))
    assert result.exit_code == 0, result.stderr
    for name in ("pre_masked_load", "pre_masked_store"):
        match = re.search(rf"^{name}:.*?^\s*\.Lfunc_end\d+:", result.stdout,
                          re.MULTILINE | re.DOTALL)
        assert match is not None, result.stdout
        assembly = match.group(0)
        assert "vpmaskmovd" in assembly, assembly
        assert re.search(rf"\bleaq\s+{offset}\(%rdi\),\s*%rax", assembly), assembly
        assert re.search(r"\bretq\b", assembly), assembly


@pytest.mark.parametrize("triple", ["aarch64-unknown-linux-gnu",
                                    "armv7-unknown-linux-gnueabihf",
                                    "powerpc64le-unknown-linux-gnu"])
def test_preindexed_backends_unavailable(run_cli, triple):
    result = run_cli(f"-mtriple={triple}", "-O2", "-o", "-", "-",
                     stdin=scalar_ir_DAGCombiner__anonymous_namespace_DAGCombiner_CombineToPreIndexedLoadStore_llvm_SDNode_p2of2(64, 8))
    assert result.exit_code != 0
    assert "unable to get target for" in result.stderr, result.stderr
    assert triple in result.stderr, result.stderr

# ---- targeted: DAGCombiner__anonymous_namespace_DAGCombiner_CombineToPreIndexedLoadStore_llvm_SDNode_p1of2 ----
# Exercise pre-index candidates through llc's IR, object and assembly CLI.
def scalar_module_DAGCombiner__anonymous_namespace_DAGCombiner_CombineToPreIndexedLoadStore_llvm_SDNode_p1of2(offset):
    # Returning the address keeps a second, non-memory use of the GEP alive.
    index = {"increment": "3", "decrement": "-3", "add": "%step",
             "subtract": "%negative"}[offset]
    negate = "%negative = sub i64 0, %step\n" if offset == "subtract" else ""
    return f"""
define ptr @load_update(ptr %base, i64 %step, ptr %out) {{
  {negate}%address = getelementptr i64, ptr %base, i64 {index}
  %value = load volatile i64, ptr %address, align 8
  store i64 %value, ptr %out, align 8
  ret ptr %address
}}
define ptr @store_update(ptr %base, i64 %step, i64 %value) {{
  {negate}%address = getelementptr i64, ptr %base, i64 {index}
  store volatile i64 %value, ptr %address, align 8
  ret ptr %address
}}
"""


@pytest.mark.parametrize("offset", ["increment", "decrement", "add", "subtract"])
def test_scalar_preindex_candidates(run_cli, tmp_path, offset):
    lib = compile_library(run_cli, tmp_path, scalar_module_DAGCombiner__anonymous_namespace_DAGCombiner_CombineToPreIndexedLoadStore_llvm_SDNode_p1of2(offset), "-O2",
                          "-disable-cgp", "-verify-machineinstrs")
    load, store = lib.load_update, lib.store_update
    load.argtypes = [ctypes.c_void_p, ctypes.c_int64, ctypes.c_void_p]
    store.argtypes = [ctypes.c_void_p, ctypes.c_int64, ctypes.c_uint64]
    load.restype = store.restype = ctypes.c_void_p
    for step in (-3, 0, 2):
        values = [(j * 0x102030405 + 17) & ((1 << 64) - 1) for j in range(32)]
        array = (ctypes.c_uint64 * 32)(*values)
        base = ctypes.addressof(array) + 16 * 8
        delta = {"increment": 3, "decrement": -3, "add": step,
                 "subtract": -step}[offset]
        expected_ptr = base + delta * 8
        out = ctypes.c_uint64(0)
        assert load(base, step, ctypes.byref(out)) == expected_ptr
        assert out.value == values[16 + delta]
        assert list(array) == values
        replacement = 0xFEED123456789ABC
        assert store(base, step, replacement) == expected_ptr
        values[16 + delta] = replacement
        assert list(array) == values


MASKED_IR = """
declare <8 x i32> @llvm.masked.load.v8i32.p0(ptr, <8 x i1>, <8 x i32>)
declare void @llvm.masked.store.v8i32.p0(<8 x i32>, ptr, <8 x i1>)

define ptr @masked_load_update(ptr %base, <8 x i32> %conditions, ptr %out) {
  %address = getelementptr i32, ptr %base, i64 8
  %mask = icmp slt <8 x i32> %conditions, zeroinitializer
  %value = call <8 x i32> @llvm.masked.load.v8i32.p0(
      ptr %address, <8 x i1> %mask, <8 x i32> zeroinitializer)
  store <8 x i32> %value, ptr %out, align 1
  ret ptr %address
}
define ptr @masked_store_update(ptr %base, <8 x i32> %conditions,
                                <8 x i32> %value) {
  %address = getelementptr i32, ptr %base, i64 -8
  %mask = icmp slt <8 x i32> %conditions, zeroinitializer
  call void @llvm.masked.store.v8i32.p0(
      <8 x i32> %value, ptr %address, <8 x i1> %mask)
  ret ptr %address
}
"""


@pytest.mark.parametrize("cpu,opcode", [("haswell", "vpmaskmovd"),
                                       ("skylake-avx512", "vmovdqu32")])
def test_masked_preindex_candidates(run_cli, cpu, opcode):
    result = run_cli("-mtriple=x86_64-unknown-linux-gnu", "-mcpu=" + cpu,
                     "-O2", "-fast-isel=false", "-disable-cgp",
                     "-verify-machineinstrs", "-o", "-", "-", stdin=MASKED_IR)
    assert result.exit_code == 0, result.stderr
    for name in ("masked_load_update", "masked_store_update"):
        body = result.stdout.split(name + ":", 1)[1].split(".Lfunc_end", 1)[0]
        assert re.search(r"\b" + opcode + r"\b", body), body
        assert re.search(r"\bretq\b", body), body
        # The updated address remains independently available to the caller.
        assert re.search(r"\bleaq\b.*%rax", body), body


@pytest.mark.parametrize("triple", ["armv7-unknown-linux-gnueabihf",
                                    "aarch64-unknown-linux-gnu",
                                    "powerpc64le-unknown-linux-gnu"])
def test_preindex_capable_backends_are_unavailable(run_cli, triple):
    result = run_cli("-mtriple=" + triple, "-O2", "-o", "-", "-",
                     stdin=scalar_module_DAGCombiner__anonymous_namespace_DAGCombiner_CombineToPreIndexedLoadStore_llvm_SDNode_p1of2("increment"))
    assert result.exit_code != 0
    assert "unable to get target for" in result.stderr, result.stderr
    assert triple in result.stderr, result.stderr


def test_registered_targets_DAGCombiner__anonymous_namespace_DAGCombiner_CombineToPreIndexedLoadStore_llvm_SDNode_p1of2(run_cli):
    result = run_cli("--version")
    assert result.exit_code == 0, result.stderr
    targets = result.stdout.split("Registered Targets:", 1)[1]
    assert re.findall(r"^\s*(\S+)\s+-", targets, re.MULTILINE) == ["x86", "x86-64"]
