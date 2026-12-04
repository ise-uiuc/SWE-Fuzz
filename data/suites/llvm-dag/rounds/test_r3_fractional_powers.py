"""Constant fractional powers visit cube-root and nested-square-root guards."""
import ctypes
import re
import struct
import pytest
from test_r1_scalar import compile_library


def fractional_module():
    decl,defs,cases=set(),[],[]
    for t,n in (('float',1),('double',1),('float',4),('double',2),('float',8),('double',4)):
        vt=t if n==1 else f'<{n} x {t}>';suffix=('f32' if t=='float' else 'f64') if n==1 else f'v{n}'+('f32' if t=='float' else 'f64')
        decl.add(f'declare {vt} @llvm.pow.{suffix}({vt}, {vt})')
        for exponent in (1./3.,0.25,0.75,0.2,2.,-0.25):
            value=struct.unpack('f',struct.pack('f',exponent))[0] if t=='float' else exponent
            hexc='0x'+struct.pack('>d',value).hex().upper()
            c=hexc if n==1 else '<'+', '.join(f'{t} {hexc}' for _ in range(n))+'>'
            for flags in ('','nsz ','nsz ninf ','nsz ninf nnan ','nsz ninf nnan afn ','ninf afn ','nsz nnan afn ','fast '):
                for attr in ('','optsize','minsize optsize'):
                    name=f'fractional_power_{len(cases)}'
                    defs.append(f'define void @{name}(ptr %p, ptr %out) {attr} "reciprocal-estimates"="none" {{\n%a = load {vt}, ptr %p, align 1\n%r = call {flags}{vt} @llvm.pow.{suffix}({vt} %a, {vt} {c})\nstore {vt} %r, ptr %out, align 1\nret void\n}}')
                    cases.append((name,t,n,exponent,flags,attr))
    return '\n'.join(sorted(decl)+defs),cases


@pytest.mark.parametrize('options',[('-O2','-disable-cgp'),('-O3','-disable-cgp','-mcpu=haswell')])
def test_fractional_powers_unit_base_exact_result(run_cli,tmp_path,options):
    ir,cases=fractional_module()
    lib=compile_library(run_cli,tmp_path,ir,*options)
    for name,t,n,*_ in cases:
        array=(ctypes.c_float if t=='float' else ctypes.c_double)*n
        fn=getattr(lib,name);fn.argtypes=[ctypes.c_void_p]*2;fn.restype=None
        a,out=array(*([1.]*n)),array()
        fn(a,out)
        assert bytes(out)==bytes(a),name


def test_fractional_power_assembly_rewrites(run_cli,tmp_path):
    ir,cases=fractional_module()
    src=tmp_path/'powers.ll';asm=tmp_path/'powers.s';src.write_text(ir)
    result=run_cli('-mtriple=x86_64-unknown-linux-gnu','-O2','-disable-cgp',str(src),'-o',str(asm),timeout=90)
    assert result.exit_code==0,result.stderr
    text=asm.read_text()
    for name,t,n,exponent,flags,attr in cases:
        if n!=1:continue
        body=text.split(name+':',1)[1].split('.Lfunc_end',1)[0]
        if flags=='nsz ninf nnan afn ' and not attr:
            if exponent in (0.25,0.75):
                assert len(re.findall(r'\bsqrt(?:ss|sd)\b',body))==2,body
                assert not re.search(r'\bpowf?@',body),body
            elif exponent==1./3.:
                assert re.search(r'\bcbrtf?@',body),body
