"""The normal cc1 interface is silent when vectorization reports are off."""

import re

import pytest

from test_r2_gather import indirect_source
from test_r2_precision import precision_source, conditional_reductions
from test_r2_slp import chains_source, masked_source
from test_r3_gimple_arithmetic import division_source
from test_r3_inductions import induction_source
from test_r3_outer import outer_source
from test_r3_quantized_patterns import quantized_source
from test_r3_vector_lanes import lane_source
from test_r4_bfloat import small_float_source
from test_r4_butterfly import butterfly_source
from test_r4_early_exits import early_source
from test_r4_mixed_reductions import mixed_source
from test_r4_shifts import shift_source
from test_r4_strided import strided_source
from test_r5_bitcounts import bitcount_source
from test_r5_conversions import conversion_source
from test_r5_invariant import invariant_source
from test_r5_masked_gaps import masked_gap_source
from test_r5_scan import scan_source
from test_r6_aggregate_returns import aggregate_source
from test_r6_clip_patterns import clipping_source
from test_r6_clone_linear import linear_source
from test_r6_conditional_gimple import conditional_source
from test_r6_exception_roots import exception_source
from test_r6_object_alias import object_source
from test_r6_wrapping_counts import wrapping_source as count_source
from test_r7_custom_scans import custom_scan_source
from test_r7_early_fields import early_fields_source
from test_r7_mask_relations import mask_relation_source
from test_r7_pow_clones import power_source
from test_r7_rotate_patterns import rotate_source
from test_r7_wrapping_chains import wrapping_source
from test_r8_group_dependences import dependence_source
from test_r8_pointer_operations import pointer_source
from test_r8_repeated_inductions import repeated_source
from test_r8_word_vectors import word_source


CASES = [
    ("precision", lambda: precision_source()+clipping_source(),
     "sat_signed_byte", ()),
    ("high_products", lambda: quantized_source()+bitcount_source(),
     "high_h_same_14_1", ("-fno-tree-forwprop",)),
    ("shifts", lambda: shift_source()+rotate_source(),
     "shared_counts", ()),
    ("floating", lambda: "\n".join([small_float_source(), conversion_source(), power_source()]),
     "fp_bf_add_0", ()),
    ("reductions", lambda: conditional_reductions()+mixed_source()+wrapping_source(),
     "wrap_i_4_add_tree", ("-fno-tree-reassoc",)),
    ("inductions", lambda: induction_source()+outer_source()+count_source(),
     "iv_u_16_repeat", ("-fwrapv", "-fno-loop-interchange",
                           "--param=max-completely-peel-times=0")),
    ("indirect", lambda: indirect_source()+masked_gap_source()+masked_source(),
     "packed_gather", ()),
    ("strides", lambda: strided_source()+dependence_source()+pointer_source(),
     "stride_i_16_subchain", ()),
    ("invariants", lambda: invariant_source()+object_source(),
     "known_invariant", ("-fno-tree-loop-im", "-fno-tree-fre", "-fno-tree-pre")),
    ("slp_chains", lambda: chains_source()+butterfly_source(),
     "butterfly_u_4_distinct", ("-fno-tree-reassoc",)),
    ("slp_results", lambda: aggregate_source()+lane_source(),
     "return_pair", ("-fno-tree-sra", "-fno-tree-loop-vectorize")),
    ("slp_exceptions", exception_source,
     "bb_throw_i_8_guard", ("-fexceptions", "-fnon-call-exceptions",
                              "-fno-tree-loop-vectorize")),
    ("early_exits", lambda: early_source()+early_fields_source(),
     "trap_before_break", ()),
    ("scan", lambda: scan_source(simdlen=32)+custom_scan_source(),
     "custom_sub_exclusive", ()),
    ("simd_calls", linear_source,
     "masked_narrow_p_32_inbranch", ()),
    ("gimple", lambda: division_source()+conditional_source()+mask_relation_source(),
     "floor_div_i_7", ("-fgimple", "--param=vect-partial-vector-usage=0")),
    ("gimple_inductions", repeated_source,
     "repeat_u_32_4_steps", ("-fgimple", "-fno-tree-fre", "-fno-tree-pre",
                               "-fno-tree-dominator-opts", "-fno-tree-forwprop")),
]


def compile_silently(run_cli, tmp_path, source, symbol, flags):
    src = tmp_path / "normal.c"
    asm = tmp_path / "normal.s"
    src.write_text(source)
    result = run_cli(
        "-quiet", "-w", "-Wno-psabi", "-std=gnu11", "-O3", "-ftree-vectorize",
        "-fvect-cost-model=unlimited", "-ffast-math", "-fopenmp-simd",
        "-fno-tree-loop-distribute-patterns", "-fno-tree-loop-distribution",
        *flags, src, "-o", asm, cwd=tmp_path, timeout=90,
        env={"LC_ALL": "C"},
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout == ""
    assert result.stderr == ""
    assert re.search(r"^"+re.escape(symbol)+r":$", asm.read_text(), re.M)


@pytest.mark.parametrize("name,source,symbol,flags", CASES,
                         ids=[case[0] for case in CASES])
@pytest.mark.parametrize("target", ["x86-64", "haswell", "icelake-server"])
def test_vectorization_without_reports(run_cli, tmp_path, name, source, symbol,
                                       flags, target):
    compile_silently(run_cli, tmp_path, source(), symbol, ("-march="+target, *flags))


@pytest.mark.parametrize("abi", ["-m32", "-m64"])
def test_word_vectorization_without_reports(run_cli, tmp_path, abi):
    compile_silently(run_cli, tmp_path, word_source(), "word_b_sub_16_0",
                     (abi, "-march=x86-64", "-mno-sse", "-mno-sse2", "-mno-mmx",
                      "--param=vect_allow_possibly_not_worthwhile_vectorizations=1"))
