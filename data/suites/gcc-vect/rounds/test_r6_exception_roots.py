"""SLP can pack scalar values whose definitions have exception edges."""

import pytest

from test_r1_vectorizer import compile_c


def exception_source():
    functions = ["extern void release_guard(int *);"]
    for typ, tag in [("int", "i"), ("float", "f"), ("double", "d")]:
        functions.append(f"extern {typ} scalar_{tag}(int) __attribute__((const));")
        for width in (2, 4, 8):
            for variant in ("plain", "guard", "branch", "loop"):
                guard = "int g __attribute__((cleanup(release_guard)))=7;" if variant != "plain" else ""
                calls = "".join(f"{typ} v{j}=scalar_{tag}(x+{j});" for j in range(width))
                stores = "".join(f"d[{j}]=a[{j}]+v{j};" for j in range(width))
                if variant == "branch":
                    stores = f"if(x>0){{{stores}}}else{{" + "".join(f"d[{j}]=a[{j}]-v{j};" for j in range(width)) + "}"
                if variant == "loop":
                    stores = "for(int i=0;i<n;i++){" + stores.replace("[", f"[{width}*i+") + "}"
                functions.append(f"void bb_throw_{tag}_{width}_{variant}({typ} *restrict d,const {typ} *restrict a,int x,int n){{{guard}{calls}{stores}}}")
    functions.append(r"""
extern int variable_args(int,...) __attribute__((const));
void calls_with_different_arity(int *restrict d,int x) {
 d[0]=variable_args(x);d[1]=variable_args(x,1);
 d[2]=variable_args(x,1,2);d[3]=variable_args(x,1,2,3);
}
void region_loops(int *restrict d,const int *restrict a,int n,int m) {
 for(int i=0;i<n;i++) {
  d[4*i]=a[4*i]+1;d[4*i+1]=a[4*i+1]+2;
  d[4*i+2]=a[4*i+2]+3;d[4*i+3]=a[4*i+3]+4;
#pragma GCC novector
  for(int j=0;j<m;j++)d[8*j+i]+=a[8*j+i];
  d[4*i]+=1;d[4*i+1]+=2;d[4*i+2]+=3;d[4*i+3]+=4;
 }
}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64", "-fexceptions"),
    ("-march=haswell", "-fexceptions", "-fnon-call-exceptions"),
    ("-march=icelake-server", "-fexceptions", "-mprefer-vector-width=512"),
])
def test_slp_after_throwing_definitions(run_cli, tmp_path, flags):
    _, assembly, _, slp = compile_c(
        run_cli, tmp_path, exception_source(),
        (*flags, "-fno-tree-loop-vectorize"))
    assert "bb_throw_i_8_guard:" in assembly
    assert "release_guard" in assembly
    assert "Basic block will be vectorized" in slp
    assert ";; Function calls_with_different_arity " in slp
