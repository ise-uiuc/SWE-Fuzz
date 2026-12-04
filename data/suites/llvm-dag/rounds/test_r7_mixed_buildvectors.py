"""Build vectors from differently sized sources and shuffle padded halves."""
import ctypes
import pytest
from test_r1_scalar import compile_library


def module():
    definitions, cases = [], []
    for bits in (16,32,64):
        for outn,an,bn in [(8,4,4),(16,4,4),(4,8,0),(4,8,4),(4,8,2),(4,4,2),(4,16,4),(4,16,8),(2,8,2),(8,16,4),(8,4,2),(4,6,2)]:
            for phase in (0,1):
                t,vt,at = f'i{bits}',f'<{outn} x i{bits}>',f'<{an} x i{bits}>'
                name = f'r7_build_{len(cases)}'
                body = [f'%a = load {at}, ptr %p, align 1']
                if bn:
                    body += [f'%b = load <{bn} x {t}>, ptr %q, align 1']
                indexes = []
                for i in range(outn):
                    src = 'b' if bn and i%2 == phase else 'a'
                    size = bn if src == 'b' else an
                    idx = (i*3+phase+size//2)%size
                    indexes.append((src,idx))
                    body += [f'%e{i} = extractelement <{size} x {t}> %{src}, i32 {idx}',f'%v{i} = insertelement {vt} '+('poison' if i == 0 else f'%v{i-1}')+f', {t} %e{i}, i32 {i}']
                body += [f'store {vt} %v{outn-1}, ptr %out, align 1','ret void']
                definitions += [f'define void @{name}(ptr %p, ptr %q, ptr %out) {{\n'+'\n'.join(body)+'\n}']
                cases.append((name,bits,an,bn,indexes))
        for half in (2,4,8):
            n = 2*half
            ht,vt = f'<{half} x i{bits}>',f'<{n} x i{bits}>'
            for phase in (0,1,2):
                name = f'r7_build_{len(cases)}'
                pad = '<'+', '.join('i32 '+(str(i) if i<half else 'poison') for i in range(n))+'>'
                mask = [(i*3+phase)%half+(n if (i+phase)%3 else 0) for i in range(n)]
                mm = '<'+', '.join(f'i32 {i}' for i in mask)+'>'
                definitions.append(f'''define void @{name}(ptr %p, ptr %q, ptr %out) {{
%a = load {ht}, ptr %p, align 1
%b = load {ht}, ptr %q, align 1
%ap = shufflevector {ht} %a, {ht} poison, <{n} x i32> {pad}
%bp = shufflevector {ht} %b, {ht} poison, <{n} x i32> {pad}
%r = shufflevector {vt} %ap, {vt} %bp, <{n} x i32> {mm}
store {vt} %r, ptr %out, align 1
ret void
}}''')
                cases.append((name,bits,half,half,[('a',i) if i<n else ('b',i-n) for i in mask]))
    return '\n'.join(definitions),cases


@pytest.mark.parametrize('options',[('-O2','-disable-cgp'),('-O3','-disable-cgp','-mcpu=haswell')])
def test_vectors_built_from_mixed_sizes(run_cli,tmp_path,options):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,*options)
    for name,bits,an,bn,indexes in cases:
        ty = {16:ctypes.c_uint16,32:ctypes.c_uint32,64:ctypes.c_uint64}[bits]
        av = [(0xCAFEBABE01929384*(i+1)) & ((1<<bits)-1) for i in range(an)]
        bv = [(0x01929384CAFEBABE*(i+7)) & ((1<<bits)-1) for i in range(bn)]
        a,b = (ty*an)(*av),(ty*max(1,bn))(*bv)
        out = (ty*(len(indexes)+1))(*([177]*(len(indexes)+1)))
        fn = getattr(lib,name)
        fn.argtypes = [ctypes.c_void_p]*3
        fn.restype = None
        fn(a,b,out)
        assert list(out) == [(av if s == 'a' else bv)[i] for s,i in indexes]+[177], name
