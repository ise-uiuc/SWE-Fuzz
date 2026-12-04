"""Vectorization with SSE1, MMX, x87 and 32-bit pointer arithmetic."""

import pytest

from test_r1_vectorizer import KERNELS, compile_c
from test_r1_memory_slp import memory_source
from test_r1_reductions import reductions_source


@pytest.mark.parametrize("flags", [
    ("-march=pentium3", "-msse", "-mno-sse2", "-mfpmath=sse"),
    ("-march=athlon", "-m3dnow", "-mfpmath=387"),
    ("-march=atom", "-mno-sse2", "-mfpmath=sse"),
    ("-march=pentium-m", "-mno-sse", "-mno-sse2", "-mmmx"),
    ("-march=haswell", "-mno-mmx", "-fvect-cost-model=cheap"),
])
def test_legacy_vector_modes(run_cli, tmp_path, flags):
    _, assembly, vect, slp = compile_c(
        run_cli, tmp_path, KERNELS + memory_source() + reductions_source(),
        ("-m32", *flags, "-ffast-math", "-fno-tree-loop-distribute-patterns"))
    assert "LOOP VECTORIZED" in vect
    assert "group_i16:" in assembly
    assert "f_chain8:" in assembly
    assert "Basic block will be vectorized" in slp
    assert "not vectorized:" in vect
