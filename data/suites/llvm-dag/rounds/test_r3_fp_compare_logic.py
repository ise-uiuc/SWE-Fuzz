"""Logical combinations of FP comparisons, including shared operands and NaNs."""
import ctypes
import math
import pytest
from test_r1_scalar import compile_library
from test_r1_floating import fcompare


def fp_compare_logic_module():
    defs,cases=[],[]
    for t,n in (('float',1),('float',4),('float',8),('double',1),('double',2),('double',4)):
        v=t if n==1 else f'<{n} x {t}>'
        bt='i1' if n==1 else f'<{n} x i1>'
        it='i32' if n==1 else f'<{n} x i32>'
        for flags in ('','nnan '):
            for logic in ('and','or'):
                for pred in ('oeq','one','olt','ole','ogt','oge','ueq','une','ult','ule','ugt','uge','ord','uno'):
                    inverse={'olt':'ogt','ole':'oge','ogt':'olt','oge':'ole','ult':'ugt','ule':'uge','ugt':'ult','uge':'ule'}.get(pred,pred)
                    for operands in (('a','c','b','c',pred),('c','a','c','b',pred),('a','c','c','b',inverse),('c','a','b','c',inverse),('a','b','b','c',pred)):
                        x,y,z,w,q=operands
                        name=f'fp_logic_{len(cases)}'
                        body='\n'.join(f'%{p} = load {v}, ptr %p{p}, align 1' for p in 'abc')
                        body+=f'\n%left = fcmp {flags}{pred} {v} %{x}, %{y}\n%right = fcmp {flags}{q} {v} %{z}, %{w}\n%both = {logic} {bt} %left, %right\n%r = zext {bt} %both to {it}\nstore {it} %r, ptr %out, align 1\nret void'
                        defs.append(f'define void @{name}(ptr %pa, ptr %pb, ptr %pc, ptr %out) {{\n{body}\n}}')
                        cases.append((name,t,n,flags,logic,pred,operands))
    return '\n'.join(defs),cases


@pytest.mark.parametrize('options',[('-O2','-disable-cgp'),('-O3','-disable-cgp','-mcpu=haswell')])
def test_fp_comparison_logic_minmax_predicates(run_cli,tmp_path,options):
    ir,cases=fp_compare_logic_module()
    lib=compile_library(run_cli,tmp_path,ir,*options)
    for name,t,n,flags,logic,pred,operands in cases:
        array=(ctypes.c_float if t=='float' else ctypes.c_double)*n
        outty=ctypes.c_uint32*n
        fn=getattr(lib,name); fn.argtypes=[ctypes.c_void_p]*4; fn.restype=None
        triples=[(-2.,3.,1.),(3.,-2.,1.),(1.,1.,1.),(0.,-0.,0.)]
        if not flags:triples += [(math.nan,1.,2.),(1.,math.nan,2.),(1.,2.,math.nan),(math.inf,-math.inf,0.)]
        for triple in triples:
            values={k:[triple[(i+j)%3] for j in range(n)] for i,k in enumerate('abc')}
            args=[array(*values[k]) for k in 'abc']; out=outty()
            fn(*args,out)
            x,y,z,w,q=operands
            left=[fcompare(a,b,pred) for a,b in zip(values[x],values[y])]
            right=[fcompare(a,b,q) for a,b in zip(values[z],values[w])]
            expected=[int(a and b) if logic=='and' else int(a or b) for a,b in zip(left,right)]
            assert list(out)==expected,(name,pred,operands,triple)
