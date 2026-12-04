import re

import pytest

from test_r1_vectorizer import compile_c


def memory_source():
    funcs = []
    for size in [2, 3, 4, 5, 6, 7, 8, 9, 16]:
        for typ, tag in [("float", "f"), ("unsigned char", "b"), ("int", "i")]:
            body = "".join(f"d[{size}*i+{j}]=a[{size}*i+{size-1-j}]+{j+1};" for j in range(size))
            funcs.append(f"void group_{tag}{size}({typ} *restrict d,const {typ} *restrict a,int n){{for(int i=0;i<n;i++){{{body}}}}}")
            body = "".join(f"d[{size-1}*i+{j}]=a[{size}*i+{j}]+1;" for j in range(size-1))
            funcs.append(f"void gap_{tag}{size}({typ} *restrict d,const {typ} *restrict a,int n){{for(int i=0;i<n;i++){{{body}}}}}")
    for stride in [2, 3, 5, 7, 16, -1, -3]:
        tag = str(stride).replace("-", "neg")
        funcs.append(f"void stride_{tag}(int *restrict d,const int *restrict a,int n){{for(int i=0;i<n;i++)d[{stride}*i]=a[{stride}*i]+1;}}")
    for width in [3, 4, 5, 6, 8, 12, 16]:
        indices = [((j*3+1) % width) for j in range(width)]
        body = "".join(f"d[{j}]=a[{indices[j]}]+b[{j}];" for j in range(width))
        funcs.append(f"void perm_{width}(int *restrict d,const int *restrict a,const int *restrict b){{{body}}}")
        body = "".join(f"d[{j}]=a[{j}]{'+' if j%2 else '-'}b[{j}];" for j in range(width))
        funcs.append(f"void mixed_{width}(float *restrict d,const float *restrict a,const float *restrict b){{{body}}}")
    funcs.append(r"""
void bb(float *restrict d,const float *restrict a){d[0]=a[0]+1;d[1]=a[1]+2;d[2]=a[2]+3;d[3]=a[3]+4;}
void dup(int *restrict d,const int *restrict a){d[0]=a[0]+1;d[1]=a[1]+2;d[2]=a[0]+3;d[3]=a[1]+4;}
void external(int *d,int a,int b,int c,int e){d[0]=a+1;d[1]=b+2;d[2]=c+3;d[3]=e+4;}
void sparse_bb(int *restrict d,const int *restrict a){d[0]=a[0]+1;d[2]=a[2]+1;d[4]=a[4]+1;d[6]=a[6]+1;}
void depend_bb(int *d){d[0]+=d[2];d[1]+=d[3];d[2]+=d[0];d[3]+=d[1];}
void anti_dep(int *d,const int *a){d[0]=a[1];d[1]=a[2];d[2]=a[3];d[3]=a[4];}
int reduce_bb(const int *a){return a[3]+a[0]+a[1]+a[2];}
float fma_bb(const float *a,const float *b){return a[0]*b[0]+a[1]*b[1]+a[2]*b[2]+a[3]*b[3];}
void splat(int *d,const int *a){d[0]=a[0];d[1]=a[0];d[2]=a[0];d[3]=a[0];}
void alias_sets(float *d,const int *a,int n){for(int i=0;i<n;i++)d[i]=a[i];}
void reverse_groups(int *restrict d,const int *restrict a,int n){for(int i=0;i<n;i++){d[-2*i]=a[-2*i]+1;d[-2*i-1]=a[-2*i-1]+2;}}
void global_align(int *d,int n){static int a[1024];for(int i=0;i<n;i++)d[i]=a[i+1];}
void stack_align(int *d,int n){int a[1024];for(int i=0;i<1024;i++)a[i]=i;for(int i=0;i<n;i++)d[i]=a[i];}
struct __attribute__((packed)) packed {char x; int y;};
void packed_load(int *restrict d,const struct packed *restrict a,int n){for(int i=0;i<n;i++)d[i]=a[i].y;}
void packed_store(struct packed *restrict d,const int *restrict a,int n){for(int i=0;i<n;i++)d[i].y=a[i];}
void outer(float *restrict d,const float *restrict a,int n){for(int j=0;j<n;j++){float s=0;for(int i=0;i<8;i++)s+=a[i*n+j];d[j]=s;}}
void outer_variable(float *restrict d,const float *restrict a,int n,int m){for(int j=0;j<n;j++){float s=0;for(int i=0;i<m;i++)s+=a[i*n+j];d[j]=s;}}
void phi_bb(int *restrict d,const int *restrict a,int x){int t0,t1,t2,t3;if(x){t0=a[0];t1=a[1];t2=a[2];t3=a[3];}else{t0=a[4];t1=a[5];t2=a[6];t3=a[7];}d[0]=t0+1;d[1]=t1+1;d[2]=t2+1;d[3]=t3+1;}
""")
    return "\n".join(funcs)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=core2", "-mtune=atom"),
    ("-march=haswell", "-ffast-math"),
    ("-march=skylake-avx512", "--param=vect-partial-vector-usage=1"),
    ("-march=icelake-server", "--param=vect-partial-vector-usage=2", "-ffast-math"),
    ("-march=haswell", "--param=vect-max-layout-candidates=1", "--param=vect_allow_possibly_not_worthwhile_vectorizations=1"),
    ("-march=haswell", "-fno-tree-loop-vectorize", "-fvect-cost-model=dynamic"),
    ("-m32", "-march=haswell", "-ffast-math"),
])
def test_grouped_memory_and_slp_layout(run_cli, tmp_path, flags):
    _, assembly, vect, slp = compile_c(run_cli, tmp_path, memory_source(), flags)
    assert "Basic block will be vectorized" in slp
    assert "bb:" in assembly
    assert "packed_store:" in assembly
    if "-fno-tree-loop-vectorize" not in flags:
        assert "LOOP VECTORIZED" in vect
        assert "Detected interleaving load" in vect


@pytest.mark.parametrize("flags", [
    ("-march=skylake-avx512", "--param=vect-partial-vector-usage=1"),
    ("-march=skylake-avx512", "--param=vect-partial-vector-usage=2", "--param=vect-epilogues-nomask=0"),
    ("-march=icelake-server", "-mprefer-vector-width=512", "--param=vect-partial-vector-usage=2"),
])
def test_masked_partial_vectors(run_cli, tmp_path, flags):
    source = r"""
    void partial(float *restrict d,const float *restrict a,int n){for(int i=0;i<n;i++)d[i]=a[i]+1;}
    void partial_fixed(float *restrict d,const float *restrict a){for(int i=0;i<19;i++)d[i]=a[i]+1;}
    void partial_mix(char *restrict d,const double *restrict a,int n){for(int i=0;i<n;i++)d[i]=a[i];}
    int partial_sum(const int *a,int n){int s=0;for(int i=0;i<n;i++)s+=a[i];return s;}
    void mask_load(int *restrict d,const int *restrict a,const int *restrict b,int n){for(int i=0;i<n;i++)d[i]=b[i]>0?a[i]:7;}
    void mask_store(int *restrict d,const int *restrict a,const int *restrict b,int n){for(int i=0;i<n;i++)if(b[i]>0)d[i]=a[i];}
    void mask_gather(double *restrict d,const double *restrict a,const long *restrict ix,int n){for(int i=0;i<n;i++)d[i]=ix[i]>=0?a[ix[i]]:0;}
    void mask_scatter(double *restrict d,const double *restrict a,const long *restrict ix,int n){for(int i=0;i<n;i++)if(ix[i]>=0)d[ix[i]]=a[i];}
    """
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, source, flags)
    assert "LOOP VECTORIZED" in vect
    assert "partial_fixed:" in assembly
    assert re.search(r"%k[1-7]", assembly)
