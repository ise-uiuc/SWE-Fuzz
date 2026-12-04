"""OpenMP scan combiners with nontrivial initialization and field layouts."""

import pytest

from test_r1_vectorizer import compile_c


def custom_scan_source():
    functions = []
    combiners = [
        ("add", "omp_out+=omp_in", "0"),
        ("sub", "omp_out-=omp_in", "0"),
        ("masked", "omp_out=(omp_out+omp_in)&255", "0"),
        ("xor_not", "omp_out^=~omp_in", "0"),
        ("choose", "omp_out=omp_in?omp_in:omp_out", "0"),
        ("param", "omp_out+=omp_in", "omp_orig"),
        ("mul", "omp_out*=omp_in", "1"),
    ]
    for name, combiner, initial in combiners:
        functions.append(f"#pragma omp declare reduction ({name}:int:{combiner}) initializer(omp_priv={initial})")
        for kind in ("inclusive", "exclusive"):
            step = "s+=a[i];"
            body = f"{step}\n#pragma omp scan inclusive(s)\nd[i]=s;" if kind == "inclusive" else f"d[i]=s;\n#pragma omp scan exclusive(s)\n{step}"
            functions.append(f"int custom_{name}_{kind}(int *restrict d,const int *a,int n,int init){{int s=init;\n#pragma omp simd reduction(inscan,{name}:s)\nfor(int i=0;i<n;i++){{{body}}}return s;}}")
    for width in (2, 3, 4, 8):
        typ = f"aggregate{width}"
        fields = ''.join(f"int f{j};" for j in range(width))
        combine = ','.join(f"omp_out.f{j}+=omp_in.f{j}" for j in range(width))
        initial = ','.join(str(j) for j in range(width))
        functions.append(f"typedef struct {{{fields}}} {typ};\n#pragma omp declare reduction (agg{width}:{typ}:{combine}) initializer(omp_priv=({typ}){{{initial}}})")
        for kind in ("inclusive", "exclusive"):
            step = ''.join(f"s.f{j}+=a[i].f{j};" for j in range(width))
            body = f"{step}\n#pragma omp scan inclusive(s)\nd[i]=s;" if kind == "inclusive" else f"d[i]=s;\n#pragma omp scan exclusive(s)\n{step}"
            functions.append(f"{typ} aggregate_{width}_{kind}({typ} *restrict d,const {typ} *a,int n){{{typ} s={{{initial}}};\n#pragma omp simd reduction(inscan,agg{width}:s)\nfor(int i=0;i<n;i++){{{body}}}return s;}}")
    return '\n'.join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
    ("-march=haswell", "-fno-tree-forwprop", "-fno-tree-fre", "-fno-tree-dse"),
])
def test_custom_scan_combiner_analysis(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, custom_scan_source(),
                                    (*flags, "-fopenmp-simd", "-g"))
    assert "custom_sub_exclusive:" in assembly
    assert "aggregate_8_inclusive:" in assembly
    assert "unsupported OpenMP scan combiner pattern." in vect
    assert "transform scan store." in vect
