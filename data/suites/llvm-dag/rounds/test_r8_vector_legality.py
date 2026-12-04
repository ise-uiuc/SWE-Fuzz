"""Compile memory and narrowing DAGs with AVX512's legal mask/vector types."""
import re

import pytest

from test_r3_truncation_shapes import truncation_module
from test_r5_average_operands import module as average_module
from test_r7_masked_extensions import module as masked_module
from test_r5_subvector_casts import module as subvector_module


@pytest.mark.parametrize("factory", [truncation_module, average_module,
                                     masked_module, subvector_module])
@pytest.mark.parametrize("features", [
    "+avx512f,+avx512bw,+avx512vl,+avx512dq",
    "+avx512f,-avx512bw,-avx512vl,-avx512dq",
])
def test_legal_masks_memory_and_narrowing(run_cli, tmp_path, factory, features):
    ir, cases = factory()
    source = tmp_path / "vectors.ll"
    source.write_text(ir)
    result = run_cli("-mtriple=x86_64-unknown-linux-gnu", "-mcpu=x86-64",
                     "-mattr=" + features, "-O3", "-disable-cgp",
                     "-fast-isel=false", "-verify-machineinstrs",
                     str(source), "-o", "-", timeout=90)
    assert result.exit_code == 0, result.stderr
    names = [case[0] for case in cases]
    labels = re.findall(r"^([A-Za-z_][A-Za-z_0-9]*):", result.stdout, re.M)
    assert labels == names
    for name in names:
        body = result.stdout.split(name + ":", 1)[1].split(".Lfunc_end", 1)[0]
        returns = re.findall(r"^\s*(retq)\s*$", body, re.M)
        assert set(returns) == {"retq"}, name
    # Every module reads/stores vectors; enabling AVX512 keeps these in the
    # vector register file even when byte and word operations need expansion.
    assert re.search(r"%[xyz]mm\d+\b", result.stdout) is not None
    if factory is average_module:
        assert "vpavgb" in result.stdout
        assert "vpavgw" in result.stdout
    if factory is masked_module and "+avx512bw" in features:
        assert "vpmovsxbd" in result.stdout
