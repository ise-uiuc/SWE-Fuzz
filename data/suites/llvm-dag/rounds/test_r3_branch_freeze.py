"""Real conditional branches keep freeze and bit-test rewrites in the DAG."""
import ctypes
import pytest
from test_r1_scalar import compile_library, compare


def branch_module():
    defs,cases=[],[]
    def add(bits,body,oracle,extra=None):
        if f'%fr = freeze i{bits} %a' in body:
            body = f'%possible = add nsw i{bits} %a, 1\n' + body.replace(f'%fr = freeze i{bits} %a', f'%fr = freeze i{bits} %possible')
            original = oracle
            oracle = lambda a,b,fn=original,mask=(1<<bits)-1:fn((a+1)&mask,b)
            if extra:
                original_extra = extra
                extra = lambda a,b,fn=original_extra,mask=(1<<bits)-1:fn((a+1)&mask,b)
        name=f'branch_freeze_{len(cases)}'
        prefix=f'%a = trunc i64 %aw to i{bits}\n%b = trunc i64 %bw to i{bits}' if bits<64 else '%a = add i64 %aw, 0\n%b = add i64 %bw, 0'
        defs.append(f'''define i64 @{name}(i64 %aw, i64 %bw, ptr %out) {{
entry:
{prefix}
{body}
br i1 %cond, label %yes, label %no
yes:
store volatile i64 111, ptr %out, align 1
br label %exit
no:
store volatile i64 222, ptr %out, align 1
br label %exit
exit:
%result = phi i64 [111, %yes], [222, %no]
ret i64 %result
}}''')
        cases.append((name,bits,oracle,extra))
    for bits in (8,16,32,64):
        t=f'i{bits}'; mask=(1<<bits)-1
        for pred in ('eq','ne','ult','ule','ugt','uge','slt','sle','sgt','sge'):
            for constant in (0,-1,1<<(bits-1),(1<<(bits-1))-1,7,-7):
                for swapped in (False,True):
                    for multiuse in (False,True):
                        x,y=(str(constant),'%fr') if swapped else ('%fr',str(constant))
                        body=f'%fr = freeze {t} %a\n%cond = icmp {pred} {t} {x}, {y}'
                        if multiuse:
                            body+=f'\n%extra = zext {t} %fr to i64' if bits<64 else '\n%extra = add i64 %fr, 0'
                            body+='\n%ep = getelementptr i8, ptr %out, i64 8\nstore i64 %extra, ptr %ep, align 1'
                        add(bits,body,lambda a,b,pred=pred,k=constant,swapped=swapped,bits=bits:compare(k & ((1<<bits)-1),a,pred,bits) if swapped else compare(a,k & ((1<<bits)-1),pred,bits),lambda a,b,mask=mask,multiuse=multiuse:a&mask if multiuse else None)
            add(bits,f'%fr = freeze {t} %a\n%cond = icmp {pred} {t} %fr, %b',lambda a,b,pred=pred,bits=bits:compare(a,b,pred,bits))
        for inverse in (False,True):
            body=f'%cmp = icmp ult {t} %a, %b\n%fr = freeze i1 %cmp\n%cond = xor i1 %fr, {str(inverse).lower()}'
            add(bits,body,lambda a,b,inverse=inverse:(a<b)!=inverse)
        for shift in (0,1,3,bits-1):
            for invert in (False,True):
                body=f'%masked = and {t} %a, {1<<shift}\n%shifted = lshr {t} %masked, {shift}\n%test = trunc {t} %shifted to i1\n%cond = xor i1 %test, {str(invert).lower()}'
                add(bits,body,lambda a,b,shift=shift,invert=invert:bool((a>>shift)&1)!=invert)
        for logic in ('and','or','xor'):
            for invert in (False,True):
                body=f'%x = icmp slt {t} %a, %b\n%y = icmp eq {t} %a, 7\n%v = {logic} i1 %x, %y\n%cond = xor i1 %v, {str(invert).lower()}'
                def oracle(a,b,logic=logic,inv=invert,bits=bits):
                    x=compare(a,b,'slt',bits); y=a==7
                    return ({'and':x and y,'or':x or y,'xor':x!=y}[logic])!=inv
                add(bits,body,oracle)
    return '\n'.join(defs),cases


@pytest.mark.parametrize('options',[('-O2','-disable-cgp'),('-O0','-fast-isel=false'),('-O3','-disable-cgp','-combiner-topological-sorting=true')])
def test_frozen_comparisons_and_branch_bit_tests(run_cli,tmp_path,options):
    ir,cases=branch_module()
    lib=compile_library(run_cli,tmp_path,ir,*options)
    for name,bits,oracle,extra in cases:
        fn=getattr(lib,name); fn.argtypes=[ctypes.c_uint64,ctypes.c_uint64,ctypes.c_void_p]; fn.restype=ctypes.c_uint64
        mask=(1<<bits)-1
        for a,b in ((0,1),(1,0),(7,7),(mask,mask-1),(1<<(bits-1),37),((1<<(bits-1))-2,mask)):
            out=(ctypes.c_ubyte*24)(*([0xcc]*24))
            expected=111 if oracle(a,b) else 222
            assert fn(a,b,out)==expected,(name,a,b)
            saved=extra(a,b) if extra else None
            tail=bytes([0xcc]*16) if saved is None else saved.to_bytes(8,'little')+bytes([0xcc]*8)
            assert bytes(out)==expected.to_bytes(8,'little')+tail,(name,a,b)
