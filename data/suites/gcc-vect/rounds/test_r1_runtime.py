import ctypes
import subprocess

import pytest

from test_r1_vectorizer import compile_c


SOURCE = r"""
void plus(unsigned *d,const unsigned *a,const unsigned *b,int n){for(int i=0;i<n;i++)d[i]=a[i]+3*b[i];}
void sat(unsigned char *restrict d,const unsigned char *restrict a,const unsigned char *restrict b,int n){for(int i=0;i<n;i++){unsigned t=(unsigned)a[i]+b[i];d[i]=t>255?255:t;}}
void reverse(int *restrict d,const int *restrict a,int n){for(int i=0;i<n;i++)d[i]=a[n-1-i]*3;}
void groups(int *restrict d,const int *restrict a,int n){for(int i=0;i<n;i++){d[3*i]=a[3*i+2]+1;d[3*i+1]=a[3*i]+2;d[3*i+2]=a[3*i+1]+3;}}
int sum(const int *a,int n){int s=19;for(int i=0;i<n;i++)s+=a[i];return s;}
int dot(const short *a,const short *b,int n){int s=0;for(int i=0;i<n;i++)s+=(int)a[i]*b[i];return s;}
int find(const int *a,int n,int x){int i;for(i=0;i<n;i++)if(a[i]==x)break;return i;}
int last(const int *a,int n){int v=-7;for(int i=0;i<n;i++)if(a[i]>0)v=a[i];return v;}
int scan(int *restrict d,const int *restrict a,int n){int s=0;
#pragma omp simd reduction(inscan,+:s)
for(int i=0;i<n;i++){s+=a[i];
#pragma omp scan inclusive(s)
d[i]=s;}return s;}
"""


def ptr(array, offset=0):
    return ctypes.cast(ctypes.byref(array, offset * ctypes.sizeof(array._type_)), ctypes.POINTER(array._type_))


@pytest.mark.parametrize("flags", [
    ("-O2", "-march=x86-64", "-fvect-cost-model=dynamic"),
    ("-march=x86-64",),
    ("-march=core2", "-ffast-math"),
    ("-march=x86-64", "-fno-tree-slp-vectorize"),
])
def test_compiled_vectorized_results(run_cli, tmp_path, flags):
    _, _, vect, _ = compile_c(run_cli, tmp_path, SOURCE, ("-fPIC", "-fopenmp-simd", *flags))
    assert "LOOP VECTORIZED" in vect
    library = tmp_path / "kernels.so"
    linked = subprocess.run(["/usr/bin/gcc", "-shared", str(tmp_path / "output.s"), "-o", str(library)], capture_output=True, text=True, timeout=30)
    assert linked.returncode == 0, linked.stderr
    assert linked.stderr == ""
    lib = ctypes.CDLL(str(library))
    ui, integer, byte, short = ctypes.c_uint, ctypes.c_int, ctypes.c_ubyte, ctypes.c_short
    for name, types, result in [
        ("plus", [ctypes.POINTER(ui)]*3+[integer], None),
        ("sat", [ctypes.POINTER(byte)]*3+[integer], None),
        ("reverse", [ctypes.POINTER(integer)]*2+[integer], None),
        ("groups", [ctypes.POINTER(integer)]*2+[integer], None),
        ("sum", [ctypes.POINTER(integer),integer], integer),
        ("dot", [ctypes.POINTER(short)]*2+[integer], integer),
        ("find", [ctypes.POINTER(integer),integer,integer], integer),
        ("last", [ctypes.POINTER(integer),integer], integer),
        ("scan", [ctypes.POINTER(integer)]*2+[integer], integer),
    ]:
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = types, result
    for n in [0,1,2,3,4,5,7,8,15,16,17,31,32,33,63,64,65]:
        for offset in range(4):
            values = [((i*17)%101)-50 for i in range(256)]
            a = (integer*256)(*values)
            data = values[offset:offset+n]
            assert lib.sum(ptr(a,offset),n) == 19+sum(data)
            assert lib.last(ptr(a,offset),n) == next((x for x in reversed(data) if x>0),-7)
            for target in [-100, 0, 17, 50]:
                assert lib.find(ptr(a,offset),n,target) == next((i for i,x in enumerate(data) if x==target),n)
            d = (integer*256)(*([-12345]*256))
            lib.reverse(ptr(d,offset),ptr(a,offset),n)
            assert list(d) == [-12345]*offset+[3*x for x in reversed(data)]+[-12345]*(256-offset-n)
            lib.groups(ptr(d),ptr(a,offset),n)
            expected = [x for i in range(n) for x in (values[offset+3*i+2]+1,values[offset+3*i]+2,values[offset+3*i+1]+3)]
            assert list(d)[:3*n] == expected
            lib.scan(ptr(d,offset),ptr(a,offset),n)
            running,total=[],0
            for x in data:
                total+=x
                running.append(total)
            assert list(d)[offset:offset+n] == running
            assert lib.scan(ptr(d,offset),ptr(a,offset),n) == total
            aa = (short*256)(*values)
            bb = (short*256)(*[i%13-6 for i in range(256)])
            assert lib.dot(ptr(aa,offset),ptr(bb,offset),n) == sum(values[offset+i]*( (offset+i)%13-6) for i in range(n))
            ba = (byte*256)(*[i*13%256 for i in range(256)])
            bc = (byte*256)(*[i*29%256 for i in range(256)])
            bd = (byte*256)(*([83]*256))
            lib.sat(ptr(bd,offset),ptr(ba,offset),ptr(bc,offset),n)
            assert list(bd) == [83]*offset+[min(255,ba[offset+i]+bc[offset+i]) for i in range(n)]+[83]*(256-offset-n)
    # Legal overlapping pointers require the scalar version or a safe vector order.
    for dst_offset,src_offset in [(0,0),(1,0),(0,1),(8,0),(0,8),(64,0)]:
        expected=[i*5+1 for i in range(256)]
        a=(ui*256)(*expected)
        b=(ui*256)(*[i*7 for i in range(256)])
        for i in range(65):
            expected[dst_offset+i]=(expected[src_offset+i]+3*b[i])&0xffffffff
        lib.plus(ptr(a,dst_offset),ptr(a,src_offset),ptr(b),65)
        assert list(a) == expected
