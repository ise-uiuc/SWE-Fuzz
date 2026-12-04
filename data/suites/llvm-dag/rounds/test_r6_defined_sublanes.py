"""Explicit subvector intrinsics with observable, fully defined result lanes."""
import ctypes

import pytest

from test_r1_scalar import compile_library


def module():
    definitions, declarations, cases = [], set(), []
    for bits, lanes in ((8, 32), (16, 16), (32, 8), (64, 4), (32, 16)):
        for count in (lanes//2, lanes//4):
            wide, sub = f"<{lanes} x i{bits}>", f"<{count} x i{bits}>"
            insert = f"llvm.vector.insert.v{lanes}i{bits}.v{count}i{bits}"
            extract = f"llvm.vector.extract.v{count}i{bits}.v{lanes}i{bits}"
            declarations.add(f"declare {wide} @{insert}({wide}, {sub}, i64 immarg)")
            declarations.add(f"declare {sub} @{extract}({wide}, i64 immarg)")
            for insertion in (0, lanes-count):
                for value in ("undef", "poison", "loaded", "extracted"):
                    for freeze in (False, True):
                        for observe in ("inserted", "outside"):
                            if value in ("undef", "poison") and observe == "inserted":
                                continue
                            idx = insertion if observe == "inserted" else lanes-count if insertion == 0 else 0
                            name = f"r6_sublanes_{len(cases)}"
                            body = f"%a = load {wide}, ptr %pa, align 1\n%b = load {sub}, ptr %pb, align 1\n"
                            if value == "extracted":
                                body += f"%ex = call {sub} @{extract}({wide} %a, i64 {insertion})\n"
                            operand = "%b" if value == "loaded" else "%ex" if value == "extracted" else value
                            body += f"%ins = call {wide} @{insert}({wide} %a, {sub} {operand}, i64 {insertion})\n"
                            if freeze:
                                body += f"%frozen = freeze {wide} %ins\n"
                            body += f"%r = call {sub} @{extract}({wide} {'%frozen' if freeze else '%ins'}, i64 {idx})\nstore {sub} %r, ptr %out, align 1\nret void"
                            definitions.append(f"define void @{name}(ptr %pa, ptr %pb, ptr %out) {{\n{body}\n}}")
                            cases.append((name, bits, count, idx, value == "loaded" and observe == "inserted"))
            # Truncate a vector concatenation containing one defined half,
            # then extract precisely that half. The other half is unobserved.
            smallbits = bits//2
            if smallbits >= 8:
                narrowsub = f"<{count} x i{smallbits}>"
                narrowwide = f"<{lanes} x i{smallbits}>"
                narrowextract = f"llvm.vector.extract.v{count}i{smallbits}.v{lanes}i{smallbits}"
                declarations.add(f"declare {narrowsub} @{narrowextract}({narrowwide}, i64 immarg)")
                for insertion in (0, lanes-count):
                    for base in ("undef", "poison"):
                        name = f"r6_sublanes_{len(cases)}"
                        body = f"%b = load {sub}, ptr %pb, align 1\n%ins = call {wide} @{insert}({wide} {base}, {sub} %b, i64 {insertion})\n%tr = trunc {wide} %ins to {narrowwide}\n%r = call {narrowsub} @{narrowextract}({narrowwide} %tr, i64 {insertion})\nstore {narrowsub} %r, ptr %out, align 1\nret void"
                        definitions.append(f"define void @{name}(ptr %pa, ptr %pb, ptr %out) {{\n{body}\n}}")
                        cases.append((name, bits, count, -smallbits, True))
                if count == lanes//2:
                    # Keep the full partial vector observable. Freeze chooses
                    # values for its undefined lanes; defined lanes retain the
                    # exact loaded value, which is what the oracle checks.
                    for insertion in (0, count):
                        for base in ("undef", "poison"):
                            name = f"r6_sublanes_{len(cases)}"
                            indices = [j if insertion == 0 else j+count for j in range(count)]
                            indices += [j+count if insertion == 0 else j for j in range(count)]
                            mask = "<" + ", ".join(f"i32 {j}" for j in indices) + ">"
                            body = f"%b = load {sub}, ptr %pb, align 1\n%concat = shufflevector {sub} %b, {sub} {base}, <{lanes} x i32> {mask}\n%tr = trunc {wide} %concat to {narrowwide}\n%frozen = freeze {narrowwide} %tr\nstore {narrowwide} %frozen, ptr %out, align 1\nret void"
                            definitions.append(f"define void @{name}(ptr %pa, ptr %pb, ptr %out) {{\n{body}\n}}")
                            cases.append((name, bits, count, -smallbits, True, lanes, insertion))
    return "\n".join(sorted(declarations)+definitions), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp"),
                                     ("-O3", "-disable-cgp", "-mcpu=haswell")])
def test_insert_extract_and_partial_vector_truncations(run_cli, tmp_path, options):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    raw = ctypes.c_ubyte*256
    for name, bits, count, idx, from_b, *full in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p]*3
        fn.restype = None
        for seed in (0, 173):
            a = bytes((j*19+seed) & 255 for j in range(256))
            b = bytes((j*37+seed+5) & 255 for j in range(256))
            if idx < 0:
                nb = -idx//8
                result = b"".join(b[j*bits//8:j*bits//8+nb] for j in range(count))
            else:
                start = 0 if from_b else idx*bits//8
                source = b if from_b else a
                result = source[start:start+count*bits//8]
            out = raw(*([0xcc]*256))
            fn(raw(*a), raw(*b), out)
            if full:
                lanes, insertion = full
                width = (-idx)//8
                start = insertion*width
                assert bytes(out)[start:start+len(result)] == result, (name, seed)
                assert bytes(out)[lanes*width:] == bytes([0xcc])*(256-lanes*width), name
            else:
                assert bytes(out) == result + bytes([0xcc])*(256-len(result)), (name, seed)
