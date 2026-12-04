"""Narrow shifted operands, leading-zero predicates and live intermediate uses."""
import ctypes

import pytest

from test_r1_scalar import compile_library


def module():
    defs, decls, cases = [], set(), []
    for bits, n in ((16, 1), (32, 1), (64, 1), (16, 8), (32, 4), (64, 2), (32, 8)):
        t = f'i{bits}' if n == 1 else f'<{n} x i{bits}>'
        small = bits // 2
        st = f'i{small}' if n == 1 else f'<{n} x i{small}>'
        suffix = f'i{bits}' if n == 1 else f'v{n}i{bits}'
        def c(k):
            return str(k) if n == 1 else '<' + ', '.join(f'i{bits} {k}' for _ in range(n)) + '>'
        def add(body, oracle, keep=False, extra=lambda a,b: 0):
            name = f'r11_shift_{len(cases)}'
            lines = [f'%a = load {t}, ptr %pa, align 1', f'%b = load {st}, ptr %pb, align 1', body,
                     f'store {t} %r, ptr %out, align 1']
            if keep:
                lines += [f'%ep = getelementptr i8, ptr %out, i64 64', f'store {t} %x, ptr %ep, align 1']
            defs.append(f'define void @{name}(ptr %pa, ptr %pb, ptr %out) {{\n' + '\n'.join(lines) + '\nret void\n}')
            cases.append((name,bits,small,n,oracle,keep,extra))
        for op, fn in (('and',lambda a,b:a&b), ('or',lambda a,b:a|b), ('xor',lambda a,b:a^b)):
            for shift in (1, small, small+1):
                for keep in (False,True):
                    body = f'%z = zext {st} %b to {t}\n%s = shl {t} %z, {c(shift)}\n%x = {op} {t} %a, %s\n%r = lshr {t} %x, {c(shift)}'
                    mask = (1 << bits)-1
                    intermediate = lambda a,b,fn=fn,shift=shift,mask=mask: fn(a,(b<<shift)&mask)
                    add(body, lambda a,b,f=intermediate,shift=shift:f(a,b)>>shift,keep,intermediate)
        decls.add(f'declare {t} @llvm.ctlz.{suffix}({t}, i1 immarg)')
        for mask in (1, 2, 1 << (bits-1), 3, 5):
            for force in (False,True):
                for keep in (False,True):
                    body = f'%v = and {t} %a, {c(mask)}\n'
                    operand = '%v'
                    if force:
                        body += f'%w = or {t} %v, {c(1)}\n'
                        operand = '%w'
                    body += f'%x = call {t} @llvm.ctlz.{suffix}({t} {operand}, i1 false)\n%r = lshr {t} %x, {c(bits.bit_length()-1)}'
                    count = lambda a,b,mask=mask,force=force,bits=bits: bits-((a&mask)|(1 if force else 0)).bit_length()
                    add(body,lambda a,b,f=count,bits=bits:f(a,b)>>(bits.bit_length()-1),keep,count)
    return '\n'.join(sorted(decls)+defs),cases


@pytest.mark.parametrize('cpu',['x86-64','haswell'])
def test_shifted_narrow_logic_and_ctlz(run_cli,tmp_path,cpu):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu='+cpu,'-verify-machineinstrs')
    buf = ctypes.c_ubyte*160
    for name,bits,small,n,oracle,keep,extra in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*3,None
        mask = (1 << bits)-1
        for seed in (0,1,mask):
            aa = [(seed ^ (j*117))&mask for j in range(n)]
            bb = [(seed+j*23)&((1 << small)-1) for j in range(n)]
            pack = lambda xs,b: b''.join(x.to_bytes(b//8,'little') for x in xs)
            out = buf(*([0xa5]*160))
            fn(buf(*pack(aa,bits)),buf(*pack(bb,small)),out)
            expected = bytearray([0xa5]*160)
            data = pack([oracle(a,b)&mask for a,b in zip(aa,bb)],bits)
            expected[:len(data)] = data
            if keep:
                more = pack([extra(a,b)&mask for a,b in zip(aa,bb)],bits)
                expected[64:64+len(more)] = more
            assert bytes(out) == expected,(name,seed)
