"""Exercise grouped IV construction and IVs nested in an outer vector loop."""

import pytest

from test_r1_vectorizer import compile_c


def induction_source():
    functions = []
    for typ, tag in [("unsigned", "u"), ("unsigned long", "l"),
                     ("float", "f"), ("double", "d")]:
        for width in (3, 4, 8, 16, 32):
            for variant in ("same", "different", "runtime", "repeat"):
                initial = []
                body = []
                for j in range(width):
                    initial.append(f"x{j}=start+{j % 4 if variant == 'repeat' else j}")
                    step = "step" if variant == "runtime" else str(j+1 if variant == "different" else 4)
                    body.append(f"d[{width}*i+{j}]=x{j};x{j}+={step};")
                functions.append(f"void iv_{tag}_{width}_{variant}({typ} *d,int n,{typ} start,{typ} step){{{typ} {','.join(initial)};for(int i=0;i<n;i++){{" + ''.join(body) + "}}")
    for typ, tag in [("int", "i"), ("float", "f"), ("double", "d")]:
        for nonlinear in (False, True):
            update = "x*=3" if nonlinear else "x+=step"
            functions.append(f"void outer_{tag}_{int(nonlinear)}({typ} *restrict d,const {typ} *restrict a,int n,int m,{typ} start,{typ} step){{for(int i=0;i<n;i++){{{typ} x=start+i;for(int j=0;j<m;j++){{d[j*1024+i]=a[j*1024+i]+x;{update};}}}}}}")
        functions.append(f"void outer_live_{tag}({typ} *restrict d,const {typ} *restrict a,int n,int m,{typ} start){{for(int i=0;i<n;i++){{{typ} x=start+i;for(int j=0;j<m;j++){{d[j*1024+i]=a[j*1024+i]+x;x+=2;}}d[1048576+i]=x;}}}}")
    for typ, tag in [("unsigned", "u"), ("int", "i"), ("unsigned long", "l"),
                     ("signed char", "b"), ("unsigned _BitInt(15)", "p")]:
        for name, update in [("mul", "x*=3"), ("shl", "x<<=1"),
                             ("shr", "x>>=2"), ("neg", "x=-x")]:
            functions.append(f"void nonlinear_{tag}_{name}({typ} *d,const unsigned char *restrict a,int n,{typ} x){{for(int i=0;i<n;i++){{d[i]=x+a[i];{update};}}}}")
            functions.append(f"void nonlinear_group_{tag}_{name}({typ} *d,int n,{typ} x,{typ} y){{for(int i=0;i<n;i++){{d[2*i]=x;d[2*i+1]=y;{update};{update.replace('x','y')};}}}}")
    functions.append("void bit_iv(unsigned _BitInt(15) *d,int n,unsigned _BitInt(15) x){for(int i=0;i<n;i++,x+=3)d[i]=x;}")
    functions += [f.replace("i<n", "i<97").replace("void nonlinear_", "void fixed_nonlinear_")
                  for f in list(functions) if f.startswith("void nonlinear_")]
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
    ("-march=haswell", "--param=vect-induction-float=0"),
    ("-march=haswell", "--param=ix86-vect-unroll-limit=8", "-fvect-cost-model=dynamic"),
])
def test_grouped_and_nested_inductions(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, induction_source(),
        (*flags, "-ffast-math", "-fwrapv", "-fno-loop-interchange",
         "-fno-tree-loop-distribute-patterns", "-fno-unroll-loops",
         "--param=max-completely-peel-times=0"))
    assert "iv_u_16_repeat:" in assembly
    assert "transform induction phi." in vect
    assert "Peeling for epilogue is not supported for this nonlinear induction" in vect
    if "--param=vect-induction-float=0" in flags:
        assert "floating point induction vectorization disabled" in vect
    else:
        assert "LOOP VECTORIZED" in vect
