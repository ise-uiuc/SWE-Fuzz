"""Constant-base powers can use declared vector exp clones."""

import re

import pytest

from test_r1_vectorizer import compile_c


def power_source():
    functions = []
    for typ, suffix, tag in [("float", "f", "f"), ("double", "", "d"),
                              ("long double", "l", "l")]:
        functions.append(f"#pragma omp declare simd notinbranch\nextern {typ} __builtin_exp{suffix}({typ}) __attribute__((const));")
        for base, name in [("2.0", "two"), ("4.0", "four"), ("0.5", "half"),
                           ("3.0", "three"), ("-2.0", "negative")]:
            literal = base + (suffix.upper() if suffix else "")
            functions.append(f"void power_{tag}_{name}({typ} *restrict d,const {typ} *restrict a,int n){{for(int i=0;i<n;i++)d[i]=__builtin_pow{suffix}({literal},a[i]);}}")
        for exponent, name in [("2.0", "square"), ("0.5", "sqrt"), ("3.0", "cube")]:
            literal = exponent + (suffix.upper() if suffix else "")
            functions.append(f"void exponent_{tag}_{name}({typ} *restrict d,const {typ} *restrict a,int n){{for(int i=0;i<n;i++)d[i]=__builtin_pow{suffix}(a[i],{literal});}}")
    return '\n'.join(functions)


@pytest.mark.parametrize("target", ["x86-64", "haswell", "icelake-server"])
def test_constant_base_pow_vector_exp(run_cli, tmp_path, target):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, power_source(),
        ("-march="+target, "-ffast-math", "-fopenmp-simd"))
    assert "power_d_two:" in assembly
    assert "LOOP VECTORIZED" in vect
    assert re.search(r"call\s+_ZGV\w+_exp(?:f)?\b", assembly)
