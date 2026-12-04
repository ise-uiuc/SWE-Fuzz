"""Exercise SelectionDAG through llc's ordinary IR-to-object interface."""
import ctypes
import subprocess

import pytest


def compile_library(run_cli, tmp_path, ir, *options):
    src = tmp_path / "input.ll"
    obj = tmp_path / "output.o"
    lib = tmp_path / "output.so"
    src.write_text(ir)
    result = run_cli("-mtriple=x86_64-unknown-linux-gnu", "-relocation-model=pic",
                     "-fast-isel=false", "-filetype=obj", *options,
                     str(src), "-o", str(obj), timeout=90)
    assert result.exit_code == 0, result.stderr
    assert obj.read_bytes()[:5] == b"\x7fELF\x02"
    linked = subprocess.run(["cc", "-shared", str(obj), "-o", str(lib)],
                            capture_output=True, text=True, timeout=30)
    assert linked.returncode == 0, linked.stderr
    return ctypes.CDLL(str(lib))


def signed(x, bits):
    x &= (1 << bits) - 1
    return x - (1 << bits) if x >> (bits - 1) else x


def scalar_module():
    definitions, cases = [], []
    def add(bits, body, oracle):
        name = f"f{len(cases)}"
        ty = f"i{bits}"
        definitions.append(f"define {ty} @{name}({ty} %a, {ty} %b, {ty} %c) {{\n{body}\nret {ty} %r\n}}")
        cases.append((name, bits, oracle))
    for bits in (8, 16, 32, 64):
        t = f"i{bits}"
        mask = (1 << bits) - 1
        for op, oracle in [("add", lambda a,b:a+b), ("sub", lambda a,b:a-b),
                           ("mul", lambda a,b:a*b), ("and", lambda a,b:a&b),
                           ("or", lambda a,b:a|b), ("xor", lambda a,b:a^b)]:
            add(bits, f"%r = {op} {t} %a, %b", lambda a,b,c,fn=oracle: fn(a,b))
            for k in (0, 1, 2, 3, 7, 16, mask, 1 << (bits-1)):
                add(bits, f"%r = {op} {t} %a, {k}", lambda a,b,c,fn=oracle,k=k:fn(a,k))
                add(bits, f"%x = {op} {t} %a, {k}\n%r = {op} {t} %x, %b",
                    lambda a,b,c,fn=oracle,k=k:fn(fn(a,k),b))
        for k in (1, 3, bits-1):
            for op, fn in [("shl", lambda a,k:a<<k), ("lshr", lambda a,k:a>>k),
                           ("ashr", lambda a,k,bits=bits:signed(a,bits)>>k)]:
                add(bits, f"%r = {op} {t} %a, {k}", lambda a,b,c,fn=fn,k=k:fn(a,k))
                add(bits, f"%x = {op} {t} %a, {k}\n%r = and {t} %x, 7",
                    lambda a,b,c,fn=fn,k=k:fn(a,k)&7)
        add(bits, f"%s = and {t} %b, {bits-1}\n%r = shl {t} %a, %s",
            lambda a,b,c,bits=bits:a<<(b&(bits-1)))
        add(bits, f"%s = and {t} %b, {bits-1}\n%r = lshr {t} %a, %s",
            lambda a,b,c,bits=bits:a>>(b&(bits-1)))
        patterns = [
            (f"%x = sub {t} %b, %a\n%r = add {t} %x, %a", lambda a,b,c:b),
            (f"%x = sub {t} 0, %a\n%r = add {t} %b, %x", lambda a,b,c:b-a),
            (f"%x = sub {t} %a, %b\n%y = sub {t} %c, %a\n%r = add {t} %x, %y",lambda a,b,c:c-b),
            (f"%x = xor {t} %a, -1\n%r = add {t} %x, 1",lambda a,b,c:-a),
            (f"%x = mul {t} %a, %b\n%y = mul {t} %a, %c\n%r = add {t} %x, %y",lambda a,b,c:a*(b+c)),
            (f"%x = and {t} %a, %b\n%y = xor {t} %b, -1\n%z = and {t} %c, %y\n%r = or {t} %x, %z",lambda a,b,c:(a&b)|(c&~b)),
            (f"%x = and {t} %a, %b\n%y = or {t} %a, %b\n%r = xor {t} %x, %y",lambda a,b,c:a^b),
            (f"%x = ashr {t} %a, {bits-1}\n%y = xor {t} %a, %x\n%r = sub {t} %y, %x",lambda a,b,c,bits=bits:abs(signed(a,bits))),
            (f"%x = shl {t} %a, 3\n%y = lshr {t} %a, {bits-3}\n%r = or {t} %x, %y",lambda a,b,c,bits=bits:(a<<3)|(a>>(bits-3))),
            (f"%x = sub {t} 127, %a\n%r = sub {t} %x, %b",lambda a,b,c:127-a-b),
            (f"%x = add {t} %a, 3\n%y = mul {t} %x, 7\n%r = add {t} %y, 5",lambda a,b,c:(a+3)*7+5),
            (f"%x = and {t} %a, 15\n%y = or {t} %x, 32\n%r = add {t} %y, 9",lambda a,b,c:(a&15)+41),
        ]
        for body, fn in patterns:
            add(bits,body,fn)
        for op in ("udiv", "urem", "sdiv", "srem"):
            for k in (1, 2, 3, 7, 16):
                def div(a,b,c,op=op,k=k,bits=bits):
                    x = signed(a,bits) if op.startswith("s") else a
                    q = abs(x)//k * (-1 if x<0 else 1)
                    return q if op.endswith("div") else x-q*k
                add(bits, f"%r = {op} {t} %a, {k}", div)
            add(bits, f"%d = or {t} %b, 1\n%r = {op} {t} %a, %d",
                lambda a,b,c,op=op,bits=bits: variable_div(a,b,op,bits))
        for pred in ("eq", "ne", "ugt", "uge", "ult", "ule", "sgt", "sge", "slt", "sle"):
            for extension in ("zext", "sext"):
                add(bits, f"%x = icmp {pred} {t} %a, %b\n%r = {extension} i1 %x to {t}",
                    lambda a,b,c,pred=pred,ext=extension,bits=bits: compare(a,b,pred,bits)*(-1 if ext=="sext" else 1))
            add(bits, f"%x = icmp {pred} {t} %a, %b\n%r = select i1 %x, {t} %a, {t} %b",
                lambda a,b,c,pred=pred,bits=bits:a if compare(a,b,pred,bits) else b)
            add(bits, f"%x = icmp {pred} {t} %a, 0\n%r = select i1 %x, {t} 8, {t} 0",
                lambda a,b,c,pred=pred,bits=bits:8 if compare(a,0,pred,bits) else 0)
        for narrow in (1, 7):
            for ext in ("sext", "zext"):
                add(bits, f"%x = trunc {t} %a to i{narrow}\n%r = {ext} i{narrow} %x to {t}",
                    lambda a,b,c,n=narrow,ext=ext:signed(a,n) if ext=="sext" else a&((1<<n)-1))
    return "\n".join(definitions), cases


def variable_div(a, b, op, bits):
    d = b | 1
    if op.startswith("s"):
        a, d = signed(a,bits), signed(d,bits)
        # The sole signed division overflow is excluded by the input triples.
    q = abs(a)//abs(d) * (-1 if (a<0) != (d<0) else 1)
    return q if op.endswith("div") else a-q*d


def compare(a, b, pred, bits):
    if pred.startswith("s"):
        a,b = signed(a,bits), signed(b,bits)
    p = pred[1:] if pred[0] in "su" else pred
    return {"eq":a==b,"ne":a!=b,"gt":a>b,"ge":a>=b,"lt":a<b,"le":a<=b}[p]


@pytest.mark.parametrize("options", [("-O0",), ("-O2",), ("-O3", "-mcpu=x86-64", "-combiner-topological-sorting=false")])
def test_integer_arithmetic_and_comparisons(run_cli, tmp_path, options):
    ir, cases = scalar_module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    types = {8:ctypes.c_uint8,16:ctypes.c_uint16,32:ctypes.c_uint32,64:ctypes.c_uint64}
    for name, bits, oracle in cases:
        fn = getattr(lib,name)
        fn.argtypes = [types[bits]]*3
        fn.restype = types[bits]
        mask = (1<<bits)-1
        for a,b,c in [(0,1,2),(1,2,3),(7,15,31),(mask,3,5),(1<<(bits-1),7,11),
                      (mask-1,mask-3,mask-5),(mask//3,mask//5,mask//7)]:
            assert fn(a,b,c) == oracle(a,b,c)&mask, (name,bits,a,b,c)
