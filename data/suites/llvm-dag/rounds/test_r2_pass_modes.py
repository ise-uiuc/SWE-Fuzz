"""Keep IR idioms intact until SelectionDAG, and preserve reduction nodes."""
import pytest
from test_r2_extensions import test_load_logic_extension_multiusers_and_cast_flags as check_extensions
from test_r2_logic_trees import test_interacting_logic_compare_minmax_and_shift_patterns as check_logic
from test_r2_reductions import test_integer_reduction_chains_and_neutral_subvectors as check_reductions
from test_r2_memory_vectors import test_memory_vector_insertion_and_cross_type_forwarding as check_memory
from test_r2_vector_casts import test_vector_subranges_and_shuffle_bitcasts as check_vectors
from test_r1_scalar import test_integer_arithmetic_and_comparisons as check_scalar
from test_r1_algebra import test_algebraic_idioms_and_nested_selects as check_algebra
from test_r1_floating import test_floating_arithmetic_intrinsics_and_strict_ops as check_fp
from test_r1_memory_idioms import test_memory_packing_partial_forwarding_and_lane_stores as check_packing


@pytest.mark.parametrize('verify,options',[
    (check_extensions,('-O2','-disable-cgp')),
    (check_logic,('-O2','-disable-cgp','-mcpu=haswell')),
    (check_reductions,('-O2','-disable-expand-reductions')),
    (check_memory,('-O2','-disable-cgp')),
    (check_vectors,('-O2','-disable-cgp')),
    (check_scalar,('-O2','-disable-cgp')),
    (check_algebra,('-O2','-disable-cgp')),
    (check_fp,('-O2','-disable-cgp')),
    (check_packing,('-O2','-disable-cgp')),
],ids=['ext','logic','reduce','memory','vectors','scalar','algebra','fp','packing'])
def test_dag_before_ir_preparation(run_cli,tmp_path,verify,options):
    # These are the same semantic checks as the ordinary pipeline cases; only
    # the public llc pass-control options change when the DAG sees each idiom.
    verify(run_cli,tmp_path,options)
