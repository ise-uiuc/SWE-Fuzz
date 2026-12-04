"""Byte-exact checks of inserts/extracts with changing element widths."""
import ctypes

import pytest

from test_r1_scalar import compile_library


def module():
    declarations, definitions, cases = set(), [], []

    def vt(n, bits):
        return f"<{n} x i{bits}>"

    def intrinsic(op, n, m, bits):
        wide, small = vt(n, bits), vt(m, bits)
        name = f"llvm.vector.{op}.v{n if op == 'insert' else m}i{bits}.v{m if op == 'insert' else n}i{bits}"
        signature = f"{wide}, {small}, i64 immarg" if op == "insert" else f"{wide}, i64 immarg"
        declarations.add(f"declare {wide if op == 'insert' else small} @{name}({signature})")
        return name

    def add(body, oracle):
        name = f"r5_subcast_{len(cases)}"
        definitions.append(f"define void @{name}(ptr %p, ptr %q, ptr %out) {{\n{body}\nret void\n}}")
        cases.append((name, oracle))

    for total in (16, 32, 64):
        for bits in (8, 16, 32, 64):
            n = total*8//bits
            src = vt(n, bits)
            # XOR forces a vector value which must survive the casts instead
            # of being folded into a narrower load.
            prefix = f"%pa = load {src}, ptr %p, align 1\n%pb = load {src}, ptr %q, align 1\n%a = xor {src} %pa, %pb\n"
            for otherbits in (8, 16, 32, 64):
                dn = total*8//otherbits
                dst = vt(dn, otherbits)
                smalln = dn//2
                small = vt(smalln, otherbits)
                srcsmall = vt(n//2, bits)
                ext = intrinsic("extract", dn, smalln, otherbits)
                ins = intrinsic("insert", dn, smalln, otherbits)
                for idx in (0, smalln):
                    for base in ("value", "undef", "poison"):
                        body = prefix + f"%s = load {srcsmall}, ptr %q, align 1\n%bc = bitcast {src} %a to {dst}\n%sc = bitcast {srcsmall} %s to {small}\n"
                        body += f"%v = call {dst} @{ins}({dst} {'%bc' if base == 'value' else base}, {small} %sc, i64 {idx})\n"
                        if base == "value":
                            body += f"store {dst} %v, ptr %out, align 1"
                            def oracle(p,q,total=total,idx=idx,otherbits=otherbits):
                                out = bytearray(x^y for x,y in zip(p[:total],q[:total]))
                                off = idx*otherbits//8
                                out[off:off+total//2] = q[:total//2]
                                return out
                        else:
                            body += f"%r = call {small} @{ext}({dst} %v, i64 {idx})\nstore {small} %r, ptr %out, align 1"
                            oracle = lambda p,q,total=total:q[:total//2]
                        add(body, oracle)

                    # Extract a subrange from a bitcast, then extract again
                    # after another cast. Keep both extracts live.
                    outbits = bits
                    outn = total*2//outbits
                    if outn == 0:
                        continue
                    half = vt(total*4//outbits, outbits)
                    quarter = vt(outn, outbits)
                    ext2 = intrinsic("extract", total*4//outbits, outn, outbits)
                    body = prefix + f"%bc = bitcast {src} %a to {dst}\n%x = call {small} @{ext}({dst} %bc, i64 {idx})\n%cast = bitcast {small} %x to {half}\n%r = call {quarter} @{ext2}({half} %cast, i64 {outn})\nstore {quarter} %r, ptr %out, align 1\n%more = getelementptr i8, ptr %out, i64 128\nstore {small} %x, ptr %more, align 1"
                    def oracle(p,q,total=total,idx=idx,otherbits=otherbits):
                        v = bytes(x^y for x,y in zip(p[:total],q[:total]))
                        off = idx*otherbits//8
                        sub = v[off:off+total//2]
                        out = bytearray([0xa5]*256)
                        out[:total//4] = sub[total//4:]
                        out[128:128+total//2] = sub
                        return out
                    add(body, oracle)

            # A small insert wholly inside one operand of a CONCAT_VECTORS.
            if n >= 8:
                half = vt(n//2, bits)
                quarter = vt(n//4, bits)
                ins = intrinsic("insert", n, n//4, bits)
                mask = "<" + ", ".join(f"i32 {j}" for j in range(n)) + ">"
                for idx in (0, n//4, n//2, 3*n//4):
                    body = f"%a = load {half}, ptr %p, align 1\n%b = load {half}, ptr %q, align 1\n%cat = shufflevector {half} %a, {half} %b, <{n} x i32> {mask}\n%s = load {quarter}, ptr %p, align 1\n%r = call {src} @{ins}({src} %cat, {quarter} %s, i64 {idx})\nstore {src} %r, ptr %out, align 1"
                    def oracle(p,q,total=total,idx=idx,bits=bits):
                        out = bytearray(p[:total//2]+q[:total//2])
                        off = idx*bits//8
                        out[off:off+total//4] = p[:total//4]
                        return out
                    add(body, oracle)

    return "\n".join(sorted(declarations)+definitions), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp"), ("-O3", "-disable-cgp", "-mcpu=haswell")])
def test_casts_around_subvector_inserts_and_extracts(run_cli, tmp_path, options):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    array = ctypes.c_ubyte*256
    for name, oracle in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p]*3
        fn.restype = None
        for seed in (0, 151):
            p = bytes((j*19+seed)&255 for j in range(256))
            q = bytes((j*37+seed+11)&255 for j in range(256))
            pp, qq, out = array(*p), array(*q), array(*([0xa5]*256))
            expected = bytes(oracle(p,q))
            fn(pp, qq, out)
            assert bytes(out) == expected+bytes([0xa5])*(256-len(expected)), (name, seed)
