"""Integer/FP round trips across signedness, precision, and vector widths."""
import ctypes
import pytest
from test_r1_scalar import compile_library, signed


def module():
    definitions, cases = [], []
    for srcbits in (8, 16, 32, 64):
        for dstbits in (8, 16, 32, 64):
            for fp in ('float', 'double'):
                for n in (1, 4):
                    st = f'i{srcbits}' if n == 1 else f'<{n} x i{srcbits}>'
                    dt = f'i{dstbits}' if n == 1 else f'<{n} x i{dstbits}>'
                    ft = fp if n == 1 else f'<{n} x {fp}>'
                    for sin in (False, True):
                        for sout in (False, True):
                            name = f'r7_intfp_{len(cases)}'
                            op0, op1 = ('sitofp' if sin else 'uitofp'), ('fptosi' if sout else 'fptoui')
                            body = f'%x = load {st}, ptr %p, align 1\n%f = {op0} {st} %x to {ft}\n%r = {op1} {ft} %f to {dt}\nstore {dt} %r, ptr %out, align 1\nret void'
                            definitions.append(f'define void @{name}(ptr %p, ptr %out) {{\n{body}\n}}')
                            cases.append((name,srcbits,dstbits,fp,n,sin,sout))
    return '\n'.join(definitions), cases


@pytest.mark.parametrize('options', [('-O2', '-disable-cgp'), ('-O3', '-disable-cgp', '-mcpu=haswell')])
def test_integer_float_integer_extensions_and_truncations(run_cli, tmp_path, options):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    raw = ctypes.c_ubyte*64
    for name,sb,db,fp,n,sin,sout in cases:
        fn = getattr(lib,name)
        fn.argtypes = [ctypes.c_void_p]*2
        fn.restype = None
        # Inputs stay in both conversion ranges; all are exact in f32/f64.
        samples = [0,1,17,63]
        if sin and sout:
            samples += [-1,-17,-63]
        for start in range(len(samples)):
            values = [samples[(j+start)%len(samples)] for j in range(n)]
            data = b''.join((x&((1 << sb)-1)).to_bytes(sb//8,'little') for x in values)
            expected = b''.join((x&((1 << db)-1)).to_bytes(db//8,'little') for x in values)
            out = raw(*([0xcc]*64))
            fn(raw(*data),out)
            assert bytes(out) == expected+bytes([0xcc]*(64-len(expected))), (name,values)
