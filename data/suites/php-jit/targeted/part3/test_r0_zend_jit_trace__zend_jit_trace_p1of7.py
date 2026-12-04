"""CLI regressions for arithmetic and entry guards in the tracing JIT."""
import json
import pytest
import test_r0 as builders
from test_r10_property_guards import run_php


@pytest.mark.parametrize('mode', ['tracing', '0053', '0153', '1254'])
@pytest.mark.parametrize('optimization', ['0', '0x7FFEBFFF'])
@pytest.mark.parametrize('builder', [
    builders.test_reused_numeric_results_and_zero_length_entry,
    builders.test_live_scalar_destinations_and_phi_inputs,
    builders.test_numeric_and_array_workloads,
    builders.test_recursive_return_rebuilds_numeric_caller_frame,
])
def test_public_arithmetic_and_recursive_entries(run_cli, tmp_path, mode, optimization, builder):
    builder(run_cli, tmp_path, mode, optimization)


@pytest.mark.parametrize('mode', ['tracing', '0053', '0153'])
@pytest.mark.parametrize('optimization', ['0', '0x7FFEBFFF'])
def test_packed_and_hash_array_loop_guards(run_cli, tmp_path, mode, optimization):
    code = r'''
function loop($a,$n) {
    $s=0;
    for($i=0;$i<$n;$i++) {$s+=$a[0];$a[0]=$a[0]+1;}
    return [$s,$a];
}
function rec($n,$a) {
    if(!$n)return $a;
    $b=rec($n-1,$a);return $b+[2=>7];
}
$out=[];
foreach([[1,2], [0=>1,'x'=>2], [1,2]] as $a) {
    for($i=0;$i<80;$i++)$r=[loop($a,20),rec(8,$a)];$out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ['opcache.optimization_level='+optimization,
                    'opcache.jit_max_recursive_calls=1', 'opcache.jit_max_recursive_returns=3'])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [
        [[210,[21,2]],[1,2,7]],
        [[210,{'0':21,'x':2}],{'0':1,'x':2,'2':7}],
        [[210,[21,2]],[1,2,7]],
    ]
    assert p.stderr == ''
