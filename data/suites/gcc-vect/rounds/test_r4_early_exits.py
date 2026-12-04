"""Early exits following a count exit, with live IVs and stores to sink."""

import ctypes
import subprocess

import pytest

from test_r1_vectorizer import compile_c


def early_source():
    functions = []
    for typ, tag in [("signed char", "b"), ("short", "h"), ("int", "i"),
                     ("float", "f"), ("double", "d")]:
        for kind in ("before", "after", "two", "reverse", "nostore"):
            for index_type, itag in [("int", "i"), ("unsigned long", "l")]:
                ix = "n-i-1" if kind == "reverse" else "i"
                store = f"d[{ix}]=a[{ix}]+3;"
                if kind == "nostore":
                    store = ""
                checks = f"if(a[{ix}]<0)break;"
                if kind == "two":
                    checks += f"if(b[{ix}]>7)break;"
                if kind == "before":
                    body = f"{checks}{store}i++;if(i>=n)break;"
                elif kind == "after":
                    body = f"{store}{checks}i++;if(i>=n)break;"
                else:
                    # The count exit is not the last exit on the path to the latch.
                    previous = f"({ix})-1" if ix == "i" else f"({ix})+1"
                    body = f"{store}i++;if(i>=n)break;" + checks.replace(f"[{ix}]", f"[{previous}]")
                functions.append(f"{index_type} early_{tag}_{kind}_{itag}({typ} *restrict d,const {typ} *restrict a,const {typ} *restrict b,{index_type} n){{{index_type} i=0;if(n==0)return 0;do{{{body}}}while(1);return i;}}")
    functions.append(r"""
int trap_before_break(int *restrict d,const int *restrict a,int n,int k) {
 int i=0;if(n<=0)return 0;do{d[i]=a[i]/k;if(a[i]<0)break;i++;}while(i<n);return i;
}
int alias_before_break(int *d,const int *a,const int *b,int n) {
 int i=0;for(;i<n;i++){d[i]=a[i]+1;if(b[i]<0)break;}return i;
}
int bounded[1024] __attribute__((aligned(64)));
int uncounted_inverted(int x) {
 int i=0;do {if(i>=1000)break;i++;} while(bounded[i]!=x);return i;
}
void pointer_live(const int *restrict a,int *restrict d,const int *end,const int **out) {
 if(a!=end)do{*d++=*a+3;if(++a==end)break;}while(*a>=0);*out=a;
}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512", "--param=vect-partial-vector-usage=2"),
    ("-march=icelake-server", "--param=vect-partial-vector-usage=0"),
])
def test_inverted_count_exits(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, early_source(),
                                    (*flags, "-g", "-fno-tree-loop-distribute-patterns"))
    assert "early_i_two_l:" in assembly
    assert "alternate exit has been chosen as main exit." in vect
    assert "loop contains multiple exits, analyzing statement dependencies." in vect
    assert "cannot vectorize as operation may trap." in vect
    if "-march=x86-64" in flags:
        assert "vectorized 0 loops in function" in vect
        assert "unsupported SLP instances" in vect
    else:
        assert "LOOP VECTORIZED" in vect


def test_early_store_results(run_cli, tmp_path):
    _, _, vect, _ = compile_c(run_cli, tmp_path, early_source(),
                              ("-march=x86-64", "-fPIC"))
    assert "alternate exit has been chosen as main exit." in vect
    library = tmp_path / "early.so"
    linked = subprocess.run(["/usr/bin/gcc", "-shared", "-fPIC",
                             str(tmp_path / "output.s"), "-o", str(library)],
                            capture_output=True, text=True, timeout=30)
    assert linked.returncode == 0, linked.stderr
    lib = ctypes.CDLL(str(library))
    scalar = ctypes.c_int
    array = scalar * 128
    for kind in ("before", "after", "two", "nostore"):
        fn = getattr(lib, f"early_i_{kind}_i")
        fn.argtypes = [ctypes.POINTER(scalar)]*3 + [scalar]
        fn.restype = scalar
        for n in (0, 1, 3, 4, 7, 16, 31, 65):
            for stop in (0, 2, 8, 30, 70):
                av = [j+1 for j in range(128)]
                av[stop] = -1
                bv = [0]*128
                bv[stop//2] = 9
                result = array(*([123456]*128))
                ret = fn(result, array(*av), array(*bv), n)
                expected = [123456]*128
                i = 0
                if n:
                    while True:
                        if kind == "before":
                            if av[i] < 0:
                                break
                            expected[i] = av[i]+3
                            i += 1
                            if i >= n:
                                break
                        elif kind == "after":
                            expected[i] = av[i]+3
                            if av[i] < 0:
                                break
                            i += 1
                            if i >= n:
                                break
                        else:
                            if kind != "nostore":
                                expected[i] = av[i]+3
                            i += 1
                            if i >= n or av[i-1] < 0 or (kind == "two" and bv[i-1] > 7):
                                break
                assert ret == i, (kind, n, stop)
                assert list(result) == expected, (kind, n, stop)
