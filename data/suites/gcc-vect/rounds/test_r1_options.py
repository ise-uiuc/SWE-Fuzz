import pytest

from test_r1_vectorizer import KERNELS, compile_c
from test_r1_advanced import ADVANCED


@pytest.mark.parametrize("flags", [
    ("-O1", "-ftree-vectorize", "-march=haswell"),
    ("-Os", "-ftree-vectorize", "-march=haswell"),
    ("-Oz", "-ftree-vectorize", "-march=skylake-avx512"),
    ("-O2", "-march=haswell", "-fvect-cost-model=cheap"),
    ("-march=haswell", "-fno-if-conversion", "-fno-if-conversion2"),
    ("-march=haswell", "-fno-tree-forwprop", "-fno-tree-reassoc"),
    ("-march=haswell", "-fno-tree-ccp", "-fno-tree-dce", "-fno-tree-dominator-opts"),
    ("-march=haswell", "-fexceptions", "-fnon-call-exceptions"),
    ("-march=haswell", "-frounding-math", "-fsignaling-nans", "-ffp-contract=off"),
    ("-march=haswell", "-ffast-math", "-fvect-cost-model=dynamic", "--param=min-vect-loop-bound=4"),
    ("-march=skylake-avx512", "-ffast-math", "-fvect-cost-model=dynamic", "--param=vect-max-peeling-for-alignment=64", "--param=ix86-vect-compare-costs=0"),
    ("-m32", "-march=i686", "-msse2", "-ffast-math"),
    ("-march=haswell", "-ffast-math", "--param=ix86-vect-unroll-limit=1", "-fno-peel-loops"),
    ("-march=haswell", "-fno-strict-aliasing", "--param=vect-max-version-for-alias-checks=1"),
])
def test_vectorizer_pass_and_cost_settings(run_cli, tmp_path, flags):
    result, assembly, vect, _ = compile_c(run_cli, tmp_path, KERNELS + ADVANCED, ("-fopenmp-simd", *flags))
    assert "vectorized" in result.stderr
    assert ";; Function alias_add" in vect
    assert ";; Function peel_shift" in vect
    assert "add:" in assembly
    assert "private_array:" in assembly
