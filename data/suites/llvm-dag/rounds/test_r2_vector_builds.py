"""Build-vectors of mixed sources and shuffles with zero-filled lanes."""
import ctypes
import operator
import pytest
from test_r1_scalar import compile_library


def builds_module():
    defs,cases=[],[]
    for bits in (8,16,32,64):
        for n in (4,8,16):
            t=f'<{n} x i{bits}>'; mask=(1<<bits)-1
            prefix=f'%av = load {t}, ptr %pa, align 1\n%bv = load {t}, ptr %pb, align 1\n%a = extractelement {t} %av, i32 0\n%b = extractelement {t} %bv, i32 0\n%c = extractelement {t} %av, i32 {n-1}\n'
            def add(body,oracle):
                name=f'buildcase{len(cases)}'
                defs.append(f'define void @{name}(ptr %pa, ptr %pb, ptr %out) {{\n{prefix}{body}\nstore {t} %r, ptr %out, align 1\nret void\n}}')
                cases.append((name,bits,n,oracle))
            def build(label,values):
                lines=[]; old='poison'
                for j,v in enumerate(values):
                    dst=f'%{label}{j}'; value='%'+v if isinstance(v,str) else str(v)
                    lines.append(f'{dst} = insertelement {t} {old}, i{bits} {value}, i32 {j}'); old=dst
                return '\n'.join(lines)+'\n',old
            def sh(label,x,y,mask):
                return f'%{label} = shufflevector {t} {x}, {t} {y}, <{n} x i32> <'+', '.join(f'i32 {j}' for j in mask)+'>\n'
            pairs=[(['a',0,-1,'c'],[0,'b','b','c']),([0,'a',-1,37],['b',0,'a',91]),(['a','b','c',0],['a','b','c',0]),(['a','b','c',-1],['b','a','c',0])]
            for left,right in pairs:
                left=(left*(n//4)); right=(right*(n//4))
                lb,l=build('left',left); rb,r=build('right',right)
                for op,fn in (('or',operator.or_),('and',operator.and_),('xor',operator.xor)):
                    def oracle(a,b,left=left,right=right,fn=fn,mask=mask):
                        values={'a':a[0],'b':b[0],'c':a[-1]}
                        return [fn(values[x] if isinstance(x,str) else x,values[y] if isinstance(y,str) else y)&mask for x,y in zip(left,right)]
                    add(lb+rb+f'%r = {op} {t} {l}, {r}',oracle)
            for same in (False,True):
                values=['a']*n if same else ['a' if j%2==0 else 'b' for j in range(n)]
                body,vector=build('mixed',values)
                for idx in (0,n-1):
                    add(body+sh('r',vector,'poison',[idx]*n),lambda a,b,idx=idx,same=same,n=n:[a[0] if same or idx%2==0 else b[0]]*n)
            for op,fn in (('add',operator.add),('sub',operator.sub),('xor',operator.xor)):
                for idx in (0,n-1):
                    body=f'%v = {op} {t} %av, %bv\n'+sh('r','%v','poison',[idx]*n)
                    add(body,lambda a,b,idx=idx,n=n,fn=fn,mask=mask:[fn(a[idx],b[idx])&mask]*n)
            for zero_first in (False,True):
                for overlap in (False,True):
                    ml=[j if j%2==0 else n for j in range(n)]
                    mr=[n if j%2==0 else n-1-j for j in range(n)]
                    if overlap: mr[0]=1
                    l='zeroinitializer' if zero_first else '%av'; r='%av' if zero_first else 'zeroinitializer'
                    if zero_first: ml=[j+n if j<n else 0 for j in ml]
                    body=sh('x',l,r,ml)+sh('y','%bv','zeroinitializer',mr)+f'%r = or {t} %x, %y'
                    def oracle(a,b,ml=ml,mr=mr,zero_first=zero_first):
                        lc=([0]*len(a)+a) if zero_first else (a+[0]*len(a)); rc=b+[0]*len(b)
                        return [lc[x]|rc[y] for x,y in zip(ml,mr)]
                    add(body,oracle)
            # A non-lane-preserving shuffle whose selected foreign lanes are
            # known zero may become a clear-mask AND.
            for j in (1,n-1):
                body=f'%cleared = insertelement {t} %av, i{bits} 0, i32 {j}\n'
                m=[k if k%2==0 else j for k in range(n)]
                add(body+sh('r','%cleared','poison',m),lambda a,b,m=m,j=j:[0 if k==j else a[k] for k in m])
    return '\n'.join(defs),cases


@pytest.mark.parametrize('options',[("-O2","-disable-cgp"),("-O3","-mcpu=haswell")])
def test_mixed_build_vectors_splats_and_zero_shuffles(run_cli,tmp_path,options):
    ir,cases=builds_module()
    lib=compile_library(run_cli,tmp_path,ir,*options)
    for name,bits,n,oracle in cases:
        ty={8:ctypes.c_uint8,16:ctypes.c_uint16,32:ctypes.c_uint32,64:ctypes.c_uint64}[bits]
        array=ty*n; mask=(1<<bits)-1
        fn=getattr(lib,name); fn.argtypes=[ctypes.c_void_p]*3; fn.restype=None
        for seed in (0,mask):
            aa=[(seed+j*79)&mask for j in range(n)]; bb=[(seed-j*37)&mask for j in range(n)]
            a,b,out=array(*aa),array(*bb),array()
            fn(a,b,out)
            assert list(out)==oracle(aa,bb),(name,aa,bb)
