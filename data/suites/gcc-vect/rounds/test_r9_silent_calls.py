"""The special vector call transformations also work without dump requests."""

import re

import pytest

from test_r9_decreasing_reductions import decreasing_source
from test_r9_grouped_gathers import grouped_gather_source
from test_r9_integer_rounding import rounding_source
from test_r9_narrow_counts import narrow_count_source
from test_r9_private_clones import private_source
from test_r9_private_offsets import private_offset_source


@pytest.mark.parametrize("target", ["nehalem", "icelake-server"])
def test_special_calls_without_reports(run_cli, tmp_path, target):
    src = tmp_path / "calls.c"
    asm = tmp_path / "calls.s"
    src.write_text("\n".join([rounding_source(), narrow_count_source(),
                             private_source(), private_offset_source(),
                             decreasing_source(), grouped_gather_source()]))
    result = run_cli(
        "-quiet", "-std=gnu11", "-O3", "-ftree-vectorize",
        "-fvect-cost-model=unlimited", "-fopenmp-simd", "-fno-math-errno",
        "-fno-trapping-math", "-march="+target, "-fno-tree-loop-im",
        "-fno-tree-pre", "-fno-tree-loop-distribute-patterns", "-fPIC",
        str(src), "-o", str(asm), cwd=tmp_path, env={"LC_ALL": "C"}, timeout=90)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == ""
    assert result.stderr == ""
    assembly = asm.read_text()
    assert "ifloor_d_1_0:" in assembly
    assert re.search(r"call\s+_ZGV\w+_update_i_4_0(?:@PLT)?\b", assembly)
    assert "cvtpd2dq" in assembly
    if target == "icelake-server":
        assert "vpopcntq" in assembly
