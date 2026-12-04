"""FP partial reductions through casts, negated products and predication."""
import ctypes
import re
import pytest
from test_r1_scalar import compile_library


def fp_partial_module(families):
    defs,decl,cases=[],set(),[]
    for src,wide in families:
        for n,accn in ((4,2),(8,4),(16,8),(32,16)):
            t=f'<{n} x {src}>';wt=f'<{n} x {wide}>';at=f'<{accn} x {wide}>';bt=f'<{n} x i1>'
            code={'float':'f32','double':'f64','half':'f16','bfloat':'bf16'}
            intr=f'llvm.vector.partial.reduce.fadd.v{accn}{code[wide]}.v{n}{code[wide]}'
            decl.add(f'declare {at} @{intr}({at}, {wt})')
            for mode in ('sum','neg_sum','sum_select','neg_sum_select','mul','mul_rhsneg','mul_neg','mul_select','mul_rhsneg_select','mul_plain_rhs','mul_other_type'):
                qt=wt if mode=='mul_plain_rhs' else f'<{n} x half>' if src=='bfloat' and mode=='mul_other_type' else f'<{n} x bfloat>' if src=='half' and mode=='mul_other_type' else t
                name=f'fp_partial_{len(cases)}'
                body=f'%a = load {t}, ptr %p, align 1\n%b = load {qt}, ptr %q, align 1\n%acc = load {at}, ptr %pc, align 1\n%x = fpext {t} %a to {wt}\n'
                y='%b'
                if qt!=wt:body+=f'%y = fpext {qt} %b to {wt}\n';y='%y'
                value='%x'
                if mode.startswith('mul'):
                    if 'rhsneg' in mode:body+=f'%neg_y = fneg {wt} {y}\n';y='%neg_y'
                    body+=f'%product = fmul {wt} %x, {y}\n';value='%product'
                if mode.startswith('neg_') or mode=='mul_neg':body+=f'%negative = fneg {wt} {value}\n';value='%negative'
                if 'select' in mode:
                    body+=f'%mask = fcmp ogt {t} %a, zeroinitializer\n%selected = select {bt} %mask, {wt} {value}, {wt} zeroinitializer\n';value='%selected'
                body+=f'%r = call {at} @{intr}({at} %acc, {wt} {value})\nstore {at} %r, ptr %out, align 1\nret void'
                defs.append(f'define void @{name}(ptr %p, ptr %q, ptr %pc, ptr %out) {{\n{body}\n}}')
                cases.append((name,src,wide,n,accn,mode,qt==wt))
    return '\n'.join(sorted(decl)+defs),cases


@pytest.mark.parametrize('options',[('-O2','-disable-cgp'),('-O3','-disable-cgp','-mcpu=haswell')])
def test_widened_fp_partial_reductions_exact_integers(run_cli,tmp_path,options):
    ir,cases=fp_partial_module((('float','double'),))
    lib=compile_library(run_cli,tmp_path,ir,*options)
    for name,src,wide,n,accn,mode,wide_rhs in cases:
        inputs=ctypes.c_float*n;rhs=(ctypes.c_double if wide_rhs else ctypes.c_float)*n;outputs=ctypes.c_double*accn
        fn=getattr(lib,name);fn.argtypes=[ctypes.c_void_p]*4;fn.restype=None
        for x,y in ((2.,4.),(-4.,2.),(8.,-2.)):
            a,b,c,out=inputs(*([x]*n)),rhs(*([y]*n)),outputs(*([256.]*accn)),outputs()
            fn(a,b,c,out)
            product=x*y if mode.startswith('mul') else x
            if 'rhsneg' in mode or mode=='mul_neg' or mode.startswith('neg_'):product=-product
            if 'select' in mode and x<=0:product=0.
            assert bytes(out)==bytes(outputs(*([256.+product*(n//accn)]*accn))),(name,x,y)


@pytest.mark.parametrize('attrs',['+avx512bf16,+avx512fp16','+avx10.2-512,+avx512bf16,+avx512fp16'])
def test_bfloat_and_half_partial_dot_product_legality(run_cli,tmp_path,attrs):
    ir,cases=fp_partial_module((('bfloat','float'),('half','float')))
    ir+='''
declare <4 x float> @llvm.vector.partial.reduce.fadd.v4f32.v8f32(<4 x float>, <8 x float>)
define void @bf16_dot(ptr %p, ptr %q, ptr %out) {
 %a = load <8 x bfloat>, ptr %p, align 1
 %b = load <8 x bfloat>, ptr %q, align 1
 %x = fpext <8 x bfloat> %a to <8 x float>
 %y = fpext <8 x bfloat> %b to <8 x float>
 %m = fmul <8 x float> %x, %y
 %r = call <4 x float> @llvm.vector.partial.reduce.fadd.v4f32.v8f32(<4 x float> zeroinitializer, <8 x float> %m)
 store <4 x float> %r, ptr %out, align 1
 ret void
}
'''
    ir=ir.replace('\ndeclare <4 x float> @llvm.vector.partial.reduce.fadd.v4f32.v8f32(<4 x float>, <8 x float>)\ndefine void @bf16_dot','\ndefine void @bf16_dot')
    src=tmp_path/'fp_partial.ll';asm=tmp_path/'fp_partial.s';src.write_text(ir)
    result=run_cli('-mtriple=x86_64-unknown-linux-gnu','-O2','-disable-cgp','-mcpu=sapphirerapids',f'-mattr={attrs}',str(src),'-o',str(asm),timeout=90)
    assert result.exit_code==0,result.stderr
    text=asm.read_text()
    for name,*_ in cases:
        assert f'\t.type\t{name},@function' in text,name
        assert '\tretq' in text.split(name+':',1)[1].split('.Lfunc_end',1)[0],name
    body=text.split('bf16_dot:',1)[1].split('.Lfunc_end',1)[0]
    assert len(re.findall(r'\bvdpbf16ps\b',body))==1,body
