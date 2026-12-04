"""Run exact semantic cases through optsize/minsize target cost decisions."""
import re
import pytest
import test_r1_scalar as scalar
import test_r2_logic_trees as logic
import test_r3_memory_shapes as memory
import test_r3_fp_integer_scale as floating
from test_r1_scalar import compile_library as compile_original


@pytest.mark.parametrize('module,check',[
    (scalar,scalar.test_integer_arithmetic_and_comparisons),
    (logic,logic.test_interacting_logic_compare_minmax_and_shift_patterns),
    (memory,memory.test_copy_orders_slices_and_load_modify_store),
    (floating,floating.test_integer_pow2_scaling_and_fp_select_binops),
],ids=['scalar','logic','memory','floating'])
@pytest.mark.parametrize('attributes,options',[
    ('minsize optsize',('-O2','-disable-cgp','-mcpu=bonnell')),
    ('optsize',('-O1','-disable-cgp','-mcpu=haswell','-has-predecessor-max-steps=1','-combiner-store-merge-dependence-limit=0')),
])
def test_size_attributes_and_combiner_search_limits(run_cli,tmp_path,monkeypatch,module,check,attributes,options):
    def compile_sized(cli,path,ir,*opts):
        sized=re.sub(r'(^define [^\n]*\))([^\n{]*)(\{)',lambda m:m[0] if 'optnone' in m[2] else m[1]+m[2]+' '+attributes+' '+m[3],ir,flags=re.M)
        return compile_original(cli,path,sized,*opts)
    monkeypatch.setattr(module,'compile_library',compile_sized)
    check(run_cli,tmp_path,options)
