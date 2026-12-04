"""Public CLI regressions for tracing JIT guards and recorder boundaries."""
import json
import pytest
import test_r0 as builders
from test_r10_property_guards import run_php


@pytest.mark.parametrize('mode', ['tracing', '0053', '0153', '1254'])
@pytest.mark.parametrize('optimization', ['0', '0x7FFEBFFF'])
@pytest.mark.parametrize('builder', [
    builders.test_live_scalar_destinations_and_phi_inputs,
    builders.test_recursive_return_rebuilds_numeric_caller_frame,
    builders.test_computed_numeric_copy_source_dies_after_assignment,
    builders.test_array_and_object_writes_with_live_results,
    builders.test_symbol_table_guards_and_dynamic_sends,
    builders.test_numeric_loop_copies_ternaries_and_send_variables,
    builders.test_loop_values_change_type_and_keep_numeric_copies,
])
def test_cli_values_and_recursive_frames(run_cli, tmp_path, mode, optimization, builder):
    builder(run_cli, tmp_path, mode, optimization)


@pytest.mark.parametrize('mode', ['tracing', '0053', '0153'])
@pytest.mark.parametrize('optimization', ['0', '0x7FFEBFFF'])
@pytest.mark.parametrize('builder', [
    builders.test_batched_defaults_and_globals,
    builders.test_nested_call_frames_and_return_traces,
    builders.test_trait_pending_calls,
    builders.test_assignment_lifetimes,
    builders.test_dead_copy_sources_and_foreach_definitions,
])
def test_cli_pending_calls(run_cli, tmp_path, mode, optimization, builder):
    builder(run_cli, tmp_path, mode, ['opcache.optimization_level='+optimization])


@pytest.mark.parametrize('optimization', ['0', '0x7FFEBFFF'])
@pytest.mark.parametrize('hot', [0, 1])
def test_symbol_table_reference_updates(run_cli, tmp_path, optimization, hot):
    code = r'''
class Box {public $p=2;}
function work($name) {
    $o=new Box;$a=['x'=>['v'=>1]];$alias=&$o;$ar=&$a;
    $$name=$$name;
    ++$o->p;$o->p+=3;
    $a['x']['v']+=2;
    $yes=isset($a['x']);
    return [$o->p,$a['x']['v'],$yes];
}
function indirect() {
    $inner=['v'=>1];$ref=&$inner;$a=['x'=>&$ref];
    $a['x']['v']+=2;
    return $a['x']['v'];
}
function self_union($o) {$o->p+=$o;return $o->p;}
function concat_undef($a) {return $a.$missing;}
set_error_handler(function(){return true;});
for($i=0;$i<100;$i++)$r=[work('o'),indirect(),self_union((object)['p'=>[]]),concat_undef('ab')];
echo json_encode($r);
'''
    # The self compound expression intentionally raises a type error.
    code = code.replace("$o->p+=$o;return $o->p;", "try{$o->p+=$o;}catch(TypeError $e){return get_class($e);}")
    p = run_php(run_cli, tmp_path, code, options=[
        'opcache.optimization_level='+optimization, 'opcache.jit_hot_func='+str(hot)])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[6,3,True],3,'TypeError','ab']
    assert p.stderr == ''


@pytest.mark.parametrize('debug', [0, 4096, 262144])
@pytest.mark.parametrize('optimization', ['0', '0x7FFEBFFF'])
def test_static_property_argument_modes(run_cli, tmp_path, debug, optimization):
    code = r'''
class Base {public static $p=7;}
class Child extends Base {
    public static function work($f) {return [$f(self::$p),$f(parent::$p),$f(static::$p)];}
}
function value($x){return $x;}
function reference(&$x){return $x;}
function invoke($f){return $f(Base::$p);}
$out=[];
foreach(['value','reference'] as $f) {
    for($i=0;$i<100;$i++)$r=[Child::work($f),invoke($f)];$out[]=$r;
}
echo json_encode($out);
'''
    p = run_php(run_cli, tmp_path, code, options=[
        'opcache.optimization_level='+optimization, 'opcache.jit_debug='+str(debug)])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[[7,7,7],7]]*2
    if debug == 4096:
        assert 'TRACE' in p.stderr
    elif debug:
        assert 'RETURN' in p.stderr
    else:
        assert p.stderr == ''


@pytest.mark.parametrize('debug', [0, 4096, 262144])
@pytest.mark.parametrize('local', [False, True])
def test_namespace_frameless_function_lookup(run_cli, tmp_path, debug, local):
    definition = 'function str_contains($a,$b){return false;}' if local else ''
    code = r'''
namespace Lookup;
DEFINITION
function work($x){return str_contains($x,'b');}
for($i=0;$i<100;$i++)$r=work('abc');
echo json_encode($r);
'''.replace('DEFINITION', definition)
    p = run_php(run_cli, tmp_path, code, options=['opcache.jit_debug='+str(debug)])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) is (not local)
    if debug == 4096:
        assert 'TRACE' in p.stderr
    elif debug:
        assert 'RETURN' in p.stderr


@pytest.mark.parametrize('debug', [0, 4096])
@pytest.mark.parametrize('kind', ['function', 'method', 'main'])
@pytest.mark.parametrize('hot_loop', [0, 1, 255])
def test_recorder_restarts_at_inner_loop(run_cli, tmp_path, debug, kind, hot_loop):
    body = '$sum=0;for($j=0;$j<20;$j++){$sum+=$j;}return $sum;'
    if kind == 'function':
        code = 'function work(){'+body+'}for($i=0;$i<80;$i++)$r=work();'
    elif kind == 'method':
        code = 'class Worker {function work(){'+body+'}}$o=new Worker;for($i=0;$i<80;$i++)$r=$o->work();'
    else:
        code = '$r=0;for($i=0;$i<80;$i++){$r=0;for($j=0;$j<20;$j++)$r+=$j;}'
    p = run_php(run_cli, tmp_path, code+'echo $r;', options=[
        'opcache.jit_debug='+str(debug), 'opcache.jit_hot_loop='+str(hot_loop),
        'opcache.jit_blacklist_root_trace=4', 'opcache.jit_max_loop_unrolls=8'])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == '190'
    if debug:
        assert 'TRACE' in p.stderr
    else:
        assert p.stderr == ''


@pytest.mark.parametrize('optimization', ['0', '0x7FFEBFFF'])
@pytest.mark.parametrize('hot_func', [0, 1])
def test_receiver_parameters_at_loop_entry(run_cli, tmp_path, optimization, hot_func):
    code = r'''
class Box {public $p=0;function get(){return $this->p;}}
function inc($o){for($j=0;$j<20;$j++)++$o->p;return $o->p;}
function add($o){for($j=0;$j<20;$j++)$o->p+=2;return $o->p;}
function method($o){$s=0;for($j=0;$j<20;$j++)$s+=$o->get();return $s;}
function alias_this($o){$x=$o;$y=$o;for($j=0;$j<20;$j++){$x->p=$j;$y->get();}return $x->p;}
for($i=0;$i<80;$i++){$o=new Box;$r=[inc($o),add($o),method($o),alias_this($o)];}
echo json_encode($r);
'''
    p = run_php(run_cli, tmp_path, code, options=[
        'opcache.optimization_level='+optimization, 'opcache.jit_hot_func='+str(hot_func)])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [20,60,1200,19]
    assert p.stderr == ''


@pytest.mark.parametrize('optimization', ['0', '0x7FFEBFFF'])
def test_fetch_this_multiple_uses_and_zero_argument_unpack(run_cli, tmp_path, optimization):
    code = r'''
class Box {
    public $p=4;
    function work(){ $x=$this;$a=$x->p;$b=$x->p;return [$a,$b]; }
    function more(){ $x=$this;return [$x->p,$x]; }
}
function noargs(){return 7;}
function unpack_call($f,$a){return $f(...$a);}
$o=new Box;
for($i=0;$i<100;$i++)$r=[$o->work(),$o->more()[0],unpack_call('noargs',[])];
echo json_encode($r);
'''
    p = run_php(run_cli, tmp_path, code, options=['opcache.optimization_level='+optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[4,4],4,7]
    assert p.stderr == ''


@pytest.mark.parametrize('optimization', ['0', '0x7FFEBFFF'])
def test_nullsafe_this_const_array_branch_and_nested_reference(run_cli, tmp_path, optimization):
    code = r'''
class Box {
    public $p=3;public $a;
    function nullable(){return $this?->p;}
}
function constant_isset($k){if(isset([1,2,3][$k]))return 7;return 9;}
function nested_ref($o){$o->a[0][0]+=1;return $o->a[0][0];}
function static_ref(){Box2::$a[0][0]+=1;return Box2::$a[0][0];}
class Box2 {public static $a;}
function refs(){
    $x=[2];$a=[&$x];$o=new Box;$o->a=&$a;Box2::$a=&$a;
    return [nested_ref($o),static_ref(),$x];
}
for($i=0;$i<100;$i++)$r=[(new Box)->nullable(),constant_isset(1),refs()];
echo json_encode($r);
'''
    p = run_php(run_cli, tmp_path, code, options=['opcache.optimization_level='+optimization,
                                               'opcache.jit_debug=262144'])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [3,7,[3,4,[4]]]
    assert 'RETURN' in p.stderr


@pytest.mark.parametrize('debug', [0,4096])
@pytest.mark.parametrize('blacklist', [1,2,4])
def test_short_inner_loop_trace_restart(run_cli, tmp_path, debug, blacklist):
    code = r'''
function work(){ $s=0;for($j=0;$j<3;$j++)$s+=$j;return $s; }
class Worker {function work(){ $s=0;for($j=0;$j<3;$j++)$s+=$j;return $s; }}
$o=new Worker;for($i=0;$i<120;$i++){$a=work();$b=$o->work();}
$s=0;for($i=0;$i<120;$i++){ $s=0;for($j=0;$j<3;$j++)$s+=$j; }
echo json_encode([$a,$b,$s]);
'''
    p = run_php(run_cli, tmp_path, code, options=[
        'opcache.jit_debug='+str(debug), 'opcache.jit_hot_func=1',
        'opcache.jit_hot_loop=255', 'opcache.jit_hot_return=0',
        'opcache.jit_blacklist_root_trace='+str(blacklist)])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [3,3,3]
    if debug:
        assert 'start (loop)' in p.stderr
    else:
        assert p.stderr == ''


@pytest.mark.parametrize('optimization', ['0', '0x7FFEBFFF'])
@pytest.mark.parametrize('registers', [0, 2])
def test_numeric_property_assignment_and_dynamic_reference_dump(run_cli, tmp_path, optimization, registers):
    code = r'''
class Box {public $p=0;}
function assign($o,int $v){$z=($o->p=$v+1);return $z+2;}
function bind($name){$x=3;$a=&$$name;return $a;}
function bind_ref($name){$x=3;$alias=&$x;$a=&$$name;return $a;}
for($i=0;$i<100;$i++)$r=[assign(new Box,3),bind('x'),bind_ref('x')];
echo json_encode($r);
'''
    p = run_php(run_cli, tmp_path, code, options=[
        'opcache.optimization_level='+optimization, 'opcache.jit_reg_alloc='+str(registers),
        'opcache.jit_debug=262144'])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [6,3,3]
    assert 'ASSIGN_REF' in p.stderr


@pytest.mark.parametrize('optimization', ['0', '0x7FFEBFFF'])
def test_user_call_to_instance_method_and_eval_callee(run_cli, tmp_path, optimization):
    code = r'''
class Box {function method($v){return $v+1;} static function stat($v){return $v+2;}}
function usercall($cb,$x){return call_user_func($cb,$x);}
function direct($x){return ephemeral($x);}
eval('function ephemeral($x){$y=$x+1;return $y;}');
$o=new Box;
for($i=0;$i<100;$i++)$r=[usercall([$o,'method'],3),usercall(['Box','stat'],3),direct(3)];
echo json_encode($r);
'''
    p = run_php(run_cli, tmp_path, code, options=['opcache.optimization_level='+optimization,
                                               'opcache.jit_hot_loop=0'])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [4,5,4]
    assert p.stderr == ''


@pytest.mark.parametrize('optimization', ['0', '0x7FFEBFFF'])
def test_bound_closure_coalescing_and_self_concatenation(run_cli, tmp_path, optimization):
    code = r'''
class Box {public $p='a';function __toString(){return 'b';}}
$ops=[function(){return $this->p??='x';},
      function(){return $this->p??='y';},
      function(){return $this->p;},
      function(){return ++$this->p;},
      function(){$this->p.=$this;return $this->p;}];
$out=[];
foreach($ops as $index=>$op){
    $o=new Box;$f=Closure::bind($op,$o,null);
    for($i=0;$i<100;$i++){$o->p=$index===3?2:($index===0?null:'a');$r=$f();}
    $out[]=$r;
}
function self_concat($o){$o->p.=$o;return $o->p;}
for($i=0;$i<100;$i++)$r=self_concat(new Box);$out[]=$r;
echo json_encode($out);
'''
    p = run_php(run_cli, tmp_path, code, options=['opcache.optimization_level='+optimization,
                                               'opcache.jit_debug=262144'])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == ['x','a','a',3,'ab','ab']
    assert 'FETCH_THIS' in p.stderr


@pytest.mark.parametrize('hot_func', [0, 1, 255])
@pytest.mark.parametrize('returns', [1, 2, 3])
def test_recursive_array_return_guards(run_cli, tmp_path, hot_func, returns):
    code = r'''
function rec($n,$a){if(!$n)return $a;$r=rec($n-1,$a);$a[0]++;return $r+$a;}
function bounce($n,$a){if(!$n)return $a;$r=bounce($n-1,$a);return [$r[0]+$a[0],$r[1]+1];}
for($i=0;$i<80;$i++)$r=[rec(12,[1,2]),bounce(12,[1,2])];
echo json_encode($r);
'''
    p = run_php(run_cli, tmp_path, code, options=[
        'opcache.jit_hot_func='+str(hot_func), 'opcache.jit_hot_loop=0',
        'opcache.jit_max_recursive_calls=1', 'opcache.jit_max_recursive_returns='+str(returns)])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[1,2],[13,14]]
    assert p.stderr == ''


@pytest.mark.parametrize('opt', ['0', '0x7FFEBFFF'])
@pytest.mark.parametrize('mode', ['tracing','0053','0153'])
def test_existing_phi_register_inputs(run_cli, tmp_path, opt, mode):
    from test_r5_phi_results import test_loop_backedge_values_from_increment_results_and_left_operands as case
    case(tmp_path,mode,opt)


@pytest.mark.parametrize('opt', ['0', '0x7FFEBFFF'])
def test_existing_scope_free_closure_receivers(run_cli, tmp_path, opt):
    from test_r5_closure_this import test_public_properties_in_closures_bound_without_a_class_scope as case
    case(tmp_path,'tracing',opt)


@pytest.mark.parametrize('debug', [0,4096])
@pytest.mark.parametrize('kind', ['function','method','main'])
def test_inner_loop_restart_after_one_iteration_exit(run_cli, tmp_path, debug, kind):
    body = '$s=0;for($j=0;$j<20;$j++){if($n===1)break;$s+=$j;}return $s;'
    if kind == 'function':
        code = 'function work($n){'+body+'}$r=work(1);for($i=0;$i<80;$i++)$r=work(20);'
    elif kind == 'method':
        code = 'class Work {function run($n){'+body+'}}$o=new Work;$r=$o->run(1);for($i=0;$i<80;$i++)$r=$o->run(20);'
    else:
        code = '$n=1;for($i=0;$i<80;$i++){$r=0;for($j=0;$j<20;$j++){if($n===1)break;$r+=$j;}$n=20;}'
    p = run_php(run_cli, tmp_path, code+'echo $r;', options=[
        'opcache.jit_debug='+str(debug), 'opcache.jit_blacklist_root_trace=2',
        'opcache.jit_hot_return=0'])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == '190'
    if debug:
        assert 'start (loop)' in p.stderr
    else:
        assert p.stderr == ''


@pytest.mark.parametrize('optimization', ['0','0x7FFEBFFF'])
@pytest.mark.parametrize('builder', [
    builders.test_this_aliases_and_bound_closure_property_scope,
    builders.test_reference_reads_and_assignment_results,
    builders.test_assignment_replaces_refcounted_local_and_keeps_result,
    builders.test_copies_followed_by_refcount_only_uses,
    builders.test_reused_numeric_results_and_zero_length_entry,
    builders.test_live_scalar_destinations_and_phi_inputs,
    builders.test_numeric_and_array_workloads,
])
def test_function_entries_after_initial_interpretation(run_cli, tmp_path, optimization, builder):
    def warm_cli(*args, **kwargs):
        return run_cli(*(a.replace('opcache.jit_hot_func=1','opcache.jit_hot_func=2') for a in args), **kwargs)
    builder(warm_cli,tmp_path,'tracing',optimization)


@pytest.mark.parametrize('debug', [0,4096])
def test_reincluded_main_trace_restarts_at_loop(run_cli, tmp_path, debug):
    inner=tmp_path/'inner.php'
    inner.write_text('<?php $r=0;for($j=0;$j<20;$j++){if($prime)break;$r+=$j;}return $r;')
    code = "$prime=true;require __DIR__.'/inner.php';$prime=false;for($i=0;$i<80;$i++)$r=require __DIR__.'/inner.php';echo $r;"
    p = run_php(run_cli,tmp_path,code,options=['opcache.jit_debug='+str(debug),
                  'opcache.jit_blacklist_root_trace=2','opcache.jit_hot_return=0'])
    assert p.exit_code==0,p.stderr
    assert p.stdout=='190'
    if debug:
        assert '$main()' in p.stderr
    else:
        assert p.stderr==''


@pytest.mark.parametrize('optimization',['0','0x7FFEBFFF'])
@pytest.mark.parametrize('mode',['tracing','0053','0153'])
def test_loop_phi_memory_type_changes(run_cli,tmp_path,optimization,mode):
    code=r'''
function identity($x){return $x;}
function work($n,$seed){
    $x=$seed;$a=0;$out=[];
    for($i=0;$i<$n;$i++){
        $a=$x+1;$x='text';$out[0]=identity($x);$x=$a;
    }
    return [$x,$out];
}
function sends($n){
    $x=0;$s=0;
    for($i=0;$i<$n;$i++){
        $x=$i+1;$s+=identity($x);unset($x);
    }
    return $s;
}
for($j=0;$j<60;$j++)$r=[work(20,1),work(20,1.5),sends(20)];
echo json_encode($r);
'''
    p=run_php(run_cli,tmp_path,code,mode,['opcache.optimization_level='+optimization,
                                       'opcache.jit_hot_func=0'])
    assert p.exit_code==0,p.stderr
    assert json.loads(p.stdout)==[[21,['text']],[21.5,['text']],210]
    assert p.stderr==''


@pytest.mark.parametrize('optimization',['0','0x7FFEBFFF'])
@pytest.mark.parametrize('hot_func',[0,2])
def test_register_defaults_and_static_numeric_sources(run_cli,tmp_path,optimization,hot_func):
    code=r'''
class Box {public static $p;}
function defaults(int $a=1,int $b=2,int $c=3){$x=$a+$b+$c;return $x;}
function rec(int $n,int $a=2,int $b=3){if(!$n)return $a+$b;return rec($n-1)+$a+$b;}
function typed(int $x){$y=($x&15)+1;Box::$p=$y;unset($y);return Box::$p;}
function untyped($x){$y=$x;Box::$p=$y;unset($y);return Box::$p;}
for($j=0;$j<80;$j++)$r=[defaults(),rec(12),typed(3),untyped('text')];
echo json_encode($r);
'''
    p=run_php(run_cli,tmp_path,code,options=['opcache.optimization_level='+optimization,
        'opcache.jit_hot_func='+str(hot_func),'opcache.jit_max_recursive_calls=1',
        'opcache.jit_max_recursive_returns=3'])
    assert p.exit_code==0,p.stderr
    assert json.loads(p.stdout)==[6,65,4,'text']
    assert p.stderr==''


@pytest.mark.parametrize('reserve',[0,64,256,512,1024])
def test_root_trace_with_exhausted_shared_opcode_memory(run_cli,tmp_path,reserve):
    code=r'''
function hot(int $x,$flag){$a=$x+1;$b=$x+2;if($flag)return [$a,$b];return [$b,$a];}
$overhead=2000;
for($i=0;$i<512;$i++){
    $free=opcache_get_status(false)['memory_usage']['free_memory'];
    $size=min(32768,$free-$overhead-RESERVE);
    if($size<1)break;
    $path=__DIR__.'/pad'.$i.'.php';
    file_put_contents($path,"<?php return '".str_repeat('x',$size)."';");
    if(!opcache_compile_file($path))break;
    $after=opcache_get_status(false)['memory_usage']['free_memory'];
    $overhead=$free-$after-$size;
}
$out=[];foreach([true,false]as $flag){for($j=0;$j<40;$j++)$r=hot(3,$flag);$out[]=$r;}
echo json_encode($out);
'''.replace('RESERVE',str(reserve))
    p=run_php(run_cli,tmp_path,code,options=['opcache.memory_consumption=8',
        'opcache.interned_strings_buffer=0','opcache.jit_hot_loop=0',
        'opcache.jit_hot_func=2','opcache.jit_hot_return=0','opcache.jit_max_root_traces=128'])
    assert p.exit_code==0,p.stderr
    assert json.loads(p.stdout)==[[4,5],[5,4]]
    assert p.stderr==''


@pytest.mark.parametrize('optimization',['0','0x7FFEBFFF'])
@pytest.mark.parametrize('hot_func',[0,2])
def test_known_integer_property_results_and_method_receivers(run_cli,tmp_path,optimization,hot_func):
    code=r'''
final class Box {public int $p=0;function get(){return $this->p;}}
class Other {public $p=0;function get(){return $this->p;}}
function assign(Box $o,int $v){$z=($o->p=($v&15));return $z+2;}
function assign_unknown($o,int $v){$z=($o->p=($v&15));return $z+2;}
function methods($o){for($i=0;$i<20;$i++)$o->get();return $o->p;}
function initial_receiver($o){while($o->p<20){$o->get();$o->p++;}return $o->p;}
for($i=0;$i<80;$i++)$r=[assign(new Box,3),assign_unknown(new Other,3),methods(new Other),initial_receiver(new Other)];
echo json_encode($r);
'''
    p=run_php(run_cli,tmp_path,code,options=['opcache.optimization_level='+optimization,
                                          'opcache.jit_hot_func='+str(hot_func)])
    assert p.exit_code==0,p.stderr
    assert json.loads(p.stdout)==[5,5,0,20]
    assert p.stderr==''


@pytest.mark.parametrize('optimization',['0','0x7FFEBFFF'])
@pytest.mark.parametrize('hot_func',[0,2])
def test_pending_virtual_call_prototypes(run_cli,tmp_path,optimization,hot_func):
    code=r'''
function hot(){ $s=0;for($j=0;$j<20;$j++)$s+=$j;return $s; }
class Base {function leaf($x){return $x+1;} function work(){return $this->leaf(hot());}}
class Child extends Base {function leaf($x){return $x+2;}}
trait Calls {function invoke(){return $this->leaf(hot());}}
class Blend extends Base {use Calls;}
function wrapper(Base $o){return $o->leaf(hot());}
$out=[];foreach([new Base,new Child,new Blend]as $o){
    for($i=0;$i<80;$i++)$r=[$o->work(),wrapper($o)];$out[]=$r;
}
echo json_encode($out);
'''
    p=run_php(run_cli,tmp_path,code,options=['opcache.optimization_level='+optimization,
                                          'opcache.jit_hot_func='+str(hot_func)])
    assert p.exit_code==0,p.stderr
    assert json.loads(p.stdout)==[[191,191],[192,192],[191,191]]
    assert p.stderr==''


@pytest.mark.parametrize('trace_length',[4,5,6,8,12,16])
@pytest.mark.parametrize('optimization',['0','0x7FFEBFFF'])
def test_trace_boundaries_after_coalescing_and_numeric_static_store(run_cli,tmp_path,trace_length,optimization):
    code=r'''
class Box {public static $p;public $v=3;}
function coalesce($x){$z=$x??7;return $z+1;}
function elvis($x){$z=$x?:7;return $z+1;}
function nullsafe($x){$z=$x?->v;return $z;}
function store($x){$z=$x+1;Box::$p=$z;return Box::$p;}
for($i=0;$i<100;$i++)$r=[coalesce(3),elvis(3),nullsafe(new Box),store(3)];
echo json_encode($r);
'''
    p=run_php(run_cli,tmp_path,code,options=['opcache.optimization_level='+optimization,
        'opcache.jit_hot_func=2','opcache.jit_max_trace_length='+str(trace_length)])
    assert p.exit_code==0,p.stderr
    assert json.loads(p.stdout)==[4,4,3,4]
    assert p.stderr==''


@pytest.mark.parametrize('optimization',['0','0x7FFEBFFF'])
def test_this_as_reused_match_and_switch_subject(run_cli,tmp_path,optimization):
    code=r'''
class Box {function choose(){return match($this){null=>1,$this=>2,default=>3};}
           function select(){switch($this){case null:return 1;case $this:return 2;default:return 3;}}}
$f=function(){return match($this){null=>1,$this=>2,default=>3};};
$o=new Box;$g=Closure::bind($f,$o,null);
for($i=0;$i<100;$i++)$r=[$o->choose(),$o->select(),$g()];
echo json_encode($r);
'''
    p=run_php(run_cli,tmp_path,code,options=['opcache.optimization_level='+optimization])
    assert p.exit_code==0,p.stderr
    assert json.loads(p.stdout)==[2,2,2]
    assert p.stderr==''


@pytest.mark.parametrize('optimization',['0','0x7FFEBFFF'])
@pytest.mark.parametrize('calls',[1,2,3])
def test_recursive_trace_contains_return_from_helper(run_cli,tmp_path,optimization,calls):
    code=r'''
function helper($n){return $n+1;}
function rec($n,$a){if(!$n)return $a;$v=helper($n);$a[0]+=$v;return rec($n-1,$a);}
function optional(int $n,int $a=1,int $b=2,int $c=3){if(!$n)return $a+$b+$c;return optional($n-1)+$a+$b+$c;}
for($i=0;$i<80;$i++)$r=[rec(12,[1,2]),optional(12)];
echo json_encode($r);
'''
    p=run_php(run_cli,tmp_path,code,options=['opcache.optimization_level='+optimization,
        'opcache.jit_hot_func=2','opcache.jit_hot_loop=0','opcache.jit_max_recursive_calls='+str(calls)])
    assert p.exit_code==0,p.stderr
    assert json.loads(p.stdout)==[[91,2],78]
    assert p.stderr==''


@pytest.mark.parametrize('optimization',['0','0x7FFEBFFF'])
@pytest.mark.parametrize('middle',["$x=1.5;unset($x);", "$x=1.5;", "$x=null;", "$x=false;"])
def test_numeric_phi_after_scalar_slot_overwrite(run_cli,tmp_path,optimization,middle):
    code=r'''
function work(int $n){$x=1;for($i=0;$i<$n;$i++){$a=$x+1;MIDDLE$x=$a;}return $x;}
for($j=0;$j<80;$j++)$r=work(20);echo $r;
'''.replace('MIDDLE',middle)
    p=run_php(run_cli,tmp_path,code,options=['opcache.optimization_level='+optimization,
                                          'opcache.jit_hot_func=0'])
    assert p.exit_code==0,p.stderr
    assert p.stdout=='21'
    assert p.stderr==''


@pytest.mark.parametrize('optimization',['0','0x7FFEBFFF'])
def test_property_assignment_result_with_known_this_scope(run_cli,tmp_path,optimization):
    code=r'''
final class Box {
    public int $p=0;public float $q=0;
    function set(int $v){return ($this->p=$v&15)+2;}
    function floating(float $v){return ($this->q=$v)+2;}
}
$o=new Box;for($i=0;$i<100;$i++)$r=[$o->set(3),$o->floating(1.5)];echo json_encode($r);
'''
    p=run_php(run_cli,tmp_path,code,options=['opcache.optimization_level='+optimization,
                                          'opcache.jit_hot_func=2'])
    assert p.exit_code==0,p.stderr
    assert json.loads(p.stdout)==[5,3.5]
    assert p.stderr==''


@pytest.mark.parametrize('mode',['1252','0052','0152','1253'])
@pytest.mark.parametrize('optimization',['0','0x7FFEBFFF'])
def test_typed_optional_arguments_during_low_optimization_trace_entry(run_cli,tmp_path,mode,optimization):
    code=r'''
function defaults(int $a=1,int $b=2,int $c=3){return $a+$b+$c;}
function floats(float $a=1.5,float $b=2.5,float $c=3.5){return $a+$b+$c;}
function caller(){return [defaults(),defaults(4,5,6),floats(),floats(4.5,5.5,6.5)];}
for($i=0;$i<80;$i++)$r=caller();echo json_encode($r);
'''
    p=run_php(run_cli,tmp_path,code,mode,['opcache.optimization_level='+optimization,
                                       'opcache.jit_hot_func=2'])
    assert p.exit_code==0,p.stderr
    assert json.loads(p.stdout)==[6,15,7.5,16.5]
    assert p.stderr==''


@pytest.mark.parametrize('hot_func',[1,2,3,255])
@pytest.mark.parametrize('optimization',['0','0x7FFEBFFF'])
def test_nullsafe_call_skips_to_preheated_return(run_cli,tmp_path,hot_func,optimization):
    code=r'''
class Box {function value(){return 7;}}
function direct($o){return $o?->value();}
function coalesce($x,$o){return $x??$o->value();}
function elvis($x,$o){return $x?:$o->value();}
$o=new Box;$out=[];
for($i=0;$i<600;$i++){$a=$o->value();}
for($i=0;$i<3;$i++)$r=[direct($o),coalesce(null,$o),elvis(0,$o)];$out[]=$r;
for($i=0;$i<600;$i++)$r=[direct(null),coalesce(3,$o),elvis(3,$o)];$out[]=$r;
echo json_encode($out);
'''
    p=run_php(run_cli,tmp_path,code,options=['opcache.optimization_level='+optimization,
        'opcache.jit_hot_func='+str(hot_func),'opcache.jit_hot_loop=0',
        'opcache.jit_hot_return=1','opcache.jit_hot_side_exit=1'])
    assert p.exit_code==0,p.stderr
    assert json.loads(p.stdout)==[[7,7,7],[None,3,3]]
    assert p.stderr==''


@pytest.mark.parametrize('optimization',['0','0x7FFEBFFF'])
@pytest.mark.parametrize('hot_func',[1,2,3])
def test_shortcircuit_side_trace_links_to_warm_return(run_cli,tmp_path,optimization,hot_func):
    code=r''' 
class Box {function value(){return 7;}}
function direct($o,$warm){if($warm){$v=1;}else{$v=2;}return $o?->value();}
function coalesce($x,$o,$warm){if($warm){$v=1;}else{$v=2;}return $x??$o->value();}
function elvis($x,$o,$warm){if($warm){$v=1;}else{$v=2;}return $x?:$o->value();}
$o=new Box;$out=[];
for($i=0;$i<600;$i++)$a=$o->value();
for($i=0;$i<80;$i++)$r=[direct($o,true),coalesce(null,$o,true),elvis(0,$o,true)];$out[]=$r;
for($i=0;$i<80;$i++)$r=[direct(null,false),coalesce(3,$o,false),elvis(3,$o,false)];$out[]=$r;
echo json_encode($out);
'''
    p=run_php(run_cli,tmp_path,code,options=['opcache.optimization_level='+optimization,
        'opcache.jit_hot_func='+str(hot_func),'opcache.jit_hot_loop=0',
        'opcache.jit_hot_return=1','opcache.jit_hot_side_exit=1'])
    assert p.exit_code==0,p.stderr
    assert json.loads(p.stdout)==[[7,7,7],[None,3,3]]
    assert p.stderr==''
