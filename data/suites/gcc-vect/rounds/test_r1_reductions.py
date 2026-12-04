import pytest

from test_r1_vectorizer import compile_c


def reductions_source():
    funcs = []
    for typ, tag in [("int", "i"), ("unsigned short", "h"), ("long long", "l"), ("float", "f"), ("double", "d")]:
        for op, init, name in [("+", "13", "sum"), ("*", "1", "product"), ("min", "100000", "min"), ("max", "-100000", "max")]:
            expr = f"s {op} a[i]" if op in ("+", "*") else f"s {'<' if op=='min' else '>'} a[i]?s:a[i]"
            funcs.append(f"{typ} {tag}_{name}(const {typ} *a,int n){{{typ} s={init};for(int i=0;i<n;i++)s={expr};return s;}}")
        for width in [2, 3, 4, 5, 8]:
            decl = ",".join(f"s{j}={j+1}" for j in range(width))
            body = "".join(f"s{j}+=a[{width}*i+{j}];" for j in range(width))
            stores = "".join(f"d[{j}]=s{j};" for j in range(width))
            funcs.append(f"void {tag}_group{width}({typ} *d,const {typ} *a,int n){{{typ} {decl};for(int i=0;i<n;i++){{{body}}}{stores}}}")
            body = "".join(f"s+=a[{width}*i+{j}];" for j in range(width))
            funcs.append(f"{typ} {tag}_chain{width}(const {typ} *a,int n){{{typ} s=0;for(int i=0;i<n;i++){{{body}}}return s;}}")
    funcs.append(r"""
int cond_sum(const int *a,int n){int s=7;for(int i=0;i<n;i++)if(a[i]>0)s+=a[i];return s;}
int cond_const(const int *a,int n){int s=7;for(int i=0;i<n;i++)if(a[i]>0)s=42;return s;}
int cond_invariant(const int *a,int n,int x){int s=7;for(int i=0;i<n;i++)if(a[i]>0)s=x;return s;}
int cond_index(const int *a,int n){int s=-1;for(int i=0;i<n;i++)if(a[i]>0)s=i;return s;}
int cond_value(const int *a,int n){int s=7;for(int i=0;i<n;i++)if(a[i]>0)s=a[i];return s;}
int cond_opposite(const int *a,int n){int s=7;for(int i=0;i<n;i++)s=a[i]>0?s:a[i];return s;}
int nested_sum(const int *a,int n,int m){int s=0;for(int i=0;i<n;i++)for(int j=0;j<m;j++)s+=a[j*n+i];return s;}
int nested_min(const int *a,int n,int m){int s=2147483647;for(int i=0;i<n;i++)for(int j=0;j<m;j++)s=s<a[j*n+i]?s:a[j*n+i];return s;}
void nested_cycle(int *restrict d,const int *restrict a,int n,int m){for(int i=0;i<n;i++){int s=10;for(int j=0;j<m;j++)s+=a[j*n+i];d[i]=s;}}
void nested_bool(_Bool *restrict d,const unsigned char *restrict a,int n,int m){for(int i=0;i<n;i++){_Bool s=0;for(int j=0;j<m;j++)s|=a[j*n+i]!=0;d[i]=s;}}
int dot_chain(const short *a,const short *b,int n){int s=0;for(int i=0;i<n;i++){s+=a[2*i]*b[2*i];s+=a[2*i+1]*b[2*i+1];}return s;}
int sad_chain(const unsigned char *a,const unsigned char *b,int n){int s=0;for(int i=0;i<n;i++){s+=__builtin_abs(a[2*i]-b[2*i]);s+=__builtin_abs(a[2*i+1]-b[2*i+1]);}return s;}
void multi_dot(int *d,const short *a,const short *b,int n){int s=0,t=0;for(int i=0;i<n;i++){s+=a[2*i]*b[2*i];t+=a[2*i+1]*b[2*i+1];}d[0]=s;d[1]=t;}
_Bool all(const int *a,int n){_Bool s=1;for(int i=0;i<n;i++)s&=a[i]!=0;return s;}
_Bool any(const int *a,int n){_Bool s=0;for(int i=0;i<n;i++)s|=a[i]!=0;return s;}
unsigned bits(const unsigned *a,int n){unsigned s=~0u,t=0,u=0;for(int i=0;i<n;i++){s&=a[i];t|=a[i];u^=a[i];}return s^t^u;}
""")
    return "\n".join(funcs)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell", "-ffast-math"),
    ("-march=haswell", "-ffast-math", "-fno-tree-slp-vectorize"),
    ("-march=skylake-avx512", "-ffast-math", "--param=vect-partial-vector-usage=2"),
    ("-march=icelake-server", "-ffast-math", "--param=ix86-vect-unroll-limit=8"),
    ("-march=haswell", "-fvect-cost-model=dynamic", "--param=vect-inner-loop-cost-factor=1"),
])
def test_reduction_forms(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, reductions_source(), flags)
    assert "LOOP VECTORIZED" in vect
    assert "Detected reduction" in vect
    assert "nested_cycle:" in assembly
    assert "cond_value:" in assembly


@pytest.mark.parametrize("source,flags,message", [
    ("void f(int *d,const volatile int *a,int n){for(int i=0;i<n;i++)d[i]=a[i];}", (), "not vectorized: volatile type"),
    ("void f(long double *d,const long double *a,int n){for(int i=0;i<n;i++)d[i]=a[i]+1;}", (), "not vectorized: no vectype for stmt"),
    ("void f(__int128 *d,const __int128 *a,int n){for(int i=0;i<n;i++)d[i]=a[i]*3;}", (), "not vectorized: no vectype for stmt"),
    ("void f(int *d,int n){int *a=(int*)4096;for(int i=0;i<n;i++)d[i]=a[i];}", (), "not vectorized: base addr of dr is a constant"),
    ("void f(int *d,const int *a,int n){for(int i=0;i<n;i++)d[i]=a[i]+1;}", ("-mno-sse", "-mno-sse2"), "LOOP VECTORIZED"),
    ("void f(int *restrict d,const int *restrict a){for(int i=0;i<8;i++)d[i]=a[i]+1;}", ("-fno-unroll-loops", "-fno-peel-loops", "-fvect-cost-model=dynamic", "--param=min-vect-loop-bound=128"), "iteration count smaller than user specified loop bound"),
    ("void f(int *d,const int *a,int n){\n#pragma omp simd if(0)\nfor(int i=0;i<n;i++)d[i]=a[i]+1;}", ("-fopenmp-simd",), "vectorized 0 loops in function"),
    ("void f(int *d,const int *a,int n){for(int i=1;i<n;i++)d[i]=d[i-1]+a[i];}", (), "possible dependence between data-refs"),
])
def test_analysis_diagnostics(run_cli, tmp_path, source, flags, message):
    result, assembly, vect, _ = compile_c(run_cli, tmp_path, source, flags)
    assert "f:" in assembly
    assert message in vect, result.stderr
