"""Observable results for extending loads, cast flags and mixed-width casts."""
import ctypes
import pytest
from test_r1_scalar import compile_library, signed


def extension_module():
    defs, cases = [], []
    def add(body, oracle, stored=None):
        name = f"extcase{len(cases)}"
        defs.append(f"define i64 @{name}(ptr %p, ptr %out, i64 %a, i64 %b) {{\n{body}\nret i64 %r\n}}")
        cases.append((name, oracle, stored))
    for bits in (8, 16, 32):
        t = f"i{bits}"
        mask = (1 << bits) - 1
        for ext in ("sext", "zext"):
            convert = lambda x, ext=ext, bits=bits: signed(x, bits) if ext == "sext" else x
            for op in ("and", "or", "xor"):
                for k in (1, mask // 3, mask ^ 1, 1 << (bits - 1)):
                    for uses in (0, 1, 2, 3):
                        body = f"%ld = load {t}, ptr %p, align 1\n%v = {op} {t} %ld, {k}\n%wide = {ext} {t} %v to i64\n"
                        if uses & 1:
                            body += f"store {t} %v, ptr %out, align 1\n"
                        if uses & 2:
                            body += f"%cmp = icmp {'slt' if ext == 'sext' else 'ult'} {t} %ld, {k}\n%r = select i1 %cmp, i64 %wide, i64 %a\n"
                        else:
                            body += "%r = add i64 %wide, 0\n"
                        def value(p, a, b, op=op, k=k, mask=mask):
                            return {"and": p & k, "or": p | k, "xor": p ^ k}[op] & mask
                        def oracle(p, a, b, value=value, convert=convert, uses=uses, k=k):
                            return convert(value(p, a, b)) if not uses & 2 or convert(p) < convert(k) else a
                        add(body, oracle, (bits, value) if uses & 1 else None)
            for order in ("monotonic", "acquire", "seq_cst"):
                add(f"%ld = load atomic {t}, ptr %p {order}, align {bits//8}\n%r = {ext} {t} %ld to i64", lambda p,a,b,convert=convert: convert(p))
            for extra in ("load", "ext", "cmp", "arith"):
                body = f"%ld = load {t}, ptr %p, align 1\n%wide = {ext} {t} %ld to i64\n"
                if extra == "load":
                    body += f"store {t} %ld, ptr %out, align 1\n%r = add i64 %wide, 0"
                    add(body,lambda p,a,b,convert=convert:convert(p),(bits,lambda p,a,b:p))
                elif extra == "ext":
                    other = "zext" if ext == "sext" else "sext"
                    body += f"%other = {other} {t} %ld to i64\n%r = add i64 %wide, %other"
                    add(body,lambda p,a,b,bits=bits:p+signed(p,bits))
                elif extra == "cmp":
                    body += f"%cmp = icmp eq {t} %ld, 3\n%r = select i1 %cmp, i64 %a, i64 %wide"
                    add(body,lambda p,a,b,convert=convert:a if p==3 else convert(p))
                else:
                    body += f"%inc = add {t} %ld, 7\n%winc = {ext} {t} %inc to i64\n%r = xor i64 %wide, %winc"
                    add(body,lambda p,a,b,mask=mask,convert=convert:convert(p)^convert((p+7)&mask))
    # Casts with known sign bits, nsw truncation, and intermediate types both
    # wider and narrower than the final type. Inputs are restricted by masks.
    for source in (16,32,64):
        for middle in (1,3,7,8,9):
            for dest in (16,32,64):
                if middle >= min(source,dest): continue
                for ext in ("sext", "zext nneg"):
                    t,m,d = f"i{source}",f"i{middle}",f"i{dest}"
                    for known in (False,True):
                        if ext.startswith("zext") and not known: continue
                        prefix = f"%src = trunc i64 %a to {t}\n" if source<64 else "%src = add i64 %a, 0\n"
                        if known:
                            prefix += f"%s = and {t} %src, {(1<<(middle-1))-1}\n"
                        else:
                            prefix += f"%s = ashr {t} %src, {source-middle}\n"
                        prefix += f"%tr = trunc nsw {t} %s to {m}\n%ex = {ext} {m} %tr to {d}\n"
                        prefix += f"%r = zext {d} %ex to i64" if dest<64 else "%r = add i64 %ex, 0"
                        add(prefix,lambda p,a,b,source=source,middle=middle,dest=dest,known=known:(a&((1<<(middle-1))-1) if known else signed(a,source)>>(source-middle))&((1<<dest)-1))
    for narrow in (1,8,16):
        for middle in (16,32):
            if narrow>=middle: continue
            for op in ("shl", "lshr"):
                for shift in (1, middle-narrow, middle-1):
                    for mask in ((1<<narrow)-1, 1):
                        body=f"%masked = and i64 %a, {mask}\n%n = trunc i64 %masked to i{narrow}\n%m = zext i{narrow} %n to i{middle}\n%s = {op} i{middle} %m, {shift}\n%r = zext i{middle} %s to i64"
                        add(body, lambda p,a,b,op=op,shift=shift,mask=mask,middle=middle:((a&mask)<<shift if op=="shl" else (a&mask)>>shift)&((1<<middle)-1))
            for op in ("neg", "dec"):
                body=f"%n = trunc i64 %a to i{narrow}\n%m = zext i{narrow} %n to i{middle}\n"
                body += f"%v = sub i{middle} 0, %m\n" if op=="neg" else f"%v = add i{middle} %m, -1\n"
                body += f"%r = sext i{middle} %v to i64"
                add(body,lambda p,a,b,narrow=narrow,op=op:-(a&((1<<narrow)-1)) if op=="neg" else (a&((1<<narrow)-1))-1)
    return "\n".join(defs),cases


@pytest.mark.parametrize("options",[("-O2",),("-O3","-combiner-topological-sorting=true")])
def test_load_logic_extension_multiusers_and_cast_flags(run_cli,tmp_path,options):
    ir,cases=extension_module()
    lib=compile_library(run_cli,tmp_path,ir,*options)
    for name,oracle,stored in cases:
        fn=getattr(lib,name)
        fn.argtypes=[ctypes.c_void_p,ctypes.c_void_p,ctypes.c_uint64,ctypes.c_uint64]
        fn.restype=ctypes.c_uint64
        for raw,a,b in [(0,0,0),(3,1,2),(0x879abcdefedcba98,0xffffffffffffffff,7),(0xffffffffffffffff,0x8000000000000000,11)]:
            p=ctypes.c_uint64(raw)
            out=ctypes.c_uint64(0x7654321098765432)
            # Each IR load has its own type; determine its width from the body.
            definition=ir.split(f"@{name}(",1)[1].split("}\n",1)[0]
            load_bits=next((n for n in (8,16,32) if f"load i{n}," in definition or f"load atomic i{n}," in definition),64)
            val=raw&((1<<load_bits)-1)
            assert fn(ctypes.byref(p),ctypes.byref(out),a,b)==oracle(val,a,b)&((1<<64)-1),(name,raw,a)
            expected=0x7654321098765432
            if stored:
                bits,value=stored
                expected=(expected&~((1<<bits)-1))|(value(val,a,b)&((1<<bits)-1))
            assert out.value==expected,name
            assert p.value==raw,name
