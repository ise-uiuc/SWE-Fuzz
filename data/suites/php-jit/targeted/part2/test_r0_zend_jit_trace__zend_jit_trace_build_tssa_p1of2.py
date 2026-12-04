"""Exercise trace SSA through cached PHP CLI scripts and verify their results."""
import json
import pytest
import test_r0 as builders
from test_r10_property_guards import run_php


@pytest.mark.parametrize('mode', ['tracing', '1253', '0053', '0153'])
@pytest.mark.parametrize('optimization', ['0', '0x7FFEBFFF'])
@pytest.mark.parametrize('alias', ['plain', 'reference', 'symbol'])
def test_independent_opcode_guards(run_cli, tmp_path, mode, optimization, alias):
    code = [r'''
function take($x){return $x;}
function mutate(&$x){return ++$x;}
class KeyBox implements ArrayAccess {
    public function __construct(public $p) {}
    public function &offsetGet(mixed $k): mixed {return $this->p;}
    public function offsetSet(mixed $k,mixed $v): void {$this->p=$v;}
    public function offsetExists(mixed $k): bool {return true;}
    public function offsetUnset(mixed $k): void {}
}
set_error_handler(function(){return true;});$out=[];
''']
    for j, (args, body, result, expected) in enumerate(builders.CASES):
        setup = {'plain': '', 'reference': '$rx=&$x;$ry=&$y;$rz=&$z;',
                 'symbol': '$name="x";$$name=$x;'}[alias]
        code.append(f'function c{j}($x,$y,$z){{{setup}{body}return {result};}}')
        code.append(f'for($i=0;$i<100;$i++){{try{{$r=c{j}({args});}}'
                    'catch(Throwable $e){$r=get_class($e);}}$out[]=$r;')
    code.append('echo "\\nRESULT:",json_encode($out),"\\n";')
    p = run_php(run_cli, tmp_path, '\n'.join(code), mode,
                ['opcache.optimization_level='+optimization])
    assert p.exit_code == 0, p.stderr
    assert p.stderr == ''
    assert json.loads(p.stdout.split('\nRESULT:')[1]) == [c[3] for c in builders.CASES]


@pytest.mark.parametrize('mode', ['tracing', '0053', '0153'])
@pytest.mark.parametrize('optimization', ['0', '0x7FFEBFFF'])
@pytest.mark.parametrize('builder', [
    builders.test_direct_dynamic_and_array_calls,
    builders.test_recursive_return_rebuilds_numeric_caller_frame,
    builders.test_array_and_object_writes_with_live_results,
    builders.test_symbol_table_guards_and_dynamic_sends,
])
def test_calls_and_live_values(run_cli, tmp_path, mode, optimization, builder):
    if builder is builders.test_direct_dynamic_and_array_calls:
        builder(run_cli, tmp_path, mode, False, optimization)
    else:
        builder(run_cli, tmp_path, mode, optimization)


@pytest.mark.parametrize('mode', ['tracing', '0053', '0153'])
@pytest.mark.parametrize('options', [[], ['opcache.jit_hot_func=0', 'opcache.jit_hot_loop=0',
                                      'opcache.jit_hot_return=1']])
def test_nested_returns_and_trait_frames(run_cli, tmp_path, mode, options):
    builders.test_nested_call_frames_and_return_traces(run_cli, tmp_path, mode, options)
    builders.test_trait_pending_calls(run_cli, tmp_path, mode, options)
    builders.test_property_hooks_and_native_callbacks(run_cli, tmp_path, mode, options)
