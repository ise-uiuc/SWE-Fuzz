"""Compile loops with alignment offsets and ordered, overlapping references."""

import pytest

from test_r1_vectorizer import compile_c


def alignment_source():
    functions = []
    for typ, tag, size in [("short", "h", 2), ("int", "i", 4), ("double", "d", 8)]:
        for offset in (0, size, 3*size):
            for reverse in (False, True):
                for bound in ("n", "101"):
                    for assumption in ("both", "load", "none"):
                        name = f"align_{tag}_{offset}_{int(reverse)}_{bound}_{assumption}"
                        assumptions = ""
                        if assumption in ("both", "load"):
                            assumptions += f"a=__builtin_assume_aligned(a,64,{offset});"
                        if assumption == "both":
                            assumptions += f"d=__builtin_assume_aligned(d,64,{offset});"
                        index = "-i" if reverse else "i"
                        functions.append(f"void {name}({typ} *restrict d,const {typ} *restrict a,int n){{{assumptions}for(int i=0;i<{bound};i++)d[{index}]=a[{index}]+a[{index}+4]+a[{index}+8];}}")
    for distance in (1, 2, 3, 4, 7, 8, 16):
        for width in (2, 3, 4):
            for reverse in (False, True):
                sign = "-" if reverse else ""
                body = ''.join(f"a[{sign}{width}*i+{j}]=a[{sign}{width}*i+{j+distance}]+b[{width}*i+{j}];" for j in range(width))
                functions.append(f"void dependence_{distance}_{width}_{int(reverse)}(int *a,const int *restrict b,int n){{for(int i=0;i<n;i++){{{body}}}}}")
    functions.append(r"""
void alias_many(int *d,const int *a,const int *b,const int *c,int n){for(int i=0;i<n;i++){d[4*i]=a[4*i]+b[4*i]+c[4*i];d[4*i+1]=a[4*i+1]+b[4*i+1]+c[4*i+1];d[4*i+2]=a[4*i+2]+b[4*i+2]+c[4*i+2];d[4*i+3]=a[4*i+3]+b[4*i+3]+c[4*i+3];}}
void step_three(int *a,int n,int step){for(int i=0;i<n;i++){a[i*step]=a[i*step+8]+1;a[i*step+1]=a[i*step+9]+2;a[i*step+2]=a[i*step+10]+3;}}
void step_negative(int *a,int n,int step){for(int i=0;i<n;i++){a[-i*step]=a[-i*step-3]+1;a[-i*step-1]=a[-i*step-4]+2;}}
int globally_bounded[1024] __attribute__((aligned(64)));
int global_exit(int x){int i;for(i=0;i<997;i++)if(globally_bounded[i]==x)break;return i;}
int global_two_exits(int x,int y){int i;for(i=0;i<997;i++)if(globally_bounded[i]==x||globally_bounded[i+1]==y)break;return i;}
int global_reverse(int x){int i;for(i=997;i>0;i--)if(globally_bounded[i]==x)break;return i;}
int global_sum(int x){int s=0;for(int i=0;i<997;i++){if(globally_bounded[i]==x)break;s+=globally_bounded[i];}return s;}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-m32", "-march=core2", "-mtune=pentium4"),
    ("-march=core2", "-mtune=atom", "-fvect-cost-model=dynamic"),
    ("-march=haswell", "-mtune=bdver1", "-fvect-cost-model=dynamic", "--param=vect-max-peeling-for-alignment=1"),
    ("-march=icelake-server", "-mprefer-vector-width=512", "--param=vect-partial-vector-usage=2"),
])
def test_alignment_and_ordered_references(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, alignment_source(),
                                  (*flags, "-g", "-fno-unroll-loops", "--param=max-completely-peel-times=0"))
    assert "LOOP VECTORIZED" in vect
    assert "misalign = 4 bytes" in vect
    assert "versioning for alias required" in vect
    assert "global_two_exits:" in assembly
    assert ".debug_info" in assembly
    if "-mtune=atom" in flags:
        assert "Peeling for alignment will be applied." in vect
    if "--param=vect-max-peeling-for-alignment=1" in flags:
        assert "Disable peeling, max peels reached:" in vect
