"""Boolean-to-FP conversions, double rounding, and copysign through FP casts."""
import ctypes
import math
import struct
import pytest
from test_r1_scalar import compile_library


def module():
    definitions, declarations, cases = [], set(), []
    for ext in ('direct', 'zext', 'sext'):
        for signed_conversion in (False, True):
            for pred in ('eq', 'slt', 'ult'):
                for t in ('float', 'double'):
                    name = f'r7_fpcast_{len(cases)}'
                    it = 'i1' if ext == 'direct' else 'i32'
                    body = f'%cmp = icmp {pred} i32 %a, %b\n'
                    if ext != 'direct':
                        body += f'%x = {ext} i1 %cmp to i32\n'
                    value = '%cmp' if ext == 'direct' else '%x'
                    op = 'sitofp' if signed_conversion else 'uitofp'
                    body += f'%r = {op} {it} {value} to {t}\nstore {t} %r, ptr %out, align 1\nret void'
                    definitions.append(f'define void @{name}(i32 %a, i32 %b, double %input, double %sign, ptr %out) {{\n{body}\n}}')
                    cases.append((name, t, ('bool', ext, signed_conversion, pred)))
    for chain in (('double', 'float', 'half'), ('x86_fp80', 'double', 'float'), ('fp128', 'double', 'float')):
        src, mid, dst = chain
        for flags in ('', 'contract ', 'fast '):
            for form in ('plain', 'copysign_before', 'copysign_between', 'extend_back'):
                name = f'r7_fpcast_{len(cases)}'
                body = '%x = fadd double %input, 0.0\n' if src == 'double' else f'%x = fpext double %input to {src}\n'
                v = '%x'
                if form == 'copysign_before':
                    suffix = {'double': 'f64', 'x86_fp80': 'f80', 'fp128': 'f128'}[src]
                    declarations.add(f'declare {src} @llvm.copysign.{suffix}({src}, {src})')
                    body += '%sg = fadd double %sign, 0.0\n' if src == 'double' else f'%sg = fpext double %sign to {src}\n'
                    body += f'%cs = call {src} @llvm.copysign.{suffix}({src} %x, {src} %sg)\n'
                    v = '%cs'
                body += f'%m = fptrunc {flags}{src} {v} to {mid}\n'
                v = '%m'
                if form == 'copysign_between':
                    suffix = 'f32' if mid == 'float' else 'f64'
                    declarations.add(f'declare {mid} @llvm.copysign.{suffix}({mid}, {mid})')
                    body += f'%sg = fptrunc double %sign to {mid}\n' if mid == 'float' else '%sg = fadd double %sign, 0.0\n'
                    body += f'%cs = call {mid} @llvm.copysign.{suffix}({mid} %m, {mid} %sg)\n'
                    v = '%cs'
                body += f'%d = fptrunc {flags}{mid} {v} to {dst}\n'
                outt = dst
                if form == 'extend_back':
                    body += f'%r = fpext {dst} %d to double\n'
                    outt, v = 'double', '%r'
                else:
                    v = '%d'
                body += f'store {outt} {v}, ptr %out, align 1\nret void'
                definitions.append(f'define void @{name}(i32 %a, i32 %b, double %input, double %sign, ptr %out) {{\n{body}\n}}')
                cases.append((name, outt, ('round', src, mid, dst, flags, form)))
    return '\n'.join(sorted(declarations)+definitions), cases


def round_to(x, t):
    fmt = {'float': '<f', 'double': '<d', 'half': '<e'}[t]
    return struct.unpack(fmt, struct.pack(fmt, x))[0]


@pytest.mark.parametrize('options', [('-O2', '-disable-cgp'), ('-O3', '-disable-cgp', '-mcpu=haswell')])
def test_fp_cast_chains_and_comparison_conversions(run_cli, tmp_path, options):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    raw = ctypes.c_ubyte*16
    for name, outt, spec in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_double, ctypes.c_double, ctypes.c_void_p]
        fn.restype = None
        if spec[0] == 'bool':
            _, ext, sc, pred = spec
            inputs = [(1, 1, 1.0, 1.0), (0, 1, 1.0, 1.0), (0xffffffff, 0, 1.0, 1.0)]
        else:
            _, src, mid, dst, flags, form = spec
            inputs = [(0, 0, x, s) for x in (0.5, -2.0, 17.25, -0.125) for s in (-3.0, 3.0)]
            if not flags:
                inputs += [(0, 0, x, -3.0) for x in (1+2**-11+2**-25, 1+2**-11-2**-25)]
        for a, b, x, sign in inputs:
            if spec[0] == 'bool':
                sa = a-(1 << 32) if a >> 31 else a
                sb = b-(1 << 32) if b >> 31 else b
                truth = {'eq': a == b, 'slt': sa < sb, 'ult': a < b}[pred]
                value = int(truth)
                if truth and ext == 'sext':
                    value = -1 if sc else (1 << 32)-1
                elif truth and ext == 'direct' and sc:
                    value = -1
                value = round_to(float(value), outt)
            else:
                value = math.copysign(x, sign) if form == 'copysign_before' else x
                value = round_to(value, mid)
                if form == 'copysign_between':
                    value = math.copysign(value, sign)
                value = round_to(value, dst)
            packed = struct.pack({'float': '<f', 'double': '<d', 'half': '<e'}[outt], value)
            out = raw(*([0xcc]*16))
            fn(a, b, x, sign, out)
            assert bytes(out) == packed+bytes([0xcc]*(16-len(packed))), (name, x, a, b)
