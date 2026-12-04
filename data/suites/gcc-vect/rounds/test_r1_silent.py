import re

import pytest

from test_r1_vectorizer import KERNELS
from test_r1_patterns import pattern_source, FLOW
from test_r1_memory_slp import memory_source
from test_r1_reductions import reductions_source
from test_r1_simd import CLONES, PRAGMAS


@pytest.mark.parametrize("source,symbol", [
    (KERNELS, "add"),
    (pattern_source(), "bswap32"),
    (memory_source(), "bb"),
    (reductions_source().replace("unsigned short s=100000", "unsigned short s=65535").replace("unsigned short s=-100000", "unsigned short s=0"), "i_sum"),
    (FLOW, "find"),
    (CLONES + PRAGMAS, "use_scalar"),
], ids=["kernels", "patterns", "memory", "reductions", "flow", "omp"])
@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=icelake-server", "--param=vect-partial-vector-usage=2", "-mprefer-vector-width=512"),
])
def test_vectorizer_without_diagnostics(run_cli, tmp_path, source, symbol, flags):
    src = tmp_path / "silent.c"
    asm = tmp_path / "silent.s"
    src.write_text(source)
    result = run_cli("-quiet", "-O3", "-std=gnu11", "-ftree-vectorize", "-fvect-cost-model=unlimited", "-ffast-math", "-fopenmp-simd", *flags, src, "-o", asm, cwd=tmp_path, timeout=90, env={"LC_ALL": "C"})
    assert result.exit_code == 0, result.stderr
    assert result.stdout == ""
    assert result.stderr == ""
    text = asm.read_text()
    assert re.search(r"^" + symbol + r":$", text, re.M)
    assert re.search(r"%[xyz]mm\d+", text)
