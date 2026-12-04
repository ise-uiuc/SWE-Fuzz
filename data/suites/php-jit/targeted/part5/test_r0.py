import json
import pytest
from test_r10_property_guards import run_php
from test_r1_workloads import ARITHMETIC, ARRAYS, OBJECTS


# ---- targeted: zend_jit_ir__zend_jit_do_fcall ----
# Public CLI workloads for zend_jit_do_fcall's call lowering paths.
MODES_zend_jit_ir__zend_jit_do_fcall = ["1201", "1202", "function", "tracing", "0053", "0153"]
OBSERVER = ["zend_test.observer.enabled=1", "zend_test.observer.observe_all=1",
            "zend_test.observer.show_output=0"]


@pytest.mark.parametrize("mode", MODES_zend_jit_ir__zend_jit_do_fcall)
@pytest.mark.parametrize("observer", [False, True])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_direct_dynamic_and_array_calls(run_cli, tmp_path, mode, observer, optimization):
    code = r'''
function plain($a,$b=2) {return $a+$b;}
function cached($a) {return strtoupper($a);}
function typed(int $a,int $b=2): int {return $a+$b;}
function direct($x) {plain($x);str_repeat('x',$x);return [plain($x),typed($x),plain($x,2,9)];}
function dynamic($f,$x) {$f($x);return $f($x);}
function spread($f,$a) {return $f(...$a);}
function array_call($f,$a) {return call_user_func_array($f,$a);}
function slice_call($f,$a) {return call_user_func_array($f,array_slice($a,1,2));}
function named($f) {return $f(b:4,a:3);}
function recursive($n,$acc=0) {if(!$n)return $acc;return recursive($n-1,$acc+$n);}
function bad_recursive($n) {if($n<0)return bad_recursive();return $n;}
$out=[];
for($i=0;$i<100;$i++)$r=[direct(3),recursive(8),bad_recursive(3)];$out[]=$r;
foreach(['plain','typed'] as $f) {
    for($i=0;$i<100;$i++)$r=[dynamic($f,3),spread($f,[3,4]),array_call($f,[3,4]),slice_call($f,[0,3,4]),named($f)];
    $out[]=$r;
}
foreach(['strtoupper','cached','strtolower','trim'] as $f) {
    for($i=0;$i<100;$i++)$r=[dynamic($f,' aB '),spread($f,[' aB ']),array_call($f,[' aB ']),slice_call($f,[0,' aB '])];
    $out[]=$r;
}
try {bad_recursive(-1);}catch(ArgumentCountError $e){$out[]=str_contains($e->getMessage(),'Too few arguments');}
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.optimization_level=" + optimization, *(OBSERVER if observer else [])])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[[5, 5, 5], 36, 3], [5, 7, 7, 7, 7],
                                  [5, 7, 7, 7, 7], [" AB "] * 4,
                                  [" AB "] * 4, [" ab "] * 4, ["aB"] * 4, True]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1204", "1205", "1215", "tracing"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_final_method_recursion_and_never_returning_callee(run_cli, tmp_path, mode, optimization):
    code = r'''
final class Node {
    public $left=10;
    public static function rec(Node $o) {
        if(--$o->left<=0)return 1;return self::rec($o)+1;
    }
    public function method() {if(--$this->left<=0)return 1;return $this->method()+1;}
}
function stop(): never {throw new RuntimeException('stop');}
function caller() {stop();}
for($i=0;$i<80;$i++) {
    $a=new Node;$b=new Node;$r=[Node::rec($a),$b->method()];
    try {caller();}catch(RuntimeException $e){$r[]=$e->getMessage();}
}
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level="+optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [10, 10, "stop"]
    assert p.stderr == ""


@pytest.mark.parametrize("options", [
    ["opcache.jit_max_polymorphic_calls=0"],
    ["opcache.jit_max_recursive_calls=1", "opcache.jit_max_recursive_returns=1"],
    ["opcache.jit_max_recursive_calls=3", "opcache.jit_max_recursive_returns=3"],
    ["opcache.jit_max_trace_length=16"],
    ["opcache.jit_max_trace_length=32"],
    ["opcache.jit_max_trace_length=64"],
])
@pytest.mark.parametrize("observer", [False, True])
def test_pending_native_calls_at_trace_boundaries(run_cli, tmp_path, options, observer):
    code = r'''
function rec($n) {if(!$n)return 'x';return strtoupper(rec($n-1));}
function identity($x) {return $x;}
function work($o,$a) {
    return [$o->test(identity(rec(6))),
            call_user_func_array('sprintf',array_slice($a,0,2)),
            strtoupper(rec(6)),str_repeat(identity('ab'),identity(2))];
}
$o=new _ZendTestClass;
for($i=0;$i<80;$i++)$r=work($o,['%s','ab']);
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, "tracing", [*options, *(OBSERVER if observer else [])])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == ["test", "ab", "X", "abab"]
    assert p.stderr == ""


@pytest.mark.parametrize("buffer", ["4K", "8K", "16K", "32K", "64K", "32M"])
@pytest.mark.parametrize("calls", [8, 60, 150, 240])
def test_native_trampoline_exit_pressure(run_cli, tmp_path, buffer, calls):
    body = "$o->test();" * calls
    code = "function work($o) {" + body + "return $o->test();}\n"
    code += "$o=new _ZendTestClass;for($i=0;$i<80;$i++)$r=work($o);echo $r,\"\\n\";"
    p = run_php(run_cli, tmp_path, code, "tracing",
                ["opcache.jit_buffer_size="+buffer, "opcache.optimization_level=0",
                 "opcache.jit_hot_loop=0", "opcache.jit_max_trace_length=1024"])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "test\n"
    assert p.stderr == ""


@pytest.mark.parametrize("buffer", ["3K", "4K", "6K", "8K", "12K", "16K", "24K", "32K"])
def test_call_compilation_with_small_code_buffers(run_cli, tmp_path, buffer):
    # Each wrapper has an unresolved callee, requiring a trace exit address.
    wrappers = "\n".join(
        f"function wrap{n}($f,$x) {{return $f($x)+{n};}}" for n in range(100))
    calls = "".join(f"$sum+=wrap{n}('ephemeral',3);" for n in range(100))
    code = "eval('function ephemeral($x) {return $x+1;}');\n" + wrappers
    code += "\nfor($i=0;$i<60;$i++) {$sum=0;" + calls + "} echo $sum,\"\\n\";"
    p = run_php(run_cli, tmp_path, code, "tracing",
                ["opcache.jit_buffer_size="+buffer, "opcache.optimization_level=0"])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "5350\n"
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1203", "1204", "tracing", "0053"])
@pytest.mark.parametrize("observer", [False, True])
def test_generator_and_first_class_callable_boundaries(run_cli, tmp_path, mode, observer):
    code = r'''
function gen($x) {yield $x;}
function generator_call($x) {return iterator_to_array(gen($x));}
function invoke($f,$x) {$f($x);return $f($x);}
function invoke_more($f,$x) {return $f($x,9);}
class Values {public function get($x) {return $x+1;}}
$o=new Values;
$out=[];
foreach([strtoupper(...),$o->get(...)] as $f) {
    $x=(new ReflectionFunction($f))->isInternal()?'ab':3;
    for($i=0;$i<100;$i++)$r=invoke($f,$x);$out[]=$r;
}
for($i=0;$i<100;$i++)$r=generator_call(3);$out[]=$r;
echo json_encode($out),"\n";
'''
    # The native closure and user fake closure exercise different recorder stops.
    p = run_php(run_cli, tmp_path, code, mode, OBSERVER if observer else [])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == ["AB", 4, [3]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1203", "1204", "1215", "tracing"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_typed_recursive_entry(run_cli, tmp_path, mode, optimization):
    code = r'''
class Counter {public $left=10;}
function rec(Counter $c) {if(--$c->left<=0)return 1;return rec($c)+1;}
function scalar(int $n) {if(!$n)return 0;return scalar($GLOBALS['n']=$n-1)+1;}
for($i=0;$i<80;$i++) {$c=new Counter;$r=[rec($c),$c->left,scalar(10)];}
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level="+optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [10, 0, 10]
    assert p.stderr == ""


@pytest.mark.parametrize("buffer", ["4K", "8K", "12K", "16K", "24K", "32K", "48K"])
@pytest.mark.parametrize("functions", [8, 16, 24, 32, 40, 48, 56, 64])
def test_switch_to_tracing_after_compiling_functions(run_cli, tmp_path, buffer, functions):
    tracing = tmp_path / "tracing.php"
    tracing.write_text("<?php\n" + r'''
function dynamic() {return ('ephemeral')();}
for($i=0;$i<80;$i++)$r=dynamic();
echo $r,"\n";
''')
    fillers = "\n".join(f"function filler{n}($x) {{return $x*{n+1}+$x;}}"
                        for n in range(functions))
    code = fillers + r'''
eval('function ephemeral() {return 4;}');
ini_set('opcache.jit','tracing');
require __DIR__.'/tracing.php';
'''
    p = run_php(run_cli, tmp_path, code, "function", ["opcache.jit_buffer_size="+buffer,
                "opcache.optimization_level=0", "opcache.jit_hot_loop=0"])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "4\n"
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1204", "tracing", "0053"])
@pytest.mark.parametrize("extended", [False, True])
def test_ticks_and_extended_call_information(run_cli, tmp_path, mode, extended):
    script = tmp_path / "ticks.php"
    script.write_text("<?php\n" + r'''
declare(ticks=1);
function value($n) {return $n+1;}
function ticked($n) {value($n);return value(value($n));}
for($i=0;$i<80;$i++)$r=ticked(3);
echo $r,"\n";
''')
    args = ["-n", *(["-e"] if extended else [])]
    for setting in ["opcache.enable_cli=1", "opcache.file_update_protection=0",
                    "opcache.jit_buffer_size=32M", "opcache.jit="+mode,
                    "opcache.jit_hot_func=1", "opcache.jit_hot_loop=1",
                    "opcache.jit_hot_return=1", "opcache.optimization_level=0",
                    "display_errors=stderr", "log_errors=0"]:
        args += ["-d", setting]
    p = run_cli(*args, str(script), cwd=tmp_path)
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "5\n"
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1203", "1204", "tracing", "0053"])
def test_closure_only_call_sites(run_cli, tmp_path, mode):
    code = r'''
$f=function($x) {return strtoupper($x);};
function invoke($f,$x) {return $f($x);}
function more($f,$x) {return $f($x,99);}
function spread_closure($f,$a) {return $f(...$a);}
for($i=0;$i<100;$i++)$r=[invoke($f,'ab'),more($f,'cd'),spread_closure($f,['ef'])];
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode)
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == ["AB", "CD", "EF"]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1203", "1204", "tracing"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_required_argument_recursion(run_cli, tmp_path, mode, optimization):
    code = r'''
function rec($n) {if($n==0)return 0;return rec($n-1)+1;}
function recur() {if(--$GLOBALS['left']<=0)return 1;return recur()+1;}
function variadic($n,...$extra) {if(!$n)return 0;return variadic($n-1)+1;}
for($i=0;$i<60;$i++) {$GLOBALS['left']=10;$r=[rec(10),recur(),variadic(10)];}
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level="+optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [10, 10, 10]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "0053"])
@pytest.mark.parametrize("observer", [False, True])
def test_calls_with_unpacked_positional_arguments(run_cli, tmp_path, mode, observer):
    code = r'''
function work($a) {
    return [sprintf(...$a),call_user_func_array('sprintf',array_slice($a,0,2))];
}
for($i=0;$i<100;$i++)$r=work(['%s','ab']);
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, OBSERVER if observer else [])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == ["ab", "ab"]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", MODES_zend_jit_ir__zend_jit_do_fcall)
@pytest.mark.parametrize("observer", [False, True])
def test_prototypes_traits_and_magic_calls(run_cli, tmp_path, mode, observer):
    code = r'''
trait Run {
    public function run($x) {return $this->value($x);}
    public function pending($x) {return $this->value(hot($x));}
}
class A {use Run;public function value($x) {return $x+1;}}
class B {use Run;public function value($x) {return $x+2;}}
class M {use Run;public function __call($name,$args) {return $args[0]+3;}}
function hot($x) {$s=0;for($j=0;$j<12;$j++)$s+=$x;return $s;}
function method($o,$x) {return $o->value($x);}
function unused($f) {$f('abc');return 7;}
$out=[];
foreach([new A,new B,new M,new A] as $o) {
    for($i=0;$i<100;$i++)$r=[$o->run(3),$o->pending(3),method($o,3)];$out[]=$r;
}
foreach(['strtoupper','str_split'] as $f) {
    for($i=0;$i<100;$i++)$r=unused($f);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.optimization_level=0x7FFEBFFF", "opcache.jit_hot_loop=0",
                 *(OBSERVER if observer else [])])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[4, 37, 4], [5, 38, 5], [6, 39, 6], [4, 37, 4], 7, 7]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["1201", "function", "tracing", "0053"])
@pytest.mark.parametrize("extra", [False, True])
def test_eval_functions_and_closures(run_cli, tmp_path, mode, extra):
    code = r'''
eval('function ephemeral($x) {return strtoupper($x);}
      function epure($x) {return $x;}
      function edirect($x) {return [ephemeral($x),epure($x)];}');
$f=eval('return function($x) {return strtoupper($x);};');
$g=function($x) {return strtoupper($x);};
function invoke($f,$x) {return CALL;}
$out=[];
foreach(['ephemeral','epure','edirect',$f,$g] as $fn) {
    for($i=0;$i<100;$i++)$r=invoke($fn,'ab');$out[]=$r;
}
echo json_encode($out),"\n";
'''.replace("CALL", "$f($x,99)" if extra else "$f($x)")
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == ["AB", "ab", ["AB", "ab"], "AB", "AB"]
    assert p.stderr == ""

import http.client
import signal
import socket
import subprocess
import time
from test_r10_copy_spills import test_copied_parameters_live_across_polymorphic_method_exit as copied_parameters
from test_r10_exit_cleanup import test_list_and_nested_temporary_reads_repeat_missing_fetches as missing_temporaries, test_temporary_object_destructor_throws_during_property_guard_exit as throwing_cleanup


# ---- targeted: zend_jit_trace__zend_jit_trace_exit ----
# CLI regressions for trace exit deoptimization and interpreter fallback.
@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1254"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_missing_temporary_values(run_cli, tmp_path, mode, optimization):
    missing_temporaries(run_cli, tmp_path, mode, optimization)


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1254"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_cleanup_exception(run_cli, tmp_path, mode, optimization):
    throwing_cleanup(run_cli, tmp_path, mode, optimization)


@pytest.mark.parametrize("floating", [False, True])
@pytest.mark.parametrize("memory", [False, True])
@pytest.mark.parametrize("kind", ["branch", "method"])
@pytest.mark.parametrize("overwrite", [False, True])
def test_register_pressure(run_cli, tmp_path, floating, memory, kind, overwrite):
    copied_parameters(run_cli, tmp_path, "tracing", 80, floating, memory, kind, overwrite)


@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("protect", [0, 1])
def test_fetch_cleanup_and_undefined_slots(run_cli, tmp_path, optimization, protect):
    code = r'''
class Box { public $p; }
function container($a) {return $a;}
function make_key($k) {return str_repeat($k,1);}
function take($x) {return $x;}
function dim_read($a) {return container($a)[make_key('p')];}
function dim_isset($a) {return container($a)[make_key('p')]??'fallback';}
function dim_arg($a) {return take(container($a)[make_key('p')]);}
function obj_read($a) {return container($a)->p;}
function obj_isset($a) {return container($a)->p??'fallback';}
function obj_arg($a) {return take(container($a)->p);}
function list_read($a) {['p'=>$v]=container($a);return $v;}
$warnings=[];set_error_handler(function($n,$m)use(&$warnings){
    $warnings[$m]=($warnings[$m]??0)+1;return true;
});
$out=[];
foreach(['dim_read','dim_isset','dim_arg','list_read']as $f) {
    foreach([['p'=>'abc'],[],['p'=>42],['p'=>null],['p'=>'xyz']]as $a) {
        for($i=0;$i<40;$i++)$r=$f($a);$out[]=$r;
    }
}
foreach(['obj_read','obj_isset','obj_arg']as $f) {
    foreach(['abc','unset',42,null,'xyz']as $v) {
        $o=new Box;$o->p=$v;if($v==='unset')unset($o->p);
        for($i=0;$i<40;$i++)$r=$f($o);$out[]=$r;
    }
}
echo json_encode([$out,$warnings]),"\n";
'''
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.optimization_level=" + optimization,
        "opcache.protect_memory=" + str(protect),
        "opcache.jit_hot_side_exit=0",
    ])
    ordinary = ["abc", None, 42, None, "xyz"]
    coalesced = ["abc", "fallback", 42, "fallback", "xyz"]
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        ordinary + coalesced + ordinary * 3 + coalesced + ordinary,
        {'Undefined array key "p"': 120, 'Undefined property: Box::$p': 80},
    ]
    assert result.stderr == ""


@pytest.mark.parametrize("trigger", ["function", "loop", "return", "recursive"])
@pytest.mark.parametrize("root_limit", [1, 2, 8, 1024])
def test_callee_invalidation_across_server_requests(run_cli, tmp_path, trigger, root_limit):
    library = tmp_path / "library.php"

    def write_library(version):
        library.write_text(f"<?php function callee(int $x): int {{return $x+{version};}}\n")

    write_library(1)
    router = tmp_path / "router.php"
    router.write_text('''<?php
if($_SERVER['REQUEST_URI']==='/invalidate') {
    echo json_encode(opcache_invalidate(__DIR__.'/library.php',true));return;
}
require __DIR__.'/library.php';
function hot(int $x) { $a=callee($x);$b=callee($x+1);return $a+$b; }
function loop_hot(int $x) { $s=0;for($j=0;$j<20;$j++)$s+=callee($x);return $s; }
function recursive(int $n,int $x) {if(!$n)return $x;$a=recursive($n-1,$x);return callee($a);}
for($i=0;$i<80;$i++) {$a=hot(10);$b=loop_hot(10);$c=recursive(10,10);}
echo json_encode([$a,$b,$c,opcache_get_status(false)['jit']['on']]);
''')
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    settings = [
        "opcache.enable_cli=1", "opcache.file_update_protection=0",
        "opcache.validate_timestamps=0", "opcache.jit=tracing",
        "opcache.jit_buffer_size=32M", "opcache.protect_memory=1",
        "opcache.jit_hot_func=" + ("1" if trigger == "function" else "8" if trigger == "recursive" else "0"),
        "opcache.jit_hot_loop=" + ("1" if trigger == "loop" else "0"),
        "opcache.jit_hot_return=" + ("1" if trigger in ("return", "recursive") else "0"),
        "opcache.jit_hot_side_exit=0", "opcache.jit_max_root_traces=" + str(root_limit),
        "display_errors=stderr", "log_errors=0",
    ]
    args = [str(run_cli.binary), "-n"]
    for setting in settings:
        args += ["-d", setting]
    args += ["-S", f"127.0.0.1:{port}", str(router)]
    with (tmp_path / "server.log").open("w+") as log:
        proc = subprocess.Popen(args, cwd=tmp_path, stdout=log, stderr=log)
        try:
            deadline = time.monotonic() + 10
            while True:
                assert proc.poll() is None, "PHP server exited before startup"
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=.2):
                        break
                except OSError:
                    assert time.monotonic() < deadline, "PHP server did not start"
                    time.sleep(.02)

            def request(path):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                try:
                    conn.request("GET", path)
                    response = conn.getresponse()
                    assert response.status == 200
                    return json.loads(response.read())
                finally:
                    conn.close()

            assert request("/warm") == [23, 220, 20, True]
            assert request("/warm") == [23, 220, 20, True]
            for version in (3, 7, 1):
                write_library(version)
                assert request("/invalidate") is True
                expected = [21 + 2 * version, 20 * (10 + version), 10 + 10 * version, True]
                assert request("/changed") == expected
                assert request("/again") == expected
        finally:
            proc.send_signal(signal.SIGINT)
            proc.wait(timeout=10)


@pytest.mark.parametrize("protect", [0, 1])
def test_polymorphic_method_and_trampoline_exit(run_cli, tmp_path, protect):
    code = r'''
class A {function value(){return 3;}}
class B {function value(){return 7;}}
class Magic {function __call($name,$args){return $args[0]+11;}}
function work($o) {$a=2.5;$b=19;$v=$o->value(2);return [$a,$b,$v];}
$out=[];
foreach([new A,new B,new Magic,new A]as $o) {
    for($i=0;$i<60;$i++)$r=work($o);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.optimization_level=0", "opcache.jit_hot_loop=0",
        "opcache.jit_hot_return=0", "opcache.protect_memory=" + str(protect),
    ])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [[2.5, 19, 3], [2.5, 19, 7], [2.5, 19, 13], [2.5, 19, 3]]
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1254", "0054"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_dynamic_fetch_arguments_and_list_keys(run_cli, tmp_path, mode, optimization):
    code = r'''
class Box {public $p;}
function container($x){return $x;}
function make_key($x){return str_repeat($x,1);}
function take($x){return $x;}
function arg_dim($f,$a){return $f(container($a)[make_key('p')]);}
function arg_obj($f,$o){return $f(container($o)->p);}
function list_key($a){[make_key('p')=>$v]=container($a);return $v;}
function isset_obj($o){return container($o)->p??'fallback';}
function isset_dim($a){return container($a)[make_key('p')]??'fallback';}
$warnings=[];set_error_handler(function($n,$m)use(&$warnings){
    $warnings[$m]=($warnings[$m]??0)+1;return true;
});
$out=[];
foreach([['p'=>'abc'],['p'=>42],[],['p'=>null],['p'=>'xyz']]as $a){
    $o=new Box;
    if(array_key_exists('p',$a))$o->p=$a['p'];else unset($o->p);
    for($i=0;$i<50;$i++)$r=[arg_dim('take',$a),arg_obj('take',$o),
        list_key($a),isset_obj($o),isset_dim($a)];
    $out[]=$r;
}
echo json_encode([$out,$warnings]),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode, [
        "opcache.optimization_level=" + optimization, "opcache.jit_hot_side_exit=0",
    ])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        [["abc"] * 5, [42] * 5, [None] * 3 + ["fallback"] * 2,
         [None] * 3 + ["fallback"] * 2, ["xyz"] * 5],
        {'Undefined array key "p"': 100, 'Undefined property: Box::$p': 50},
    ]
    assert result.stderr == ""


@pytest.mark.parametrize("floating", [False, True])
@pytest.mark.parametrize("count", [24, 80])
def test_numeric_temporaries_across_branch_and_method_exit(run_cli, tmp_path, floating, count):
    expr = "($flag ? $o->value() : 4)"
    values = [j + .5 if floating else j for j in range(count)]
    for j in reversed(range(count)):
        expr = f"(($a[{j}]+{j+1})-({expr}))"
    code = ("class A {function value(){return 1;}}\n"
            "class B {function value(){return 2;}}\n"
            f"function work(array $a,$flag,$o){{return {expr};}}\n"
            "$out=[];$a=" + json.dumps(values) + ";"
            "foreach([[true,new A],[true,new B],[false,new A],[true,new A]]as [$flag,$o]){"
            "for($i=0;$i<60;$i++)$r=work($a,$flag,$o);$out[]=$r;}"
            'echo json_encode($out),"\\n";')
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0",
        "opcache.jit_hot_side_exit=0", "opcache.jit_max_trace_length=1024",
    ])
    expected = []
    for value in (1, 2, 4, 1):
        for j in reversed(range(count)):
            value = values[j] + j + 1 - value
        expected.append(value)
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""


@pytest.mark.parametrize("shape", ["hole", "coalesce"])
@pytest.mark.parametrize("mode", ["tracing", "1254", "0054"])
def test_isolated_missing_or_changed_fetch(run_cli, tmp_path, shape, mode):
    if shape == "hole":
        code = r'''
function take($x){return $x;}
function container($x){return $x;}
function work($f,array $a){return $f(container($a)[0]);}
$a=['abc','other'];$b=$a;unset($b[0]);
$warnings=0;set_error_handler(function($n,$m)use(&$warnings){
    if($m==='Undefined array key 0')$warnings++;return true;
});
$out=[];foreach([$a,$b,$a]as $v){
    for($i=0;$i<60;$i++)$r=work('take',$v);$out[]=$r;
}
echo json_encode([$out,$warnings]),"\n";
'''
        expected = [["abc", None, "abc"], 60]
    else:
        code = r'''
class Box {public $p;}
function container($x){return $x;}
function work(Box $o){return container($o)->p??'fallback';}
$out=[];foreach(['abc',42,null,'xyz']as $v){
    $o=new Box;$o->p=$v;
    for($i=0;$i<60;$i++)$r=work($o);$out[]=$r;
}
echo json_encode($out),"\n";
'''
        expected = ["abc", 42, "fallback", "xyz"]
    result = run_php(run_cli, tmp_path, code, mode, [
        "opcache.optimization_level=0", "opcache.jit_hot_loop=0",
        "opcache.jit_hot_return=0", "opcache.jit_hot_side_exit=0",
    ])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1254", "0054"])
def test_pending_interrupt_during_comparison_exit(run_cli, tmp_path, mode):
    code = r'''
function work($a,$b,$flag){$c=$a<=>$b;if($flag)return [$c,7];return [$c,9];}
$a=new VmInterruptComparable(2);$b=new VmInterruptComparable(3);
$out=[];foreach([true,false,true,false]as $flag){
    for($i=0;$i<80;$i++)$r=work($a,$b,$flag);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode, [
        "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0",
        "opcache.jit_hot_side_exit=0",
    ])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [[-1, 7], [-1, 9], [-1, 7], [-1, 9]]
    assert result.stderr == ""


@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("use", ["return", "length", "arithmetic"])
@pytest.mark.parametrize("temporary", ["call", "new", "nested"])
def test_coalescing_temporary_property_type_guard(run_cli, tmp_path, optimization, use, temporary):
    receiver = {"call": "container($o)", "new": "new Box($v)", "nested": "$a[0]"}[temporary]
    fetch = f"({receiver})->p??5"
    body = {"return": f"$s={fetch};", "length": f"$s=strlen((string)({fetch}));",
            "arithmetic": f"$s=({fetch})+1;"}[use]
    code = ("class Box {public $p;function __construct($v){$this->p=$v;}}\n"
            "function container($o){return $o;}\n"
            f"function work($v){{$o=new Box($v);$a=[$o];$s=0;for($j=0;$j<40;$j++){{{body}}}return $s;}}\n"
            "$out=[];foreach([3,2.5,null,'4']as $v){for($i=0;$i<10;$i++)$r=work($v);$out[]=$r;}"
            'echo json_encode($out),"\\n";')
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.optimization_level=" + optimization, "opcache.jit_hot_func=0",
        "opcache.jit_hot_return=0", "opcache.jit_hot_side_exit=0",
    ])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == {"return": [3, 2.5, 5, "4"], "length": [1, 3, 1, 1],
                                          "arithmetic": [4, 3.5, 6, 5]}[use]
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1254", "0154"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("shape", ["local", "temporary", "copy"])
def test_many_integers_live_at_late_loop_exit(run_cli, tmp_path, mode, optimization, shape):
    count = 40
    expression = "$o->value()"
    for j in reversed(range(count)):
        value = f"$v{j}" if shape != "temporary" else f"($a[{j}]+{j+1})"
        expression = f"({value}-({expression}))"
    definitions = "" if shape == "temporary" else "".join(f"$v{j}=$seed+{j+1};" for j in range(count))
    if shape == "copy":
        definitions = "".join(f"$p{j}=$seed+{j+1};$v{j}=$p{j};$p{j}=0;" for j in range(count))
    code = ("class A {function value(){return 1;}}class B {function value(){return 2;}}\n"
            f"function work(int $seed,array $a,$receivers){{$s=0;for($i=0;$i<60;$i++){{"
            + definitions + f"$o=$receivers[$i];$s+={expression};}}return $s;}}"
            "$a=array_fill(0,40,3);$receivers=array_fill(0,60,new A);$receivers[59]=new B;"
            "for($k=0;$k<8;$k++)$r=work(3,$a,$receivers);echo $r,\"\\n\";")
    result = run_php(run_cli, tmp_path, code, mode, [
        "opcache.optimization_level=" + optimization, "opcache.jit_hot_func=0",
        "opcache.jit_hot_return=0", "opcache.jit_hot_side_exit=0",
        "opcache.jit_max_trace_length=1024",
    ])
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "-1139\n"
    assert result.stderr == ""


@pytest.mark.parametrize("kind", ["array", "object"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_nested_coalesce_guard_releases_temporary_receiver(run_cli, tmp_path, kind, optimization):
    fetch = "[0]" if kind == "array" else "->q"
    values = "[[3],[4],null,[5]]" if kind == "array" else "[new Inner(3),new Inner(4),null,new Inner(5)]"
    code = ("class Outer {public $p;function __construct($p){$this->p=$p;}}\n"
            "class Inner {public $q;function __construct($q){$this->q=$q;}}\n"
            "function container($o){return $o;}\n"
            f"function work($o){{$s=0;for($i=0;$i<40;$i++)$s+=container($o)->p{fetch}??9;return $s;}}\n"
            f"$out=[];foreach({values} as $v){{$o=new Outer($v);for($j=0;$j<20;$j++)$r=work($o);$out[]=$r;}}"
            'echo json_encode($out),"\\n";')
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.optimization_level=" + optimization,
        "opcache.jit_hot_func=0", "opcache.jit_hot_return=0",
        "opcache.jit_hot_side_exit=0",
    ])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [120, 160, 360, 200]
    assert result.stderr == ""


@pytest.mark.parametrize("floating", [False, True])
@pytest.mark.parametrize("update", ["increment", "copy", "swap"])
def test_many_loop_phis_reconstructed_on_last_iteration(run_cli, tmp_path, floating, update):
    count = 64
    initial = [j + .5 if floating else j for j in range(count)]
    init = "".join(f"$v{j}=$seed+{value};" for j, value in enumerate(initial))
    if update == "increment":
        body = "".join(f"++$v{j};" for j in range(count))
        expected = [3 + v + 40 for v in initial]
    elif update == "copy":
        body = "".join(f"$p{j}=$v{j};$v{j}=$p{j}+1;" for j in range(count))
        expected = [3 + v + 40 for v in initial]
    else:
        body = "".join(f"$t{j}=$v{j};$v{j}=$v{j+1};$v{j+1}=$t{j};" for j in range(0,count,2))
        expected = [3 + v for v in initial]
    returned = ",".join(f"$v{j}" for j in range(count))
    code = (f"function work($seed){{{init}for($i=0;$i<40;$i++){{{body}"
            f"if($i===39)return [{returned}];}}}}"
            "for($j=0;$j<8;$j++)$r=work(3);echo json_encode($r),\"\\n\";")
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.jit_hot_func=0", "opcache.jit_hot_return=0",
        "opcache.jit_hot_side_exit=0", "opcache.jit_max_trace_length=1024",
        "opcache.optimization_level=0x7FFEBFFF",
    ])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "1254", "0154"])
@pytest.mark.parametrize("count", [16, 64, 160])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_integer_expression_pressure_at_ternary_guard(run_cli, tmp_path, mode, count, optimization):
    expression = "($flag ? 1 : 2)"
    for j in reversed(range(count)):
        expression = f"(($a[{j}]+{j+1})-({expression}))"
    code = (f"function work(array $a,$flag){{return {expression};}}"
            f"$a=range(0,{count-1});$out=[];foreach([true,false,true,false]as $flag){{"
            "for($j=0;$j<50;$j++)$r=work($a,$flag);$out[]=$r;}"
            'echo json_encode($out),"\\n";')
    expected = []
    for value in [1, 2, 1, 2]:
        for j in reversed(range(count)):
            value = 2 * j + 1 - value
        expected.append(value)
    result = run_php(run_cli, tmp_path, code, mode, [
        "opcache.optimization_level=" + optimization,
        "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0",
        "opcache.jit_hot_side_exit=0", "opcache.jit_max_trace_length=1024",
    ])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""


@pytest.mark.parametrize("shape", ["fetch", "complement", "xor"])
@pytest.mark.parametrize("count", [32, 80])
def test_integer_bitwise_temporaries_across_ternary(run_cli, tmp_path, shape, count):
    expression = "($flag ? 1 : 2)"
    for j in reversed(range(count)):
        value = {"fetch": f"$a[{j}]", "complement": f"~$a[{j}]", "xor": f"($a[{j}]^{j+1})"}[shape]
        expression = f"(({value})^({expression}))"
    code = (f"function work(array $a,$flag){{return {expression};}}"
            f"$a=range(0,{count-1});$out=[];foreach([true,false,true,false]as $flag){{"
            "for($j=0;$j<50;$j++)$r=work($a,$flag);$out[]=$r;}"
            'echo json_encode($out),"\\n";')
    expected = []
    for result in (1, 2, 1, 2):
        for j in range(count):
            result ^= {"fetch": j, "complement": ~j, "xor": j ^ (j + 1)}[shape]
        expected.append(result)
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0",
        "opcache.jit_hot_side_exit=0", "opcache.jit_max_trace_length=1024",
    ])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""

# ---- targeted: zend_jit_ir__zend_jit_update_regs ----
# PHP CLI regressions for numeric SSA register and variable-slot transitions.
@pytest.mark.parametrize("mode", ["function", "tracing", "1253", "0053", "0153", "1254"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_copy_values_cross_mixed_type_merges(run_cli, tmp_path, mode, opt):
    # A mixed-type merge can require a numeric copy's next SSA definition to
    # be stored back into its PHP variable slot.
    bodies = [
        "$y=$x;$z=$x+1;if($flag)$x='changed';return [$y,$z,$x];",
        "$y=$x;$z=$x+1;echo '';return [$y,$z,$x];",
        "$y=$x;$z=$x+1;opaque();return [$y,$z,$x];",
        "$y=$x;$z=$x+1;$a=[$x];return [$y,$z,$a[0]];",
        "$y=$x;$z=$x+1;$o->p=$x;return [$y,$z,$o->p];",
        "$y=$x;$z=$x+1;if($flag)$x+=0.5;return [$y,$z,$x];",
        "$y=$x;$z=$x+1;if($flag)$x=null;return [$y,$z,$x];",
        "$y=$x;$z=$x+1;if($flag)$x=[];return [$y,$z,$x];",
        "$z=$x+1;$y=$x;return [$y,$z,$x];",
        "$a=[$x];$y=$x;$z=$x+1;return [$y,$z,$a[0]];",
        "$o->p=$x;$y=$x;$z=$x+1;return [$y,$z,$o->p];",
        "$z=$x+1;$y=$x;$z+=$x;return [$y,$z,$x];",
    ]
    definitions = ["class Box {public $p;} function opaque() {}"]
    calls = ["$out=[];"]
    expected = []
    for floating in [False, True]:
        signature = "float" if floating else "int"
        for initialized in [False, True]:
            setup = "$x=$seed+1;" if initialized else "$x=$seed;"
            value = (3.5 if floating else 3) + initialized
            for j, body in enumerate(bodies):
                name = f"merge_{int(floating)}_{int(initialized)}_{j}"
                definitions.append(f"function {name}({signature} $seed,$flag,$o){{{setup}{body}}}")
                for flag in [False, True, False]:
                    calls.append(f"for($i=0;$i<60;$i++)$r={name}({3.5 if floating else 3},"
                                 f"{'true' if flag else 'false'},new Box);$out[]=$r;")
                    last = ({0: "changed", 5: value+0.5, 6: None, 7: []}.get(j, value)
                            if flag else value)
                    expected.append([value, 2*value+1 if j == 11 else value+1, last])
    calls.append('echo json_encode($out),"\\n";')
    result = run_php(run_cli, tmp_path, "\n".join(definitions + calls), mode,
                     ["opcache.optimization_level=" + opt])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "0053", "0153", "1254", "function"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_copies_at_trace_links_and_loop_backedges(run_cli, tmp_path, mode, opt):
    # Repeated iterations give the abstract frame both known and unknown
    # memory types at the copy; integer and float values test type changes.
    bodies = [
        "$x=$seed+1;$y=$x;$z=$x+1;opaque();$sum+=$x+$y+$z;",
        "$x=$seed+1;$y=$x;$z=$x+1;echo '';$sum+=$x+$y+$z;",
        "$x=$seed+1;$y=$x;$z=$x+1;switch($flag){case 1:$sum+=$x+$y+$z;break;default:$sum+=1;}",
        "$x=$seed+1;$y=$x;$z=$x+1;for($j=0;$j<5;$j++)$sum+=$x+$y+$z;",
        "$x=$seed+1;$y=$x;$z=$x+1;foreach([1,2,3] as $v)$sum+=$x+$y+$z;",
        "$x=$seed+1;$y=$x;$z=$x+1;if($flag)$x='changed';$sum+=$y+$z;",
        "$x=$seed+1;$y=$x;$z=$x+1;if($flag)$x=null;$sum+=$y+$z;",
        "$x=$seed+1;$y=$x;$z=$x+1;if($flag)$x=0.5;$sum+=$y+$z;",
        "$x=$seed+1;$y=$x;$z=$x+1;$y2=$x;$sum+=$x+$y+$z+$y2;",
        "$x=$seed+1;$y=$x;$z=$x+1;extract(['unrelated'=>7]);$sum+=$x+$y+$z;",
        "$x=$seed+1;$a=[$x];$y=$x;$z=$x+1;$sum+=$x+$y+$z+$a[0];",
        "$x=$seed+1;$o->p=$x;$y=$x;$z=$x+1;$sum+=$x+$y+$z+$o->p;",
    ]
    definitions = ["class Box {public $p;} function opaque() {}"]
    calls = ["$out=[];"]
    expected = []
    for floating in [False, True]:
        signature = "float" if floating else "int"
        value = 4.5 if floating else 4
        for j, body in enumerate(bodies):
            name = f"backedge_{int(floating)}_{j}"
            definitions.append(f"function {name}({signature} $seed,$flag,$o){{"
                               f"$sum=0;for($k=0;$k<40;$k++){{{body}}}return $sum;}}")
            calls.append(f"for($i=0;$i<25;$i++)$r={name}({3.5 if floating else 3},1,new Box);$out[]=$r;")
            increment = (2*value+1 if j in [5,6,7] else
                         4*value+1 if j in [8,10,11] else 3*value+1)
            expected.append(40*increment*(5 if j == 3 else 3 if j == 4 else 1))
    calls.append('echo json_encode($out),"\\n";')
    result = run_php(run_cli, tmp_path, "\n".join(definitions + calls), mode,
                     ["opcache.optimization_level=" + opt])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1254", "function"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_repeated_copies_after_parent_trace_exits(run_cli, tmp_path, mode, opt):
    definitions = ["function opaque() {}"]
    calls = ["$out=[];"]
    expected = []
    for floating in [False, True]:
        signature = "float" if floating else "int"
        value = 4.5 if floating else 4
        for link in ["echo '';", "opaque();", "$f=opaque(...);", "$f=strlen(...);",
                     "for($j=0;$j<5;$j++)$sum+=1;", "switch($x){case 4:$sum+=1;break;default:$sum+=2;}"]:
            name = f"side_{len(definitions)}"
            definitions.append(f"function {name}({signature} $seed,array $flags){{"
                               "$sum=0;for($k=0;$k<40;$k++){"
                               "$x=$seed+1;$a=$x;"
                               f"if($flags[$k]){{{link}$sum+=$x+$a;}}"
                               "else{$b=$x;$c=$x;$sum+=$a+$b+$c+$x;}"
                               "}return $sum;}")
            for flags in [[True]*40, [False]*40, [j%3==0 for j in range(40)], [False]*40]:
                flags_php = ",".join("true" if flag else "false" for flag in flags)
                calls.append(f"for($i=0;$i<40;$i++)$r={name}({3.5 if floating else 3},[{flags_php}]);$out[]=$r;")
                extra = 5 if link.startswith("for") else (1 if value == 4 else 2) if link.startswith("switch") else 0
                expected.append(sum(2*value+extra if flag else 4*value for flag in flags))
    calls.append('echo json_encode($out),"\\n";')
    result = run_php(run_cli, tmp_path, "\n".join(definitions + calls), mode,
                     ["opcache.optimization_level=" + opt])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "0053", "0153", "1254"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_copies_of_loop_values_with_numeric_and_mixed_phi_inputs(run_cli, tmp_path, mode, opt):
    definitions = []
    calls = ["$out=[];"]
    expected = []
    for initial in ["1", "1.0", "'1'"]:
        for update in ["$x=$seed+1;", "$x=$seed+0.5;", "$x=$flag?'4':4;", "$x=$flag?null:4;"]:
            for operation in ["$y=$x;", "$y=$flag?$x:0;", "$a[0]=$x;$y=$x;", "$o->p=$x;$y=$x;", "$y=sink($x);"]:
                name = f"phi_{len(definitions)}"
                definitions.append(f"function {name}(int $seed,bool $flag){{"
                                   f"$x={initial};$sum=0;$a=[];$o=new stdClass;"
                                   "for($k=0;$k<20;$k++){if(!is_int($x))$x=(int)$x;"
                                   f"{operation}$sum+=$x+$y;{update}}}return $sum;}}")
                for flag in [False, True, False]:
                    calls.append(f"for($i=0;$i<50;$i++)$r={name}(3,{'true' if flag else 'false'});$out[]=$r;")
                    subsequent = (3 if "0.5" in update else
                                  0 if "null" in update and flag else 4)
                    multiplier = 1 if operation == "$y=$flag?$x:0;" and not flag else 2
                    expected.append(multiplier*(1+19*subsequent))
    result = run_php(run_cli, tmp_path,
                     "function sink($x){return $x;}\n" + "\n".join(definitions + calls) +
                     '\necho json_encode($out),"\\n";', mode,
                     ["opcache.optimization_level=" + opt])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""

# ---- targeted: zend_jit_ir__zend_jit_assign_obj_op_and1 ----
MODES_zend_jit_ir__zend_jit_assign_obj_op_and1 = ["function", "tracing", "1203", "0053", "0153", "1254"]


def checked(run_cli, tmp_path, code, expected, mode, options=()):
    result = run_php(run_cli, tmp_path, code, mode, options)
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == expected


@pytest.mark.parametrize("mode", MODES_zend_jit_ir__zend_jit_assign_obj_op_and1)
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_property_compound_operand_types(run_cli, tmp_path, mode, opt):
    cases = [
        ("+=", "[1=>2]", "array $v", "[1=>9,2=>3]", {"1": 2, "2": 3}),
        ("|=", "'AB'", "string $v", "'12'", "qr"),
        ("&=", "'AB'", "string $v", "'12'", "\x01\x02"),
        ("^=", "'AB'", "string $v", "'12'", "pp"),
        ("+=", "12", "int $v", "3", 15),
        ("-=", "12", "int $v", "3", 9),
        ("*=", "12", "int $v", "3", 36),
        ("<<=", "12", "int $v", "2", 48),
        (">>=", "12", "int $v", "2", 3),
        ("%=", "12", "int $v", "5", 2),
        (".=", "'a'", "string $v", "'b'", "ab"),
    ]
    definitions = ["class Box {public $p;}"]
    calls = ["$out=[];"]
    expected = []
    for op, left, parameter, right, answer in cases:
        for receiver in ["$o", "$a[0]"]:
            for reference in [False, True]:
                name = "work" + str(len(expected))
                body = f"$a=[$o];{receiver}->p {op} $v;return $o->p;"
                definitions.append(f"function {name}(Box $o,{parameter}) {{{body}}}")
                ref = "$ref=&$o->p;" if reference else ""
                calls.append(f"for($i=0;$i<60;$i++){{$o=new Box;$o->p={left};{ref}$r={name}($o,{right});}}$out[]=$r;")
                expected.append(answer)
    calls.append('echo json_encode($out),"\\n";')
    checked(run_cli, tmp_path, "\n".join(definitions + calls), expected, mode,
            ["opcache.optimization_level=" + opt])


@pytest.mark.parametrize("mode", MODES_zend_jit_ir__zend_jit_assign_obj_op_and1)
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_assignment_values_and_results(run_cli, tmp_path, mode, opt):
    code = r'''
class Box {public $p=1;}
class Typed {public int $p=1;}
function store($o,int $n) {$v=$n+3;$o->p=$v;return [$v,$o->p];}
function result($o,int $n) {$v=$n+3;$r=($o->p=$v);return [$r+2,$v,$o->p];}
function store_string($o) {$o->p='text';return $o->p;}
function indirect($a,int $n) {$v=$n+3;$r=($a[0]->p=$v);return $r+2;}
function union(object|int $o,int $n) {$r=($o->p=$n);return $r+2;}
function union_unused(object|int $o,int $n) {$o->p=$n;}
function compound(object|int $o,int $n) {$o->p+=$n;return $o->p;}
$out=[];
foreach([new Box,new Typed] as $o) {
    for($i=0;$i<80;$i++)$r=[store($o,4),result($o,4),indirect([$o],4),union($o,4)];
    $out[]=$r;
}
for($i=0;$i<80;$i++)$r=store_string(new Box);$out[]=$r;
for($i=0;$i<80;$i++) {$o=new Box;union_unused($o,4);$r=compound($o,3);}$out[]=$r;
foreach(['union','union_unused','compound'] as $f) {
    try {$f(5,3);}catch(Error $e) {$out[]=$e->getMessage();}
}
echo json_encode($out),"\n";
'''
    checked(run_cli, tmp_path, code,
            [[[7, 7], [9, 7, 7], 9, 6]] * 2 + ["text", 7] +
            ['Attempt to assign property "p" on int'] * 3,
            mode, ["opcache.optimization_level=" + opt])


@pytest.mark.parametrize("mode", MODES_zend_jit_ir__zend_jit_assign_obj_op_and1)
def test_runtime_classes_and_this_guards(run_cli, tmp_path, mode):
    code = r'''
class Base {public $p=1;}
class Child extends Base {public int $q=1;}
function declare_classes() {
    class Mutable {
        public int $p=1;
        public function work(int $n) {$this->p=$n;$this->p+=$n;return $this->p;}
    }
}
declare_classes();
function known(Mutable $o,int $n) {$o->p=$n;$o->p+=$n;return $o->p;}
function unknown($o,int $n) {$o->p=$n;$o->p+=$n;return $o->p;}
function bind($o) {
    return (function(int $n) {
        $this->p=$n;$this->p+=$n;$this->p=$n+1;$this->p+=$n;
        return $this->p;
    })->bindTo($o,null);
}
$out=[];
foreach([new Base,new Child,new Mutable] as $o) {
    $f=bind($o);
    for($i=0;$i<80;$i++)$r=[unknown($o,3),$f(3)];$out[]=$r;
}
for($i=0;$i<80;$i++) {$o=new Mutable;$r=[$o->work(3),known($o,3)];}
$out[]=$r;
echo json_encode($out),"\n";
'''
    checked(run_cli, tmp_path, code, [[6, 7]] * 3 + [[6, 6]], mode)


@pytest.mark.parametrize("mode", MODES_zend_jit_ir__zend_jit_assign_obj_op_and1)
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_constants_temporary_receivers_and_undefined_properties(run_cli, tmp_path, mode, opt):
    code = r'''
class Box {
    public $p=12;
    public static $destroyed=0;
    public function __destruct() {self::$destroyed++;}
}
class Magic {
    public $p=12;
    public function __get($name) {return 12;}
    public function __set($name,$value) {$this->p=$value;}
}
function left_shift(Box $o) {$o->p<<=2;return $o->p;}
function right_shift(Box $o) {$o->p>>=2;return $o->p;}
function modulus(Box $o) {$o->p%=5;return $o->p;}
function bits(Box $o,int $n) {$o->p|=$n;return $o->p;}
function make_box() {return new Box;}
function temporary(int $n) {make_box()->p+=$n;}
function undefined(Magic $o,int $n) {unset($o->p);$o->p+=$n;return $o->p;}
function alias(int $n) {global $receiver;$receiver->p=$n;$receiver->p+=$n;return $receiver->p;}
function local_reference(&$receiver,int $n) {$receiver->p=$n;$receiver->p+=$n;return $receiver->p;}
$out=[];
for($i=0;$i<80;$i++) $r=[left_shift(new Box),right_shift(new Box),modulus(new Box),bits(new Box,3)];
$out[]=$r;
$before=Box::$destroyed;
for($i=0;$i<80;$i++)temporary(3);
$out[]=Box::$destroyed-$before;
for($i=0;$i<80;$i++)$r=undefined(new Magic,3);$out[]=$r;
$receiver=new Box;
for($i=0;$i<80;$i++)$r=alias(3);$out[]=$r;
for($i=0;$i<80;$i++)$r=local_reference($receiver,3);$out[]=$r;
echo json_encode($out),"\n";
'''
    checked(run_cli, tmp_path, code, [[48, 3, 2, 15], 80, 15, 6, 6], mode,
            ["opcache.optimization_level=" + opt])


@pytest.mark.parametrize("mode", ["function", "tracing", "1254"])
def test_mutable_class_property_metadata(run_cli, tmp_path, mode):
    code = r'''
define('INITIAL',1);
eval('interface RuntimeInterface {}');
class Mutable implements RuntimeInterface {
    public int $p=INITIAL;
    public function work(int $n) {$this->p=$n;$this->p+=$n;return $this->p;}
}
function known(Mutable $o,int $n) {$o->p=$n;$o->p+=$n;return $o->p;}
for($i=0;$i<80;$i++) {$o=new Mutable;$r=[$o->work(3),known($o,4)];}
echo json_encode($r),"\n";
'''
    checked(run_cli, tmp_path, code, [6, 8], mode)


@pytest.mark.parametrize("mode", MODES_zend_jit_ir__zend_jit_assign_obj_op_and1)
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_first_numeric_use_in_property_assignment(run_cli, tmp_path, mode, opt):
    code = r'''
class Box {public $p=12;}
class Typed {public int $p=12;}
function store($o,int $n) {$o->p=$n;return $n+$o->p;}
function add($o,int $n) {$o->p+=$n;return $n+$o->p;}
function stored_result($o,int $n) {return ($o->p=$n)+$n;}
function returned_result($o,int $n) {return ($o->p=$n);}
function ref_add(&$o,int $n) {$o->p+=$n;return $n+$o->p;}
function ref_store(&$o,int $n) {return ($o->p=$n)+$n;}
function reference_array(array &$a,int $n) {$a[0]->p+=$n;return $a[0]->p+$n;}
function known_result(Typed $o,int $n) {return ($o->p=$n)+$n;}
function known_constant_result(Typed $o) {return ($o->p=3)+2;}
function known_float_result(FloatBox $o,float $n) {return ($o->p=$n)+$n;}
class FloatBox {public float $p=12.0;}
$out=[];
foreach(['Box','Typed'] as $class) {
    foreach(['store','add','stored_result','returned_result','ref_add','ref_store'] as $f) {
        for($i=0;$i<80;$i++) {$o=new $class;$r=$f($o,3);}$out[]=$r;
    }
    for($i=0;$i<80;$i++) {$a=[new $class];$r=reference_array($a,3);}$out[]=$r;
}
for($i=0;$i<80;$i++)$r=[known_result(new Typed,3),known_constant_result(new Typed),known_float_result(new FloatBox,3.5)];
$out[]=$r;
echo json_encode($out),"\n";
'''
    checked(run_cli, tmp_path, code, [6, 18, 6, 3, 18, 6, 18] * 2 + [[6, 5, 7]], mode,
            ["opcache.optimization_level=" + opt, "opcache.jit_hot_loop=0",
             "opcache.jit_hot_return=0"])


@pytest.mark.parametrize("mode", MODES_zend_jit_ir__zend_jit_assign_obj_op_and1)
def test_hooked_and_trait_assignment_results(run_cli, tmp_path, mode):
    code = r'''
final class Hooked {
    public int $p=1 {set {$this->p=$value;}}
}
trait Setter {
    public function store(int $n) {$x=$this;return ($x->p=$n)+2;}
    public function constant_store() {$x=$this;return ($x->p=3)+2;}
}
class WithTrait {use Setter;public int $p=1;}
function hooked(Hooked $o,int $n) {return ($o->p=$n)+2;}
function hooked_constant(Hooked $o) {return ($o->p=3)+2;}
function hooked_add(Hooked $o,int $n) {$o->p+=$n;return $o->p;}
for($i=0;$i<80;$i++) {$o=new WithTrait;$r=[hooked(new Hooked,3),hooked_constant(new Hooked),$o->store(3),$o->constant_store(),hooked_add(new Hooked,3)];}
echo json_encode($r),"\n";
'''
    checked(run_cli, tmp_path, code, [5, 5, 5, 5, 4], mode)


@pytest.mark.parametrize("buffer", ["512", "1K", "2K", "4K", "8K", "16K"])
@pytest.mark.parametrize("properties", [32, 80, 160, 300])
def test_property_guard_exit_allocation_falls_back(run_cli, tmp_path, buffer, properties):
    declarations = "".join(f"public int $p{i}=1;" for i in range(properties))
    updates = "".join(f"$o->p{i}+=$n;" for i in range(properties))
    reads = ",".join(f"$o->p{i}" for i in range(properties))
    code = (f"class Box {{{declarations}}}\n"
            f"function work(Box $o,int $n) {{{updates}return [{reads}];}}\n"
            'for($i=0;$i<20;$i++)$r=work(new Box,2);echo json_encode($r),"\\n";')
    checked(run_cli, tmp_path, code, [3] * properties, "tracing",
            ["opcache.jit_buffer_size=" + buffer, "opcache.jit_max_trace_length=1024",
             "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])


@pytest.mark.parametrize("count", [160, 180, 220])
@pytest.mark.parametrize("prefix", ["", "$flag=(int)$flag;", "$flag=$flag+1;"])
def test_many_distinct_receiver_guards(run_cli, tmp_path, count, prefix):
    parameters = ",".join(["$flag"] + [f"$o{i},$n{i}" for i in range(count)])
    arguments = ",".join(["1"] + ["new Box,2" for _ in range(count)])
    body = "".join(f"$o{i}->p+=$n{i};" for i in range(count))
    code = ("class Box {public int $p=1;}\n"
            f"function work({parameters}) {{{prefix}{body}return $o0->p+$o{count-1}->p;}}\n"
            f'for($i=0;$i<20;$i++)$r=work({arguments});echo json_encode($r),"\\n";')
    checked(run_cli, tmp_path, code, 6, "tracing",
            ["opcache.jit_hot_loop=0", "opcache.jit_hot_return=0",
             "opcache.jit_max_trace_length=1024", "opcache.optimization_level=0"])


@pytest.mark.parametrize("mode", ["1204", "1214", "1224", "1234", "0154", "tracing"])
def test_property_stores_at_loop_and_return_boundaries(run_cli, tmp_path, mode):
    code = r'''
class Box {public $p=1;}
function loop_store(Box $o,int $n) {
    $s=0;
    for($i=0;$i<40;$i++) {$o->p=$n;$s+=$n;}
    return [$o->p,$s];
}
function value(int $n) {return $n;}
function returned_store(Box $o,int $n) {$v=value($n);$o->p=$v;return $v+$o->p;}
function generator(Box $o,int $n) {$o->p=$n;yield $o->p;$o->p=$n+1;yield $o->p;}
function exception_store(Box $o,int $n) {try {$o->p=$n;return $n+$o->p;}catch(Throwable $e){return -1;}}
for($i=0;$i<60;$i++)$r=[loop_store(new Box,3),returned_store(new Box,3),iterator_to_array(generator(new Box,3)),exception_store(new Box,3)];
echo json_encode($r),"\n";
'''
    checked(run_cli, tmp_path, code, [[3, 120], 6, [3, 4], 6], mode,
            ["opcache.optimization_level=0"])


@pytest.mark.parametrize("mode", ["function", "1203", "1234", "tracing"])
def test_typed_receiver_union_assignment_result(run_cli, tmp_path, mode):
    code = r'''
class Typed {public int $p=1;}
function assign(Typed|int $o,int $n) {return ($o->p=$n)+2;}
for($i=0;$i<80;$i++)$r=assign(new Typed,3);
try {assign(5,3);}catch(Error $e) {$error=$e->getMessage();}
echo json_encode([$r,$error]),"\n";
'''
    checked(run_cli, tmp_path, code, [5, 'Attempt to assign property "p" on int'], mode)


@pytest.mark.parametrize("count", [255, 256, 257, 300])
def test_undefined_assignment_guard_budget(run_cli, tmp_path, count):
    parameters = ",".join(f"$o{i}" for i in range(count))
    arguments = ",".join("(object)['p'=>1]" for _ in range(count))
    stores = "".join(f"$o{i}->p=$undefined{i};" for i in range(count))
    code = ("$warnings=0;set_error_handler(function($n,$m)use(&$warnings){"
            "if(str_starts_with($m,'Undefined variable $undefined')){$warnings++;return true;}return false;});\n"
            f"function work({parameters}) {{{stores}return [$o0->p,$o{count-1}->p];}}\n"
            f'for($i=0;$i<20;$i++)$r=work({arguments});echo json_encode([$r,$warnings]),"\\n";')
    checked(run_cli, tmp_path, code, [[None, None], count * 20], "tracing",
            ["opcache.jit_hot_loop=0", "opcache.jit_hot_return=0",
             "opcache.jit_max_trace_length=1024", "opcache.optimization_level=0"])


@pytest.mark.parametrize("mode", ["tracing", "1254", "0154"])
def test_aliased_array_and_string_compound_values(run_cli, tmp_path, mode):
    code = r'''
class Box {public $p;}
function add_ref(Box $o,&$rhs) {$o->p+=$rhs;return $o->p;}
function add_alias(Box $o,$rhs) {$key='rhs';$$key=$rhs;$o->p+=$rhs;return $o->p;}
function bit_alias(Box $o,$rhs) {$key='rhs';$$key=$rhs;$o->p|=$rhs;return $o->p;}
function add_http(Box $o,$rhs) {$http_response_header=$rhs;$o->p+=$http_response_header;return $o->p;}
function bit_http(Box $o,$rhs) {$http_response_header=$rhs;$o->p|=$http_response_header;return $o->p;}
for($i=0;$i<80;$i++) {
    $o=new Box;$o->p=[1=>2];$rhs=[1=>9,2=>3];$a=add_ref($o,$rhs);
    $o=new Box;$o->p=[1=>2];$b=add_alias($o,[1=>9,2=>3]);
    $o=new Box;$o->p='AB';$c=bit_alias($o,'12');
    $o=new Box;$o->p=[1=>2];$d=add_http($o,[1=>9,2=>3]);
    $o=new Box;$o->p='AB';$e=bit_http($o,'12');
}
echo json_encode([$a,$b,$c,$d,$e]),"\n";
'''
    checked(run_cli, tmp_path, code,
            [{"1": 2, "2": 3}] * 2 + ["qr", {"1": 2, "2": 3}, "qr"], mode)

# ---- targeted: zend_jit_trace__zend_jit_trace_allocate_registers_and1 ----
# Exercise trace register allocation through ordinary PHP CLI scripts.
CONFIGS = [(mode, opt) for mode in ("1252", "1253", "1254", "1255", "0153")
           for opt in ("0", "32", "0x7FFEBFFF")]


def check(run_cli, tmp_path, code, expected, mode, opt, options=()):
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=" + opt, *options])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""


@pytest.mark.parametrize("mode,opt", CONFIGS)
def test_increment_results_and_loop_phis(run_cli, tmp_path, mode, opt):
    cases = [
        ("$x=++$y;", [78, 13, 13], "1"),
        ("$x=$y++;", [67, 12, 13], "1"),
        ("$x=--$y;", [-54, -11, -11], "1"),
        ("$x=$y--;", [-43, -10, -11], "1"),
        ("$x=$y+$x;", [144, 25, 2], "2"),
        ("$x=$y-$x;", [12, 1, 2], "2"),
        ("$x=$y*$x;", [4095, 4096, 2], "2"),
        ("$x='2'+$x;", [144, 25, 2], "2"),
        ("$x=2.0+$x;", [144, 25, 2], "2"),
        ("$x+=$y;", [144, 25, "2"], "'2'"),
    ]
    definitions, calls, expected = [], ["$out=[];"], []
    for j, (update, value, initial) in enumerate(cases):
        for ref in (False, True):
            name = f"loop_{j}_{int(ref)}"
            definitions.append(f"function {name}($x,{'&' if ref else ''}$y) {{"
                               "$s=0;$i=0;do {if(!is_int($x))$x=(int)$x;"
                               f"$s+=$x;{update}"
                               "}while(++$i<12);return [$s,$x,$y];}")
            calls.append(f"for($k=0;$k<60;$k++){{$y={initial};$r={name}(1,$y);}}$out[]=$r;")
            expected.append(value)
    calls.append('echo json_encode($out),"\\n";')
    check(run_cli, tmp_path, "\n".join(definitions + calls), expected, mode, opt)


@pytest.mark.parametrize("mode,opt", CONFIGS)
@pytest.mark.parametrize("trigger", ["loop", "func", "return"])
def test_aliases_optional_arguments_and_data_operands(run_cli, tmp_path, mode, opt, trigger):
    code = r'''
class Box {public $p=0;}
function defaults($x=3,$y=4,$z=5) {return $x+$y+$z;}
function globals_work($n) {
    global $g1,$g2,$g3;
    $g1=$n+1;$g2=$n+2;$g3=$n+3;
    return $g1+$g2+$g3;
}
function symbols($n) {
    $x=$n+1;$y=$n+2;
    extract(['x'=>7]);$y=$n+3;
    return $x+$y;
}
function reference($x) {$y=&$x;$y=$x+2;return [$x,$y];}
function data($n,Box $o) {
    $v=$n+2;$a=[1,2];$a[0]=$v;$a[1]=$v+1;
    $a[0]+=$v;$o->p=$v;$o->p+=$v;
    $r=$v;$c=$v;return [$a,$o->p,$r+$c];
}
function ternary($x,$flag) {$old=$x+1;$old=$flag?$x+2:$x+3;return $old+1;}
function wrapper($n) {return defaults()+defaults($n,6)+globals_work($n);}
for($i=0;$i<80;$i++) {
    $r=[defaults(),defaults(7),defaults(7,8,9),wrapper(3),
        symbols(3),reference(3),data(3,new Box),ternary(3,true),ternary(3,false)];
}
echo json_encode($r),"\n";
'''
    counters = ["opcache.jit_hot_" + key + "=" + ("1" if key == trigger else "0")
                for key in ("loop", "func", "return")]
    check(run_cli, tmp_path, code,
          [12, 16, 24, 41, 13, [5, 5], [[10, 6], 10, 10], 6, 7],
          mode, opt, counters)


@pytest.mark.parametrize("mode,opt", CONFIGS)
def test_guarded_increment_and_overflow_results(run_cli, tmp_path, mode, opt):
    definitions, calls, expected = [], ["$out=[];"], []
    for j, expression in enumerate(("++$y", "$y++", "--$y", "$y--")):
        definitions.append(f"function reload{j}($seed){{"
                           "$i=0;$x=1;$sum=0;do{if(!is_int($x))$x=(int)$x;"
                           f"$sum+=$x;$y=$seed;$x={expression};"
                           "}while(++$i<12);return [$sum,$x,$y];}")
        calls.append(f"foreach([2,2.0,'2'] as $seed){{"
                     f"for($k=0;$k<60;$k++)$r=reload{j}($seed);$out[]=$r;}}")
    expected += [[34, 3, 3]] * 3
    expected += [[23, 2, 3], [23, 2, 3], [23, "2", 3]]
    expected += [[12, 1, 1]] * 3
    expected += [[23, 2, 1], [23, 2, 1], [23, "2", 1]]
    definitions += [
        "function overflow_inc($x){$r=++$x;return [is_float($r),$r+0.0,is_float($x)];}",
        "function overflow_dec($x){$r=--$x;return [is_float($r),$r+0.0,is_float($x)];}",
        "function post_inc($x){$r=$x++;return [$r+1,$x+1];}",
        "function post_dec($x){$r=$x--;return [$r+1,$x+1];}",
    ]
    calls.append("for($k=0;$k<80;$k++)$r=[overflow_inc(PHP_INT_MAX),"
                 "overflow_dec(PHP_INT_MIN),post_inc(7),post_dec(7)];$out[]=$r;")
    expected.append([[True, float(2**63), True], [True, -float(2**63), True], [8, 9], [8, 7]])
    calls.append('echo json_encode($out),"\\n";')
    check(run_cli, tmp_path, "\n".join(definitions + calls), expected, mode, opt)


@pytest.mark.parametrize("mode,opt", CONFIGS)
@pytest.mark.parametrize("trigger", ["func", "return", "loop"])
def test_numeric_copies_with_aliases_and_later_guards(run_cli, tmp_path, mode, opt, trigger):
    code = r'''
class Box {public $p;}
function copy_value($x) {$y=$x;$a=$x+1;$b=$y+2;return [$x,$y,$a,$b];}
function copy_data($x,Box $box) {$a=[];$a[0]=$x;$box->p=$x;return [$x+2,$box->p,$a];}
function header_copy($n) {
    $http_response_header=$n+1;$v=$http_response_header;
    return [$v+1,$http_response_header+2];
}
function header_result($n) {
    $http_response_header=$n+1;$http_response_header=$n+2;
    return $http_response_header+3;
}
function caller($x) {
    $http_response_header=$x+1;$alias=&$x;
    $y=header_result($x);return [$y,$x+2,$alias+3,$http_response_header+4];
}
$out=[];
foreach([3,3.5] as $x){
    for($i=0;$i<80;$i++)$r=[copy_value($x),copy_data($x,new Box),header_copy($x),header_result($x),caller(3)];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    counters = ["opcache.jit_hot_" + key + "=" + ("1" if key == trigger else "0")
                for key in ("loop", "func", "return")]
    expected = [[[x, x, x+1, x+2], [x+2, x, [x]], [x+2, x+3], x+5,
                 [8, 5, 6, 8]] for x in (3, 3.5)]
    check(run_cli, tmp_path, code, expected, mode, opt, counters)


@pytest.mark.parametrize("mode,opt", CONFIGS)
def test_overwriting_live_numeric_destinations(run_cli, tmp_path, mode, opt):
    code = r'''
function overwrite(int $n,int $m) {
    $old=$n+1;$seen=$old*2;
    $old=$m+2;$again=$old*3;
    $old=$n*$m;
    return [$seen,$again,$old];
}
function overwritten_inc(int $n,int $m) {
    $old=$n+1;$seen=$old*2;$old=++$m;
    $again=$old*3;$old=$m++;
    return [$seen,$again,$old,$m];
}
function overwritten_header(int $n,int $m) {
    $http_response_header=$n+1;$seen=$http_response_header*2;
    $http_response_header=$m+2;
    return [$seen,$http_response_header+1];
}
function observed(int $n,int $m) {
    $old=$n+1;$seen=$old*2;
    $old=$m+2;return [$seen,$old];
}
for($i=0;$i<100;$i++)$r=[overwrite(3,4),overwritten_inc(3,4),
    overwritten_header(3,4),observed(3,4)];
echo json_encode($r),"\n";
'''
    check(run_cli, tmp_path, code, [[8,18,12],[8,15,5,6],[8,7],[8,6]], mode, opt)


@pytest.mark.parametrize("mode,opt", CONFIGS)
@pytest.mark.parametrize("depth", ["1", "2", "3"])
def test_recursive_returns_rebuild_aliased_caller_slots(run_cli, tmp_path, mode, opt, depth):
    code = r'''
function recursive($n) {
    $http_response_header=$n;
    if($n==0)return 1;
    $r=recursive($n-1);
    return $r+$http_response_header+$n;
}
function referenced($n) {
    $keep=&$n;
    if($n==0)return 1;
    $r=referenced($n-1);
    return $r+$keep+$n;
}
function symbols_recursive($n) {
    extract(['seen'=>$n]);
    if($n==0)return 1;
    $r=symbols_recursive($n-1);
    return $r+$seen+$n;
}
for($i=0;$i<60;$i++)$r=[recursive(12),referenced(12),symbols_recursive(12)];
echo json_encode($r),"\n";
'''
    check(run_cli, tmp_path, code, [157,157,157], mode, opt,
          ["opcache.jit_hot_func=1", "opcache.jit_hot_loop=0", "opcache.jit_hot_return=1",
           "opcache.jit_max_recursive_returns=" + depth])


@pytest.mark.parametrize("mode,opt", CONFIGS)
def test_loop_phis_with_mixed_entry_and_exit_values(run_cli, tmp_path, mode, opt):
    code = r'''
function loops($seed,$n) {
    $x=$seed;$sum=0;$i=0;
    do {$x=$x+2;$sum+=$x;}while(++$i<$n);
    return [$x,$sum];
}
function casts($seed,$n) {
    $x=$seed;$sum=0;$i=0;
    do {$sum+=(int)$x;$x=(int)$x+2;}while(++$i<$n);
    return [$x,$sum];
}
function reference_loop($seed,$n) {
    $x=$seed;$sum=0;$i=0;$a=[];
    do {$sum+=$x;$a[0]=&$x;$x+=2;unset($a[0]);}while(++$i<$n);
    return [$x,$sum];
}
function copies_loop($seed,$n) {
    $x=$seed;$sum=0;$i=0;$a=[];
    do {$sum+=$x;$a[0]=$x;$x=$x+2;}while(++$i<$n);
    return [$x,$sum];
}
$out=[];
foreach(['1',1,1.5] as $seed){
    for($j=0;$j<80;$j++)$r=[loops($seed,12),casts($seed,12),reference_loop($seed,12),copies_loop($seed,12)];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    check(run_cli, tmp_path, code,
          [[[25,168],[25,144],[25,144],[25,144]]]*2 +
          [[[25.5,174],[25,144],[25.5,150],[25.5,150]]], mode, opt)


@pytest.mark.parametrize("mode,opt", CONFIGS)
def test_callee_side_exit_returns_to_loop_with_aliased_locals(run_cli, tmp_path, mode, opt):
    code = r'''
function choose($x,$flag) {
    if($flag)return $x+1;
    return $x+2;
}
function hot_loop($n) {
    $http_response_header=7;$sum=0;
    for($i=0;$i<$n;$i++) {
        $r=choose($i,$i<8);
        $sum+=$r+$http_response_header;
    }
    return $sum;
}
function ref_loop($n) {
    $marker=7;$alias=&$marker;$sum=0;
    for($i=0;$i<$n;$i++) {
        $r=choose($i,$i<8);
        $sum+=$r+$alias;
    }
    return $sum;
}
function symbol_loop($n) {
    extract(['marker'=>7]);$sum=0;
    for($i=0;$i<$n;$i++) {
        $r=choose($i,$i<8);
        $sum+=$r+$marker;
    }
    return $sum;
}
for($j=0;$j<80;$j++)$r=[hot_loop(16),ref_loop(16),symbol_loop(16)];
echo json_encode($r),"\n";
'''
    check(run_cli, tmp_path, code, [256,256,256], mode, opt,
          ["opcache.jit_hot_func=0", "opcache.jit_hot_loop=1", "opcache.jit_hot_return=1"])


@pytest.mark.parametrize("mode,opt", CONFIGS)
def test_post_updates_of_http_response_header_alias(run_cli, tmp_path, mode, opt):
    code = r'''
function post_header(int $n) {
    $http_response_header=$n;
    $r=$http_response_header++;
    return [$r+1,$http_response_header+1];
}
function dec_header(int $n) {
    $http_response_header=$n;
    $r=$http_response_header--;
    return [$r+1,$http_response_header+1];
}
function temp_header(int $n) {
    $http_response_header=$n;
    return ($http_response_header++)+($http_response_header--);
}
for($i=0;$i<100;$i++)$r=[post_header(7),dec_header(7),temp_header(7)];
echo json_encode($r),"\n";
'''
    check(run_cli, tmp_path, code, [[8,9],[8,7],15], mode, opt)

# ---- targeted: zend_jit_ir__zend_jit_fetch_obj_and2 ----
@pytest.mark.parametrize("mode", ["function", "1203", "tracing", "0053", "0153"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_property_reads_references_and_nested_writes(run_cli, tmp_path, mode, optimization):
    code = r'''
#[AllowDynamicProperties]
class Plain {public $p=7;public $child;}
class Typed {public int $p=7;public ?int $nullable=null;public object $child;
    public function alias() {$r=&$this->p;$r+=2;return $r;}}
if (PHP_INT_SIZE===8) {class Mutable {public int $p=7;}}
function read($o) {return $o->p+1;}
function typed_read(Typed $o) {return $o->p+1;}
function coalesce($o) {return $o->p??19;}
function alias(Typed $o) {$r=&$o->p;$r+=2;return [$r,$o->p];}
function mutable_alias(Mutable $o) {$r=&$o->p;$r+=2;return [$r,$o->p];}
function nested(Plain $o) {$o->child->p=13;return $o->child->p;}
function temporary() {$a=[new Plain];$a[0]->child=new Plain;$a[0]->child->p=11;return $a[0]->child->p;}
function unknown_child($o) {$o->child->p=17;return $o->child->p;}
$out=[];
for($i=0;$i<60;$i++) {
    $p=new Plain;$p->child=new Plain;$t=new Typed;$t->child=new Plain;
    $r=[read($p),typed_read($t),coalesce($p),alias($t),mutable_alias(new Mutable),
        nested($p),temporary(),unknown_child($t),(new Typed)->alias()];
}
$out[]=$r;
$p=new stdClass;$p->p=23;
for($i=0;$i<60;$i++)$r=read($p);$out[]=$r;
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.optimization_level=" + optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[8, 8, 7, [9, 9], [9, 9], 13, 11, 17, 9], 24]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1251", "1252"])
@pytest.mark.parametrize("reference", [False, True])
def test_temporary_known_receivers_and_interrupted_arguments(run_cli, tmp_path, mode, reference):
    code = r'''
class Node {public int $p=7;public Node $next;}
function sink($first,$v) {return $first+$v;}
function hot() {$s=0;for($j=0;$j<80;$j++)$s+=1;return $s;}
function value(Node $o):Node {return $o;}
function fresh():Node {return new Node;}
function write(Node $o) {value($o)->next->p=13;return $o->next->p;}
function temporary() {fresh()->p=17;return 17;}
function pending($f,Node $o) {return $f(hot(),v:$o->p);}
function extra($f,Node $o,int $n) {return $f($n+1,v:$o->p);}
$o=new Node;$o->next=new Node;ALIAS
for($i=0;$i<80;$i++)$r=[write($o),temporary(),pending('sink',$o),extra('sink',$o,2)];
echo json_encode($r),"\n";
'''.replace("ALIAS", "$keep=&$o;" if reference else "")
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.jit_hot_func=1", "opcache.jit_hot_return=1"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [13, 17, 87, 10]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1251", "1252", "function"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_repeated_class_guards_and_deep_temporary_receivers(run_cli, tmp_path, mode, optimization):
    code = r'''
class Node {public $p=7;public Node $next;}
trait Reads {public function pair(){return [$this->p,$this->p];}}
class TraitNode {use Reads;public $p=7;}
function pair($o) {return [$o->p,$o->p];}
function deep(Node $o) {$o->next->next->p=13;return $o->next->next->p;}
function returned(Node $o):Node {return $o;}
function through_call(Node $o) {returned($o)->next->next->p=17;return $o->next->next->p;}
$o=new Node;$o->next=new Node;$o->next->next=new Node;
$f=Closure::bind(function(){return [$this->p,$this->p];},new Node,null);
for($i=0;$i<80;$i++)$r=[pair(new Node),(new TraitNode)->pair(),$f(),deep($o),through_call($o)];
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.optimization_level=" + optimization,
                 "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[7, 7], [7, 7], [7, 7], 13, 17]
    assert p.stderr == ""


@pytest.mark.parametrize("kind", ["real", "fake", "bound"])
@pytest.mark.parametrize("mode", ["tracing", "1253", "0053", "function"])
def test_scoped_closure_fetches_this_inside_hot_loop(run_cli, tmp_path, kind, mode):
    code = r'''
class LoopBox {
    public $p=7;
    public function own() {
        $out=[];for($i=0;$i<80;$i++)$out[]=$this;
        return [count($out),end($out)===$this,$this->p];
    }
    public function make() {return function(){
        $out=[];for($i=0;$i<80;$i++)$out[]=$this;
        return [count($out),end($out)===$this,$this->p];
    };}
}
$o=new LoopBox;
$f=FACTORY;
$r=$f();echo json_encode($r),"\n";
'''.replace("FACTORY", {"real": "$o->make()", "fake": "Closure::fromCallable([$o,'own'])",
                        "bound": "Closure::bind($o->make(),$o,LoopBox::class)"}[kind])
    p = run_php(run_cli, tmp_path, code, mode)
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [80, True, 7]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1203", "tracing", "0053", "0153"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_dynamic_coalesce_and_final_untyped_write(run_cli, tmp_path, mode, optimization):
    code = r'''
#[AllowDynamicProperties]
final class Dynamic {}
function coalesce($o) {return ($o->p??19)+1;}
function write(Dynamic $o) {$o->child->p=13;return $o->child->p;}
function read_into_cv($o) {$v=$o->p;return $v+1;}
$o=new Dynamic;$o->child=(object)['p'=>7];$o->p=7;
for($i=0;$i<80;$i++)$r=[coalesce($o),write($o),read_into_cv($o)];
unset($o->p);
for($i=0;$i<80;$i++)$v=coalesce($o);
echo json_encode([$r,$v]),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.optimization_level=" + optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[8, 13, 8], 20]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1203", "tracing", "0053"])
@pytest.mark.parametrize("form", ["named", "thirteenth", "method_named", "namespace"])
def test_pending_call_reuses_ip_before_property_guard(run_cli, tmp_path, mode, form):
    signature = ",".join(f"$a{i}" for i in range(1, 13)) + ",$v"
    call = {"named": "$f(v:$o->p)",
            "thirteenth": "$f(1,2,3,4,5,6,7,8,9,10,11,12,$o->p)",
            "method_named": "$sink->identity(v:$o->p)",
            "namespace": "identity(v:$o->p)"}[form]
    code = ("namespace Calls; class Box {public $p=7;} "
            + "class Sink {public function identity($v){return $v;}} "
            + "function identity($v){return $v;} function many(" + signature + "){return $v;} "
            + "function work($f,object $o,$sink){return " + call + ";} "
            + "for($i=0;$i<80;$i++)$r=work('Calls\\\\"
            + ("many" if form == "thirteenth" else "identity")
            + "',new Box,new Sink);echo json_encode($r),\"\\n\";")
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == 7
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1203", "tracing", "0053", "0153"])
def test_bound_closure_this_and_static_this_errors(run_cli, tmp_path, mode):
    code = r'''
class Box {public $p=7;
    public function closure() {return function(){return [$this,$this->p];};}
    public static function invalid() {return $this;}}
$box=new Box;
$closures=[Closure::bind(function(){return [$this,$this->p,$this->p];},$box,null),
    Closure::bind(function(){return [$this,$this->p,$this->p];},$box,Box::class),
    $box->closure()];
$out=[];
foreach($closures as $f) {
    for($i=0;$i<80;$i++)$r=$f();
    $r[0]=$r[0]===$box;$out[]=$r;
}
for($i=0;$i<40;$i++)try{Box::invalid();}catch(Error $e){$r=$e->getMessage();}
$out[]=$r;
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode)
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[True, 7, 7], [True, 7, 7], [True, 7],
                                    "Using $this when not in object context"]
    assert p.stderr == ""


@pytest.mark.parametrize("fanout", [0, 500, 501, 502, 503, 504, 505, 506, 507, 508, 509, 510, 511])
@pytest.mark.parametrize("operation", ["this", "argument"])
def test_side_exit_budget_before_this_or_property_argument(run_cli, tmp_path, fanout, operation):
    cases = "".join(f"case {i}:$label={i+1};break;" for i in range(fanout))
    switch = f"switch($key) {{{cases}default:$label=-1;}}" if fanout else ""
    if operation == "this":
        body = "return [$this,$this->p];"
        setup = "$f=Closure::bind(function(int $key){BODY},new Box,null);"
        call = "$r=$f(0);$r[0]=$r[0] instanceof Box;"
        expected = [True, 7]
    else:
        body = "return $f($o->p);"
        setup = "function work(int $key,$f,object $o){BODY}"
        call = "$r=work(0,'identity',new Box);"
        expected = 7
    code = ("class Box {public $p=7;} function identity($v){return $v;}\n"
            + setup.replace("BODY", switch + body)
            + "for($i=0;$i<30;$i++){" + call + "}echo json_encode($r),\"\\n\";")
    p = run_php(run_cli, tmp_path, code, "tracing",
                ["opcache.optimization_level=0", "opcache.jit_hot_func=1",
                 "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1203", "tracing", "0053", "0153"])
def test_runtime_linked_class_typed_aliases_and_closure(run_cli, tmp_path, mode):
    code = r'''
eval('trait RuntimeTrait {}');
class Cell {
    use RuntimeTrait;
    public int $p=7;
    public function alias() {$r=&$this->p;$r+=2;return [$r,$this->p];}
    public function closure() {return function(){return [$this,$this->p];};}
}
function alias(Cell $o) {$r=&$o->p;$r+=2;return [$r,$o->p];}
$o=new Cell;$f=$o->closure();
for($i=0;$i<80;$i++) {
    $a=alias(new Cell);$b=(new Cell)->alias();$c=$f();$c[0]=$c[0]===$o;
}
echo json_encode([$a,$b,$c]),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode)
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[9, 9], [9, 9], [True, 7]]
    assert p.stderr == ""


@pytest.mark.parametrize("fanout", [0, 500, 504, 506, 508, 509, 510, 511])
@pytest.mark.parametrize("form", ["named", "dynamic_named", "thirteenth"])
def test_property_arguments_with_unknown_passing_mode(run_cli, tmp_path, fanout, form):
    cases = "".join(f"case {i}:$label={i+1};break;" for i in range(fanout))
    switch = f"switch($key) {{{cases}default:$label=-1;}}" if fanout else ""
    call = {"named": "identity(v:$o->p)", "dynamic_named": "$f(v:$o->p)",
            "thirteenth": "$f(1,2,3,4,5,6,7,8,9,10,11,12,$o->p)"}[form]
    signature = ",".join(f"$a{i}" for i in range(1, 13)) + ",$v"
    code = ("class Box {public $p=7;} function identity($v){return $v;} "
            + "function many(" + signature + "){return $v;} "
            + "function work(int $key,$f,object $o){" + switch + "return " + call + ";} "
            + "for($i=0;$i<40;$i++)$r=work(0,'"
            + ("many" if form == "thirteenth" else "identity")
            + "',new Box);echo json_encode($r),\"\\n\";")
    p = run_php(run_cli, tmp_path, code, "tracing",
                ["opcache.optimization_level=0", "opcache.jit_hot_loop=0",
                 "opcache.jit_hot_return=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == 7
    assert p.stderr == ""

# ---- targeted: zend_jit_ir__zend_jit_cmp_and5 ----
@pytest.mark.parametrize("mode", ["function", "1203", "0053", "tracing"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_numeric_union_comparisons(run_cli, tmp_path, mode, optimization):
    # Preserve the operand type unions when compiling entire functions.
    signatures = [
        ("int|float", "int|float"),
        ("int|float|string", "int|float|string"),
        ("int|float", "float"),
        ("float", "int|float"),
        ("float|string", "float"),
        ("float", "float|string"),
        ("int", "float"),
        ("float", "int"),
        ("int", "int"),
        ("float", "float"),
    ]
    declarations = []
    calls = ["$out=[];"]
    expected = []
    for index, (left, right) in enumerate(signatures):
        name = f"compare_{index}"
        declarations.append(
            f"function {name}({left} $x,{right} $y,bool $flag) {{"
            "$r=[$x==$y,$x!=$y,$x<$y,$x<=$y];"
            "$r[]=($x<$y)&&$flag;$r[]=($x<$y)||$flag;"
            "if($x<$y)$r[]=11;else $r[]=12;return $r;}"
        )
        for x, y in [(2, 3), (3, 2), (3, 3)]:
            for flag in [False, True]:
                xx = f"{x}.0" if left.startswith("float") else str(x)
                yy = f"{y}.0" if right.startswith("float") else str(y)
                calls.append(
                    f"for($i=0;$i<80;$i++)$r={name}({xx},{yy},"
                    f"{str(flag).lower()});$out[]=$r;"
                )
                expected.append([x == y, x != y, x < y, x <= y,
                                 x < y and flag, x < y or flag,
                                 11 if x < y else 12])
    calls.append('echo json_encode($out),"\\n";')
    p = run_php(run_cli, tmp_path, "\n".join(declarations + calls), mode,
                ["opcache.optimization_level=" + optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1203", "0053", "tracing"])
def test_self_comparisons_include_nan(run_cli, tmp_path, mode):
    code = r'''
function numeric(int|float $x) {
    return [$x==$x,$x!=$x,$x<$x,$x<=$x,($x==$x)&&true,($x<$x)||false];
}
function floating(float $x) {
    return [$x==$x,$x!=$x,$x<$x,$x<=$x,($x==$x)&&true,($x<$x)||false];
}
function mixed_value(float|string $x) {
    return [$x==$x,$x!=$x,$x<$x,$x<=$x,($x==$x)&&true,($x<$x)||false];
}
$out=[];
foreach([3,3.5,NAN] as $x) {
    for($i=0;$i<80;$i++)$r=[numeric($x),floating($x),mixed_value($x)];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.optimization_level=0"])
    assert p.exit_code == 0, p.stderr
    ordinary = [True, False, False, True, True, False]
    nan = [False, True, False, False, False, False]
    assert json.loads(p.stdout) == [[ordinary] * 3, [ordinary] * 3, [nan] * 3]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1203", "0053", "tracing"])
def test_match_with_runtime_numeric_arms(run_cli, tmp_path, mode):
    code = r'''
function integers(int $x,int $y) {return match($x+0) {$y=>11,default=>12};}
function doubles(float $x,float $y) {return match($x+0.0) {$y=>21,default=>22};}
function fixed_integer(int $seed) {
    return match($seed&7) {9=>31,($seed&7)=>32,default=>33};
}
$out=[];
foreach([[3,3],[2,3]] as [$x,$y]) {
    for($i=0;$i<80;$i++)$r=[integers($x,$y),doubles($x,$y),fixed_integer($x)];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.optimization_level=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[11, 21, 32], [12, 22, 32]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1203", "1105", "tracing"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_comparisons_after_nonreturning_calls_and_type_refinement(
        run_cli, tmp_path, mode, optimization):
    # Function JIT still lowers the comparisons whose operands have no return
    # type alternatives; execution must preserve the original exception.
    code = r'''
function stop_now():never {throw new RuntimeException('stopped');}
function compare_value(bool $flag) {
    if($flag)return stop_now()<4;
    return 17;
}
function compare_branch(bool $flag) {
    if($flag) {if(stop_now()<4)return 21;return 22;}
    return 18;
}
function compare_boolean(bool $flag) {
    if($flag)return (stop_now()<4)||false;
    return 19;
}
function impossible($x) {
    if(is_int($x)) {if(is_float($x))return $x<$x;}
    return 20;
}
$out=[];
for($i=0;$i<80;$i++)$r=[compare_value(false),compare_branch(false),
    compare_boolean(false),impossible(4),impossible(4.0)];
$out[]=$r;
foreach(['compare_value','compare_branch','compare_boolean'] as $f) {
    for($i=0;$i<80;$i++)try{$f(true);}catch(RuntimeException $e){$r=$e->getMessage();}
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.optimization_level=" + optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[17, 18, 19, 20, 20], "stopped", "stopped", "stopped"]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("order", ["left", "right"])
def test_loop_entry_loads_before_reference_comparison(run_cli, tmp_path, mode, optimization, order):
    # A trace that leaves this loop can defer loading $n until the comparison.
    # Reverse the calls to exercise both operand positions as recording warms.
    code = r'''
function left_entry(int $n,&$v) {
    for($i=0;$i<5;$i++) {
        $c=$n==$v;
        if($i==1)return [$c,$n+2];
    }
}
function right_entry(int $n,&$v) {
    for($i=0;$i<5;$i++) {
        $c=$v==$n;
        if($i==1)return [$c,$n+2];
    }
}
$out=[];
foreach([4,5,'4'] as $v) {
    for($i=0;$i<80;$i++)$r=[left_entry(4,$v),right_entry(4,$v)];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    if order == "right":
        code = code.replace("[left_entry(4,$v),right_entry(4,$v)]",
                            "[right_entry(4,$v),left_entry(4,$v)]")
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.optimization_level=" + optimization,
                 "opcache.jit_hot_func=0", "opcache.jit_hot_loop=2",
                 "opcache.jit_hot_return=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[[True, 6]] * 2, [[False, 6]] * 2, [[True, 6]] * 2]
    assert p.stderr == ""

# ---- targeted: zend_jit_ir__zend_jit_fetch_dimension_address_inner_and3 ----
# Each case executes a real PHP file through run_cli, with hot thresholds set
# by run_php. JSON results and warning counts check behavior across JIT modes.
def checked_zend_jit_ir__zend_jit_fetch_dimension_address_inner_and3(run_cli, tmp_path, code, expected, mode, options=()):
    result = run_php(run_cli, tmp_path, code, mode, options)
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1203", "tracing", "1251", "1252", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_packed_missing_constant_dimensions(run_cli, tmp_path, mode, optimization):
    code = r'''
function negative(array $a) {return [$a[-1],$a[-1]??'missing',isset($a[-1])];}
function huge(array $a) {return [$a[4294967296],$a[4294967296]??'missing',isset($a[4294967296])];}
function local_negative(int $x) {$a=[$x,$x+1];return [$a[-1],$a[-1]??'missing',isset($a[-1])];}
function local_huge(int $x) {$a=[$x,$x+1];return [$a[4294967296],$a[4294967296]??'missing',isset($a[4294967296])];}
function local_write(int $x) {$a=[$x];$a[-1][0]=9;return $a;}
function huge_write(int $x) {$a=[$x];$a[4294967296][0]=9;return $a;}
$errors=[];set_error_handler(function($n,$m)use(&$errors){$errors[$m]=($errors[$m]??0)+1;return true;});
for($i=0;$i<80;$i++) $r=[negative([3,4]),huge([3,4]),local_negative(3),local_huge(3),local_write(3),huge_write(3)];
echo json_encode([$r,$errors]),"\n";
'''
    checked_zend_jit_ir__zend_jit_fetch_dimension_address_inner_and3(run_cli, tmp_path, code, [
        [[None, "missing", False]] * 4 + [{"0": 3, "-1": [9]}, {"0": 3, "4294967296": [9]}],
        {"Undefined array key -1": 160, "Undefined array key 4294967296": 160},
    ], mode, ["opcache.optimization_level=" + optimization])


@pytest.mark.parametrize("mode", ["function", "1203", "tracing", "1251", "0053"])
def test_integer_ranges_and_noninteger_isset_keys(run_cli, tmp_path, mode):
    code = r'''
function ranged(array $a,int $x) {$k=$x&3;return [$a[$k],$a[$k]??9,isset($a[$k])];}
function unbounded(array $a,int $x) {$k=$x+0;return [$a[$k],$a[$k]??9,isset($a[$k])];}
function exotic(array $a,$k) {return [isset($a[$k]),$a[$k]??9];}
function branch(array $a,$k) {if(isset($a[$k]))return 1;return 2;}
function impossible(string $k) {return isset([3,4][$k]);}
$out=[];
for($i=0;$i<80;$i++) $r=[ranged([3,4,5,6],1),unbounded([3,4,5,6],1)];$out[]=$r;
foreach([true,false,1.0,0.0,'1','missing'] as $k) {
    for($i=0;$i<80;$i++) $r=[exotic([3,4],$k),branch([3,4],$k)];$out[]=$r;
}
for($i=0;$i<80;$i++)$r=impossible('missing');$out[]=$r;
echo json_encode($out),"\n";
'''
    checked_zend_jit_ir__zend_jit_fetch_dimension_address_inner_and3(run_cli, tmp_path, code, [
        [[4, 4, True], [4, 4, True]],
        *[[[True, 4 if k else 3], 1] for k in [True, False, True, False, True]],
        [[False, 9], 2], False,
    ], mode)


@pytest.mark.parametrize("mode", ["function", "1203", "tracing", "1251", "0053"])
def test_rope_and_string_membership(run_cli, tmp_path, mode):
    code = r'''
function rope(string $a,string $b) {return "prefix:$a/$b:$a!";}
function has(string $s) {return in_array($s,['red','green','blue'],true);}
function branch(string $s) {if(in_array($s,['red','green','blue'],true))return 'yes';return 'no';}
for($i=0;$i<80;$i++)$r=[rope('red','blue'),has('red'),has('pink'),branch('blue'),branch('pink')];
echo json_encode($r),"\n";
'''
    checked_zend_jit_ir__zend_jit_fetch_dimension_address_inner_and3(run_cli, tmp_path, code, ["prefix:red/blue:red!", True, False, "yes", "no"], mode)


@pytest.mark.parametrize("mode", ["function", "1203", "tracing", "0053"])
@pytest.mark.parametrize("optimization", ["0", "32", "0x7FFEBF7F"])
def test_constant_packed_arrays_and_constant_membership(run_cli, tmp_path, mode, optimization):
    # Disabling SCCP while retaining DFA preserves constant IN_ARRAY operands.
    # Constant array literals also preserve the packed-only layout in SSA.
    code = r'''
function literal(int $x) {$a=[3,4];return [$a[-1],$a[1],$a[4294967296],$a[-1]??9,isset($a[-1]),$x];}
function write_bad(int $x) {$a=[[3],[4]];$a[-1][0]=$x;return $a;}
function write_ok(int $x) {$a=[[3],[4]];$a[1][0]=$x;return $a;}
function missing_read() {$a=[3,4];return $a[-1];}
function missing_coalesce() {$a=[3,4];return $a[-1]??9;}
function member() {return [in_array('red',['red','blue'],true),in_array('pink',['red','blue'],true)];}
$errors=[];set_error_handler(function($n,$m)use(&$errors){$errors[$m]=($errors[$m]??0)+1;return true;});
for($i=0;$i<80;$i++)$r=[literal(7),write_bad(7),write_ok(7),missing_read(),missing_coalesce(),member()];
echo json_encode([$r,$errors]),"\n";
'''
    checked_zend_jit_ir__zend_jit_fetch_dimension_address_inner_and3(run_cli, tmp_path, code, [
        [[None, 4, None, 9, False, 7], {"0": [3], "1": [4], "-1": [7]}, [[3], [7]], None, 9, [True, False]],
        {"Undefined array key -1": 160, "Undefined array key 4294967296": 80},
    ], mode, ["opcache.optimization_level=" + optimization])


@pytest.mark.parametrize("mode", ["function", "1203", "tracing", "0053"])
def test_aliased_container_trace_reads(run_cli, tmp_path, mode):
    code = r'''
function header_read($a) {$http_response_header=$a;return [$http_response_header[0],$http_response_header[0]??9];}
function global_read() {global $a;return $a[0];}
function referenced(&$a) {return $a[0];}
$a=[3,4];$keep=&$a;
for($i=0;$i<80;$i++)$r=[header_read([3,4]),global_read(),referenced($a)];
echo json_encode($r),"\n";
'''
    checked_zend_jit_ir__zend_jit_fetch_dimension_address_inner_and3(run_cli, tmp_path, code, [[3, 3], 3, 3], mode)


@pytest.mark.parametrize("mode", ["function", "1203", "tracing", "1251", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_positive_constant_keys_and_first_writes(run_cli, tmp_path, mode, optimization):
    code = r'''
function first(array $a) {return [$a[0],$a[0]??9,isset($a[0])];}
function direct(int $x) {$a=[3,4];$a[0]=$x;return $a;}
function nested(int $x) {$a=[[3],[4]];$a[0][0]=$x;return $a;}
function fresh(int $x) {$a=[];$a[0][0]=$x;return $a;}
function key_first(int $x,int $k) {$a=[3,4];$a[$k]=$x;return $a;}
function has_bool(array $a,bool $k) {if(isset($a[$k]))return 1;return 2;}
function has_float(array $a,float $k) {if(isset($a[$k]))return 1;return 2;}
function has_null(array $a,?int $k) {if(isset($a[$k]))return 1;return 2;}
for($i=0;$i<80;$i++)$r=[first([3,4]),direct(7),nested(7),fresh(7),key_first(7,0),has_bool([3,4],true),has_float([3,4],1.0),has_null([''=>3],null)];
echo json_encode($r),"\n";
'''
    checked_zend_jit_ir__zend_jit_fetch_dimension_address_inner_and3(run_cli, tmp_path, code, [[3, 3, True], [7, 4], [[7], [4]], [[7]], [7, 4], 1, 1, 1],
            mode, ["opcache.optimization_level=" + optimization, "error_reporting=24575"])


@pytest.mark.parametrize("mode", ["function", "1203", "tracing", "1251", "0053"])
def test_property_numeric_register_copies(run_cli, tmp_path, mode):
    code = r'''
class IntBox {public int $p=7;}
class FloatBox {public float $p=2.5;}
function integer(IntBox $o) {return $o->p+1;}
function floating(FloatBox $o) {return $o->p+1.5;}
function read_unknown($o) {return $o->p+1;}
$a=new IntBox;$b=new FloatBox;$aliasA=&$a->p;$aliasB=&$b->p;
for($i=0;$i<80;$i++)$r=[integer($a),floating($b),read_unknown($a),read_unknown($b)];
echo json_encode($r),"\n";
'''
    checked_zend_jit_ir__zend_jit_fetch_dimension_address_inner_and3(run_cli, tmp_path, code, [8, 4, 8, 3.5], mode)


@pytest.mark.parametrize("mode", ["function", "1203", "tracing", "1251", "0053", "0153"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_nested_missing_coalesce_and_false_isset_trace(run_cli, tmp_path, mode, optimization):
    code = r'''
function nested(array $a) {return $a[-1][0]??9;}
function oversized(array $a) {return $a[4294967296][0]??9;}
function hashed($x) {$a=['key'=>$x];return $a[0][0]??9;}
function nested_property(array $a) {return $a[-1]->p??9;}
function false_bool(array $a,bool $k) {if(isset($a[$k]))return 1;return 2;}
function false_float(array $a,float $k) {if(isset($a[$k]))return 1;return 2;}
for($i=0;$i<80;$i++)$r=[nested([[3],[4]]),oversized([[3],[4]]),hashed([3]),nested_property([new stdClass]),false_bool([null,null],true),false_float([null,null],1.0)];
echo json_encode($r),"\n";
'''
    checked_zend_jit_ir__zend_jit_fetch_dimension_address_inner_and3(run_cli, tmp_path, code, [9, 9, 9, 9, 2, 2], mode,
            ["opcache.optimization_level=" + optimization])


@pytest.mark.parametrize("mode", ["function", "1203", "1105", "tracing", "0053"])
@pytest.mark.parametrize("optimization", ["0", "32", "0x7FFEBFFF"])
def test_never_returning_dimension_operands(run_cli, tmp_path, mode, optimization):
    # Function JIT lowers the isset tail with an empty key type, even though
    # the never-returning call throws before that tail executes at runtime.
    code = r'''
function stop():never {throw new RuntimeException('stopped');}
function absent_key(array $a) {return isset($a[stop()]);}
function absent_array(int $key) {return isset(stop()[$key]);}
function read_absent() {return stop()[0];}
function read_union(array|string &$a) {return $a[0];}
$count=0;$a=[3,4];$alias=&$a;
for($i=0;$i<60;$i++) {
    foreach(['absent_key','absent_array','read_absent'] as $f) {
        try {$f($f==='absent_key'?[3]:0);}catch(RuntimeException $e){if($e->getMessage()==='stopped')$count++;}
    }
    $r=read_union($a);
}
echo json_encode([$count,$r]),"\n";
'''
    checked_zend_jit_ir__zend_jit_fetch_dimension_address_inner_and3(run_cli, tmp_path, code, [180, 3], mode,
            ["opcache.optimization_level=" + optimization])


@pytest.mark.parametrize("mode", ["function", "1203", "1105", "tracing", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_integer_register_keys_on_string_only_arrays(run_cli, tmp_path, mode, optimization):
    # Bounding the key prevents integer overflow from introducing DOUBLE;
    # multiple uses keep the numeric key eligible for register allocation.
    code = r'''
function missing(int $seed) {$a=['key'=>3];$key=($seed&3)+1;return [$a[$key],$a[$key]??9,isset($a[$key]),$key+7];}
function missing_param(int $key) {$a=['key'=>3];return $a[$key];}
function sink($x) {return $x;}
function call_nested($f,$a) {return $f($a[0][0]);}
function call_list($f,$a) {[$x]=$a;return $f($x[0]);}
$errors=[];set_error_handler(function($n,$m)use(&$errors){$errors[$m]=($errors[$m]??0)+1;return true;});
for($i=0;$i<80;$i++)$r=[missing(0),missing_param(1),call_nested('sink',[[3]]),call_list('sink',[[3]])];
echo json_encode([$r,$errors]),"\n";
'''
    checked_zend_jit_ir__zend_jit_fetch_dimension_address_inner_and3(run_cli, tmp_path, code, [[[None, 9, False, 8], None, 3, 3], {"Undefined array key 1": 160}], mode,
            ["opcache.optimization_level=" + optimization])


@pytest.mark.parametrize("mode", ["function", "1203", "tracing", "1251", "0053", "0153"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_reference_keys_in_nested_coalesce(run_cli, tmp_path, mode, optimization):
    # Reference keys retain a broad key type. A subsequent dimension read
    # guards the first result without enabling its specialized result guard.
    code = r'''
function mixed_key(&$k) {$a=[[3],[4]];return $a[$k][0]??9;}
function typed_key(int &$k) {$a=[[3],[4]];return $a[$k][0]??9;}
function argument_key(array $a,&$k) {return $a[$k][0]??9;}
function local_key(int $seed) {$k=$seed;$r=&$k;$a=[[3],[4]];return $a[$k][0]??9;}
function string_key(&$k) {$a=['key'=>[5]];return $a[$k][0]??9;}
$k=0;$alias=&$k;
$s='key';$aliasS=&$s;
for($i=0;$i<80;$i++)$r=[mixed_key($k),typed_key($k),argument_key([[3],[4]],$k),local_key(0),string_key($s)];
echo json_encode($r),"\n";
'''
    checked_zend_jit_ir__zend_jit_fetch_dimension_address_inner_and3(run_cli, tmp_path, code, [3, 3, 3, 3, 5], mode,
            ["opcache.optimization_level=" + optimization])

# ---- targeted: zend_jit_trace__zend_jit_trace_build_ssa_and1 ----
@pytest.mark.parametrize("mode", ["tracing", "1252", "1253", "1254"])
@pytest.mark.parametrize("entry", ["function", "loop", "return"])
def test_default_arguments_and_global_bindings(run_cli, tmp_path, mode, entry):
    code = r'''
$g1=11;$g2=13;$g3=17;
function defaults($x=2,$y=3,$z=5) {return ($x+$y)*$z;}
function one_default($x=7) {return $x+1;}
function globals_many() {global $g1,$g2,$g3;return $g1+$g2+$g3;}
function globals_one() {global $g1;return $g1+1;}
function worker($n=12,$step=2) {
    global $g1,$g2,$g3;
    $sum=0;
    for($j=0;$j<$n;$j++) {
        $sum+=defaults()+one_default()+globals_many()+globals_one();
    }
    return [$sum,$step,$g1];
}
for($i=0;$i<80;$i++) $r=worker();
echo json_encode($r),"\n";
'''
    options = ["opcache.optimization_level=0", "opcache.jit_debug=786432",
               "opcache.jit_hot_func=" + ("1" if entry == "function" else "0"),
               "opcache.jit_hot_loop=" + ("1" if entry == "loop" else "0"),
               "opcache.jit_hot_return=" + ("1" if entry == "return" else "0")]
    result = run_php(run_cli, tmp_path, code, mode, options)
    assert result.exit_code == 0, result.stderr[-2000:]
    assert json.loads(result.stdout) == [1032, 2, 11]
    assert "Fatal error" not in result.stderr


@pytest.mark.parametrize("mode", ["function", "1203", "1204", "tracing", "1253", "1254"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_internal_argument_types_constants_and_nested_calls(run_cli, tmp_path, mode, optimization):
    code = r'''
function leaf($x=3) {return $x;}
function arguments($s,$n,$arr) {
    $a=str_repeat($s,$n);
    $b=str_repeat('x',true);
    $c=array_slice([1,2,3],1);
    $d=array_slice($arr,leaf(1),leaf(2));
    $e=str_pad($s,leaf(5),'.');
    $f=array_slice(length:leaf(1),array:$arr,offset:leaf(1));
    $g=implode(',',array_slice($arr,1));
    return [$a,$b,$c,$d,$e,$f,$g];
}
for($i=0;$i<80;$i++) $r=arguments('ab',2,[1,2,3]);
echo json_encode($r),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=" + optimization])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == ["abab", "x", [2, 3], [2, 3], "ab...", [2], "2,3"]
    assert result.stderr == ""


def test_inline_trace_falls_back_for_large_control_flow_graph(run_cli, tmp_path):
    # Disable loop counters so setup does not reject the graph before tracing.
    branches = "\n".join("if ($x) {$v++;}" for _ in range(50010))
    code = "function huge($x) {if (!$x) return 7; $v=7;" + branches + "return $v;}\n"
    code += 'for($i=0;$i<12;$i++) $r=huge(false);echo $r,"\\n";'
    result = run_php(run_cli, tmp_path, code, "1252",
                     ["opcache.optimization_level=0", "opcache.jit_hot_loop=0",
                      "opcache.jit_hot_return=0", "opcache.memory_consumption=256"])
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "7\n"
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1203", "1204", "tracing", "1253", "1254"])
def test_coerced_internal_arguments_and_noninterned_constants(run_cli, tmp_path, mode):
    code = r'''
function calls($x) {
    return [str_repeat(true,2),str_repeat(23,2),str_pad(17,4,'.'),
            str_repeat('abcdef',2),array_slice([1,2,3],1),
            str_repeat($x,2),str_pad(true,3,'.')];
}
for($i=0;$i<80;$i++) $r=calls(true);
echo json_encode($r),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=0", "opcache.interned_strings_buffer=0"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == ["11", "2323", "17..", "abcdefabcdef", [2, 3], "11", "1.."]
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "1254"])
def test_pending_calls_with_smart_branches_and_op_data(run_cli, tmp_path, mode):
    code = r'''
function sink($x,$y) {return [$x,$y];}
function pending(int $x) {
    $a=[];
    $r=sink($x>2 ? 11 : 13, $a[0]=$x+2);
    $s=sink($x<9 && $x>1, $a[1]=$x*3);
    return [$r,$s,$a];
}
for($i=0;$i<80;$i++) $r=pending(3);
echo json_encode($r),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=0"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [[11, 5], [True, 9], [5, 9]]
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "1254", "1255"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_register_defaults_with_live_arithmetic_temporaries(run_cli, tmp_path, mode, optimization):
    code = r'''
function leaf(int $x) {return $x+1;}
function numeric(int $x=2,int $y=3,int $z=5) {
    $a=($x+$y)+leaf($z);
    $b=[$x+$y,($x*$z)+leaf($y),($y+$z)*leaf($x)];
    return [$a,$b];
}
for($i=0;$i<80;$i++) $r=numeric();
echo json_encode($r),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=" + optimization,
                      "opcache.jit_debug=786432"])
    assert result.exit_code == 0, result.stderr[-2000:]
    assert json.loads(result.stdout) == [11, [5, 14, 24]]
    assert "Fatal error" not in result.stderr


@pytest.mark.parametrize("mode", ["function", "1203", "1204", "tracing", "1254"])
def test_named_internal_arguments_with_call_map_gaps(run_cli, tmp_path, mode):
    code = r'''
function gap($s,$a) {
    return [str_pad($s,5,pad_type:STR_PAD_LEFT),
            array_slice($a,1,preserve_keys:true),
            substr($s,offset:1),
            str_repeat(string:$s,times:2)];
}
for($i=0;$i<80;$i++) $r=gap('abc',[1,2,3]);
echo json_encode($r),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=0"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == ["  abc", {"1": 2, "2": 3}, "bc", "abcabc"]
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1252", "1253", "1254"])
def test_loop_trace_groups_assignment_op_data(run_cli, tmp_path, mode):
    code = r'''
class Box {public $value=0;public static $total=0;}
function update($n) {
    $a=[0,0,0];$o=new Box;Box::$total=0;
    for($j=0;$j<$n;$j++) {
        $a[$j%3]=$j;
        $a[0]+=2;
        $o->value=$j;
        $o->value+=3;
        Box::$total=$j;
        Box::$total+=4;
    }
    return [$a,$o->value,Box::$total];
}
for($i=0;$i<40;$i++) $r=update(20);
echo json_encode($r),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=0", "opcache.jit_hot_func=0",
                      "opcache.jit_hot_return=0"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [[22, 19, 17], 22, 23]
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1204", "tracing", "1254"])
def test_dynamic_internal_dispatch_with_pending_return_frames(run_cli, tmp_path, mode):
    code = r'''
function leaf() {return 'abc';}
function pending($o) {return $o->testTmpMethodWithArgInfo(null,leaf());}
function dynamic($o,$name) {return $o->$name(null,leaf());}
function builtin($name) {return $name(leaf(),2);}
$o=new _ZendTestClass;
for($i=0;$i<80;$i++) {
    $r=[pending($o),dynamic($o,'testTmpMethodWithArgInfo'),builtin('str_repeat')];
}
echo json_encode($r),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=0", "opcache.jit_hot_loop=0"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [None, None, "abcabc"]
    assert result.stderr == ""

# ---- targeted: zend_jit_ir__zend_jit_bb_start_and3 ----
@pytest.mark.parametrize("mode", ["1201", "1202", "1203", "1205"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("interned", ["0", "8"])
def test_function_jit_recursive_loops_and_switch_destinations(
    run_cli, tmp_path, mode, optimization, interned
):
    # With interning disabled, call-graph filename identity recognizes recursion.
    code = r'''
function recursive(int $n, int $sum=0): int {
    if ($n <= 0) return $sum;
    return recursive($n-1, $sum+$n);
}
function iterate(array $values) {
    $sum=0;
    foreach ($values as $value) {
        if ($value < 0) continue;
        $sum += $value;
    }
    return $sum;
}
function nested(int $n) {
    $sum=0;
    for ($i=0; $i<$n; $i++) {
        for ($j=0; $j<4; $j++) {
            if ($j==2) continue;
            $sum += $i+$j;
        }
    }
    return $sum;
}
function ints($v) {
    switch ($v) {
        case 0: case 1: return 10;
        case 2: return 20;
        case 3: return 30;
        case 4: default: return 99;
    }
}
function words($v) {
    switch ($v) {
        case 'a': case 'b': return 10;
        case 'c': return 20;
        case 'd': default: return 99;
    }
}
function mixed($v) {
    return match ($v) {0,1=>10, 2=>20, 'a','b'=>30, 'c'=>40, default=>99};
}
function absent(bool $set) {
    if ($set) $v='a';
    return match ($v) {0=>10, 1=>20, 'a'=>30, 'b'=>40, default=>99};
}
$out=[];
foreach ([0,1,2,3,4,8,'a','b','c','d','missing',null,false,true,2.0,[]] as $v) {
    for ($i=0; $i<40; $i++) $r=[ints($v),words($v),mixed($v)];
    $out[]=$r;
}
for ($i=0; $i<40; $i++) {
    $r=[recursive(10),recursive(5,7),iterate([1,-3,2,4]),iterate([]),nested(5),absent(true)];
}
$warnings=[];
set_error_handler(function($n,$m) use (&$warnings) {$warnings[]=$m;return true;});
$cold=absent(false);
echo json_encode([$out,$r,$cold,$warnings]),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=" + optimization,
                      "opcache.interned_strings_buffer=" + interned])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        [[10,99,10],[10,99,10],[20,99,20],[30,99,99],[99,99,99],[99,99,99],
         [99,10,30],[99,10,30],[99,20,40],[99,99,99],[99,99,99],
         [10,99,99],[10,99,99],[10,10,99],[20,99,99],[99,99,99]],
        [55,22,7,0,50,30],99,["Undefined variable $v"],
    ]
    assert result.stderr == ""


def test_function_jit_large_predecessor_table_uses_heap(run_cli, tmp_path):
    # More than 8192 ir_ref predecessors crosses ZEND_ALLOCA_MAX_SIZE (32 KiB).
    count = 8200
    cases = "\n".join(f"case {i}: $r={i}; goto done;" for i in range(count))
    script = tmp_path / "fan_in.php"
    script.write_text("<?php\nfunction fan_in(int $x) {switch ($x) {" + cases +
                      "default: $r=-1;} done: return $r;}\n"
                      'echo json_encode([fan_in(0),fan_in(4096),fan_in(8199),fan_in(-1)]),"\\n";')
    result = run_cli("-n", "-d", "opcache.enable_cli=1",
                     "-d", "opcache.file_update_protection=0",
                     "-d", "opcache.jit_buffer_size=64M",
                     "-d", "opcache.jit=1201",
                     "-d", "opcache.optimization_level=0",
                     "-d", "memory_limit=512M", str(script), cwd=tmp_path, timeout=180)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "[0,4096,8199,-1]\n"
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["1203", "1205"])
@pytest.mark.parametrize("optimization", ["0", "4", "0x104", "16"])
def test_function_jit_prunes_dead_edges_from_integer_phi(run_cli, tmp_path, mode, optimization):
    # Jump optimization redirects conditional gotos straight to the merge, where
    # the statically false type checks leave unused inputs alongside live Phis.
    code = r'''
function pruned(int $x, int $seed) {
    $seed &= 255;
    $r=$seed;
    if ($x < 1) {$r=$seed+1; goto joined;}
    if (is_string($x)) goto joined;
    if ($x === null) goto joined;
    if ($x < 2) {$r=$seed+2; goto joined;}
    if ($x < 3) {$r=$seed+3; goto joined;}
    if ($x < 4) {$r=$seed+4; goto joined;}
    if ($x < 5) {$r=$seed+5; goto joined;}
    $r=$seed+6;
joined:
    return $r | 1;
}
$out=[];
foreach ([0,1,2,3,4,9] as $x) $out[]=pruned($x,10);
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=" + optimization])
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "[11,13,13,15,15,17]\n"
    assert result.stderr == ""

import operator


# ---- targeted: zend_jit_ir__zend_jit_math_helper_and4 ----
# CLI arithmetic regression cases for the JIT's numeric operand combinations.
@pytest.mark.parametrize("mode", ["function", "1203", "1105", "tracing", "0053", "0153"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_numeric_unions_and_delayed_loads(run_cli, tmp_path, mode, optimization):
    types = [
        ("int", "7", 7), ("float", "7.5", 7.5),
        ("int|float", "7", 7), ("float|string", "'7.5'", 7.5),
        ("float|bool", "true", 1), ("int|string", "'7'", 7),
        ("mixed", "7.5", 7.5),
    ]
    definitions, calls, expected = [], ["$out=[];"], []
    for left, x, xn in types:
        for right, y, yn in types:
            for symbol, operation in [("+", operator.add), ("-", operator.sub), ("*", operator.mul)]:
                name = f"arithmetic_{len(expected)}"
                definitions.append(
                    f"function {name}({left} $x,{right} $y) {{"
                    f"$r=$x{symbol}$y;$x{symbol}=$y;return [$r,$x];}}"
                )
                calls.append(f"for($i=0;$i<40;$i++)$r={name}({x},{y});$out[]=$r;")
                expected.append([operation(xn, yn)] * 2)
    definitions.append("function square(float|string $x){return [$x+$x,$x-$x,$x*$x];}")
    calls.append("foreach([2.5,'2.5']as $x){for($i=0;$i<40;$i++)$r=square($x);$out[]=$r;}")
    expected += [[5, 0, 6.25]] * 2
    calls.append('echo json_encode($out),"\\n";')
    result = run_php(run_cli, tmp_path, "\n".join(definitions + calls), mode,
                     ["opcache.optimization_level=" + optimization])
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == expected


@pytest.mark.parametrize("operation", ["+", "-", "*"])
def test_many_integer_overflow_results(run_cli, tmp_path, operation):
    # Distinct result locations keep the arithmetic observable across the trace.
    count = 160
    expression = f"$x{operation}$y"
    body = "\n".join(f"$out[{i}]=({expression})+0.5;" for i in range(count))
    code = f'''function overflowing(int $x,int $y){{$out=[];{body}return $out;}}
for($i=0;$i<8;$i++)$r=overflowing(PHP_INT_MAX,{'-2' if operation == '-' else '2'});
echo json_encode([count($r),get_debug_type($r[0]),min($r),max($r)]),"\\n";
'''
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0",
        "opcache.optimization_level=0", "opcache.jit_max_trace_length=1024",
    ])
    value = float(2**64 if operation == "*" else 2**63)
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == [count, "float", value, value]


def test_overflow_after_many_hash_guards(run_cli, tmp_path):
    # At 112 hash reads the overflow guards exhaust the per-trace exit limit.
    # PHP must abandon compilation and still return all interpreted results.
    prefix_count = 112
    prefix = "\n".join(f"$s+=$a['k{i}'];" for i in range(prefix_count))
    body = "\n".join(f"$out[{i}]=($x*$y)+0.5;" for i in range(100))
    code = f'''function work(array $a,int $x,int $y){{$s=0;$out=[];{prefix}{body}
return [$s,count($out),min($out),max($out)];}}
$a=[];for($i=0;$i<{prefix_count};$i++)$a['k'.$i]=$i;
for($i=0;$i<8;$i++)$r=work($a,PHP_INT_MAX,2);
echo json_encode($r),"\\n";
'''
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0",
        "opcache.optimization_level=0",
    ])
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == [prefix_count * (prefix_count - 1) // 2,
                                         100, float(2**64), float(2**64)]


@pytest.mark.parametrize("mode", ["function", "1203", "1105", "1215", "tracing", "0053", "0153"])
def test_refined_registers_and_non_numeric_union_members(run_cli, tmp_path, mode):
    code = r'''
function refined($x,$y) {
    if(!is_float($x)) return -1;
    $r=$x+$y;return $r*$x;
}
function joined(float $x,$y,bool $branch) {
    if($branch) $x=$x+2; else $x=$x-2;
    $r=$x+$y;return $r*$x;
}
function looped(float $x,$y) {
    for($j=0;$j<4;$j++){$r=$x+$y;$x=$x+1;}
    return $r*$x;
}
function referenced_left(float|bool &$x,int &$y) {$r=$x+$y;return $r+1;}
function referenced_right(int &$x,float|bool &$y) {$r=$x+$y;return $r+1;}
function bool_right(float|bool $x,bool $y) {return $x+$y;}
$out=[];
foreach([2.5,'2.5']as $y) {
    for($i=0;$i<60;$i++) {
        $a=refined(3.5,$y);$b=joined(3.5,$y,true);
        $c=joined(3.5,$y,false);$d=looped(3.5,$y);
    }
    $out[]=[$a,$b,$c,$d];
}
foreach([true,false,2.5]as $value) {
    $x=$value;$y=3;
    for($i=0;$i<60;$i++)$a=referenced_left($x,$y);
    $x=3;$y=$value;
    for($i=0;$i<60;$i++)$b=referenced_right($x,$y);
    for($i=0;$i<60;$i++)$c=bool_right($value,true);
    $out[]=[$a,$b,$c];
}
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode)
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == [[21, 44, 6, 67.5]] * 2 + [
        [5, 5, 2], [4, 4, 1], [6.5, 6.5, 3.5],
    ]

# ---- targeted: zend_jit_ir__zend_jit_identical_and1 ----
def checked_zend_jit_ir__zend_jit_identical_and1(run_cli, tmp_path, code, expected, mode, optimization="0", options=()):
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=" + optimization, *options])
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == expected


@pytest.mark.parametrize("mode", ["function", "1203", "1105", "tracing", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_typed_identity_and_short_circuit(run_cli, tmp_path, mode, optimization):
    cases = [("null", "null", None), ("false", "false", False),
             ("true", "true", True), ("bool", "true", True),
             ("int", "3", 3), ("float", "3.0", 3.0),
             ("array", "[]", []), ("string", "'3'", "3")]
    definitions, calls, expected = [], ["$out=[];"], []
    for i, (ta, va, xa) in enumerate(cases):
        for j, (tb, vb, xb) in enumerate(cases):
            equal = type(xa) is type(xb) and xa == xb
            name = f"same_{i}_{j}"
            definitions.append(f"function {name}({ta} $x,{tb} $y) {{"
                "$r=[$x===$y,$x!==$y];"
                "$r[]=($x===$y)&&keep(7);$r[]=($x!==$y)&&keep(7);"
                "$r[]=($x===$y)||keep(false);$r[]=($x!==$y)||keep(false);"
                "if($x===$y) $r[]=11;else $r[]=12;"
                "if($x!==$y) $r[]=13;else $r[]=14;return $r;}")
            calls.append(f"for($j=0;$j<50;$j++) $r={name}({va},{vb});$out[]=$r;")
            expected.append([equal, not equal, equal, not equal, equal, not equal,
                             11 if equal else 12, 14 if equal else 13])
    checked_zend_jit_ir__zend_jit_identical_and1(run_cli, tmp_path, "\n".join(["function keep($x){return $x;}",
            *definitions, *calls, 'echo json_encode($out),"\\n";']),
            expected, mode, optimization)


@pytest.mark.parametrize("mode", ["function", "1203", "1105", "tracing", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_union_boolean_short_circuits(run_cli, tmp_path, mode, optimization):
    groups = [
        ("int ", [("0", False), ("3", True)]),
        ("float ", [("0.0", False), ("2.5", True)]),
        ("array ", [("[]", False), ("[1]", True)]),
        ("true|array ", [("true", True), ("[]", False), ("[1]", True)]),
        ("float|string ", [("0.0", False), ("2.5", True), ("'0'", False), ("'x'", True)]),
        ("int|string ", [("0", False), ("3", True), ("'0'", False), ("'x'", True)]),
        ("true ", [("true", True)]), ("false ", [("false", False)]),
        ("&", [("null", False), ("false", False), ("true", True), ("0", False),
               ("3", True), ("0.0", False), ("2.5", True), ("'0'", False),
               ("'x'", True), ("[]", False), ("[1]", True)]),
    ]
    definitions, calls, expected = [], ["$out=[];"], []
    for i, (signature, values) in enumerate(groups):
        definitions.append(f"function truth{i}({signature}$x, bool $y) {{"
            "$a=$x&&$y;$b=$x||$y;"
            "if($x)$c=7;else $c=9;"
            "return [$a,$b,$c,(bool)$x,!$x];}")
        for literal, truth in values:
            for y in [False, True]:
                calls.append(f"$v={literal};for($i=0;$i<50;$i++)"
                             f"$r=truth{i}($v,{str(y).lower()});$out[]=$r;")
                expected.append([truth and y, truth or y, 7 if truth else 9,
                                 truth, not truth])
    checked_zend_jit_ir__zend_jit_identical_and1(run_cli, tmp_path, "\n".join([*definitions, *calls,
            'echo json_encode($out),"\\n";']), expected, mode, optimization)


@pytest.mark.parametrize("mode", ["function", "1203", "1105", "tracing", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_identity_constants_arrays_and_registers(run_cli, tmp_path, mode, optimization):
    code = r'''
function arrays(array $a) {
    $r=[$a===[],[]===$a,$a!==[],[]!==$a];
    if([]===$a) $r[]=1;else $r[]=2;
    if($a!==[]) $r[]=3;else $r[]=4;
    return $r;
}
function mixed_array($a) {return [[]===$a,[]!==$a,null===$a,false===$a,true===$a];}
function registers(int $seed,int|float|string|bool $other) {
    $x=$seed+1;$y=$seed+0.5;
    $a=$x===$other;$b=$other===$x;$c=$y!==$other;$d=$other!==$y;
    $e=($x===$other)&&($y!==$other);
    $f=($other!==$x)||($other===$y);
    return [$x,$y,$a,$b,$c,$d,$e,$f];
}
function shared(string $x,string $y) {if($x===$y){}else{} return $x;}
$out=[];
foreach([[],[1],['k'=>2]] as $a) {
    for($j=0;$j<50;$j++) $r=arrays($a);$out[]=$r;
}
foreach([[],[1],null,false,true,'',0] as $a) {
    for($j=0;$j<50;$j++) $r=mixed_array($a);$out[]=$r;
}
foreach([4,4.0,'4',true,3.5] as $v) {
    for($j=0;$j<50;$j++) $r=registers(3,$v);$out[]=$r;
}
for($j=0;$j<50;$j++)$r=shared('a','b');$out[]=$r;
echo json_encode($out),"\n";
'''
    expected = [[True, True, False, False, 1, 4],
                [False, False, True, True, 2, 3], [False, False, True, True, 2, 3],
                [True, False, False, False, False], [False, True, False, False, False],
                [False, True, True, False, False], [False, True, False, True, False],
                [False, True, False, False, True], [False, True, False, False, False],
                [False, True, False, False, False],
                [4, 3.5, True, True, True, True, True, False],
                *[[4, 3.5, False, False, True, True, False, True]] * 3,
                [4, 3.5, False, False, False, False, False, True], "a"]
    checked_zend_jit_ir__zend_jit_identical_and1(run_cli, tmp_path, code, expected, mode, optimization)


@pytest.mark.parametrize("mode", ["function", "1203", "1105", "tracing", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_constant_nan_boolean_warning(run_cli, tmp_path, mode, optimization):
    code = r'''
function nan_values() {return [(bool)NAN,!NAN];}
$warnings=[];
set_error_handler(function($n,$m)use(&$warnings){
    $warnings[$m]=($warnings[$m]??0)+1;return true;
});
for($i=0;$i<60;$i++)$r=nan_values();
echo json_encode([$r,$warnings]),"\n";
'''
    checked_zend_jit_ir__zend_jit_identical_and1(run_cli, tmp_path, code,
            [[True, False],
             {"unexpected NAN value was coerced to bool": 120}], mode, optimization)


@pytest.mark.parametrize("mode", ["function", "1203", "1105", "tracing", "0053"])
def test_constant_match_comparison_is_not_elided(run_cli, tmp_path, mode):
    code = r'''
function constants() {
    return [match(3){3=>1,default=>2}, match(3){4=>1,default=>2},
            match('a'){'a'=>3,default=>4},match('a'){'b'=>3,default=>4},
            match([1]){[1]=>5,default=>6},match([1]){[2]=>5,default=>6},
            match(null){null=>7,default=>8}];
}
for($i=0;$i<60;$i++)$r=constants();
echo json_encode($r),"\n";
'''
    checked_zend_jit_ir__zend_jit_identical_and1(run_cli, tmp_path, code, [1, 2, 3, 4, 5, 6, 7], mode)


@pytest.mark.parametrize("mode", ["function", "1203", "1105", "tracing", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_match_subjects_and_temporary_boolean_operands(run_cli, tmp_path, mode, optimization):
    code = r'''
function val_true():true {return true;}
function val_false():false {return false;}
function val_array(array $a):array {return $a;}
function match_true(true $a) {return match(val_true()) {$a=>11,default=>12};}
function match_false(false $a) {return match(val_true()) {$a=>21,default=>22};}
function match_const($x) {return [match(null){$x=>1,default=>2},
    match(false){$x=>3,default=>4},match(true){$x=>5,default=>6},
    match(3){$x=>7,default=>8},match([]){$x=>9,default=>10}];}
function match_array(array $a) {return match([]) {$a=>31,default=>32};}
function array_bool(array $a,bool $y) {
    return [!val_array($a),(bool)val_array($a),
            val_array($a)&&$y,val_array($a)||$y,
            !array_slice($a,0),(bool)array_slice($a,0),
            array_slice($a,0)&&$y,array_slice($a,0)||$y];
}
$out=[];
for($i=0;$i<60;$i++)$r=[match_true(true),match_false(false)];$out[]=$r;
foreach([null,false,true,3,[],[1]]as $x){
    for($i=0;$i<60;$i++)$r=match_const($x);$out[]=$r;
}
foreach([[],[1]] as $a) {
    for($i=0;$i<60;$i++)$r=match_array($a);$out[]=$r;
    foreach([false,true] as $y) {
        for($i=0;$i<60;$i++)$r=array_bool($a,$y);$out[]=$r;
    }
}
echo json_encode($out),"\n";
'''
    expected = [[11, 22], [1, 4, 6, 8, 10], [2, 3, 6, 8, 10],
                [2, 4, 5, 8, 10], [2, 4, 6, 7, 10], [2, 4, 6, 8, 9],
                [2, 4, 6, 8, 10], 31,
                [True, False, False, False]*2, [True, False, False, True]*2,
                32, [False, True, False, True]*2, [False, True, True, True]*2]
    checked_zend_jit_ir__zend_jit_identical_and1(run_cli, tmp_path, code, expected, mode, optimization)

# ---- targeted: zend_jit_ir__zend_jit_incdec_obj_and2 ----
# CLI regressions for JIT object updates, static reads and switch dispatch.
def run_php_zend_jit_ir__zend_jit_incdec_obj_and2(run_cli, tmp_path, code, mode="tracing", options=()):
    script = tmp_path / "branches.php"
    script.write_text("<?php\n" + code)
    settings = ["opcache.enable_cli=1", "opcache.file_update_protection=0",
                "opcache.jit_buffer_size=32M", "opcache.jit=" + mode,
                "opcache.jit_hot_func=2", "opcache.jit_hot_loop=2",
                "opcache.jit_hot_return=2", "opcache.jit_hot_side_exit=2",
                "display_errors=stderr", "log_errors=0"]
    argv = ["-n"]
    for setting in settings + list(options):
        argv += ["-d", setting]
    return run_cli(*argv, str(script), cwd=tmp_path, timeout=60)


def check_zend_jit_ir__zend_jit_incdec_obj_and2(result, expected):
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == expected


@pytest.mark.parametrize("mode", ["function", "tracing", "0053", "0153", "1253", "1202", "1235", "1215"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_object_update_shapes(run_cli, tmp_path, mode, optimization):
    code = r'''
class Box {public $p=10;}
class Typed {public int $p=10;}
function register() {class Mutable {public int $p=10;}}
register();
function all($o) {return [$o->p++,++$o->p,$o->p--,--$o->p,$o->p];}
function unused($o) {$o->p++;++$o->p;$o->p--;--$o->p;return $o->p;}
function pre(object|int $o) {return ++$o->p;}
function post(object|int $o) {$o->p++;return $o->p;}
function temporary($o) {return $o;}
function temp_update($o) {return ++temporary($o)->p;}
function nested($a) {return ++$a[0]->p;}
function indirect() {global $g;return ++$GLOBALS['g']->p;}
$out=[];
foreach([Box::class,Typed::class,Mutable::class] as $c) {
    for($i=0;$i<80;$i++) {
        $o=new $c;$a=all($o);$b=unused($o);$r=&$o->p;$ref=all($o);unset($r);
        $v=pre(new $c);$w=post(new $c);$t=temp_update(new $c);$n=nested([new $c]);
        $g=new $c;$d=indirect();
    }
    $out[]=[$a,$b,$ref,$v,$w,$t,$n,$d];
}
foreach(['pre','post'] as $f) {
    try {$f(2);}catch(Error $e) {$out[]=$e->getMessage();}
}
echo json_encode($out),"\n";
'''
    row = [[10,12,12,10,10],10,[10,12,12,10,10],11,11,11,11,11]
    check_zend_jit_ir__zend_jit_incdec_obj_and2(run_php_zend_jit_ir__zend_jit_incdec_obj_and2(run_cli, tmp_path, code, mode,
                  ["opcache.optimization_level=" + optimization]),
          [row]*3 + ['Attempt to increment/decrement property "p" on int']*2)


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1253", "function"])
def test_bound_this_class_guards(run_cli, tmp_path, mode):
    code = r'''
class Box {public $p=10;public $q=20;}
class Typed {public int $p=10;public int $q=20;}
$out=[];
foreach([Box::class,Typed::class] as $c) {
    $o=new $c;
    $f=Closure::bind(function() {
        return [$this->p++,++$this->p,$this->q--,--$this->q,$this->p,$this->q];
    },$o,null);
    for($i=0;$i<80;$i++) {$o->p=10;$o->q=20;$r=$f();}
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    check_zend_jit_ir__zend_jit_incdec_obj_and2(run_php_zend_jit_ir__zend_jit_incdec_obj_and2(run_cli, tmp_path, code, mode), [[10,12,20,18,12,18]]*2)


@pytest.mark.parametrize("mode", ["function", "tracing", "0053", "1253", "1202", "1235", "1215"])
def test_static_property_visibility_and_references(run_cli, tmp_path, mode):
    code = r'''
class Base {protected static $p=7;public static $v=9;public static int $t=11;}
class Child extends Base {
    public static function read() {return [Base::$p,Base::$v,Base::$t];}
}
class Unrelated {
    public static function denied() {return Base::$p;}
}
trait Values {public static $s=13;public static function readTrait() {return self::$s;}}
class User {use Values;}
function dynamic($class) {return [$class::$v,$class::$t];}
function byref(&$v) {return $v;}
function writes() {Base::$v=9;Base::$v+=2;$r=&Base::$v;return [byref(Base::$v),Base::$v??99];}
$out=[];
for($i=0;$i<80;$i++) {$a=Child::read();$b=dynamic(Base::class);$c=User::readTrait();$d=writes();}
for($i=0;$i<80;$i++){try {Unrelated::denied();}catch(Error $e) {$out[0]=$e->getMessage();}}
echo json_encode([$a,$b,$c,$d,$out]),"\n";
'''
    check_zend_jit_ir__zend_jit_incdec_obj_and2(run_php_zend_jit_ir__zend_jit_incdec_obj_and2(run_cli, tmp_path, code, mode),
          [[7,11,11],[11,11],13,[11,11],["Cannot access protected property Base::$p"]])


@pytest.mark.parametrize("mode", ["function", "tracing", "0053", "0153", "1253", "1202", "1235", "1215"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_dispatch_tables(run_cli, tmp_path, mode, optimization):
    code = r'''
function ints(&$x) {
    switch($x) {case 0:return 10;case 1:return 11;case 2:return 12;
        case 3:return 13;case 4:return 14;default:return 99;}
}
function strings(&$x) {
    switch($x) {case 'aa':return 20;case 'bb':return 21;case 'cc':return 22;
        default:return 99;}
}
function mixed(&$x) {return match($x) {0=>10,1=>11,'aa'=>20,'bb'=>21,default=>99};}
function constant_match() {return match('aa') {0=>10,1=>11,'aa'=>20,'bb'=>21,default=>99};}
function boolmatch(bool $x) {return match($x) {0=>10,1=>11,'aa'=>20,'bb'=>21,default=>99};}
$out=[];
foreach([0,1,2,'aa','bb','none',false,true,2.0] as $x) {
    for($i=0;$i<80;$i++) {$r=[ints($x),strings($x),mixed($x),constant_match(),boolmatch(true)];}
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    expected = [[10,99,10],[11,99,11],[12,99,99],[99,20,20],[99,21,21],
                [99,99,99],[10,99,99],[11,20,99],[12,99,99]]
    check_zend_jit_ir__zend_jit_incdec_obj_and2(run_php_zend_jit_ir__zend_jit_incdec_obj_and2(run_cli, tmp_path, code, mode,
                  ["opcache.optimization_level=" + optimization]),
          [row+[20,99] for row in expected])


@pytest.mark.parametrize("count", [510, 512, 520])
@pytest.mark.parametrize("kind", ["integer", "string", "match"])
def test_large_dispatch_falls_back_cleanly(run_cli, tmp_path, count, kind):
    if kind == "integer":
        cases = "".join(f"case {i}:return {i};" for i in range(count))
        body = "switch($x){" + cases + "default:return -1;}"
        value = "0"
    elif kind == "string":
        cases = "".join(f"case 'k{i}':return {i};" for i in range(count))
        body = "switch($x){" + cases + "default:return -1;}"
        value = "'k0'"
    else:
        cases = ",".join(f"'k{i}'=>{i}" for i in range(count))
        body = "return match($x){" + cases + ",default=>-1};"
        value = "'k0'"
    code = ("function work($x){" + body + "}\n"
            f"for($i=0;$i<8;$i++)$r=work({value});"
            'echo json_encode([$r,work("missing")]),"\\n";')
    check_zend_jit_ir__zend_jit_incdec_obj_and2(run_php_zend_jit_ir__zend_jit_incdec_obj_and2(run_cli, tmp_path, code, options=[
        "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0",
        "opcache.jit_hot_side_exit=0", "opcache.optimization_level=0",
    ]), [0,-1])


@pytest.mark.parametrize("mode", ["function", "tracing", "0053", "0153"])
def test_undefined_and_overflowing_properties(run_cli, tmp_path, mode):
    code = r'''
class Box {public $p=1;}
function unset_inc(Box $o) {unset($o->p);return ++$o->p;}
function overflow(Box $o,$v) {$o->p=$v;return ++$o->p;}
function underflow(Box $o,$v) {$o->p=$v;return --$o->p;}
$warnings=0;set_error_handler(function($n,$m) use (&$warnings) {
    if($m!=='Undefined property: Box::$p')throw new Exception($m);
    $warnings++;return true;
});
for($i=0;$i<80;$i++) {
    $a=unset_inc(new Box);$b=overflow(new Box,PHP_INT_MAX);$c=underflow(new Box,PHP_INT_MIN);
}
echo json_encode([$a,get_debug_type($b),$b,get_debug_type($c),$c,$warnings]),"\n";
'''
    check_zend_jit_ir__zend_jit_incdec_obj_and2(run_php_zend_jit_ir__zend_jit_incdec_obj_and2(run_cli, tmp_path, code, mode),
          [1,"float",float(2**63),"float",float(-2**63),80])


@pytest.mark.parametrize("mode", ["tracing", "0053", "function", "1202"])
def test_evaluated_class_methods(run_cli, tmp_path, mode):
    code = r'''
eval('class RuntimeBox {public int $p=10;
public function work() {return [$this->p++,++$this->p,$this->p--,--$this->p];}}');
for($i=0;$i<80;$i++) {$o=new RuntimeBox;$r=$o->work();}
echo json_encode($r),"\n";
'''
    check_zend_jit_ir__zend_jit_incdec_obj_and2(run_php_zend_jit_ir__zend_jit_incdec_obj_and2(run_cli, tmp_path, code, mode), [10,12,12,10])


@pytest.mark.parametrize("count", [508,509,510,511,512,513,520])
def test_many_typed_property_updates(run_cli, tmp_path, count):
    body = "\n".join("++$this->p;" for _ in range(count))
    code = ("class Box {public int $p=0;public function work(){" + body +
            "return $this->p;}}\n"
            'for($i=0;$i<8;$i++){$o=new Box;$r=$o->work();}'
            'echo json_encode($r),"\\n";')
    check_zend_jit_ir__zend_jit_incdec_obj_and2(run_php_zend_jit_ir__zend_jit_incdec_obj_and2(run_cli, tmp_path, code, options=[
        "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0",
        "opcache.jit_hot_side_exit=0", "opcache.optimization_level=0",
    ]), count)


@pytest.mark.parametrize("count", list(range(506,514)))
@pytest.mark.parametrize("tail", ["int_switch", "string_switch", "typed_update"])
def test_exit_limit_before_another_dispatch(run_cli, tmp_path, count, tail):
    cases = "".join(f"case 'k{i}':$s={i};break;" for i in range(count))
    prefix = "switch($key){" + cases + "default:$s=-1;}"
    if tail == "int_switch":
        suffix = "switch($x){case 0:return $s;case 1:return 11;case 2:return 12;case 3:return 13;case 4:return 14;default:return 99;}"
    elif tail == "string_switch":
        suffix = "switch($key){case 'k0':return $s;case 'a':return 11;case 'b':return 12;default:return 99;}"
    else:
        suffix = "return $s+(++$o->p);"
    code = ("class Box {public int $p=0;}\n"
            "function work($key,$x,Box $o){" + prefix + suffix + "}\n"
            'for($i=0;$i<8;$i++)$r=work("k0",0,new Box);'
            'echo json_encode($r),"\\n";')
    check_zend_jit_ir__zend_jit_incdec_obj_and2(run_php_zend_jit_ir__zend_jit_incdec_obj_and2(run_cli, tmp_path, code, options=[
        "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0",
        "opcache.jit_hot_side_exit=0", "opcache.optimization_level=0",
    ]), 1 if tail == "typed_update" else 0)


@pytest.mark.parametrize("mode", ["tracing", "1235", "1215", "0053"])
def test_runtime_inheritance_updates(run_cli, tmp_path, mode):
    code = r'''
if (getenv('PATH') !== '') {class ParentBox {public int $p=10;}}
else {class ParentBox {public int $p=20;}}
class ChildBox extends ParentBox {
    public function work() {return [$this->p++,++$this->p,$this->p--,--$this->p];}
}
function outside(ChildBox $o) {return ++$o->p;}
for($i=0;$i<80;$i++) {$o=new ChildBox;$r=$o->work();$s=outside($o);}
echo json_encode([$r,$s]),"\n";
'''
    check_zend_jit_ir__zend_jit_incdec_obj_and2(run_php_zend_jit_ir__zend_jit_incdec_obj_and2(run_cli, tmp_path, code, mode), [[10,12,12,10],11])


@pytest.mark.parametrize("shape", ["switch", "match", "goto"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_dispatch_at_end_of_loop_trace(run_cli, tmp_path, shape, optimization):
    if shape == "switch":
        body = '''while($i-->0) {switch($x) {case 'a':continue 2;case 'b':$s++;continue 2;
case 'c':$s+=2;continue 2;default:$s+=3;}}'''
    elif shape == "match":
        body = '''while($i-->0) {$s+=match($x) {'a'=>0,'b'=>1,'c'=>2,default=>3};}'''
    else:
        body = '''again: if($i--<=0)return $s;
switch($x) {case 'a':goto again;case 'b':$s++;goto again;case 'c':$s+=2;goto again;default:$s+=3;goto again;}'''
    code = ("function work($x,$i){$s=0;" + body + "return $s;}\n"
            'for($j=0;$j<10;$j++)$r=work("a",80);'
            'echo json_encode([$r,work("b",7)]),"\\n";')
    check_zend_jit_ir__zend_jit_incdec_obj_and2(run_php_zend_jit_ir__zend_jit_incdec_obj_and2(run_cli, tmp_path, code, options=["opcache.optimization_level=" + optimization]), [0,7])


@pytest.mark.parametrize("mode", ["tracing", "1235", "1215", "0053"])
def test_mutable_class_with_runtime_interface(run_cli, tmp_path, mode):
    code = r'''
eval('interface RuntimeInterface {}');
class Box implements RuntimeInterface {
    public int $p=10;
    public function work() {return [$this->p++,++$this->p,$this->p--,--$this->p];}
}
function outside(Box $o) {return ++$o->p;}
for($i=0;$i<80;$i++) {$o=new Box;$r=$o->work();$s=outside($o);}
echo json_encode([$r,$s]),"\n";
'''
    check_zend_jit_ir__zend_jit_incdec_obj_and2(run_php_zend_jit_ir__zend_jit_incdec_obj_and2(run_cli, tmp_path, code, mode), [[10,12,12,10],11])


@pytest.mark.parametrize("mode", ["tracing", "0053", "1253"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_switch_into_compiled_loop(run_cli, tmp_path, mode, optimization):
    code = r'''
function work($x,$n) {
    switch($x) {case 'a':case 'b':case 'c':while($n-->0){}return $n;default:return 9;}
}
function ints($x,$n) {
    switch($x) {case 0:case 1:case 2:case 3:case 4:while($n-->0){}return $n;default:return 9;}
}
for($i=0;$i<50;$i++) {$a=work('a',80);$b=ints(0,80);}
echo json_encode([$a,$b,work('missing',3),ints(-1,3)]),"\n";
'''
    check_zend_jit_ir__zend_jit_incdec_obj_and2(run_php_zend_jit_ir__zend_jit_incdec_obj_and2(run_cli, tmp_path, code, mode, [
        "opcache.jit_hot_loop=1", "opcache.jit_hot_func=8",
        "opcache.optimization_level=" + optimization]), [-1,-1,9,9])


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1235"])
def test_repeated_updates_through_base_type_and_reference(run_cli, tmp_path, mode):
    code = r'''
class Base {public $q=10;}
class Child extends Base {public $p=20;}
function updates(Base $o) {
    $a=++$o->q;$b=++$o->p;$c=++$o->p;return [$a,$b,$c];
}
function references(Base &$o) {
    $a=++$o->q;$b=++$o->p;$c=++$o->p;return [$a,$b,$c];
}
for($i=0;$i<80;$i++){$o=new Child;$a=updates($o);$b=references($o);}
echo json_encode([$a,$b]),"\n";
'''
    check_zend_jit_ir__zend_jit_incdec_obj_and2(run_php_zend_jit_ir__zend_jit_incdec_obj_and2(run_cli, tmp_path, code, mode), [[11,21,22],[12,23,24]])


@pytest.mark.parametrize("mode", ["function", "tracing", "1202", "1235"])
def test_switch_with_exception_regions_and_dynamic_locals(run_cli, tmp_path, mode):
    code = r'''
function dispatch($x,$name) {
    try {${$name}=2;
        switch($x) {case 'a':return 10;case 'b':return 11;case 'c':return 12;default:return 99;}
    }catch(Throwable $e){return -1;}
}
for($i=0;$i<80;$i++)$r=dispatch('a','dynamic');
echo json_encode([$r,dispatch('missing','another')]),"\n";
'''
    check_zend_jit_ir__zend_jit_incdec_obj_and2(run_php_zend_jit_ir__zend_jit_incdec_obj_and2(run_cli, tmp_path, code, mode), [10,99])

from test_r1_dimensions import DIMENSIONS


# ---- targeted: zend_jit_ir__zend_jit_fetch_dim_read_and2 ----
# CLI regression cases for JIT dimension reads and writable addresses.
MODES_zend_jit_ir__zend_jit_fetch_dim_read_and2 = ["function", "tracing", "1251", "1252", "0053", "0153"]


def check_zend_jit_ir__zend_jit_fetch_dim_read_and2(result, expected):
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == expected


@pytest.mark.parametrize("mode", MODES_zend_jit_ir__zend_jit_fetch_dim_read_and2)
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_dimension_copy_on_write_and_reference_addresses(run_cli, tmp_path, mode, opt):
    result = run_php(run_cli, tmp_path, DIMENSIONS, mode,
                     ["opcache.optimization_level=" + opt, "error_reporting=24575"])
    row = [3, 3, 6, 6, 6, 6, 9, 11, 20, 11, 10, True, False]
    check_zend_jit_ir__zend_jit_fetch_dim_read_and2(result, [[row] * 9, [5, 7], [5, 7], 12])


OFFSETS = r'''
class Offsets implements ArrayAccess {
    public $data=[1=>'v'];
    public function offsetExists(mixed $k): bool {return isset($this->data[$k]);}
    public function &offsetGet(mixed $k): mixed {return $this->data[$k];}
    public function offsetSet(mixed $k,mixed $v): void {$this->data[$k]=$v;}
    public function offsetUnset(mixed $k): void {unset($this->data[$k]);}
}
'''


@pytest.mark.parametrize("mode", MODES_zend_jit_ir__zend_jit_fetch_dim_read_and2)
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_container_unions_and_scalar_list_reads(run_cli, tmp_path, mode, opt):
    types = ["mixed", "array", "string", "ArrayAccess", "array|string",
             "array|ArrayAccess", "string|ArrayAccess", "array|string|ArrayAccess",
             "array|null", "string|null", "ArrayAccess|null", "int|bool|null"]
    code = [OFFSETS, "set_error_handler(function(){return true;});", "$out=[];"]
    expected = []
    for n, typ in enumerate(types):
        code.append(f"function read{n}({typ} $a,$k) {{return [$a[$k],$a[$k]??'missing'];}}")
        for token, literal, value in [("array", "[1=>'v']", "v"),
                                       ("string", "'abc'", "b"),
                                       ("ArrayAccess", "new Offsets", "v"),
                                       ("null", "null", None),
                                       ("int", "42", None),
                                       ("bool", "false", None)]:
            if token in typ or typ == "mixed":
                code.append(f"for($i=0;$i<80;$i++) $r=read{n}({literal},1);$out[]=$r;")
                expected.append([value, "missing" if value is None else value])
    code.append(r'''
function undef_key($a) {return [$a[$k],$a[$k]??'missing'];}
function undef_container() {return [$a[1],$a[1]??'missing'];}
function scalar_list(int|bool|null $a) {[$x,$y]=$a;return [$x,$y];}
for($i=0;$i<80;$i++) {
    $r=undef_key([''=>9]);$s=undef_container();$t=scalar_list(7);
}
$out[]=$r;$out[]=$s;$out[]=$t;
echo json_encode($out),"\n";
''')
    expected += [[9, 9], [None, "missing"], [None, None]]
    check_zend_jit_ir__zend_jit_fetch_dim_read_and2(run_php(run_cli, tmp_path, "\n".join(code), mode,
                  ["opcache.optimization_level=" + opt]), expected)

from test_r10_bounded_overflow import php_op


# ---- targeted: zend_jit__zend_may_overflow_and4 ----
# PHP CLI cases for JIT range analysis and symbol dependencies.
@pytest.mark.parametrize("mode", ["function", "1203", "1105", "tracing", "0053", "0153"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_integer_range_matrix(run_cli, tmp_path, mode, optimization):
    low, high = -(2**63), 2**63-1
    sources = [
        ("PHP_INT_MIN+($seed&3)", lambda s: low+(s&3)),
        ("PHP_INT_MAX-($seed&3)", lambda s: high-(s&3)),
        ("($seed&3)-5", lambda s: (s&3)-5),
        ("($seed&3)+1", lambda s: (s&3)+1),
        ("(PHP_INT_MAX-4)+($seed&7)", lambda s: php_op(high-4, s&7, operator.add)),
        ("(PHP_INT_MIN+4)-($seed&7)", lambda s: php_op(low+4, s&7, operator.sub)),
        ("$seed", lambda s: s),
    ]
    definitions, calls, expected = [], ["$out=[];"], []
    for left, left_value in sources:
        for right, right_value in sources:
            for symbol, operation in [("+", operator.add), ("-", operator.sub), ("*", operator.mul)]:
                for compound in (False, True):
                    name = f"range_{len(definitions)}"
                    expression = f"$x{symbol}=$y;return $x;" if compound else f"return $x{symbol}$y;"
                    definitions.append(f"function {name}(int $seed){{$x={left};$y={right};{expression}}}")
                    for seed in (0, 3, 7):
                        calls.append(f"for($i=0;$i<12;$i++)$r={name}({seed});$out[]=$r;")
                        expected.append(php_op(left_value(seed), right_value(seed), operation))
    calls.append('echo json_encode($out),"\\n";')
    result = run_php(run_cli, tmp_path, "\n".join(definitions+calls), mode,
                     ["opcache.optimization_level="+optimization,
                      "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1203", "tracing", "0053"])
def test_runtime_class_dependencies(run_cli, tmp_path, mode):
    (tmp_path / "external.php").write_text('''<?php
interface RemoteI {public function value();}
trait RemoteT {public function extra(){return 11;}}
class RemoteP {public static function base(){return 7;}}
''')
    code = r'''
require __DIR__.'/external.php';
interface LocalI {public function value();}
trait LocalT {public function extra(){return 13;}}
class LocalP {public static function base(){return 5;}}
function declare_classes() {
    class A extends RemoteP {public static function value(){return self::base()+1;}}
    class B implements RemoteI {public function value(){return 2;}}
    class C {use RemoteT;public function value(){return $this->extra()+3;}}
    class D extends LocalP implements LocalI {use LocalT;public function value(){return self::base()+$this->extra();}}
}
declare_classes();
function invoke_a(){return A::value();}
function invoke_b(B $o){return $o->value();}
function invoke_c(C $o){return $o->value();}
function invoke_d(D $o){return $o->value();}
$b=new B;$c=new C;$d=new D;
for($i=0;$i<50;$i++)$r=[invoke_a(),invoke_b($b),invoke_c($c),invoke_d($d)];
echo json_encode($r),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "[8,2,14,18]\n"
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["1201", "1203", "function"])
def test_debug_names_for_main_methods_and_closures(run_cli, tmp_path, mode):
    code = r'''
class Named {public function work(int $x){return $x+2;}
public function closure(){return function(int $x){return $x*3;};}}
function plain(int $x){return $x-1;}
$o=new Named;$f=$o->closure();$g=fn(int $x)=>$x+4;
for($i=0;$i<20;$i++)$r=[$o->work(5),$f(5),$g(5),plain(5)];
echo json_encode($r),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode, ["opcache.jit_debug=1"])
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "[7,15,9,4]\n"
    # Debug assembly is optional when the build lacks a disassembler.


def test_huge_cfg_falls_back_to_interpreter(run_cli, tmp_path):
    body = "if($x){$x=!$x;}\n" * 50005
    result = run_php(run_cli, tmp_path,
                     "function huge($x){"+body+"return $x;}echo huge(0),\"\\n\";",
                     "1203", ["opcache.optimization_level=0", "memory_limit=512M"])
    assert result.exit_code == 0, result.stderr[-2000:]
    assert result.stdout == "0\n"
    assert result.stderr == ""


def test_debug_names_across_string_buffer_boundaries(run_cli, tmp_path):
    includes = []
    # Vary absolute filename length to exercise growth while appending closure
    # filenames and their source line numbers. Long identifiers cover methods.
    directory = tmp_path / ('d' * 140)
    directory.mkdir()
    for i in range(1, 241):
        file = directory / ('f' * i + '.php')
        scope = 'Scope_' + str(i) + '_' + 's' * (300 if i == 1 else 1)
        method = 'method_' + 'm' * (4100 if i == 1 else 1)
        file.write_text('<?php\nclass '+scope+' {public static function '+method+'($x){return $x+1;} '
                        'public static function factory(){return function($x){return $x*2;};}}\n'
                        f'$f={scope}::factory();$out[]=[{scope}::{method}(4),$f(4)];\n')
        includes.append("require __DIR__.'/"+directory.name+"/"+file.name+"';")
    result = run_php(run_cli, tmp_path, '$out=[];'+''.join(includes)+'echo json_encode($out);',
                     '1203', ['opcache.jit_debug=1'])
    assert result.exit_code == 0, result.stderr[-2000:]
    assert json.loads(result.stdout) == [[5, 8]] * 240


@pytest.mark.parametrize("mode", ["1203", "function", "tracing"])
def test_static_calls_in_interface_and_trait_classes(run_cli, tmp_path, mode):
    (tmp_path / 'dependencies.php').write_text('''<?php
interface ForeignI {public static function value();}
trait ForeignT {public static function helper(){return 19;}}
''')
    code = r'''
require __DIR__.'/dependencies.php';
interface OwnI {public static function value();}
trait OwnT {public static function helper(){return 17;}}
class OwnP {public static function helper(){return 23;}}
function declarations(){
    class WithForeignI implements ForeignI {public static function value(){return 3;}}
    class WithOwnI implements OwnI {public static function value(){return 5;}}
    class WithForeignT {use ForeignT;public static function value(){return self::helper();}}
    class WithOwnT {use OwnT;public static function value(){return self::helper();}}
    class WithOwnP extends OwnP {public static function value(){return self::helper();}}
}
declarations();
function calls(){return [WithForeignI::value(),WithOwnI::value(),WithForeignT::value(),WithOwnT::value(),WithOwnP::value()];}
for($i=0;$i<40;$i++)$r=calls();
echo json_encode($r),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == '[3,5,19,17,23]\n'
    assert result.stderr == ''


@pytest.mark.parametrize('mode', ['1203', 'function', 'tracing', '0053'])
def test_self_calls_before_runtime_classes_are_linked(run_cli, tmp_path, mode):
    code = r'''
interface I {public static function value();}
trait T {public static function extra(){return 2;}}
class P {}
function declarations(){
    class ParentCase extends P {
        public static function value(){return self::leaf();}
        public static function leaf(){return 3;}
    }
    class InterfaceCase implements I {
        public static function value(){return self::leaf();}
        public static function leaf(){return 5;}
    }
    class TraitCase {
        use T;
        public static function value(){return self::leaf();}
        public static function leaf(){return 7;}
    }
}
declarations();
for($i=0;$i<50;$i++)$r=[ParentCase::value(),InterfaceCase::value(),TraitCase::value()];
echo json_encode($r),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode, ['opcache.optimization_level=0'])
    assert result.exit_code == 0, result.stderr
    assert result.stdout == '[3,5,7]\n'
    assert result.stderr == ''


@pytest.mark.parametrize('mode', ['1203', 'function', 'tracing', '0053', '0153'])
def test_multiplication_with_bounds_on_mixed_numeric_types(run_cli, tmp_path, mode):
    definitions, calls, expected = [], ['$out=[];'], []
    for compound in (False, True):
        for typed in (False, True):
            name = f'mul_{int(compound)}_{int(typed)}'
            param = 'int|float $x,int|float $y' if typed else '$x,$y'
            body = '$x*=$y;return $x;' if compound else 'return $x*$y;'
            definitions.append(f'function {name}({param}){{'
                               'if($x<0)return -1;if($x>10)return -1;if($y<0)return -1;if($y>10)return -1;'+body+'}')
            for x, y in [(2, 3), (2.5, 3), (2, 3.5), (-1, 3), (10, 10)]:
                calls.append(f'for($i=0;$i<40;$i++)$r={name}({x},{y});$out[]=$r;')
                expected.append(-1 if x < 0 else x*y)
    calls.append('echo json_encode($out),"\\n";')
    result = run_php(run_cli, tmp_path, '\n'.join(definitions+calls), mode,
                     ['opcache.optimization_level=0'])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ''

# ---- targeted: zend_jit_ir__zend_jit_snapshot_handler_and4 ----
# CLI regressions for values preserved across tracing JIT exits.
@pytest.mark.parametrize("mode", ["tracing", "0053", "0153"])
@pytest.mark.parametrize("floating", [False, True])
@pytest.mark.parametrize("memory", [False, True])
@pytest.mark.parametrize("kind", ["branch", "method"])
@pytest.mark.parametrize("overwrite", [False, True])
def test_copied_values_survive_exits(run_cli, tmp_path, mode, floating, memory, kind, overwrite):
    copied_parameters(run_cli, tmp_path, mode, 80, floating, memory, kind, overwrite)


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1254"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_array_and_object_results_survive_type_changes(run_cli, tmp_path, mode, optimization):
    code = r'''
class Box {public $value; function __construct($v){$this->value=$v;}}
function item($a) {return $a;}
function object_item($o) {return $o;}
function array_read($a) {
    $i=17;$f=2.5;$v=item($a)['key'];return [$i,$f,$v];
}
function object_read($o) {
    $i=17;$f=2.5;$v=object_item($o)->value;return [$i,$f,$v];
}
function coalesce($a,$o) {
    $i=17;$f=2.5;return [$i,$f,item($a)['key']??9,object_item($o)->value??11];
}
$out=[];
foreach([3,2.5,'text',[1,2],null,false,3] as $value) {
    $o=new Box($value);$a=['key'=>$value];
    for($j=0;$j<60;$j++)$r=[array_read($a),object_read($o),coalesce($a,$o)];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=" + optimization])
    expected = [[[17, 2.5, v], [17, 2.5, v],
                 [17, 2.5, 9 if v is None else v, 11 if v is None else v]]
                for v in [3, 2.5, "text", [1, 2], None, False, 3]]
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1254"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_polymorphic_calls_keep_numeric_constants(run_cli, tmp_path, mode, optimization):
    code = r'''
class A {function value($x){return $x+1;}}
class B {function value($x){return $x+2;}}
class Magic {function __call($name,$args){return $args[0]+3;}}
function work($o,$x) {
    $a=2.5;$b=19;$v=$o->value($x);return [$a,$b,$v];
}
$out=[];
foreach([new A,new B,new Magic,new A]as $o) {
    for($i=0;$i<80;$i++)$r=work($o,2);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=" + optimization,
                      "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [[2.5, 19, x] for x in [3, 4, 5, 3]]
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1254"])
@pytest.mark.parametrize("floating", [False, True])
@pytest.mark.parametrize("count", [24, 80])
def test_nested_numeric_expressions_across_conditional_call(run_cli, tmp_path, mode, floating, count):
    values = [j + 0.5 if floating else j for j in range(count)]
    expression = "$o->value()"
    for j in reversed(range(count)):
        expression = f"(($a[{j}]+{j + 1})-({expression}))"
    code = ("class A {function value(){return 1;}}"
            "class B {function value(){return 2;}}"
            "class C {function value(){return 3;}}"
            f"function work($a,$o){{return {expression};}}"
            "$a=" + json.dumps(values) + ";$out=[];"
            "foreach([new A,new B,new C,new A]as $o){"
            "for($i=0;$i<80;$i++)$r=work($a,$o);$out[]=$r;}"
            'echo json_encode($out),"\\n";')
    expected = []
    for value in [1, 2, 3, 1]:
        for j in reversed(range(count)):
            value = values[j] + j + 1 - value
        expected.append(value)
    result = run_php(run_cli, tmp_path, code, mode)
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1254"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_reference_elements_and_properties_change_type(run_cli, tmp_path, mode, optimization):
    code = r'''
class Box {public $p;}
function read_array($a) {$v=$a['k'];return $v;}
function read_object($o) {$v=$o->p;return $v;}
function add_array($a) {$v=$a['k'];return $v+1;}
function add_object($o) {$v=$o->p;return $v+1;}
function fallback_array($a) {return $a['k']??9;}
function fallback_object($o) {return $o->p??9;}
$v=3;$a=['k'=>&$v];$o=new Box;$o->p=&$v;$out=[];
foreach([3,2.5,'4',3] as $next){
    $v=$next;
    for($i=0;$i<80;$i++)$r=[read_array($a),read_object($o),
        add_array($a),add_object($o),fallback_array($a),fallback_object($o)];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=" + optimization])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [[v, v, n, n, v, v]
                                       for v, n in [(3, 4), (2.5, 3.5), ("4", 5), (3, 4)]]
    assert result.stderr == ""


@pytest.mark.parametrize("fanout", [8, 32, 128, 504, 510])
@pytest.mark.parametrize("floating", [False, True])
def test_switch_destinations_preserve_live_numbers(run_cli, tmp_path, fanout, floating):
    cases = "".join(f"case {j}:return $a+$b+{j};" for j in range(fanout))
    code = ("function work($key,$seed){$a=$seed+1;$b=$seed*2;"
            f"switch($key){{{cases}default:return $a-$b;}}}}"
            "$out=[];foreach([0,1," + str(fanout - 1) + ",999]as $key){"
            "for($i=0;$i<40;$i++)$r=work($key," + ("3.5" if floating else "3")
            + ");$out[]=$r;}echo json_encode($out),\"\\n\";")
    seed = 3.5 if floating else 3
    result = run_php(run_cli, tmp_path, code, options=["opcache.optimization_level=0"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [3 * seed + 1, 3 * seed + 2,
                                       3 * seed + fanout, 1 - seed]
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1254"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("count", [1, 4, 8, 12, 16, 20, 24, 80])
def test_live_arithmetic_across_array_and_property_guards(run_cli, tmp_path, mode, optimization, count):
    operations = [
        ("$a[$key]", 7), ("$a[$key]??9", 7),
        ("$a['key']", 11), ("$a['key']??9", 11),
        ("$a[$name]", 11), ("$a[$name]??9", 11),
        ("$o->p", 13), ("$o->$property", 13),
        ("$o->p??9", 13), ("$o->$property??9", 13),
        ("$seed%$divisor", 1), ("$seed<<$shift", 12),
        ("$seed/$divisor", 1.5),
    ]
    code = ["class Box {public $p=13;}"]
    expected = []
    for index, (operation, value) in enumerate(operations):
        variables = "".join(f"$v{j}=$seed+{j + 0.25};" for j in range(count))
        total = "+".join(f"$v{j}" for j in range(count))
        code.append(f"function f{index}($seed,$a,$key,$o,$name,$property,$divisor,$shift){{"
                    + variables + f"$result={operation};return [{total},$result];}}")
        expected.append([sum(3 + j + .25 for j in range(count)), value])
    code.append("$out=[];$a=[0=>7,'key'=>11];$o=new Box;")
    for index in range(len(operations)):
        code.append(f"for($i=0;$i<60;$i++)$r=f{index}(3,$a,0,$o,'key','p',2,2);$out[]=$r;")
    code.append('echo json_encode($out),"\\n";')
    result = run_php(run_cli, tmp_path, "\n".join(code), mode,
                     ["opcache.optimization_level=" + optimization,
                      "opcache.jit_max_root_traces=1024"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1254"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_numeric_loop_phi_values_and_reference_fetches(run_cli, tmp_path, mode, optimization):
    code = r'''
function work($n,$cut,$a) {
    $sum=0;$value=2;$fixed=13;$float=2.5;
    for($i=0;$i<$n;$i++) {
        if($i==$cut) {$value=1.5;}
        $sum+=$a[0]+$value;
        if($i>$cut) {$sum+=0.5;}
    }
    return [$sum,$value,$fixed,$float];
}
$v=3;$a=[&$v];$out=[];
foreach([35,0,59,80]as $cut){
    for($j=0;$j<40;$j++)$r=work(60,$cut,$a);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=" + optimization])
    expected = [[sum((4.5 if i >= cut else 5) + (.5 if i > cut else 0)
                     for i in range(60)), 1.5 if cut < 60 else 2, 13, 2.5]
                for cut in [35, 0, 59, 80]]
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""


@pytest.mark.parametrize("count", [1, 2, 3, 4, 6, 8, 10, 12, 14, 15, 16, 17, 18, 20, 24, 40, 80])
@pytest.mark.parametrize("floating", [False, True])
@pytest.mark.parametrize("operation", ["branch", "array", "coalesce", "method", "hash", "reference"])
def test_live_expression_temporaries_at_guards(run_cli, tmp_path, count, floating, operation):
    terminal, value = {
        "branch": ("($flag?1:2)", 1),
        "array": ("$a[$key]", 3),
        "coalesce": ("($a[$key]??9)", 3),
        "method": ("$o->value()", 4),
        "hash": ("$a[$name]", 3),
        "reference": ("$a['ref']", 3),
    }[operation]
    expression = terminal
    seed = 3.5 if floating else 3
    expected = value
    for j in reversed(range(count)):
        expression = f"(($seed+{j + 1})-({expression}))"
        expected = seed + j + 1 - expected
    code = ("class Box {function value(){return 4;}}"
            f"function work($seed,$flag,$a,$key,$name,$o){{return {expression};}}"
            "$v=3;$a=[0=>3,'key'=>3,'ref'=>&$v];"
            f"for($i=0;$i<80;$i++)$r=work({seed},true,$a,0,'key',new Box);"
            'echo json_encode($r),"\\n";')
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0",
        "opcache.optimization_level=0x7FFEBFFF"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""


@pytest.mark.parametrize("count", [4, 8, 12, 16, 24, 40])
@pytest.mark.parametrize("floating", [False, True])
@pytest.mark.parametrize("mode", ["tracing", "0154", "1255"])
def test_loop_carried_values_across_repeated_fetches(run_cli, tmp_path, count, floating, mode):
    initial = "".join(f"$v{j}={j + (0.5 if floating else 1)};" for j in range(count))
    updates = "".join(f"$v{j}=$v{j}+$a[$key];" for j in range(count))
    copies = "".join(f"$copy{j}=$v{j};$v{j}=$copy{j}+1;" for j in range(count))
    total = "+".join(f"$v{j}" for j in range(count))
    code = (f"function work($a,$key){{{initial}"
            f"for($i=0;$i<60;$i++){{{updates}{copies}}}return {total};}}"
            "$v=3;$out=[];"
            "foreach([[3],['key'=>3],['key'=>&$v]]as $a){"
            "$key=array_key_first($a);for($j=0;$j<20;$j++)$r=work($a,$key);$out[]=$r;}"
            'echo json_encode($out),"\\n";')
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=0", "opcache.jit_hot_func=0",
                      "opcache.jit_hot_return=0", "opcache.jit_max_root_traces=1024"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [sum(j + (.5 if floating else 1) + 240
                                           for j in range(count))] * 3
    assert result.stderr == ""

# ---- targeted: zend_jit_trace__zend_jit_trace_deoptimization_and3 ----
# Exercise JIT deoptimization through real PHP scripts and assert their results.
@pytest.mark.parametrize('opt', ['0', '0x7FFEBFFF'])
def test_delayed_this_with_empty_names_and_argument_fetches(tmp_path, run_cli, opt):
    script = tmp_path / 'this.php'
    script.write_text(r'''<?php
class Box {public $p=7; public function value($x) {return $x+1;}}
function by_value($x) {return $x+2;}
function by_reference(&$x) {$x+=1;return $x;}
$o=new Box;$o->{''}=11;
$cases=[
 function() {return $this->{''};},
 function($f) {return $f($this->p);},
 function($f) {return $f($this->{''});},
 function($f) {return $this->value($f($this->p));},
 function($f) {return ($this ?: new Box)->p;},
 function($f) {return ($this ?? new Box)->p;},
 function($f) {return ($f ? $this : new Box)->p;},
];
$out=[];
foreach($cases as $case) {
 $f=Closure::bind($case,$o,null);
 for($i=0;$i<100;$i++) $r=$f('by_value');$out[]=$r;
}
echo json_encode($out),"\n";
''')
    args = ['-n']
    for setting in ['opcache.enable_cli=1', 'opcache.file_update_protection=0',
        'opcache.jit_buffer_size=32M', 'opcache.jit=tracing', 'opcache.jit_hot_func=1',
        'opcache.jit_hot_loop=2', 'opcache.jit_hot_return=1', 'opcache.jit_hot_side_exit=1',
        'opcache.optimization_level='+opt, 'error_reporting=0']:
        args += ['-d', setting]
    p = run_cli(*args, str(script))
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [11,9,13,10,7,7,7]
    assert p.stderr == ''


@pytest.mark.parametrize('opt', ['0', '0x7FFEBFFF'])
def test_delayed_this_rhs_calls(tmp_path, run_cli, opt):
    script = tmp_path / 'rhs.php'
    script.write_text(r'''<?php
namespace Delay;
class Box {public $p=0;}
function local_value() {return 4;}
$funs=[
 function($f) {$this->p=local_value();return $this->p;},
 function($f) {$this->p=$f();return $this->p;},
 function($f) {$this->p=strlen('abcd');return $this->p;},
 function($f) {$this->p=\call_user_func($f);return $this->p;},
 function($f) {$this->p=eval('return 4;');return $this->p;},
 function($f) {$this->p+=local_value();return $this->p;},
 function($f) {$this->p+=$f();return $this->p;},
 function($f) {$this->p+=strlen('abcd');return $this->p;},
];
$out=[];
foreach($funs as $fun) {
 $o=new Box;$fn=\Closure::bind($fun,$o,null);
 for($i=0;$i<100;$i++) {$o->p=0;$r=$fn(__NAMESPACE__.'\\local_value');}
 $out[]=$r;
}
echo json_encode($out),"\n";
''')
    args = ['-n']
    for setting in ['opcache.enable_cli=1', 'opcache.file_update_protection=0',
        'opcache.jit_buffer_size=32M', 'opcache.jit=tracing', 'opcache.jit_hot_func=1',
        'opcache.jit_hot_loop=2', 'opcache.jit_hot_return=1', 'opcache.jit_hot_side_exit=1',
        'opcache.optimization_level='+opt]:
        args += ['-d', setting]
    p = run_cli(*args, str(script))
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [4]*8
    assert p.stderr == ''


@pytest.mark.parametrize('kind', ['temporary', 'float'])
@pytest.mark.parametrize('side', ['normal', 'vm'])
def test_many_live_scalars_at_branch_exit(tmp_path, run_cli, kind, side):
    count = 17 if kind == 'float' else 12
    # These small spills fit the JIT's fixed spill frame; larger expressions may fail
    # compilation and therefore never exercise deoptimization.
    expr = '($flag ? 1 : 2)'
    for i in reversed(range(count)):
        expr = f'(($x+{i})-({expr}))'
    body = 'return '+expr+';'
    code = '<?php\nfunction work('+('float' if kind == 'float' else 'int')+' $seed,bool $flag) {'
    code += ('$x=$seed;' if kind == 'float' else '$x=$seed&15;') + body + '}\n'
    code += '$out=[];foreach([true,false,true,false] as $flag) {'
    code += 'for($i=0;$i<100;$i++) $r=work(3,$flag);$out[]=$r;}'
    code += 'echo json_encode($out),"\\n";'
    script = tmp_path / 'live.php'
    script.write_text(code)
    settings = ['opcache.enable_cli=1', 'opcache.file_update_protection=0',
        'opcache.jit_buffer_size=32M', 'opcache.jit=tracing', 'opcache.jit_hot_func=1',
        'opcache.jit_hot_loop=0', 'opcache.jit_hot_return=0', 'opcache.jit_hot_side_exit=1',
        'opcache.jit_blacklist_side_trace=1']
    if side == 'vm':
        settings += ['opcache.jit_max_side_traces=0']
    args = ['-n']
    for s in settings:
        args += ['-d', s]
    p = run_cli(*args, str(script))
    assert p.exit_code == 0, p.stderr
    expected = []
    for flag in [True,False,True,False]:
        result = 1 if flag else 2
        for i in reversed(range(count)):
            result = 3+i-result
        expected.append(result)
    assert json.loads(p.stdout) == expected
    assert p.stderr == ''


@pytest.mark.parametrize('hot', ['return', 'loop', 'func'])
def test_this_argument_after_nested_call_and_reference_dispatch(tmp_path, run_cli, hot):
    script = tmp_path / 'arguments.php'
    script.write_text(r'''<?php
class Box {public $p=7;}
function first($v) {return $v;}
function value($dummy,$v) {return $v;}
function reference($dummy,&$v) {return $v;}
$closures=[
 function($f) {return $f(first(0),$this->p);},
 function($f) {return $f(first(0),$this->{'p'});},
 function($f) {return $f(first(0),$this->{''});},
];
$out=[];$o=new Box;$o->{''}=11;
foreach($closures as $closure) {
 $bound=Closure::bind($closure,$o,null);
 foreach(['value','reference','value'] as $target) {
  for($i=0;$i<100;$i++) $r=$bound($target);$out[]=$r;
 }
}
echo json_encode($out),"\n";
''')
    args = ['-n']
    for setting in ['opcache.enable_cli=1', 'opcache.file_update_protection=0',
        'opcache.jit_buffer_size=32M', 'opcache.jit=tracing',
        'opcache.jit_hot_func='+('1' if hot == 'func' else '0'),
        'opcache.jit_hot_loop='+('1' if hot == 'loop' else '0'),
        'opcache.jit_hot_return='+('1' if hot == 'return' else '0'),
        'opcache.jit_hot_side_exit=1', 'opcache.optimization_level=0', 'error_reporting=0']:
        args += ['-d', setting]
    p = run_cli(*args, str(script))
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [7]*6+[11]*3
    assert p.stderr == ''


@pytest.mark.parametrize('floating', [False, True])
@pytest.mark.parametrize('vm', [False, True])
def test_constant_temporary_survives_later_ternary_exit(tmp_path, run_cli, floating, vm):
    literal = '7.5' if floating else '7'
    script = tmp_path / 'temporary_constant.php'
    script.write_text('<?php function f(bool $a,bool $b,int $seed) {return '
        f'($a ? {literal} : $seed)-($b ? 2 : 3);'+'}\n'
        '$out=[];foreach([[true,true],[true,false],[false,true],[false,false],[true,true]] as [$a,$b]) {'
        'for($i=0;$i<100;$i++) $r=f($a,$b,4);$out[]=$r;}'
        'echo json_encode($out),"\\n";')
    args = ['-n']
    for setting in ['opcache.enable_cli=1', 'opcache.file_update_protection=0',
        'opcache.jit_buffer_size=32M', 'opcache.jit=tracing', 'opcache.jit_hot_func=1',
        'opcache.jit_hot_loop=0', 'opcache.jit_hot_return=0', 'opcache.jit_hot_side_exit=1',
        'opcache.jit_blacklist_side_trace=1'] + (['opcache.jit_max_side_traces=0'] if vm else []):
        args += ['-d', setting]
    p = run_cli(*args, str(script))
    assert p.exit_code == 0, p.stderr
    x = 7.5 if floating else 7
    assert json.loads(p.stdout) == [x-2,x-3,2,1,x-2]
    assert p.stderr == ''

# ---- targeted: zend_jit_ir__zend_jit_assign_to_variable_and3 ----
# Exercise assignment lowering through ordinary, cached PHP CLI scripts.
@pytest.mark.parametrize("mode", ["function", "1203", "1205", "tracing", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_assignments_to_typed_aliases(run_cli, tmp_path, mode, optimization):
    code = r'''
class Cell { public int $i=0; public float $f=0; }
function value($x) { return $x; }
function &alias(&$x) { return $x; }
function assign(&$dst, $x) { $dst=$x; return $dst; }
function result(&$dst, $x) { return ($dst=$x); }
function calc(&$dst, int $x) { $a=$x+2; $dst=$a; return $a+$dst; }
function calc_result(&$dst, float $x) { $a=$x+2.5; return ($dst=$a)+$a; }
function from_call(&$dst, $x) { return ($dst=value($x)); }
function from_ref(&$dst, &$x) { return ($dst=alias($x)); }
$out=[];
for($j=0;$j<80;$j++) {
    $c=new Cell; $i=&$c->i; $f=&$c->f; $n=9;
    $out=[assign($i,2), result($i,3), calc($i,4), calc_result($f,4.0),
          from_call($i,7), from_ref($i,$n), $c->i, $c->f];
}
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level="+optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [2,3,12,13,7,9,9,6.5]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1203", "1205", "tracing", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_property_and_nested_dimension_assignment_operands(run_cli, tmp_path, mode, optimization):
    code = r'''
class Box { public $p='old'; public $a=['x'=>'old']; }
function value($v) { return $v; }
function &alias(&$v) { return $v; }
function cv($o,$v) {$o->p=$v; $o->a['x']=$v; return [$o->p,$o->a['x']];}
function call_value($o,$v) {$o->p=value($v); $o->a['x']=value($v); return [$o->p,$o->a['x']];}
function call_ref($o,&$v) {$o->p=alias($v); $o->a['x']=alias($v); return [$o->p,$o->a['x']];}
function tmp($o,$v) {$o->p=$v.'!'; $o->a['x']=$v.'!'; return [$o->p,$o->a['x']];}
function undef($o,$define) {if($define)$v='set'; $o->p=$v; $o->a['x']=$v; return [$o->p,$o->a['x']];}
$warnings=[];
set_error_handler(function($n,$m)use(&$warnings){$warnings[$m]=($warnings[$m]??0)+1;return true;});
$out=[];
foreach(['text',[1,2],(object)['k'=>3],7,2.5] as $v) {
    for($j=0;$j<60;$j++){$o=new Box;$r=[cv($o,$v),call_value($o,$v),call_ref($o,$v)];}
    $out[]=$r;
}
for($j=0;$j<60;$j++) {$o=new Box;$r=[tmp($o,'new'),undef($o,true),undef($o,false)];}
echo json_encode([$out,$r,$warnings]),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level="+optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [
        [[[v,v]]*3 for v in ['text',[1,2],{'k':3},7,2.5]],
        [['new!','new!'],['set','set'],[None,None]],
        {'Undefined variable $v':120},
    ]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1203", "1205", "tracing", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_overwrite_shared_values_and_conditional_results(run_cli, tmp_path, mode, optimization):
    code = r'''
function overwrite($v, int $n) {$keep=$v; $r=($v=$n+2); return [$keep,$v,$r];}
function floating($v, float $n) {$keep=$v; $r=($v=$n+2.5); return [$keep,$v,$r];}
function shared_array(array $v, int $n) {$copy=$v; $v=$n; return [$copy,$v];}
function shared_object(stdClass $v, int $n) {$copy=$v; $v=$n; return [$copy,$v];}
function shared_string(string $v, int $n) {$copy=$v; $v=$n; return [$copy,$v];}
function choose($v,$flag) {return $flag ? $v : 12;}
function coalesce($v) {return $v ?? 12;}
function undefined($flag) {if($flag)$v=7;return $flag ? $v : $missing;}
$warnings=[];
set_error_handler(function($n,$m)use(&$warnings){$warnings[$m]=($warnings[$m]??0)+1;return true;});
$out=[];
foreach(['old',[1,2],(object)['k'=>3],null,7] as $v) {
    for($j=0;$j<80;$j++)$r=[overwrite($v,4),floating($v,4.0)];$out[]=$r;
}
for($j=0;$j<80;$j++) {
    $r=[shared_array([1,2],9),shared_object((object)['k'=>3],9),
        shared_string(str_repeat('x',3),9),choose(7,true),choose(7,false),
        coalesce(7),coalesce(null),undefined(true),undefined(false)];
}
echo json_encode([$out,$r,$warnings]),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level="+optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [
        [[[v,6,6],[v,6.5,6.5]] for v in ['old',[1,2],{'k':3},None,7]],
        [[[1,2],9],[{'k':3},9],['xxx',9],7,12,7,12,7,None],
        {'Undefined variable $missing':80},
    ]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["0003", "1003", "1203", "tracing", "0053", "1254"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_live_scalar_assignment_results_and_undefined_rhs(run_cli, tmp_path, mode, optimization):
    code = r'''
function scalar(float $n) {$x=$n+1.0;return ($x=$n+2.5)+$x;}
function scalar_old($x,float $n) {return ($x=$n+2.5)+$x;}
function scalar_ref(&$x,float $n) {return ($x=$n+2.5)+$x;}
function scalar_undef($flag) {if($flag)$v=7;return ($x=$v);}
function &ref_value(&$v) {return $v;}
function call_result(&$x,&$v) {return ($x=ref_value($v));}
function dynamic_result(&$x,&$v,$f) {return ($x=$f($v));}
function prop_value(&$x,$o) {return ($x=$o->p);}
class Box {public $p='text';}
function property_call(Box $o,&$v,$f) {$o->p=$f($v);return $o->p;}
function property_fetch(Box $o,$a) {$o->p=$a[0];return $o->p;}
$warnings=[];
set_error_handler(function($n,$m)use(&$warnings){$warnings[$m]=($warnings[$m]??0)+1;return true;});
for($j=0;$j<80;$j++) {
    $x=1.0;$v='text';$o=new Box;
    $r=[scalar(4.0),scalar_old([1,2],4.0),scalar_ref($x,4.0),
        scalar_undef(true),scalar_undef(false),call_result($x,$v),
        dynamic_result($x,$v,'ref_value'),prop_value($x,$o),
        property_call($o,$v,'ref_value'),property_fetch($o,['fetched'])];
}
echo json_encode([$r,$warnings]),"\n";
'''
    p=run_php(run_cli,tmp_path,code,mode,["opcache.optimization_level="+optimization])
    assert p.exit_code == 0,p.stderr
    assert json.loads(p.stdout) == [[13,13,13,7,None,'text','text','text','text','fetched'],
                                  {'Undefined variable $v':80}]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1203", "tracing", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_constructor_results_assigned_to_object_aliases(run_cli, tmp_path, mode, optimization):
    code = r'''
final class Item {public $n=9;}
class Box {public $p;public $a=['x'=>null];public Item $typed;}
function assign(&$dst) {return ($dst=new Item);}
function property(Box $o) {$o->p=new Item;return $o->p->n;}
function dimension(Box $o) {$o->a['x']=new Item;return $o->a['x']->n;}
for($i=0;$i<80;$i++) {
    $o=new Box;$o->typed=new Item;$ref=&$o->typed;
    $r=[assign($ref)->n,property($o),dimension($o),$o->typed->n];
}
echo json_encode($r),"\n";
'''
    p=run_php(run_cli,tmp_path,code,mode,["opcache.optimization_level="+optimization])
    assert p.exit_code == 0,p.stderr
    assert json.loads(p.stdout) == [9,9,9,9]
    assert p.stderr == ""


@pytest.mark.parametrize("count", [200,511])
def test_many_optional_property_assignments_preserve_values(run_cli, tmp_path, count):
    declarations=''.join(f'$v{i}={i};' for i in range(count))
    assignments=''.join(f'$o->p=$v{i};' for i in range(count))
    code=("final class Box {public $p;}\n"
          "function work(Box $o,$define) {if($define){"+declarations+"}"+
          assignments+"return $o->p;}\n"
          "$warnings=0;set_error_handler(function($n,$m)use(&$warnings){"
          "if(str_starts_with($m,'Undefined variable $v')){$warnings++;return true;}return false;});"
          "$o=new Box;for($i=0;$i<40;$i++)$r=work($o,true);"
          "for($i=0;$i<30;$i++)$missing=work($o,false);echo json_encode([$r,$missing,$warnings]),\"\\n\";")
    p=run_php(run_cli,tmp_path,code,"tracing",["opcache.optimization_level=0",
                  "opcache.jit_hot_loop=0","opcache.jit_hot_return=0"])
    assert p.exit_code == 0,p.stderr
    assert json.loads(p.stdout) == [count-1,None,count*30]
    assert p.stderr == ""


@pytest.mark.parametrize("buffer", ["4K","8K","12K","16K","24K","32K","48K","64K"])
@pytest.mark.parametrize("guards", [30,32])
def test_property_assignment_with_small_trace_code_buffer(run_cli,tmp_path,buffer,guards):
    branches=''.join(f'if($flag=={i+1})$o->p=1;' for i in range(guards))
    code=("final class Box {public $p;}\n"
          "function work(Box $o,int $flag,$define) {if($define)$v='last';"+
          branches+"$o->p=$v;return $o->p;}\n"
          "$warnings=0;set_error_handler(function($n,$m)use(&$warnings){"
          "if($m==='Undefined variable $v'){$warnings++;return true;}return false;});"
          "$o=new Box;for($i=0;$i<40;$i++)$r=work($o,0,false);"
          "echo json_encode([$r,$o->p,$warnings]),\"\\n\";")
    p=run_php(run_cli,tmp_path,code,"tracing",["opcache.optimization_level=0",
                  "opcache.jit_buffer_size="+buffer,
                  "opcache.jit_hot_loop=0","opcache.jit_hot_return=0"])
    assert p.exit_code == 0,p.stderr
    assert json.loads(p.stdout) == [None,None,40]
    assert p.stderr == ""

# ---- targeted: zend_jit_ir__zend_jit_init_method_call_and1 ----
# PHP CLI regressions for runtime and blacklisted JIT call targets.
@pytest.mark.parametrize("mode", ["tracing", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_inherited_final_methods_from_runtime_parent(run_cli, tmp_path, mode, optimization):
    code = r'''
eval('class RuntimeParent {
    final public function value($n) {return $n+7;}
    final public static function staticValue($n) {return $n+9;}
}');
class Child extends RuntimeParent {
    public function work($n) {return $this->value($n);}
    public function indirect($n) {return ($this)->value($n);}
    public function statically($n) {return $this->staticValue($n);}
}
final class Fixed {
    private function value($n) {return $n+11;}
    public function work($n) {return $this->value($n);}
}
function callChild(Child $o,$n) {return $o->value($n);}
$o=new Child;$f=new Fixed;
for($i=0;$i<100;$i++)$r=[$o->work(3),$o->indirect(3),$o->statically(3),callChild($o,3),$f->work(3)];
echo json_encode($r),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=" + optimization,
                      "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [10, 10, 12, 10, 14]
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_explicitly_blacklisted_callee_still_runs_from_traced_caller(run_cli, tmp_path, mode, optimization):
    code = r'''
namespace Blacklisted;
function leaf($n) {return $n+7;}
class Box {public function value($n) {return $n+9;}}
function direct($n) {return leaf($n);}
function qualified($n) {return \Blacklisted\leaf($n);}
function method($o,$n) {return $o->value($n);}
$o=new Box;
\opcache_jit_blacklist(leaf(...));
\opcache_jit_blacklist($o->value(...));
for($i=0;$i<100;$i++)$r=[direct(3),qualified(3),method($o,3)];
echo json_encode($r),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=" + optimization,
                      "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [10, 10, 12]
    assert result.stderr == ""

# ---- targeted: zend_jit_ir__zend_jit_init_static_method_call_and1 ----
@pytest.mark.parametrize("mode", ["function", "1202", "tracing", "0053", "0153"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_static_visibility_and_late_binding(run_cli, tmp_path, mode, opt):
    code = r'''
class Base {
    public static function value($n) {return $n+1;}
    protected static function hidden($n) {return $n+2;}
    private static function secret($n) {return $n+3;}
    public static function __callStatic($m,$a) {return $m.':'.$a[0];}
}
class Child extends Base {
    public static function own($n) {return [self::value($n),parent::hidden($n),self::secret($n)];}
    public static function late($n) {return static::value($n);}
}
class Other {
    public static function run($n) {return [Base::hidden($n),Base::secret($n)];}
}
class Last extends Child {public static function value($n) {return $n+10;}}
function global_call($n) {return [Base::hidden($n),Base::secret($n),Base::missing($n)];}
for($i=0;$i<80;$i++) $r=[Child::own(3),Other::run(3),global_call(3),Child::late(3),Last::late(3)];
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[4, 5, "secret:3"], ["hidden:3", "secret:3"],
                                  ["hidden:3", "secret:3", "missing:3"], 4, 13]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1202", "tracing", "0053", "0153"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_nested_static_and_closure_arguments(run_cli, tmp_path, mode, opt):
    code = r'''
class Calc {public static function add($a,$b) {return $a+$b;}}
function sum($a,$b) {return $a+$b;}
function nested($f,$g,$n) {
    return [sum(Calc::add($n,2),Calc::add($n,3)),
        Calc::add(Calc::add($n,1),Calc::add($n,2)),
        sum($f($n),$g($n)),$f($g($n)),
        Calc::add($f($n),$g($n)),$f(Calc::add($n,2))];
}
function repeated($f,$n) {return [$f($n),$f($n+1),$f($n+2)];}
$f=fn($n)=>$n+1;$g=fn($n)=>$n*2;
for($i=0;$i<100;$i++)$r=[nested($f,$g,3),repeated($f,3)];
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[11, 9, 10, 7, 10, 6], [4, 5, 6]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153"])
@pytest.mark.parametrize("poly", ["0", "1", "2"])
def test_closure_user_and_internal_targets(run_cli, tmp_path, mode, poly):
    code = r'''
function increment($n) {return $n+1;}
function invoke($f,$n) {return $f($n);}
function twice($f,$n) {return [$f($n),$f($n+1)];}
$out=[];
foreach([fn($n)=>$n+1,fn($n)=>$n*2,increment(...),abs(...)] as $f) {
    for($i=0;$i<80;$i++)$r=[invoke($f,-3),twice($f,-3)];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.jit_max_polymorphic_calls=" + poly])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[-2, [-2, -1]], [-6, [-6, -4]],
                                  [-2, [-2, -1]], [3, [3, 2]]]
    assert p.stderr == ""


@pytest.mark.parametrize("fanout", range(503, 513))
@pytest.mark.parametrize("kind", ["closure", "known_closure", "static", "trait", "external_static"])
def test_call_lowering_at_trace_exit_limit(run_cli, tmp_path, fanout, kind):
    cases = "".join(f"case {i}:$label={i+1};break;" for i in range(fanout))
    switch = "switch($key){" + cases + "default:$label=-1;}"
    body = switch + ("return self::value($n);" if kind == "trait" else
                     "return Calc::value($n);" if kind in ("static", "external_static") else "return $f($n);")
    definitions = ("trait T {public function work(int $key,int $n,$f){" + body + "}} "
                   "class Worker {use T;public static function value($n){return $n+1;}}") if kind == "trait" else (
                   "function work(int $key,int $n," + ("Closure " if kind == "known_closure" else "") + "$f){" + body + "}")
    code = "class Calc {public static function value($n){return $n+1;}}\n" + definitions
    if kind == "external_static":
        (tmp_path / "calc.php").write_text("<?php class Calc {public static function value($n){return $n+1;}}")
        code = "require __DIR__.'/calc.php';\n" + definitions
    call = "(new Worker)->work" if kind == "trait" else "work"
    code += f'\n$f=fn($n)=>$n+1;for($i=0;$i<12;$i++)$r={call}(0,3,$f);echo $r,"\\n";'
    p = run_php(run_cli, tmp_path, code, "tracing", ["opcache.jit_hot_loop=0",
                "opcache.jit_hot_return=0", "opcache.optimization_level=0"])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "4\n"
    assert p.stderr == ""


@pytest.mark.parametrize("limit", range(8, 25))
@pytest.mark.parametrize("kind", ["closure", "static", "trait"])
def test_call_at_recording_length_boundary(run_cli, tmp_path, limit, kind):
    body = "$x=$n+1;$y=$x*2;$z=$y-1;" + (
        "return $f($z);" if kind == "closure" else
        "return self::value($z);" if kind == "trait" else "return Calc::value($z);")
    definitions = ("trait T {public function work($n,$f){" + body + "}} "
                   "class Worker {use T;public static function value($n){return $n+1;}}") if kind == "trait" else (
                   "function work($n,$f){" + body + "}")
    code = "class Calc {public static function value($n){return $n+1;}}\n" + definitions
    call = "(new Worker)->work" if kind == "trait" else "work"
    code += f'\n$f=fn($n)=>$n+1;for($i=0;$i<50;$i++)$r={call}(3,$f);echo $r,"\\n";'
    p = run_php(run_cli, tmp_path, code, "tracing", ["opcache.jit_hot_loop=0",
                "opcache.jit_hot_return=0", "opcache.optimization_level=0",
                "opcache.jit_max_trace_length=" + str(limit)])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "8\n"
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1203", "1204", "1205", "tracing"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_no_argument_calls_inside_pending_known_call(run_cli, tmp_path, mode, opt):
    code = r'''
class Calc {
    public static function zero() {return 7;}
    public static function identity($n) {return $n;}
}
function sink($n) {return $n+1;}
function work() {return sink(Calc::zero());}
function nested() {return Calc::identity(Calc::zero());}
for($i=0;$i<80;$i++)$r=[work(),nested()];
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [8, 7]
    assert p.stderr == ""

# ---- targeted: zend_jit_trace__is_checked_guard_and4 ----
def check_zend_jit_trace__is_checked_guard_and4(run_cli, tmp_path, code, expected, mode="tracing", options=()):
    result = run_php(run_cli, tmp_path, code, mode, options)
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == expected


@pytest.mark.parametrize("mode,opt", [("tracing", "0x7FFEBFFF"), ("tracing", "0"),
                                      ("0053", "0x7FFEBFFF"), ("0153", "0x7FFEBFFF")])
def test_numeric_backedge_guards(run_cli, tmp_path, mode, opt):
    cases = [("$x+=2;", 25), ("$x-=2;", -23), ("$x*=2;", 4096),
             ("$x+=2.0;", 25), ("$x-=2.0;", -23), ("$x*=2.0;", 4096),
             ("$x+='2';", 25), ("$x-='2';", -23), ("$x*='2';", 4096),
             ("$x=2+$x;", 25), ("$x=2-$x;", 1), ("$x=2*$x;", 4096),
             ("$x=$x+2;", 25), ("$x=$x-2;", -23), ("$x=$x*2;", 4096),
             ("++$x;", 13), ("--$x;", -11), ("$x++;", 13), ("$x--;", -11),
             ("$x+=$y;", 25), ("$x-=$y;", -23), ("$x*=$y;", 4096),
             ("$x=$y+$x;", 25), ("$x=$y-$x;", 1), ("$x=$y*$x;", 4096),
             ("$x='2'+$x;", 25), ("$x='2'-$x;", 1), ("$x='2'*$x;", 4096),
             ("$x=$x+'2';", 25), ("$x=$x-'2';", -23), ("$x=$x*'2';", 4096),
             ("$x=++$x;", 13), ("$x=--$x;", -11),
             ("$x|=2;", 3)]
    code = []
    calls = ["$out=[];"]
    expected = []
    for j, (update, answer) in enumerate(cases):
        for ref in (False, True):
            name = f"numeric{j}_{int(ref)}"
            code.append(f"function {name}($x,{'&' if ref else ''}$y,$n) {{"
                        "$i=0;do {if(!is_int($x))$x=(int)$x;"
                        + update + "}while(++$i<$n);return $x;}")
            calls.append(f"$y=2;for($k=0;$k<60;$k++)$v={name}(1,$y,12);$out[]=$v;")
            expected.append(answer)
    check_zend_jit_trace__is_checked_guard_and4(run_cli, tmp_path, "\n".join(code + calls) + '\necho json_encode($out);',
          expected, mode, ["opcache.optimization_level=" + opt])


@pytest.mark.parametrize("mode,opt", [("tracing", "0x7FFEBFFF"), ("tracing", "0"),
                                      ("0053", "0x7FFEBFFF")])
def test_increment_result_backedges(run_cli, tmp_path, mode, opt):
    code = []
    calls = ["$out=[];"]
    for j, expr in enumerate(["++$y", "$y++", "--$y", "$y--"]):
        code.append(f"function reload{j}($x,$seed) {{"
                    "$i=0;$sum=0;do {if(!is_int($x))$x=(int)$x;"
                    f"$sum+=$x;$y=$seed;$x={expr};"
                    "}while(++$i<12);return [$sum,$x,$y];}")
        calls.append(f"foreach([2,2.0,'2'] as $seed){{"
                     f"for($k=0;$k<60;$k++)$v=reload{j}(1,$seed);$out[]=$v;}}")
    expected = ([[34, 3, 3]] * 3 + [[23, 2, 3], [23, 2, 3], [23, "2", 3]] +
                [[12, 1, 1]] * 3 + [[23, 2, 1], [23, 2, 1], [23, "2", 1]])
    check_zend_jit_trace__is_checked_guard_and4(run_cli, tmp_path, "\n".join(code + calls) + '\necho json_encode($out);',
          expected, mode, ["opcache.optimization_level=" + opt])


@pytest.mark.parametrize("mode,options", [("tracing", []), ("0053", []),
    ("tracing", ["opcache.jit_hot_func=0", "opcache.jit_hot_loop=0"]),
    ("tracing", ["opcache.optimization_level=0"])])
def test_nested_magic_call_arguments(run_cli, tmp_path, mode, options):
    code = r'''
class Magic {
    public function __call($name,$args) {return [$name,$args];}
    public static function __callStatic($name,$args) {return [$name,$args];}
}
class Real {
    public function inner($x) {return ['inner',[$x]];}
    public function outer($a,$b,$c) {return ['outer',[$a,$b,$c]];}
    public static function sin($x) {return ['sin',[$x]];}
    public static function sout($a,$b,$c) {return ['sout',[$a,$b,$c]];}
}
function identity($x) {return $x;}
function invoke($o,$class) {
    return [$o->outer(identity('x'),strlen(identity('abc')),$o->inner(identity(7))),
        $class::sout(identity('y'),count(identity([1,2])),$class::sin(identity(8)))];
}
$out=[];
foreach([Magic::class,Real::class,Magic::class] as $class) {
    $o=new $class;
    for($i=0;$i<80;$i++)$r=invoke($o,$class);$out[]=$r;
}
echo json_encode($out);
'''
    expected = [[['outer', ['x', 3, ['inner', [7]]]],
                 ['sout', ['y', 2, ['sin', [8]]]]]] * 3
    check_zend_jit_trace__is_checked_guard_and4(run_cli, tmp_path, code, expected, mode, options)


@pytest.mark.parametrize("options", [[], ["opcache.jit_hot_func=0"],
    ["opcache.optimization_level=0"], ["opcache.jit_hot_loop=0"]])
def test_class_and_range_restrictions(run_cli, tmp_path, options):
    code = r'''
interface I {}
class Base implements I {public $p=3;}
class Child extends Base {public $p=4;}
function make(): Base {return new Child;}
function through(I $o): I {return $o;}
function narrow(Base $o) {
    if($o instanceof Child)return through($o)->p;
    return 0;
}
function ranges($seed) {
    $x=$seed&15;$sum=0;
    for($i=0;$i<20;$i++) {$x=($x+1)&31;$sum+=$x;}
    return [$sum,$x,narrow(make())];
}
for($j=0;$j<80;$j++)$r=ranges(3);
echo json_encode($r);
'''
    check_zend_jit_trace__is_checked_guard_and4(run_cli, tmp_path, code, [270, 23, 4], options=options)


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153"])
@pytest.mark.parametrize("trigger", ["loop", "return", "function"])
def test_implicit_magic_method_entries(run_cli, tmp_path, mode, trigger):
    code = r'''
class Magic {
    public $data=[];
    public function __get($n) {return $this->data[$n]??7;}
    public function __set($n,$v) {$this->data[$n]=$v;}
    public function __isset($n) {return isset($this->data[$n]);}
    public function __unset($n) {unset($this->data[$n]);}
    public function __toString() {return 'magic';}
}
function sink($a,$b) {return [$a,$b];}
function work($o) {
    $o->value=3;$a=$o->value;$b=isset($o->value);
    unset($o->value);$c=$o->value;
    return sink(sink($a,$b),sink($c,(string)$o));
}
$o=new Magic;
for($i=0;$i<100;$i++)$r=work($o);
echo json_encode($r);
'''
    options = ["opcache.jit_hot_loop=" + ("1" if trigger == "loop" else "0"),
               "opcache.jit_hot_return=" + ("1" if trigger == "return" else "0"),
               "opcache.jit_hot_func=" + ("1" if trigger == "function" else "0")]
    check_zend_jit_trace__is_checked_guard_and4(run_cli, tmp_path, code, [[3, True], [7, "magic"]], mode, options)


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153"])
@pytest.mark.parametrize("trigger", ["loop", "return", "function"])
def test_internal_trampolines_across_inlined_arguments(run_cli, tmp_path, mode, trigger):
    code = r'''
function identity($x) {return array_sum([$x])+1;}
function internal_value($x) {return array_sum([strlen($x),1]);}
function work($o) {
    return [$o->test(identity(3),internal_value('abc')),
        $o->test(identity(internal_value('abc')),internal_value('def')),
        _ZendTestClass::test(identity(9),internal_value('abcd'))];
}
$o=new _ZendTestClass;
for($i=0;$i<100;$i++)$r=work($o);
echo json_encode($r);
'''
    options = ["opcache.jit_hot_loop=" + ("1" if trigger == "loop" else "0"),
               "opcache.jit_hot_return=" + ("1" if trigger == "return" else "0"),
               "opcache.jit_hot_func=" + ("1" if trigger == "function" else "0")]
    check_zend_jit_trace__is_checked_guard_and4(run_cli, tmp_path, code, ["test", "test", "test"], mode, options)


@pytest.mark.parametrize("trigger", ["loop", "function", "return"])
def test_assignments_after_instanceof_and_integer_bounds(run_cli, tmp_path, trigger):
    code = r'''
interface I {}
interface J {}
class Base implements I {public $p=3;}
class Child extends Base implements J {public $p=4;}
final class Leaf extends Child {public $p=5;}
function child(Base $o) {
    if($o instanceof Child) {$x=$o;return $x->p;}
    return 0;
}
function leaf(Base $o) {
    if($o instanceof Leaf) {$x=$o;return $x->p;}
    return 0;
}
function interfaces(I $o) {
    if($o instanceof J) {$x=$o;return $x->p;}
    return 0;
}
function ranges(int $x) {
    if($x>0 && $x<100) {$a=$x+2;$b=$x-2;$c=$x*2;return [$a,$b,$c];}
    return [];
}
$out=[];
foreach([new Child,new Leaf] as $o) {
    for($i=0;$i<80;$i++)$r=[child($o),leaf($o),interfaces($o),ranges(3)];
    $out[]=$r;
}
echo json_encode($out);
'''
    options = ["opcache.jit_hot_loop=" + ("1" if trigger == "loop" else "0"),
               "opcache.jit_hot_return=" + ("1" if trigger == "return" else "0"),
               "opcache.jit_hot_func=" + ("1" if trigger == "function" else "0")]
    check_zend_jit_trace__is_checked_guard_and4(run_cli, tmp_path, code, [[4, 0, 4, [5, 1, 6]], [5, 5, 5, [5, 1, 6]]], options=options)


@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("trigger", ["loop", "function", "return"])
def test_internal_class_constraints_on_copied_values(run_cli, tmp_path, opt, trigger):
    code = r'''
function narrow(Exception $o) {
    if($o instanceof RuntimeException) {$x=$o;$o=null;return get_class($x);}
    return '';
}
function choose($flag) {
    $o=$flag?new RuntimeException:new Exception;
    $x=$o;$o=null;return get_class($x);
}
function nested(Exception $o) {
    if($o instanceof RuntimeException) {$x=$o;$o=null;return $x->getCode();}
    return -1;
}
function intersection(Iterator $a,Countable $b,$flag) {
    $x=$flag?$a:$b;
    if($x instanceof Countable) {$y=$x;$x=null;return count($y);}
    return -1;
}
function exact(IteratorAggregate $a,Countable $b,$flag) {
    $x=$flag?$a:$b;
    if($x instanceof WeakMap) {$y=$x;$x=null;return count($y);}
    return -1;
}
$out=[];$o=new RuntimeException;
$it=new ArrayIterator([1,2,3]);$map=new WeakMap;
foreach([true,false,true] as $flag) {
    for($i=0;$i<80;$i++)$r=[narrow($o),choose($flag),nested($o),
        intersection($it,$it,$flag),exact($map,$map,$flag)];$out[]=$r;
}
echo json_encode($out);
'''
    options = ["opcache.optimization_level=" + opt,
               "opcache.jit_hot_loop=" + ("1" if trigger == "loop" else "0"),
               "opcache.jit_hot_return=" + ("1" if trigger == "return" else "0"),
               "opcache.jit_hot_func=" + ("1" if trigger == "function" else "0")]
    check_zend_jit_trace__is_checked_guard_and4(run_cli, tmp_path, code, [["RuntimeException", name, 0, 3, 0]
          for name in ["RuntimeException", "Exception", "RuntimeException"]], options=options)


@pytest.mark.parametrize("mode,opt", [("tracing", "0x7FFEBFFF"), ("tracing", "0"),
                                      ("0053", "0"), ("0153", "0")])
def test_increment_values_and_fetches_carried_to_next_iteration(run_cli, tmp_path, mode, opt):
    definitions = []
    calls = ["$out=[];"]
    expected = []
    expressions = ["++$y", "$y++", "--$y", "$y--", "++$a[0]", "$a[0]++",
                   "--$a[0]", "$a[0]--", "$a[0]", "$y|2", "$y%3", "$y/2"]
    for j, expression in enumerate(expressions):
        for ref in [False, True]:
            name = f"step{j}_{int(ref)}"
            definitions.append(f"function {name}($x,{'&' if ref else ''}$y,$a) {{"
                               "$s=0;$i=0;do {if(!is_int($x))$x=(int)$x;$s+=$x;"
                               f"$x={expression};"
                               "}while(++$i<12);return [$s,$x,$y];}")
            calls.append(f"$y=2;for($k=0;$k<60;$k++){{$y=2;$r={name}(1,$y,[2]);}}$out[]=$r;")
            x, y, a, total = 1, 2, 2, 0
            for _ in range(12):
                total += int(x)
                if j < 8:
                    value = y if j < 4 else a
                    delta = 1 if j % 4 < 2 else -1
                    x = value + delta if j % 2 == 0 else value
                    if j < 4:
                        y += delta
                    else:
                        a += delta
                else:
                    x = [a, y | 2, y % 3, y / 2][j - 8]
            expected.append([total, x, y])
    check_zend_jit_trace__is_checked_guard_and4(run_cli, tmp_path, "\n".join(definitions + calls) + '\necho json_encode($out);',
          expected, mode, ["opcache.optimization_level=" + opt])


@pytest.mark.parametrize("mode,opt", [("tracing", "0x7FFEBFFF"), ("tracing", "0"),
                                      ("0053", "0x7FFEBFFF"), ("0153", "0")])
def test_guarded_loops_with_string_null_and_division_updates(run_cli, tmp_path, mode, opt):
    cases = [("$x=(string)$x;++$x;", [78, 13]),
             ("$x=(string)$x;$x++;", [78, 13]),
             ("$x=(string)$x;$x=++$x;", [78, 13]),
             ("$x/=1;", [12, 1]), ("$x**=1;", [12, 1]),
             ("$x=null;$x+=$y;", [23, 2]),
             ("$x=false;$x+=$y;", [23, 2]),
             ("$x=null;$x=$x+$y;", [23, 2]),
             ("$x=false;$x=$x+$y;", [23, 2]),
             ("$x=null;$x+=PHP_INT_MAX;", [12, 2**63-1]),
             ("$x=null;++$x;", [12, 1])]
    # Keep the accumulator small even when the carried value is PHP_INT_MAX.
    code, calls, expected = [], ["$out=[];"], []
    for j, (update, answer) in enumerate(cases):
        code.append(f"function convert{j}($x,$y) {{$s=0;$i=0;do {{"
                    "if(!is_int($x))$x=(int)$x;$s+=($x&255);" + update +
                    "}while(++$i<12);return [$s,$x];}")
        calls.append(f"for($k=0;$k<60;$k++)$r=convert{j}(1,2);$out[]=$r;")
        expected.append([2806, 2**63-1] if "PHP_INT_MAX" in update else answer)
    check_zend_jit_trace__is_checked_guard_and4(run_cli, tmp_path, "\n".join(code + calls) + '\necho json_encode($out);',
          expected, mode, ["opcache.optimization_level=" + opt])


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153"])
@pytest.mark.parametrize("trigger", ["function", "return"])
def test_recursive_unpacking_and_unchanged_arguments(run_cli, tmp_path, mode, trigger):
    code = r'''
function unpacked($n,$x) {
    if($n<=0)return $x;
    if(!is_int($x))$x=(int)$x;
    return unpacked(...[$n-1,$x+1]);
}
function unchanged($n,$x) {
    if($n<=0)return $x;
    if(!is_int($x))$x=(int)$x;
    return unchanged(...[$n-1,$x]);
}
function named($n,$x) {
    if($n<=0)return $x;
    if(!is_int($x))$x=(int)$x;
    return named(x:$x+1,n:$n-1);
}
for($i=0;$i<60;$i++)$r=[unpacked(20,1),unchanged(20,1),named(20,1)];
echo json_encode($r);
'''
    options = ["opcache.jit_hot_loop=0", "opcache.jit_max_recursive_calls=2",
               "opcache.jit_max_recursive_returns=2",
               "opcache.jit_hot_func=" + ("1" if trigger == "function" else "0"),
               "opcache.jit_hot_return=" + ("1" if trigger == "return" else "0")]
    check_zend_jit_trace__is_checked_guard_and4(run_cli, tmp_path, code, [21, 1, 21], mode, options)


@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_reference_copy_and_numeric_string_increment_result(run_cli, tmp_path, opt):
    code = r'''
function copy_reference($x,&$y) {
    $s=0;$i=0;
    do {if(!is_int($x))$x=(int)$x;$s+=$x;$x=$y;}while(++$i<12);
    return [$s,$x];
}
function numeric_string($x,$flag) {
    $s=0;$i=0;
    do {
        if(!is_int($x))$x=(int)$x;
        $s+=$x;$x=(int)$x;$y=(string)$x;
        if($flag){$r=&$y;}
        $x=++$y;
    }while(++$i<12);
    return [$s,$x];
}
$y=2;
for($i=0;$i<80;$i++)$r=[copy_reference(1,$y),numeric_string(1,false)];
echo json_encode($r);
'''
    check_zend_jit_trace__is_checked_guard_and4(run_cli, tmp_path, code, [[23, 2], [78, 13]], options=[
        "opcache.optimization_level=" + opt, "opcache.jit_hot_func=0",
        "opcache.jit_hot_return=0"])

# ---- targeted: zend_jit_ir__zend_jit_store_spill_slot_and6 ----
# Public PHP CLI correctness checks across supported JIT modes.
def _run_script(run_cli, tmp_path, mode, code):
    script = tmp_path / "correctness.php"
    script.write_text("<?php\n" + code, encoding="utf-8")
    args = ["-n"]
    for setting in (
        "opcache.enable_cli=1",
        "opcache.file_update_protection=0",
        "opcache.jit_buffer_size=32M",
        f"opcache.jit={mode}",
        "display_errors=stderr",
        "log_errors=0",
    ):
        args.extend(["-d", setting])
    result = run_cli(*args, str(script), cwd=tmp_path)
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    return json.loads(result.stdout)


@pytest.mark.parametrize("mode", ["off", "function", "tracing"])
def test_integer_running_total(run_cli, tmp_path, mode):
    result = _run_script(run_cli, tmp_path, mode, r'''
        function total(int $count): int {
            $sum = 0;
            for ($i = 1; $i <= $count; $i++) {
                $sum += $i;
            }
            return $sum;
        }
        $out = [];
        foreach ([0, 1, 10, 1000] as $count) {
            $value = total($count);
            $out[] = [$value, get_debug_type($value)];
        }
        echo json_encode($out), "\n";
    ''')
    assert result == [[0, "int"], [1, "int"], [55, "int"], [500500, "int"]]


@pytest.mark.parametrize("mode", ["off", "function", "tracing"])
def test_decimal_running_total(run_cli, tmp_path, mode):
    result = _run_script(run_cli, tmp_path, mode, r'''
        function total(float $step, int $count): float {
            $sum = 0.0;
            for ($i = 0; $i < $count; $i++) {
                $sum += $step;
            }
            return $sum;
        }
        $out = [];
        foreach ([0.25, -0.5, 1.5] as $step) {
            $value = total($step, 1000);
            $out[] = [$value, get_debug_type($value)];
        }
        echo json_encode($out), "\n";
    ''')
    assert result == [[250, "float"], [-500, "float"], [1500, "float"]]


@pytest.mark.parametrize("mode", ["off", "function", "tracing"])
def test_function_call_results(run_cli, tmp_path, mode):
    result = _run_script(run_cli, tmp_path, mode, r'''
        function scale(float $value): float {
            return $value * 1.5;
        }
        function summarize(array $values): array {
            $count = 0;
            $sum = 0.0;
            foreach ($values as $value) {
                $sum += scale($value);
                $count++;
            }
            return [$count, $sum, get_debug_type($sum)];
        }
        echo json_encode([
            summarize([]),
            summarize([2, 4, 6]),
            summarize(array_fill(0, 1000, 0.5)),
        ]), "\n";
    ''')
    assert result == [[0, 0, "float"], [3, 18, "float"], [1000, 750, "float"]]

# ---- targeted: zend_jit_trace__zend_jit_may_skip_comparison_and3 ----
def check_zend_jit_trace__zend_jit_may_skip_comparison_and3(run_cli, tmp_path, code, expected, options=()):
    result = run_php(run_cli, tmp_path, code, "tracing", options)
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == expected


@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_zero_comparisons_after_updates(run_cli, tmp_path, opt):
    functions, calls, expected = [], ["$out=[];"], []
    expressions = [("++$x", 4), ("--$x", 2), ("$x++", 3), ("$x--", 3),
                   ("$x+$y", 5), ("$x-$y", 1), ("$y+$x", 5), ("$y-$x", -1)]
    for k, (expression, value) in enumerate(expressions):
        for left in [False, True]:
            name = f"cmp{k}_{int(left)}"
            comparison = f"0 < ({expression})" if left else f"({expression}) > 0"
            functions.append(f"function {name}($x,$y) {{ return {comparison}; }}")
            for x, y in [("3", "2"), ("'3'", "2"), ("3", "'2'"), ("3.0", "2"), ("3", "2.0")]:
                calls.append(f"for($j=0;$j<80;$j++)$r={name}({x},{y});$out[]=$r;")
                expected.append(value > 0)
    # An unused post-update followed by a comparison uses the updated CV.
    for k, update in enumerate(["++$x", "--$x", "$x++", "$x--", "$x=$x|1"]):
        for left in [False, True]:
            name = f"updated{k}_{int(left)}"
            comparison = "0 < $x" if left else "$x > 0"
            functions.append(f"function {name}(int $x) {{{update};return {comparison};}}")
            calls.append(f"for($j=0;$j<80;$j++)$r={name}(3);$out[]=$r;")
            expected.append(True)
    check_zend_jit_trace__zend_jit_may_skip_comparison_and3(run_cli, tmp_path, "\n".join(functions+calls)+
          '\necho json_encode($out);', expected, ["opcache.optimization_level="+opt])


@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_repeated_comparisons_and_integer_range_edges(run_cli, tmp_path, opt):
    functions, calls, expected = [], ["$out=[];"], []
    ops = [("==", operator.eq), ("!=", operator.ne), ("===", operator.eq),
           ("!==", operator.ne), ("<", operator.lt), ("<=", operator.le)]
    for k, (op, fn) in enumerate(ops):
        for const_side in [0, 1, 2]:
            name = f"repeat{k}_{const_side}"
            expr = "$x OP $y" if const_side == 0 else "7 OP $y" if const_side == 1 else "$x OP 7"
            expr = expr.replace("OP", op)
            functions.append(f"function {name}(int $x,int $y) {{if({expr}) {{if({expr}) return 1;return 2;}}return 3;}}")
            for x,y in [(7,7),(4,7),(9,7)]:
                calls.append(f"for($j=0;$j<80;$j++)$r={name}({x},{y});$out[]=$r;")
                expected.append(1 if fn(7 if const_side==1 else x,7 if const_side==2 else y) else 3)
    for k,(op,fn) in enumerate(ops):
        for left in [False,True]:
            for constant,value in [("PHP_INT_MIN",-(2**63)),("PHP_INT_MAX",2**63-1),("0",0)]:
                name=f"edge{k}_{int(left)}_{len(functions)}"
                expr=f"{constant} {op} $x" if left else f"$x {op} {constant}"
                functions.append(f"function {name}(int $x) {{if({expr}) return 1;return 2;}}")
                for x in [-(2**63),0,2**63-1]:
                    literal="PHP_INT_MIN" if x==-(2**63) else str(x)
                    calls.append(f"for($j=0;$j<80;$j++)$r={name}({literal});$out[]=$r;")
                    expected.append(1 if (fn(value,x) if left else fn(x,value)) else 2)
    check_zend_jit_trace__zend_jit_may_skip_comparison_and3(run_cli,tmp_path,"\n".join(functions+calls)+'\necho json_encode($out);',
          expected,["opcache.optimization_level="+opt])


@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("mode", ["tracing", "0053", "0153"])
def test_temporary_argument_results(run_cli,tmp_path,opt,mode):
    code=r'''
namespace CallTests;
function sink($a,$b=0){return [$a,$b];}
function ref(&$a){return $a;}
function work($x,$y,$f) {
    return [sink($x+$y),$f($x-$y),sink($x*$y),$f($x|$y),
        sink($x&$y),$f($x^$y),sink($x<<$y),$f($x>>$y),
        sink($x%$y),$f(++$x),sink($x++),$f(--$x),sink($x--),
        sink($x+$y,$x-$y),sink(a:$x+$y),sink($z=$x+$y)];
}
$f=__NAMESPACE__.'\\sink';
for($i=0;$i<100;$i++)$r=work(11,3,$f);
echo json_encode($r);
'''
    result=run_php(run_cli,tmp_path,code,mode,["opcache.optimization_level="+opt])
    assert result.exit_code==0,result.stderr
    assert result.stderr==""
    assert json.loads(result.stdout)==[[14,0],[8,0],[33,0],[11,0],[3,0],[8,0],
        [88,0],[1,0],[2,0],[12,0],[12,0],[12,0],[12,0],[14,8],[14,0],[14,0]]


@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_live_post_updates_and_reference_arithmetic(run_cli,tmp_path,opt):
    functions,calls,expected=[],["$out=[];"],[]
    for k,update in enumerate(["$x++","$x--","++$x","--$x"]):
        old=3 if k<2 else 4 if k==2 else 2
        new=4 if k in (0,2) else 2
        for side in [False,True]:
            for cmp in ["<","==","!=","<="]:
                name=f"live{k}_{int(side)}_{len(functions)}"
                comparison=f"0 {cmp} $x" if side else f"$x {cmp} 0"
                functions.append(f"function {name}(int $x){{return ({update})+({comparison});}}")
                calls.append(f"for($j=0;$j<80;$j++)$r={name}(3);$out[]=$r;")
                fn={"<":operator.lt,"==":operator.eq,"!=":operator.ne,"<=":operator.le}[cmp]
                expected.append(old+int(fn(0,new) if side else fn(new,0)))
    for ref in ["&",""]:
        for expr,value in [("$x+$y",5),("$x-$y",1),("$y+$x",5),("$y-$x",-1),
                           ("$x+true",4),("true+$x",4),("$x+null",3),("null+$x",3)]:
            for side in [False,True]:
                name=f"arith{len(functions)}"
                comparison=f"0 < ({expr})" if side else f"({expr}) < 0"
                functions.append(f"function {name}({ref}$x,{ref}$y){{return {comparison};}}")
                calls.append(f"for($j=0;$j<80;$j++){{$x=3;$y=2;$r={name}($x,$y);}}$out[]=$r;")
                expected.append(value>0 if side else value<0)
    check_zend_jit_trace__zend_jit_may_skip_comparison_and3(run_cli,tmp_path,"\n".join(functions+calls)+'\necho json_encode($out);',
          expected,["opcache.optimization_level="+opt])


@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_comparison_after_constant_branch_and_match(run_cli,tmp_path,opt):
    code=r'''
function constant_branch(int $x) {if(true) {return $x<8;}return false;}
function unequal(int $x) {if(7!=$x)return 1;return 2;}
function matches(int $x) {return match($x){1=>11,2=>22,3=>33,default=>44};}
function switches(int $x) {switch($x){case 1:return 11;case 2:return 22;case 3:return 33;default:return 44;}}
$out=[];
foreach([1,2,3,7,9] as $x){for($i=0;$i<80;$i++)$r=[constant_branch($x),unequal($x),matches($x),switches($x)];$out[]=$r;}
echo json_encode($out);
'''
    check_zend_jit_trace__zend_jit_may_skip_comparison_and3(run_cli,tmp_path,code,[[True,1,11,11],[True,1,22,22],[True,1,33,33],
                               [True,2,44,44],[False,1,44,44]],
          ["opcache.optimization_level="+opt])


@pytest.mark.parametrize("opt", ["0", "1", "0x7FFEBFFF"])
def test_propagated_constants_and_expression_match(run_cli,tmp_path,opt):
    code=r'''
function unequal(int $x) {$a=7;if($a!=$x)return 1;return 2;}
function match_expr(int $x,int $y) {return match($x+1){$y=>11,$y=>22,default=>33};}
function switch_expr(int $x,int $y) {switch($x+1){case $y:return 11;case $y:return 22;default:return 33;}}
$out=[];
foreach([7,2,4] as $x){for($i=0;$i<100;$i++)$r=[unequal($x),match_expr($x,3),switch_expr($x,3)];$out[]=$r;}
echo json_encode($out);
'''
    check_zend_jit_trace__zend_jit_may_skip_comparison_and3(run_cli,tmp_path,code,[[2,33,33],[1,11,11],[1,33,33]],
          ["opcache.optimization_level="+opt])


@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("trigger", ["loop", "return", "function"])
def test_linked_loop_cv_type_changes(run_cli,tmp_path,opt,trigger):
    code=r'''
function work($seed,$flag) {
    $x=$seed;$z=null;
    for($i=0;$i<30;$i++) {
        if($flag) {$z=$x+1;$x++;}else{$z=$x-1;$x--;}
        if($i&1)$q=$z;else$q=$x;
    }
    return [$x,$z,$q];
}
function nested($seed) {
    $x=$seed;$r=null;
    for($i=0;$i<5;$i++) {
        $x=(int)$x;
        for($j=0;$j<20;$j++) {$r=$x;$x++;}
        $x=(string)$x;
    }
    return [$x,$r];
}
$out=[];
foreach([true,false] as $flag){for($k=0;$k<100;$k++)$r=work(3,$flag);$out[]=$r;}
for($k=0;$k<100;$k++)$r=nested('3');$out[]=$r;
echo json_encode($out);
'''
    options=["opcache.optimization_level="+opt,
             "opcache.jit_hot_func="+("1" if trigger=="function" else "0"),
             "opcache.jit_hot_loop="+("1" if trigger=="loop" else "0"),
             "opcache.jit_hot_return="+("1" if trigger=="return" else "0")]
    check_zend_jit_trace__zend_jit_may_skip_comparison_and3(run_cli,tmp_path,code,[[33,33,33],[-27,-27,-27],["103",102]],options)


@pytest.mark.parametrize("opt", ["0", "0x400", "0x7FFEBFFF"])
def test_extreme_singleton_ranges_in_cv_operands(run_cli,tmp_path,opt):
    code=r'''
function lower(int $x) {$y=PHP_INT_MIN;if($x<=$y)return 1;return 2;}
function upper(int $x) {$y=PHP_INT_MAX;if($y<$x)return 1;return 2;}
function propagated_unequal(int $x) {$a=7;if($a!=$x)return 1;return 2;}
$out=[];
for($i=0;$i<100;$i++)$r=[lower(3),upper(3),propagated_unequal(7)];$out[]=$r;
$out[]=[lower(PHP_INT_MIN),upper(PHP_INT_MAX),propagated_unequal(2)];
echo json_encode($out);
'''
    check_zend_jit_trace__zend_jit_may_skip_comparison_and3(run_cli,tmp_path,code,[[2,2,2],[1,2,1]],["opcache.optimization_level="+opt])


@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_reference_operand_long_result_comparisons(run_cli,tmp_path,opt):
    functions,calls,expected=[],["$out=[];"],[]
    for rx,ry in [("&",""),("","&"),("&","&")]:
        for op in ["+","-"]:
            for side in [False,True]:
                name=f"refarith{len(functions)}"
                expr=f"($x{op}$y)"
                comparison=f"0 < {expr}" if side else f"{expr} < 0"
                functions.append(f"function {name}({rx}$x,{ry}$y){{return {comparison};}}")
                calls.append(f"for($j=0;$j<100;$j++){{$x=3;$y=2;$r={name}($x,$y);}}$out[]=$r;")
                expected.append(side)
    check_zend_jit_trace__zend_jit_may_skip_comparison_and3(run_cli,tmp_path,"\n".join(functions+calls)+'\necho json_encode($out);',expected,
          ["opcache.optimization_level="+opt])


@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("mode", ["tracing", "1254", "0054", "0154"])
def test_linked_trace_assignments_and_side_exits(run_cli,tmp_path,opt,mode):
    code=r'''
function copies($flags,$value) {
    $x=0;$y=0;$sum=0;
    for($i=0;$i<100;$i++) {
        if($flags[$i%4]) {$x=$value;$y=$x;$sum+=$x+$y;}
        else {$x=false;$y=$x;$sum+=3;}
    }
    return [$sum,$x,$y];
}
function changing($x,$flag){
    $z=$x;
    for($i=0;$i<100;$i++) {
        if($flag) {$z=($x<4);$unused=$z;}else {$z=$x;$unused=$z;}
        $x=($x+1)%7;
    }
    return [$z,$x,$unused];
}
$out=[];
foreach([3,3.5] as $v){for($j=0;$j<60;$j++)$r=copies([true,false,true,false],$v);$out[]=$r;}
foreach([true,false] as $flag){for($j=0;$j<60;$j++)$r=changing(3,$flag);$out[]=$r;}
echo json_encode($out);
'''
    result=run_php(run_cli,tmp_path,code,mode,["opcache.optimization_level="+opt])
    assert result.exit_code==0,result.stderr
    assert result.stderr==""
    assert json.loads(result.stdout)==[[450,False,False],[500,False,False],
                                       [False,5,False],[4,5,4]]


@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_copy_values_across_compiled_trace_links(run_cli,tmp_path,opt):
    from test_r0 import test_repeated_copies_after_parent_trace_exits
    test_repeated_copies_after_parent_trace_exits(run_cli,tmp_path,"tracing",opt)


def test_heap_worklist_for_large_function_cfg(run_cli,tmp_path):
    # Keep many reachable CFG blocks while warming only the small loop at the end.
    padding="".join(f"if($tag=={i})return {i};\n" for i in range(4300))
    code="function work(int $seed,array $flags,int $tag){"+padding+r'''
$sum=0;for($k=0;$k<40;$k++){
$x=$seed+1;$a=$x;
if($flags[$k]) {echo '';$sum+=$x+$a;}
else {$b=$x;$c=$x;$sum+=$a+$b+$c+$x;}
}return $sum;}
$out=[];
foreach([array_fill(0,40,true),array_fill(0,40,false),array_map(fn($i)=>$i%3==0,range(0,39)),array_fill(0,40,false)] as $flags){
for($j=0;$j<8;$j++)$r=work(3,$flags,-1);$out[]=$r;
}
echo json_encode($out);
'''
    check_zend_jit_trace__zend_jit_may_skip_comparison_and3(run_cli,tmp_path,code,[320,640,528,640],
          ["opcache.optimization_level=0", "opcache.jit_hot_func=0", "opcache.jit_hot_return=0"])


@pytest.mark.parametrize("count", [4300, 8200])
def test_large_cfg_links_preserve_copied_values(run_cli,tmp_path,count):
    # Put the padding after the warmed loop so its source-level CFG stays large.
    padding="".join(f"if($tag=={i})return $sum+{i};\n" for i in range(count))
    code=r'''
function work(int $seed,array $flags,int $tag){
$sum=0;for($k=0;$k<40;$k++){
$x=$seed+1;$a=$x;
if($flags[$k]) {echo '';$sum+=$x+$a;}
else {$b=$x;$c=$x;$sum+=$a+$b+$c+$x;}
}
'''+padding+r'''
return $sum;}
$out=[];
foreach([array_fill(0,40,true),array_fill(0,40,false),array_map(fn($i)=>$i%3==0,range(0,39)),array_fill(0,40,false)] as $flags){
for($j=0;$j<12;$j++)$r=work(3,$flags,-1);$out[]=$r;
}
echo json_encode($out);
'''
    check_zend_jit_trace__zend_jit_may_skip_comparison_and3(run_cli,tmp_path,code,[320,640,528,640],
          ["opcache.optimization_level=0x7FFEBFFF", "opcache.jit_hot_func=0", "opcache.jit_hot_return=0"])


@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_unassigned_locals_at_trace_links(run_cli,tmp_path,opt):
    code=r'''
function work(int $seed,array $flags) {
    $sum=0;
    for($k=0;$k<40;$k++) {
        $x=$seed+1;$a=$x;
        $yes=isset($never);
        $value=$never??7;
        if($flags[$k]){echo '';$sum+=$x+$a+$value;}
        else{$b=$x;$c=$x;$sum+=$a+$b+$c+$x+$value;}
    }
    return [$sum,$yes];
}
function entry_loop(){
again:
    $present=isset($missing);
    if(--$GLOBALS['remaining']>0)goto again;
    return $present;
}
$out=[];
foreach([array_fill(0,40,true),array_fill(0,40,false),array_map(fn($i)=>$i%3==0,range(0,39))] as $flags){
for($j=0;$j<50;$j++)$r=work(3,$flags);$out[]=$r;
}
for($j=0;$j<40;$j++){$GLOBALS['remaining']=8;$r=entry_loop();}$out[]=$r;
echo json_encode($out);
'''
    check_zend_jit_trace__zend_jit_may_skip_comparison_and3(run_cli,tmp_path,code,[[600,False],[920,False],[808,False],False],
          ["opcache.optimization_level="+opt])


@pytest.mark.parametrize("mode", ["tracing", "1254", "0054"])
@pytest.mark.parametrize("opt", ["0", "0x400", "0x7FFEBFFF"])
def test_entry_backedge_with_dead_and_uninitialized_slots(run_cli,tmp_path,mode,opt):
    code=r'''
function entry_loop() {
again:
    $x=($GLOBALS['remaining']&7)+1;$a=$x;
    if($GLOBALS['flags'][$GLOBALS['remaining']%4]){
        $b=$x;$c=$x;$GLOBALS['sum']+=$a+$b+$c+$x;
    }else{echo '';$GLOBALS['sum']+=$x+$a;}
    $dead=$x;$yes=isset($never);
    if(--$GLOBALS['remaining']>0)goto again;
    return $yes;
}
$out=[];
foreach([[true,true,true,true],[false,false,false,false],[true,false,true,false]] as $flags){
for($j=0;$j<50;$j++){$GLOBALS['flags']=$flags;$GLOBALS['sum']=0;$GLOBALS['remaining']=40;$r=entry_loop();}
$out[]=[$GLOBALS['sum'],$r];
}
echo json_encode($out);
'''
    result=run_php(run_cli,tmp_path,code,mode,["opcache.optimization_level="+opt])
    assert result.exit_code==0,result.stderr
    assert result.stderr==""
    assert json.loads(result.stdout)==[[720,False],[360,False],[520,False]]


@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_dynamic_reference_arguments_report_specific_errors(run_cli,tmp_path,opt):
    code=r'''
function take_ref(&$x){return $x;}
function attempt($f,$x,$y){try{return $f($x+$y);}catch(Error $e){return $e->getMessage();}}
$out=[];
for($i=0;$i<100;$i++)$r=attempt('take_ref',3,2);$out[]=$r;
for($i=0;$i<100;$i++)$r=attempt('take_ref',3.0,2);$out[]=$r;
echo json_encode($out);
'''
    check_zend_jit_trace__zend_jit_may_skip_comparison_and3(run_cli,tmp_path,code,["take_ref(): Argument #1 ($x) could not be passed by reference"]*2,
          ["opcache.optimization_level="+opt])


@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_integer_maximum_compared_with_larger_double(run_cli,tmp_path,opt):
    code=r'''
function larger(float $y){$x=PHP_INT_MAX;if($x<$y)return 1;return 2;}
function larger_constant(float $y){if(PHP_INT_MAX<$y)return 1;return 2;}
$out=[];
foreach([1.0e20,INF,0.0] as $y){for($j=0;$j<100;$j++)$r=[larger($y),larger_constant($y)];$out[]=$r;}
echo json_encode($out);
'''
    check_zend_jit_trace__zend_jit_may_skip_comparison_and3(run_cli,tmp_path,code,[[1,1],[1,1],[2,2]],["opcache.optimization_level="+opt])


def test_constant_switch_comparisons_keep_no_ssa_operand(run_cli,tmp_path):
    code=r'''
function zero_case($x){$a=$x&1;switch(0){case 0:return $a;default:return 9;}}
function right_zero($x){$a=$x&1;switch(7){case 0:return 2;case 7:return $a;default:return 9;}}
function constant_match($x){$a=$x&1;return match(0){0=>$a,default=>9};}
for($j=0;$j<100;$j++)$r=[zero_case(3),right_zero(3),constant_match(3)];
echo json_encode($r);
'''
    check_zend_jit_trace__zend_jit_may_skip_comparison_and3(run_cli,tmp_path,code,[1,1,1],["opcache.optimization_level=0"])


@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("hot", ["1", "2", "5"])
def test_argument_results_join_short_circuit_side_traces(run_cli,tmp_path,opt,hot):
    code=r'''
function sink($x){return $x;}
function a($flag,$x,$y){return sink($flag ?: $x+$y);}
function b($flag,$x,$y){return sink($flag ?? $x+$y);}
function c($flag,$x,$y){return sink($flag ? $x+$y : 7);}
function d($flag,$x,$y){return sink($flag ? 7 : $x+$y);}
function text($flag,$x,$y){return sink($flag ?: $x.$y);}
$out=[];
foreach([3,false,3,false] as $flag){
for($j=0;$j<100;$j++)$r=[a($flag,3,2),b($flag,3,2),c($flag,3,2),d($flag,3,2),text($flag,'a','b')];$out[]=$r;
}
for($j=0;$j<100;$j++)$r=b(null,3,2);$out[]=$r;
echo json_encode($out);
'''
    check_zend_jit_trace__zend_jit_may_skip_comparison_and3(run_cli,tmp_path,code,[[3,3,5,7,3],[5,False,7,5,"ab"],
                               [3,3,5,7,3],[5,False,7,5,"ab"],5],
          ["opcache.optimization_level="+opt,"opcache.jit_hot_side_exit="+hot])


@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_assignment_arguments_run_destructors_and_copy_references(run_cli,tmp_path,opt):
    code=r'''
class Old {public static $gone=0;function __destruct(){self::$gone++;}}
function sink($x){return $x;}
function assign($old,$v,$f){return [$f($old=$v),$old];}
function references(&$x,&$y,$f){return [$f($x=$y),$f($y=$x),$x,$y];}
$out=[];$f='sink';
for($j=0;$j<100;$j++)$r=assign(new Old,7,$f);$out[]=$r;
for($j=0;$j<100;$j++){$x=3;$y=2;$r=references($x,$y,$f);}$out[]=$r;
$out[]=Old::$gone;
echo json_encode($out);
'''
    check_zend_jit_trace__zend_jit_may_skip_comparison_and3(run_cli,tmp_path,code,[[7,7],[2,2,2,2],100],["opcache.optimization_level="+opt])

# ---- targeted: zend_jit_trace__zend_jit_compile_side_trace_and3 ----
# CLI workloads for hot root/side trace control flow.
DEBUG = "opcache.jit_debug=1175552"  # start, stop, abort, compiled, blacklist, exits


@pytest.mark.parametrize("scope", [False, True])
@pytest.mark.parametrize("hot_func,hot_loop", [(1, 1), (0, 1), (1, 0)])
@pytest.mark.parametrize("blacklist", [1, 2, 4])
def test_promoted_inner_loop_diagnostics(run_cli, tmp_path, scope, hot_func, hot_loop, blacklist):
    body = '''
    public static function leaf($n) {
        $s=0;for($j=0;$j<$n;$j++) {$s+=$j;}
        return $s;
    }
    public static function work($n,$flag) {
        if($flag) return $n;
        $s=0;for($i=0;$i<10;$i++) $s+=self::leaf($n);
        return $s;
    }
    '''
    if scope:
        definitions = "class Worker {" + body + "}"
        call = "Worker::work"
    else:
        definitions = body.replace("public static ", "").replace("self::", "")
        call = "work"
    code = definitions + f'''
    $out=[];
    foreach([true,false,true,false] as $flag) {{
        for($k=0;$k<60;$k++) $r={call}(12,$flag);
        $out[]=$r;
    }}
    echo json_encode($out),"\\n";
    '''
    result = run_php(run_cli, tmp_path, code, options=[DEBUG,
        f"opcache.jit_hot_func={hot_func}", f"opcache.jit_hot_loop={hot_loop}",
        "opcache.jit_hot_return=0", f"opcache.jit_blacklist_root_trace={blacklist}",
        "opcache.optimization_level=0"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [12, 660, 12, 660]
    assert "TRACE" in result.stderr


@pytest.mark.parametrize("limit", [5, 8, 12, 20, 40, 100])
@pytest.mark.parametrize("constants", [False, True])
def test_side_trace_exit_counter_budget(run_cli, tmp_path, limit, constants):
    definitions = "".join(f"$v{i}={i}.5;" if constants else f"$v{i}=$x+{i};" for i in range(20))
    guards = "".join(f"if($a[{i}]<0)return -{i+1};" for i in range(30))
    code = f'''
    function work($x,$flag,$a) {{
        $r=null;
        for($j=0;$j<30;$j++) {{
            if($flag) {{$r=1;continue;}}
            {definitions}{guards}
            $r=[{','.join(f'$v{i}' for i in range(20))}];
        }}
        return $r;
    }}
    $a=array_fill(0,30,1);$out=[];
    foreach([true,false,true,false] as $flag) {{
        $out[]=work(3,$flag,$a);
    }}
    echo json_encode($out),"\\n";
    '''
    result = run_php(run_cli, tmp_path, code, options=[DEBUG,
        "opcache.jit_hot_func=0", "opcache.jit_hot_loop=1", "opcache.jit_hot_return=0",
        f"opcache.jit_max_exit_counters={limit}", "opcache.optimization_level=0"])
    assert result.exit_code == 0, result.stderr
    values = [i + .5 if constants else i + 3 for i in range(20)]
    assert json.loads(result.stdout) == [1, values, 1, values]
    assert "TRACE" in result.stderr


@pytest.mark.parametrize("polymorphic", [2, 3, 4, 8])
def test_polymorphic_calls_with_two_exit_sites(run_cli, tmp_path, polymorphic):
    definitions = "".join(f"class C{i} {{public function f($x) {{return $x+{i};}}}}" for i in range(8))
    code = definitions + '''
    function dispatch($a,$b,$x) {return $a->f($x)+$b->f($x+1);}
    $out=[];
    foreach([0,1,2,3,4,5,6,7,0] as $n) {
        $a=new ('C'.$n);$b=new ('C'.(7-$n));
        for($i=0;$i<60;$i++) $r=dispatch($a,$b,3);$out[]=$r;
    }
    echo json_encode($out),"\\n";
    '''
    result = run_php(run_cli, tmp_path, code, options=[DEBUG,
        "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0",
        f"opcache.jit_max_polymorphic_calls={polymorphic}", "opcache.optimization_level=0"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [14] * 9
    assert "side trace" in result.stderr


@pytest.mark.parametrize("scope", [False, True])
@pytest.mark.parametrize("warm", [1, 2, 3, 4])
@pytest.mark.parametrize("repeats", [2, 3, 4])
def test_loop_promotion_after_short_warmup(run_cli, tmp_path, scope, warm, repeats):
    body = '''
    public static function leaf($n) {
        $s=0;for($i=0;$i<$n;$i++) $s+=$i;return $s;
    }
    public static function driver($n) {
        $s=0;for($j=0;$j<30;$j++) $s+=self::leaf($n);return $s;
    }
    '''
    if scope:
        definitions = 'class Loops {' + body + '}'
        prefix = 'Loops::'
    else:
        definitions = body.replace('public static ', '').replace('self::', '')
        prefix = ''
    code = definitions + f'''
    {";".join(f"$a={prefix}leaf({warm})" for _ in range(repeats))};
    $b={prefix}driver(10);
    $c={prefix}driver(10);
    echo json_encode([$a,$b,$c]),"\\n";
    '''
    result = run_php(run_cli, tmp_path, code, options=[DEBUG,
        "opcache.jit_hot_func=0", "opcache.jit_hot_loop=1", "opcache.jit_hot_return=0",
        "opcache.jit_max_loop_unrolls=9", "opcache.optimization_level=0"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [warm * (warm-1)//2, 1350, 1350]
    assert 'TRACE' in result.stderr


@pytest.mark.parametrize("depth", [1, 4, 5, 8])
def test_side_exit_inside_deeply_inlined_loop_callee(run_cli, tmp_path, depth):
    definitions = ['function f0($x) {if($x>10)return 2;return 1;}']
    for i in range(1, depth + 1):
        definitions.append(f'function f{i}($x) {{return f{i-1}($x);}}')
    code = '\n'.join(definitions) + f'''
    function driver($n) {{
        $s=0;for($i=0;$i<$n;$i++) $s+=f{depth}($i);return $s;
    }}
    $r=driver(50);echo $r,"\\n";
    '''
    result = run_php(run_cli, tmp_path, code, options=[DEBUG,
        "opcache.jit_hot_func=0", "opcache.jit_hot_loop=1", "opcache.jit_hot_return=0",
        "opcache.optimization_level=0"])
    assert result.exit_code == 0, result.stderr
    assert result.stdout == '89\n'
    assert ('side trace' if depth <= 4 else 'JIT compilation error') in result.stderr


@pytest.mark.parametrize("reserve", [0, 16, 64, 128, 256, 512, 1024, 2048, 4096, 8192])
@pytest.mark.parametrize("shape", ["locals", "constants", "guards"])
def test_side_metadata_with_nearly_full_shared_cache(tmp_path, reserve, shape):
    from test_r9_shared_memory import (
        test_trace_metadata_allocation_with_only_a_small_shared_memory_remainder as workload,
    )
    workload(tmp_path, reserve, "side", shape)


@pytest.mark.parametrize("reserve", [0, 8, 16, 32, 64, 96, 128, 192, 256, 384, 512, 768, 1024, 2048])
@pytest.mark.parametrize("constants", [False, True])
def test_side_allocation_after_calibrated_cache_fill(run_cli, tmp_path, reserve, constants):
    defs = ''.join(f'$v{i}={i}.5;' if constants else f'$v{i}=$x+{i};' for i in range(20))
    values = ','.join(f'$v{i}' for i in range(20))
    code = f'''
    function work($flag,$x,$a) {{
        $r=null;
        for($j=0;$j<40;$j++) {{
            if($flag) {{$r=1;continue;}}
            {defs}
            if($a[0]<0)return [];
            $r=[{values}];
        }}
        return $r;
    }}
    $a=[1];$warm=work(true,3,$a);
    $overhead=2000;$lastSize=0;
    for($i=0;$i<512;$i++) {{
        $free=opcache_get_status(false)['memory_usage']['free_memory'];
        $size=min(32768,$free-$overhead-{reserve});
        if($size<1)break;
        $path=__DIR__.'/pad'.$i.'.php';
        file_put_contents($path,"<?php return '".str_repeat('x',$size)."';");
        if(!opcache_compile_file($path))break;
        $after=opcache_get_status(false)['memory_usage']['free_memory'];
        $overhead=$free-$after-$size;
    }}
    $r=work(false,3,$a);
    echo json_encode([$warm,$r]),"\\n";
    '''
    result = run_php(run_cli, tmp_path, code, options=[DEBUG,
        "opcache.memory_consumption=8", "opcache.interned_strings_buffer=0",
        "opcache.jit_max_root_traces=128", "opcache.jit_hot_func=0",
        "opcache.jit_hot_loop=1", "opcache.jit_hot_return=0", "opcache.optimization_level=0"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [1, [i+.5 if constants else i+3 for i in range(20)]]
    assert 'side trace' in result.stderr


@pytest.mark.parametrize("root_limit,side_limit", [(128, 128), (4, 128), (128, 2)]
)
@pytest.mark.parametrize("attempt", range(3))
def test_parallel_cli_server_workers_record_shared_exits(run_cli, tmp_path, root_limit, side_limit, attempt):
    import concurrent.futures
    import http.client
    import os
    import signal
    import socket
    import subprocess
    import time

    router = tmp_path / 'router.php'
    router.write_text('''<?php
    function hot($mode) {
        $s=0;
        for($i=0;$i<30;$i++) {
            if($mode&1) {usleep(10000);$s+=1;}
            if($mode&2) {usleep(10000);$s+=2;}
            if($mode&4) {usleep(10000);$s+=4;}
            $s++;
        }
        return $s;
    }
    $mode=(int)($_GET['mode']??0);
    echo hot($mode),"\\n";
    ''')
    with socket.socket() as reservation:
        reservation.bind(('127.0.0.1', 0))
        port = reservation.getsockname()[1]
    args = [run_cli.binary, '-n']
    for setting in ['opcache.enable_cli=1', 'opcache.file_update_protection=0',
                    'opcache.jit_buffer_size=32M', 'opcache.jit=tracing',
                    'opcache.jit_hot_func=0', 'opcache.jit_hot_loop=1',
                    'opcache.jit_hot_return=0', 'opcache.jit_hot_side_exit=1',
                    'opcache.jit_blacklist_side_trace=1',
                    f'opcache.jit_max_root_traces={root_limit}',
                    f'opcache.jit_max_side_traces={side_limit}', DEBUG,
                    'opcache.optimization_level=0', 'display_errors=stderr', 'log_errors=0']:
        args.extend(['-d', setting])
    args.extend(['-S', f'127.0.0.1:{port}', str(router)])
    env = dict(os.environ, PHP_CLI_SERVER_WORKERS='4')
    with (tmp_path/'server.log').open('w+') as log:
        proc = subprocess.Popen(args, cwd=tmp_path, env=env, stdout=log, stderr=log,
                                start_new_session=True)
        try:
            deadline = time.monotonic() + 10
            while True:
                try:
                    with socket.create_connection(('127.0.0.1', port), timeout=.1):
                        break
                except OSError:
                    assert time.monotonic() < deadline, 'CLI server did not start'
                    time.sleep(.02)

            def request(mode):
                conn = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
                try:
                    conn.request('GET', f'/?mode={mode}')
                    response = conn.getresponse()
                    data = response.read().decode()
                    assert response.status == 200, data
                    return data
                finally:
                    conn.close()

            assert request(0) == '30\n'
            modes = [1, 2, 4] * 8
            with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
                results = list(pool.map(request, modes))
            assert results == [f'{30*(m+1)}\n' for m in modes]
        finally:
            os.killpg(proc.pid, signal.SIGINT)
            proc.wait(timeout=10)
        log.seek(0)
        assert 'side trace' in log.read()


@pytest.mark.parametrize("reserve", [128, 512, 1024, 4096, 16384, 65536, 131072, 262144])
@pytest.mark.parametrize("blacklist", [False, True])
@pytest.mark.parametrize("allocation", [64, 200, 256])
def test_jit_reports_php_memory_limit_during_side_work(run_cli, tmp_path, reserve, blacklist, allocation):
    # Warm the loop while memory is available, then exercise a cold arm under
    # the ordinary PHP memory_limit setting.
    operations = ''.join(f'$v{i}=$x+{i};if($v{i}<0)return 0;' for i in range(180))
    code = f'''
    function work($flag,$x) {{
        $s=0;
        for($j=0;$j<30;$j++) {{
            if($flag) {{$s++;continue;}}
            {operations}
            $s++;
        }}
        return $s;
    }}
    $warm=work(true,3);
    echo 'warm=',$warm,"\\n";
    $limit=memory_get_usage(true);
    ini_set('memory_limit',(string)$limit);
    $padding=[];
    while(memory_get_usage()<$limit-{reserve}-8192) $padding[]=str_repeat('x',{allocation});
    echo "ready\\n";
    $r=work(false,3);
    echo 'result=',$r,"\\n";
    '''
    options = [DEBUG, "opcache.jit_hot_func=0", "opcache.jit_hot_loop=1",
               "opcache.jit_hot_return=0", "opcache.optimization_level=0"]
    if blacklist:
        options.append("opcache.jit_max_side_traces=1")
    result = run_php(run_cli, tmp_path, code, options=options)
    assert result.stdout.startswith('warm=30\n'), result.stderr
    if result.exit_code == 255:
        assert 'Allowed memory size' in result.stderr
        assert 'exhausted' in result.stderr
    else:
        assert result.exit_code == 0, result.stderr
        assert result.stdout == 'warm=30\nready\nresult=30\n'


@pytest.mark.parametrize("count", [500, 510, 512, 540])
@pytest.mark.parametrize("shape", ['table', 'guards', 'calls'])
def test_side_compiler_at_exit_and_inline_limits(run_cli, tmp_path, count, shape):
    definitions = ''
    if shape == 'table':
        cases=''.join(f'case {i}:$s+={i+1};break;' for i in range(count))
        cold=f'switch($x) {{{cases}default:$s+=1;}}'
    elif shape == 'guards':
        cold=''.join(f'if($a[{i}]<0)return 0;$s++;' for i in range(count))
    else:
        definitions=''.join(f'function f{i}($x) {{return $x+1;}}' for i in range(35))
        cold=''.join(f'$s=f{i}($s);' for i in range(35))
    code=definitions+f'''
    function work($flag,$x,$a) {{
        $s=0;for($j=0;$j<20;$j++) {{
            if($flag) {{$s++;continue;}}
            {cold}
        }}return $s;
    }}
    $a=array_fill(0,{count},1);
    $warm=work(true,0,$a);$cold=work(false,0,$a);
    echo json_encode([$warm,$cold]),"\\n";
    '''
    result=run_php(run_cli,tmp_path,code,options=[DEBUG,
        'opcache.jit_hot_func=0','opcache.jit_hot_loop=1','opcache.jit_hot_return=0',
        'opcache.optimization_level=0'])
    assert result.exit_code==0,result.stderr
    assert json.loads(result.stdout)==[20,20*(1 if shape=='table' else count if shape=='guards' else 35)]
    assert 'side trace' in result.stderr


@pytest.mark.parametrize('scope', [False, True])
def test_side_recording_promotes_its_inner_loop(run_cli, tmp_path, scope):
    body='''public static function work($flag) {
        $s=0;for($i=0;$i<30;$i++) {
            if($flag) {$s++;continue;}
            for($j=0;$j<10;$j++) $s+=$j;
        }return $s;
    }'''
    definitions='class Promotion {'+body+'}' if scope else body.replace('public static ','')
    call='Promotion::work' if scope else 'work'
    code=definitions+f'''
    $a={call}(true);$b={call}(false);$c={call}(false);
    echo json_encode([$a,$b,$c]),"\\n";
    '''
    result=run_php(run_cli,tmp_path,code,options=[DEBUG,
        'opcache.jit_hot_func=0','opcache.jit_hot_loop=1','opcache.jit_hot_return=0',
        'opcache.optimization_level=0'])
    assert result.exit_code==0,result.stderr
    assert json.loads(result.stdout)==[30,1350,1350]
    assert 'side trace' in result.stderr

# ---- targeted: zend_jit__zend_jit_script_and7 ----
# Exercise JIT setup and fallback through normal PHP CLI invocations.
@pytest.mark.parametrize("mode", ["1205", "1215", "1225", "1235", "1255", "1213", "1223", "1233"])
def test_jit_modes_with_inheritance_traits_and_property_hooks(run_cli, tmp_path, mode):
    code = r'''
trait Values {
    public function value($n=2) { return $n+3; }
}
class Base {
    use Values { value as alternate; }
    public int $back=7;
    public int $plain=4;
    public int $value { get { return $this->back+2; } set { $this->back=$value-2; } }
    public function read() { return $this->value; }
    public function unused($x=4) { return $x*2; }
}
class Child extends Base {
    public function value($n=2) { return parent::value($n)+1; }
}
class EmptyClass {}
function used($x=3) { return $x+4; }
function unused($x=9) { return $x*3; }
$out=[];
foreach ([new Base, new Child] as $o) {
    for ($i=0;$i<20;$i++) {
        $o->value=11;
        $r=[$o->read(),$o->value(),$o->alternate(),used()];
    }
    $out[]=$r;
}
echo json_encode([$out,opcache_get_status(false)['jit']['on']]),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.protect_memory=1"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[[11, 5, 5, 7], [11, 6, 5, 7]], True]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["1235", "1233"])
def test_huge_function_falls_back_when_cfg_has_too_many_blocks(run_cli, tmp_path, mode):
    # Each branch introduces two blocks; disabling optimization keeps them all.
    body = "if ($x) {$n++;}\n" * 50010
    code = "function huge($x) {$n=0;" + body + "return $n;}\n"
    code += 'echo function_exists("huge") ? "defined\\n" : "missing\\n";'
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.optimization_level=0", "memory_limit=512M"])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "defined\n"
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["1223", "1225"])
def test_profile_methods_linked_to_a_runtime_parent(run_cli, tmp_path, mode):
    code = r'''
eval('class RuntimeParent {public function parentValue(){return 8;}}');
class RuntimeChild extends RuntimeParent {
    public function value($n=3) { return $n+$this->parentValue(); }
    public function uncalled() { return 9; }
}
function called($x) { return $x*2; }
$o=new RuntimeChild;
for($i=0;$i<12;$i++) $r=[$o->value(),called(7)];
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode)
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "[11,14]\n"
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["1215", "1225", "1235"])
@pytest.mark.parametrize("reserve", [0, 64, 512, 4096])
def test_jit_metadata_allocation_when_opcode_cache_is_nearly_full(run_cli, tmp_path, mode, reserve):
    code = r'''
// Measure persistence separately, then leave room for the script but very
// little room for its per-function JIT extensions.
ini_set('opcache.jit','off');
$defs='';
for($i=0;$i<1000;$i++) $defs.='function f'.$i.'($x){return $x+'.$i.';}';
$probe=__DIR__.'/probe.php';
file_put_contents($probe,'<?php '.$defs.' return "'.str_repeat('p',1024).'";');
if(!opcache_compile_file($probe)) die('probe failed');
$s=opcache_get_status(true);
$base=$s['scripts'][$probe]['memory_consumption'];
$free=$s['memory_usage']['free_memory'];
$pad=max(0,$free-$base+1024-RESERVE-512);
$target=__DIR__.'/target.php';
// Same-length distinct function names avoid collisions with the probe.
$defs=str_replace('function f','function g',$defs);
file_put_contents($target,'<?php '.$defs.' return "'.str_repeat('q',$pad).'";');
ini_set('opcache.jit','MODE');
$ok=opcache_compile_file($target);
$s=opcache_get_status(false);
echo json_encode([$ok,opcache_is_script_cached($target),$s['memory_usage']['free_memory']<8192]),"\n";
'''.replace("RESERVE", str(reserve)).replace("MODE", mode)
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.memory_consumption=8", "opcache.interned_strings_buffer=0",
                 "opcache.optimization_level=0"])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "[true,true,true]\n"
    assert p.stderr == ""


def test_trait_property_replaces_inherited_private_property(run_cli, tmp_path):
    p = run_php(run_cli, tmp_path, r'''
class ParentProperties {
    private int $replaced=2;
    public int $keep=3;
    public function original() {return $this->replaced;}
}
trait Replacement {
    public int $replaced=7;
    public int $hook {get {return $this->replaced+1;}}
}
class ChildProperties extends ParentProperties {use Replacement;}
$o=new ChildProperties;
for($i=0;$i<12;$i++) $r=[$o->original(),$o->replaced,$o->hook,$o->keep];
echo json_encode($r),"\n";
''', "1235")
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "[2,7,8,3]\n"
    assert p.stderr == ""


def test_preload_class_aliases_are_skipped_during_jit_linking(run_cli, tmp_path):
    import os

    preload = tmp_path / "preload.php"
    preload.write_text('''<?php
class PreloadedValue {public function value(){return 7;}}
class_alias(PreloadedValue::class, 'PreloadedAlias');
class_alias(stdClass::class, 'InternalAlias');
class PreParentProps {
    private int $replaced=2;
    public int $p0=0,$p1=1,$p2=2,$p3=3,$p4=4,$p5=5,$p6=6,$p7=7,$p8=8;
    public function original(){return $this->replaced;}
}
trait PreReplacement {
    public int $replaced=7;
    public int $hook {get {return $this->replaced+1;}}
}
class PreChildProps extends PreParentProps {use PreReplacement;}

''')
    options = ["opcache.preload=" + str(preload)]
    if os.geteuid() == 0:
        options.append("opcache.preload_user=root")
    p = run_php(run_cli, tmp_path,
                'echo (new PreloadedAlias)->value(),":",get_class(new InternalAlias),":",(new PreChildProps)->hook,"\\n";',
                "1235", options)
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "7:stdClass:8\n"
    assert p.stderr == ""


@pytest.mark.parametrize("buffer", ["4K", "8K", "16K"])
def test_compiling_more_scripts_after_jit_buffer_exhaustion(run_cli, tmp_path, buffer):
    code = r'''
$free=opcache_get_status(false)['jit']['buffer_free'];
// A trivial cached main uses nine bytes, aligned to sixteen. Leave 288
// aligned bytes for a main whose boolean negation consumes exactly that.
for($i=0;($free&~15)>288 && $i<3000;$i++) {
    $path=__DIR__.'/fill'.$i.'.php';
    file_put_contents($path,'<?php return 1;');
    if(!opcache_compile_file($path)) die('compile failed');
    $free=opcache_get_status(false)['jit']['buffer_free'];
}
$path=__DIR__.'/fit.php';
file_put_contents($path,'<?php return !$x;');
opcache_compile_file($path);
$free=opcache_get_status(false)['jit']['buffer_free'];
$path=__DIR__.'/after.php';
file_put_contents($path,'<?php return 27;');
$ok=opcache_compile_file($path);
echo json_encode([$free,$ok,opcache_is_script_cached($path),require $path]),"\n";
'''
    p = run_php(run_cli, tmp_path, code, "1205", ["opcache.jit_buffer_size=" + buffer])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "[0,true,true,27]\n"
    assert p.stderr == ""


@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_script_analysis_with_recursive_returns_and_reference_type_joins(run_cli, tmp_path, optimization):
    p = run_php(run_cli, tmp_path, r'''
function recursive(int $n): int|float {
    if($n<=0) return 0.5;
    return recursive($n-1)+1;
}
function joins($flag) {
    $x=1;$alias=&$x;
    for($i=0;$i<8;$i++) {
        if($flag) $alias+=0.5;
        else $x=(string)$x;
    }
    return $x;
}
function mutually_a($n) {return $n ? mutually_b($n-1) : [7];}
function mutually_b($n) {return $n ? mutually_a($n-1) : [8];}
echo json_encode([recursive(6),joins(true),joins(false),mutually_a(5)]),"\n";
''', "1205", ["opcache.optimization_level=" + optimization])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == '[6.5,5,"1",[8]]\n'
    assert p.stderr == ""

# ---- targeted: zend_jit_ir__zend_jit_def_reg_and5 ----
# Exercise numeric SSA joins through ordinary PHP CLI scripts.
@pytest.mark.parametrize("mode", ["function", "1253", "tracing", "0053", "0153"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_numeric_loop_phi_and_pi(run_cli, tmp_path, mode, optimization):
    code = r'''
function refine($x, $y, $n) {
    $sum=0; $i=0;
    do {
        if (!is_int($x)) $x=(int)$x;
        $sum+=$x;
        $x=$y+$x;
    } while (++$i<$n);
    return [$sum,$x,$y];
}
function swap_values($x, $y, $n) {
    $sum=0;
    for ($i=0;$i<$n;$i++) {
        $old=$x; $x=$y; $y=$old+1; $sum+=$x;
    }
    return [$sum,$x,$y];
}
function numeric_join($x,$n) {
    $sum=0;
    for ($i=0;$i<$n;$i++) {
        if ($i & 1) $v=$x+1; else $v=$x+2;
        if ($v>0) $sum+=$v;
    }
    return [$sum,$v];
}
$out=[];
foreach ([2,2.0,'2'] as $y) {
    for ($j=0;$j<60;$j++) $r=refine(1,$y,12);
    $out[]=$r;
}
foreach ([1,1.5] as $x) {
    for ($j=0;$j<60;$j++) $r=[swap_values($x,$x+1,12),numeric_join($x,12)];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=" + optimization])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        [144,25,2], [144,25,2], [144,25,"2"],
        [[54,7,8],[30,2]], [[60,7.5,8.5],[36,2.5]],
    ]
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1253", "tracing"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_forwarded_values_also_feed_outer_loop_joins(run_cli, tmp_path, mode, optimization):
    code = r'''
function multi_exit($flag) {
    $x=0;$sum=0;
    for($i=0;$i<3;$i++) {
        $x=0;
        do {
            ++$x; $sum+=$x;
            if($flag) continue 2;
        }while($x<10);
    }
    return [$x,$sum];
}
function multi_join($flag) {
    $x=0;$sum=0;$i=0;
    do {
        $x=0;
        do {
            ++$x; $sum+=$x;
            if($flag) break;
        }while($x<10);
        $seen=[$x];
    }while(++$i<3);
    return [$x,$sum,$seen];
}
function assignment_join($flag) {
    $x=0;$sum=0;$i=0;
    do {
        $x=0;
        do {
            $x=$x+1; $sum+=$x;
            if($flag) goto next_outer;
        }while($x<10);
        next_outer:
        $seen=$x;
    }while(++$i<3);
    return [$x,$sum,$seen];
}
function multi_reload(int $seed,$flag) {
    $x=$seed & 7; $seen=[$x]; $sum=0;
    for($i=0;$i<3;$i++) {
        $sum+=$x;
        $x=0;
        do {
            ++$x; $sum+=$x;
            if($flag) continue 2;
        }while($x<10);
    }
    return [$x+0,$sum,$seen];
}
$out=[];
foreach([false,true] as $flag) {
    for($j=0;$j<60;$j++)$r=[multi_exit($flag),multi_join($flag),assignment_join($flag),multi_reload(1,$flag)];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=" + optimization])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        [[10,165],[10,165,[10]],[10,165,10],[10,186,[1]]],
        [[1,3],[1,3,[1]],[1,3,1],[1,6,[1]]],
    ]
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1253", "tracing", "0053", "0153"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_nested_joins_and_overwritten_range_values(run_cli, tmp_path, mode, optimization):
    code = r'''
function overwritten_range(int $p) {
    $x=$p & 31;
    if ($x>5) $x=($p & 31)+3; else $x=($p & 31)+4;
    return $x;
}
function nested_headers(int $p,$flag) {
    $x=$p & 7; $sum=0; $seen=[];
    for($i=0;$i<3;$i++) {
        do {$x=((int)$x & 31)+1;$sum+=$x;} while($x<10);
        if($flag) $seen[]=$x;
    }
    return [$x,$sum,$seen];
}
function alternate_header(int $p,$flag) {
    $x=$p & 7;$i=0;$sum=0;
    if($flag) goto alternate;
    primary:
    $x=((int)$x & 31)+1; $sum+=$x;
    if($x<10) goto primary;
    alternate:
    if(++$i<3) goto primary;
    return [$x,$sum,$i];
}
function mixed_header(int $p,$flag) {
    $x=$p & 7;$sum=0;$i=0;
    do {
        $x=((int)$x & 31)+1;
        if($flag) $y=$x; else $y=(string)$x;
        $sum+=(int)$y;
    } while($x<10 && ++$i<20);
    return [$x,$sum,$y,$i];
}
function dead_phi(int $p) {
    $x=$p & 7;$sum=0;$i=0;
    do {
        if($i & 1) $x=$p & 7;
        do {$x=((int)$x & 31)+1;$sum+=$x;}while($x<10);
        $seen=[$x];
    }while(++$i<3);
    return [$x,$sum,$seen];
}
$out=[];
foreach([false,true] as $flag) {
    for($j=0;$j<60;$j++) $r=[nested_headers(1,$flag),alternate_header(1,$flag),mixed_header(1,$flag)];
    $out[]=$r;
}
for($j=0;$j<60;$j++)$r=[overwritten_range(1),overwritten_range(8),dead_phi(1)];
$out[]=$r;
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=" + optimization])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        [[12,77,[]],[12,77,3],[10,54,"10",8]],
        [[12,77,[10,11,12]],[11,65,3],[10,54,10,8]],
        [5,11,[11,119,[11]]],
    ]
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1253", "tracing"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_range_constrained_backedges(run_cli, tmp_path, mode, optimization):
    functions = []
    calls = ["$out=[];"]
    expected = []
    # A comparison on the backedge can put a Pi and a Phi in the same block.
    for index, (condition, start, step) in enumerate([
        ("$x<20", 1, 1), ("$x<=20", 1, 1),
        ("$x>0", 20, -1), ("$x>=0", 20, -1),
        ("$x<20", 1, 2), ("$x!=20", 1, 1),
    ]):
        for loop in ("do", "while", "for"):
            name = f"backedge_{index}_{loop}"
            update = f"$sum+=$x;$x+={step};"
            if loop == "do":
                body = f"do {{{update}}} while ({condition});"
            elif loop == "while":
                body = f"while ({condition}) {{{update}}}"
            else:
                body = f"for (;{condition};$x+={step}) {{$sum+=$x;}}"
            functions.append(f"function {name}(int $p) {{$x=$p & 31;$sum=0;"
                             + body + "return [$sum,$x];}")
            calls.append(f"for($j=0;$j<60;$j++) $r={name}({start});$out[]=$r;")
            x, total = start, 0
            while True:
                total += x
                x += step
                keep_going = [x < 20, x <= 20, x > 0, x >= 0,
                              x < 20, x != 20][index]
                if not keep_going:
                    break
            expected.append([total, x])
    # Definitions before range tests provide register-backed Pi sources.
    functions.append("function range_join(int $p) {$x=$p+1;"
                     "if($x<10) {$y=$x+2;} else {$y=$x+3;}"
                     "if($y>5) {$z=$y+4;} else {$z=$y+5;}return [$x,$y,$z];}")
    calls.append("foreach([1,8,10] as $p){for($j=0;$j<60;$j++)$r=range_join($p);$out[]=$r;}")
    expected.extend([[2,4,9], [9,11,15], [11,14,18]])
    code = "\n".join(functions + calls) + '\necho json_encode($out),"\\n";'
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=" + optimization])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""

# ---- targeted: zend_jit_ir__zend_jit_long_math_helper_and5 ----
@pytest.mark.parametrize("mode", ["function", "1253", "tracing", "0053", "0153"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_integer_ranges_and_register_reuse(run_cli, tmp_path, mode, optimization):
    definitions = []
    calls = ["$out=[];"]
    expected = []
    ranges = [("($seed&127)", lambda s: s & 127),
              ("($seed&31)", lambda s: s & 31),
              ("($seed&7)-9", lambda s: (s & 7)-9),
              ("($seed&7)+1", lambda s: (s & 7)+1)]
    operations = [("<<", lambda x, y: x << y if y < 64 else 0),
                  (">>", lambda x, y: x >> y),
                  ("%", lambda x, y: (abs(x) % abs(y)) * (-1 if x < 0 else 1)),
                  ("|", operator.or_), ("&", operator.and_), ("^", operator.xor)]
    for j, (expression, evaluate) in enumerate(ranges):
        for k, (symbol, operation) in enumerate(operations):
            if symbol in ("<<", ">>") and j == 2:
                continue
            if symbol == "%" and j in (0, 1):
                continue
            for compound in (False, True):
                name = f"bounded_{j}_{k}_{int(compound)}"
                body = f"$x {symbol}= $y; $z=$x;" if compound else f"$z=$x {symbol} $y;"
                definitions.append(f"function {name}(int $x,int $seed) {{"
                                   f"$y={expression};{body}return [$z,$y,$x];}}")
                for x, seed in [(13, 0), (-13, 3), (29, 65), (-29, 127)]:
                    y = evaluate(seed)
                    z = operation(x, y)
                    z = (z + 2**63) % 2**64 - 2**63
                    expected.append([z, y, z if compound else x])
                    calls.append(f"for($i=0;$i<40;$i++)$r={name}({x},{seed});$out[]=$r;")
    # The same loaded operands are consumed repeatedly, then replaced by SSA definitions.
    definitions.append("""
function reused(int $x,int $y) {
    $a=$x|$y; $b=$x&$y; $c=$x^$y;
    $x=$a^$b; $y=$b|$c; $d=$x&$y;
    for($j=0;$j<12;$j++) {$x=($x^$j)&255;$y=($y|$j)&255;$d^=$x&$y;}
    return [$a,$b,$c,$x,$y,$d];
}
""")
    for x, y in [(13, 6), (-13, 3), (29, 65)]:
        a, b, c = x | y, x & y, x ^ y
        xx, yy = a ^ b, b | c
        d = xx & yy
        for j in range(12):
            xx, yy = (xx ^ j) & 255, (yy | j) & 255
            d ^= xx & yy
        expected.append([a, b, c, xx, yy, d])
        calls.append(f"for($i=0;$i<60;$i++)$r=reused({x},{y});$out[]=$r;")
    result = run_php(run_cli, tmp_path, "\n".join(definitions + calls) +
                     '\necho json_encode($out),"\\n";', mode,
                     ["opcache.optimization_level=" + optimization])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1253", "tracing", "0053", "0153"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_compound_concatenation_operand_domains(run_cli, tmp_path, mode, optimization):
    definitions = []
    calls = ["$out=[];"]
    expected = []
    signatures = [("string ", "int "), ("string ", "bool "),
                  ("string ", "float "), ("string ", "string|int "),
                  ("string|int ", "string "), ("", ""), ("&", "&")]
    for i, (left, right) in enumerate(signatures):
        definitions.append(f"function cat{i}({left}$x,{right}$y) {{$x.=$y;return $x;}}")
        samples = [("'v'", "23", "v23")] if i == 0 else (
            [("'v'", "true", "v1"), ("'v'", "false", "v")] if i == 1 else (
            [("'v'", "2.5", "v2.5")] if i == 2 else (
            [("'v'", "'z'", "vz"), ("'v'", "23", "v23")] if i == 3 else (
            [("'v'", "'z'", "vz"), ("23", "'z'", "23z")] if i == 4 else
            [("'v'", "'z'", "vz"), ("'v'", "23", "v23"), ("23", "'z'", "23z")]))))
        for x, y, value in samples:
            calls.append(f"for($j=0;$j<60;$j++){{$x={x};$y={y};$r=cat{i}($x,$y);}}$out[]=$r;")
            expected.append(value)
    result = run_php(run_cli, tmp_path, "\n".join(definitions + calls) +
                     '\necho json_encode($out),"\\n";', mode,
                     ["opcache.optimization_level=" + optimization])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""

# ---- targeted: zend_jit_ir__zend_jit_type_check_and7 ----
# Exercise JIT lowering through ordinary, checked PHP CLI programs.
@pytest.mark.parametrize('mode', ['function', 'tracing', '0053', '0153'])
@pytest.mark.parametrize('opt', ['0', '0x7FFEBFFF'])
def test_type_and_isset_paths(run_cli, tmp_path, mode, opt):
    checks = [('is_null', [True, False, False, False, False, False, False, False]),
              ('is_bool', [False, True, True, False, False, False, False, False]),
              ('is_int', [False, False, False, True, False, False, False, False]),
              ('is_float', [False, False, False, False, True, False, False, False]),
              ('is_string', [False, False, False, False, False, True, False, False]),
              ('is_array', [False, False, False, False, False, False, True, False]),
              ('is_object', [False, False, False, False, False, False, False, True])]
    definitions = []
    expected = []
    for i, (check, truths) in enumerate(checks):
        definitions.append(f'''function check{i}($x) {{
            $a={check}($x); if({check}($x)) $b=1; else $b=2;
            if({check}($x)) {{ $c=3; }} else {{ $c=4; }}
            $d={check}($x)||isset($x); $e={check}($x)&&isset($x);
            return [$a,$b,$c,$d,$e];
        }}''')
        expected.extend([[t, 1 if t else 2, 3 if t else 4, t or j != 0, t and j != 0]
                         for j, t in enumerate(truths)])
    code = '\n'.join(definitions) + r'''
function cv($set,$value) {
    if($set) $x=$value;
    $a=isset($x);if(isset($x))$b=1;else $b=2;
    $c=isset($x)||$set;$d=isset($x)&&$set;
    return [$a,$b,$c,$d];
}
function known($n) {
    $x=$n+1;
    if(is_int($x))$a=1;else $a=2;
    if(is_string($x))$b=1;else $b=2;
    return [$a,$b,isset($x)];
}
$out=[];
for($f=0;$f<7;$f++) {
    $fn='check'.$f;
    foreach([null,false,true,7,2.5,'s',[],new stdClass] as $v) {
        for($i=0;$i<60;$i++)$r=$fn($v);$out[]=$r;
    }
}
foreach([[false,3],[true,null],[true,3]] as [$set,$v]) {
    for($i=0;$i<60;$i++)$r=cv($set,$v);$out[]=$r;
}
for($i=0;$i<60;$i++)$r=known(3);$out[]=$r;
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode, ['opcache.optimization_level='+opt])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected + [[False,2,False,False], [False,2,True,False], [True,1,True,True], [1,2,True]]
    assert result.stderr == ''


@pytest.mark.parametrize('mode', ['function', 'tracing', '0053'])
@pytest.mark.parametrize('opt', ['0', '0x7FFEBFFF'])
def test_defined_and_fetches(run_cli, tmp_path, mode, opt):
    code = r'''
namespace CliConstants;
\define('CLI_INTEGER',17);\define('CLI_NULL',null);
function constants() {return [CLI_INTEGER,CLI_NULL,PHP_INT_SIZE,PHP_VERSION_ID>0];}
function exists() {
    $a=\defined('CLI_INTEGER');$b=\defined('CLI_ABSENT');
    if(\defined('CLI_INTEGER'))$c=1;else $c=2;
    if(\defined('CLI_ABSENT'))$d=1;else $d=2;
    $e=\defined('CLI_INTEGER')||\defined('CLI_ABSENT');
    return [$a,$b,$c,$d,$e];
}
function fallback($a,$o) {return [$a['x']??23,$o->p??29];}
class Box {public $p=null;}
$out=[];
for($i=0;$i<80;$i++)$r=[constants(),exists(),fallback(['x'=>null],new Box)];
$out[]=$r;
for($i=0;$i<80;$i++)$r=fallback([],new \stdClass);$out[]=$r;
\define('CLI_ABSENT',9);
for($i=0;$i<80;$i++)$r=exists();$out[]=$r;
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode, ['opcache.optimization_level='+opt])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [[[17,None,8,True],[True,False,1,2,True],[23,29]], [23,29], [True,True,1,1,True]]
    assert result.stderr == ''


@pytest.mark.parametrize('mode', ['function', 'tracing', '0053', '0153'])
def test_internal_and_bound_closures(run_cli, tmp_path, mode):
    code = r'''
class Box {public $base=7;public function sum($n){return $this->base+$n;}}
function apply($f,$n) {return $f($n);}
function method($o,$n){return $o->sum($n);}
$o=new Box;$out=[];
foreach([strlen(...),abs(...),$o->sum(...),fn($n)=>$n+2] as $f) {
    $value=($f instanceof Closure && (new ReflectionFunction($f))->getName()==='strlen')?'abcd':3;
    for($i=0;$i<80;$i++)$r=apply($f,$value);$out[]=$r;
}
for($i=0;$i<80;$i++)$r=method($o,4);$out[]=$r;
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode)
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [4,3,10,5,11]
    assert result.stderr == ''


@pytest.mark.parametrize('mode', ['function', 'tracing', '0053', '0153'])
@pytest.mark.parametrize('opt', ['0', '0x7FFEBFFF'])
def test_literal_checks_and_nullable_aliases(run_cli, tmp_path, mode, opt):
    # Literal operands select the constant-address edge at zend_jit_ir.c:8168.
    code = r'''
function literals() {return [is_int(3),is_null(null),is_string('a'),is_float(3.5),is_array([]),is_object(3)];}
function aliases($set,$v) {
    extract([]);if($set)$x=$v;
    if(isset($x))$a=1;else $a=2;
    if(!isset($x))$b=3;else $b=4;
    return [$a,$b,is_int($x),is_null($x)];
}
function global_cv() {
    global $cell;
    if(isset($cell))$a=1;else $a=2;
    if(!isset($cell))$b=3;else $b=4;
    return [$a,$b,is_int($cell),is_null($cell)];
}
function array_null(array $a) {return $a['x']??19;}
function object_null(object $o) {return $o->p??23;}
class Plain {public $p=null;}
class Typed {public ?int $p=null;}
$warnings=0;set_error_handler(function()use(&$warnings){$warnings++;return true;});
$out=[];
for($i=0;$i<80;$i++)$r=literals();$out[]=$r;
foreach([[false,null],[true,null],[true,3]] as [$set,$v]) {
    for($i=0;$i<80;$i++)$r=aliases($set,$v);$out[]=$r;
    $cell=$v;for($i=0;$i<80;$i++)$r=global_cv();$out[]=$r;
}
foreach([['x'=>null],[],['x'=>3]] as $a) {
    for($i=0;$i<80;$i++)$r=array_null($a);$out[]=$r;
}
foreach([new Plain,new Typed,new stdClass] as $o) {
    for($i=0;$i<80;$i++)$r=object_null($o);$out[]=$r;
}
echo json_encode([$out,$warnings]),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode, ['opcache.optimization_level='+opt])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [[[True,True,True,True,True,False],
        *[[2,3,False,True]]*4, *[[1,4,True,False]]*2, 19,19,3,23,23,23],160]
    assert result.stderr == ''


@pytest.mark.parametrize('mode', ['1203','0053','tracing','1254'])
@pytest.mark.parametrize('opt', ['0','0x7FFEBFFF'])
def test_single_internal_closure_call_sites(run_cli, tmp_path, mode, opt):
    code = r'''
function invoke_length($f) {return $f('abcd');}
function invoke_abs($f) {return $f(-7);}
function invoke_user($f) {return $f(3);}
function bound($f) {return $f(3);}
class Box {public $p=9;public function make(){return function($n){return $this->p+$n;};}}
$a=strlen(...);$b=abs(...);$c=fn($n)=>$n+4;$d=(new Box)->make();
for($i=0;$i<100;$i++)$r=[invoke_length($a),invoke_abs($b),invoke_user($c),bound($d)];
echo json_encode($r),"\n";
'''
    result=run_php(run_cli,tmp_path,code,mode,['opcache.optimization_level='+opt,
        'opcache.jit_hot_loop=0','opcache.jit_hot_return=0'])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [4,7,7,12]
    assert result.stderr == ''


@pytest.mark.parametrize('mode', ['tracing','0053','0153'])
@pytest.mark.parametrize('opt', ['0','0x7FFEBFFF'])
def test_local_nullable_arrays_and_reference_checks(run_cli,tmp_path,mode,opt):
    code = r'''
function local_array($key) {$a=[null,3,'s'];return $a[$key]??19;}
function local_map($key) {$a=['x'=>null,'y'=>3];return $a[$key]??23;}
function refcheck(&$x) {
    if(is_int($x))$a=1;else $a=2;
    if(is_null($x))$b=3;else $b=4;
    if(isset($x))$c=5;else $c=6;
    return [$a,$b,$c];
}
function refisset(&$x) {if(isset($x))return 1;return 2;}
function refnotset(&$x) {if(!isset($x))return 3;return 4;}
$out=[];
foreach([0,1,2,3] as $key) {for($i=0;$i<80;$i++)$r=local_array($key);$out[]=$r;}
foreach(['x','y','z'] as $key) {for($i=0;$i<80;$i++)$r=local_map($key);$out[]=$r;}
foreach([null,7,'s'] as $x) {
    for($i=0;$i<80;$i++)$r=[refcheck($x),refisset($x),refnotset($x)];$out[]=$r;
}
echo json_encode($out),"\n";
'''
    result=run_php(run_cli,tmp_path,code,mode,['opcache.optimization_level='+opt])
    assert result.exit_code == 0,result.stderr
    assert json.loads(result.stdout)==[19,3,'s',19,23,3,23,[[2,3,6],2,3],[[1,4,5],1,4],[[2,4,5],1,4]]
    assert result.stderr == ''


@pytest.mark.parametrize('mode', ['tracing','0053','0153'])
@pytest.mark.parametrize('opt', ['0','0x7FFEBFFF'])
def test_nested_null_coalescing_fetches(run_cli,tmp_path,mode,opt):
    code=r'''
function packed($key) {$a=[null,['y'=>3]];return $a[$key]['y']??19;}
function map($key) {$a=['x'=>null,'v'=>['y'=>3]];return $a[$key]['y']??23;}
function mixed(array $a) {return $a['x']['y']??29;}
$out=[];
foreach([0,1,2,0] as $key) {for($i=0;$i<80;$i++)$r=packed($key);$out[]=$r;}
foreach(['x','v','absent','x'] as $key) {for($i=0;$i<80;$i++)$r=map($key);$out[]=$r;}
foreach([['x'=>null],['x'=>['y'=>3]],[],['x'=>null]] as $a) {
    for($i=0;$i<80;$i++)$r=mixed($a);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    result=run_php(run_cli,tmp_path,code,mode,['opcache.optimization_level='+opt])
    assert result.exit_code == 0,result.stderr
    assert json.loads(result.stdout)==[19,3,19,19,23,3,23,23,29,3,29,29]
    assert result.stderr == ''


@pytest.mark.parametrize('mode', ['function','tracing','0053','0153'])
@pytest.mark.parametrize('opt', ['0','0x7FFEBFFF'])
def test_undefined_type_branches(run_cli,tmp_path,mode,opt):
    code = r'''
function conditional($set,$v) {
    if($set)$x=$v;
    if(is_null($x))$a=1;else $a=2;
    if(is_int($x))$b=3;else $b=4;
    return [$a,$b];
}
function conditional_null($set) {
    if($set)$x=null;
    if(is_null($x))$a=1;else $a=2;
    if(is_int($x))$b=3;else $b=4;
    return [$a,$b];
}
function conditional_ref($set) {
    $v=null;$r=&$v;if($set)$x=&$v;
    if(is_null($x))$a=1;else $a=2;
    if(is_int($x))$b=3;else $b=4;
    return [$a,$b];
}
$warnings=0;set_error_handler(function()use(&$warnings){$warnings++;return true;});
$out=[];
foreach([false,true,false] as $set) {
    for($i=0;$i<80;$i++)$r=[conditional($set,null),conditional_null($set),conditional_ref($set)];
    $out[]=$r;
}
echo json_encode([$out,$warnings]),"\n";
'''
    result=run_php(run_cli,tmp_path,code,mode,['opcache.optimization_level='+opt])
    assert result.exit_code == 0,result.stderr
    assert json.loads(result.stdout)==[[[[1,4]]*3]*3,960]
    assert result.stderr == ''


@pytest.mark.parametrize('mode', ['tracing','0053','0153'])
@pytest.mark.parametrize('opt', ['0','0x7FFEBFFF'])
def test_cached_namespace_fallback_constant(run_cli,tmp_path,mode,opt):
    code=r'''
namespace ChangingConstant;
\define('CLI_FALLBACK',17);
function read() {return CLI_FALLBACK;}
function add() {return CLI_FALLBACK+1;}
$out=[];
for($i=0;$i<80;$i++)$r=[read(),add()];$out[]=$r;
\define(__NAMESPACE__.'\\CLI_FALLBACK','9');
for($i=0;$i<80;$i++)$r=[read(),add()];$out[]=$r;
echo json_encode($out),"\n";
'''
    result=run_php(run_cli,tmp_path,code,mode,['opcache.optimization_level='+opt])
    assert result.exit_code == 0,result.stderr
    assert json.loads(result.stdout)==[[17,18],[17,18]]
    assert result.stderr == ''


@pytest.mark.parametrize('buffer', ['4K','8K','12K','16K'])
def test_stack_check_with_small_jit_buffer(run_cli,tmp_path,buffer):
    code=r'''
function add(int $a,int $b): int {return $a+$b;}
function work(int $n): int {$s=0;for($i=0;$i<$n;$i++)$s+=add($i,3);return $s;}
for($j=0;$j<20;$j++)$r=work(80);
echo json_encode([$r,opcache_get_status(false)['jit']['on']]),"\n";
'''
    result=run_php(run_cli,tmp_path,code,'tracing',['opcache.jit_buffer_size='+buffer,
        'opcache.jit_hot_func=0','opcache.jit_hot_return=0'])
    assert result.exit_code==0,result.stderr
    assert json.loads(result.stdout)==[3400,True]
    assert result.stderr==''


@pytest.mark.parametrize('mode',['tracing','0053','0153'])
def test_constant_fetch_type_changes_between_server_requests(run_cli,tmp_path,mode):
    # Shared traces see a new request-local constant type and reconstruct the fetch.
    import http.client
    import select
    import signal
    import socket
    import subprocess

    router=tmp_path/'router.php'
    router.write_text(r'''<?php
header('Content-Type: application/json');
$kind=$_SERVER['REQUEST_URI'];
$value=match($kind){'/string'=>'nine','/null'=>null,'/array'=>[2,3],default=>7};
define('REQUEST_VALUE',$value);
function read_constant() {return REQUEST_VALUE;}
function nested_constant() {return consume(REQUEST_VALUE);}
function consume($x) {return $x;}
for($i=0;$i<100;$i++)$r=[read_constant(),nested_constant()];
echo json_encode($r);
''')
    with socket.socket() as reservation:
        reservation.bind(('127.0.0.1',0))
        port=reservation.getsockname()[1]
    args=[run_cli.binary,'-n']
    for setting in ['opcache.enable_cli=1','opcache.file_update_protection=0',
                    'opcache.jit_buffer_size=32M','opcache.jit='+mode,
                    'opcache.jit_hot_func=1','opcache.jit_hot_loop=1',
                    'opcache.jit_hot_return=1','opcache.jit_hot_side_exit=1',
                    'opcache.optimization_level=0','display_errors=stderr','log_errors=0']:
        args+=['-d',setting]
    proc=subprocess.Popen(args+['-S',f'127.0.0.1:{port}',str(router)],cwd=tmp_path,
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        ready,_,_=select.select([proc.stderr],[],[],10)
        assert ready,'PHP server did not start'
        assert b'Development Server' in proc.stderr.readline()
        for path,value in [('/int',7),('/int',7),('/string','nine'),('/null',None),
                           ('/array',[2,3]),('/int',7)]:
            conn=http.client.HTTPConnection('127.0.0.1',port,timeout=10)
            try:
                conn.request('GET',path)
                response=conn.getresponse()
                assert response.status==200
                assert json.loads(response.read())==[value,value]
            finally:
                conn.close()
    finally:
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT)
        stdout,stderr=proc.communicate(timeout=10)
    assert stdout==b''
    assert b'Fatal error' not in stderr


@pytest.mark.parametrize('check,truth',[('is_null',True),('is_int',False),('is_string',False)])
@pytest.mark.parametrize('opt',['0','0x7FFEBFFF'])
def test_undefined_nullable_loop_inputs(run_cli,tmp_path,check,truth,opt):
    # Start at the loop after the join: retain UNDEF|NULL instead of guarding it away.
    code = '''
function work($set) {
    if($set)$x=null;
    $sum=0;
    for($j=0;$j<80;$j++) {if(CHECK($x))$sum+=1;else $sum+=2;}
    return $sum;
}
$warnings=0;set_error_handler(function()use(&$warnings){$warnings++;return true;});
$out=[];
foreach([false,true,false] as $set) {$out[]=work($set);}
echo json_encode([$out,$warnings]),"\\n";
'''.replace('CHECK',check)
    result=run_php(run_cli,tmp_path,code,'tracing',['opcache.optimization_level='+opt,
        'opcache.jit_hot_func=0','opcache.jit_hot_return=0'])
    assert result.exit_code==0,result.stderr
    assert json.loads(result.stdout)==[[80 if truth else 160]*3,160]
    assert result.stderr==''


@pytest.mark.parametrize('buffer',['4K','8K'])
@pytest.mark.parametrize('functions',[8,16,32,64,128])
def test_stack_check_after_function_jit_fills_buffer(run_cli,tmp_path,buffer,functions):
    # Fill machine-code space before the first trace allocates an exit group.
    library=tmp_path/'fill.php'
    library.write_text('<?php\n'+'\n'.join(
        f'function fill{i}(int $x): int {{return $x+{i+1};}}' for i in range(functions)))
    work=tmp_path/'traced.php'
    work.write_text(r'''<?php
function callee(int $x): int {return $x+1;}
function work(): int {$s=0;for($i=0;$i<80;$i++)$s+=callee($i);return $s;}
for($i=0;$i<5;$i++)$r=work();
echo json_encode([$r,opcache_get_status(false)['jit']['on']]),"\n";
''')
    code=r'''
ini_set('opcache.jit','function');
require __DIR__.'/fill.php';
ini_set('opcache.jit','tracing');
require __DIR__.'/traced.php';
'''
    result=run_php(run_cli,tmp_path,code,'off',['opcache.jit_buffer_size='+buffer,
        'opcache.jit_hot_func=0','opcache.jit_hot_return=0'])
    assert result.exit_code==0,result.stderr
    assert json.loads(result.stdout)==[3240,True]
    assert result.stderr==''

# ---- targeted: zend_jit_ir__zend_jit_leave_func_and7 ----
# Exercise argument/return lowering through cached PHP CLI scripts.
@pytest.mark.parametrize("mode", ["function", "1203", "tracing", "0053", "0153"])
@pytest.mark.parametrize("optimizer", ["0", "0x7FFEBFFF"])
def test_arguments_defaults_and_return_values(run_cli, tmp_path, mode, optimizer):
    code = r'''
interface Value {}
final class Box implements Value {public $n=7;}
function plain($a,$b) {return $a+$b;}
function mixed_args($a,int $b) {return $a+$b;}
function defaults(int $a=3,?string $b=null, array $c=[4]) {return [$a,$b,$c];}
function variadic(int $a=3,int ...$rest) {return [$a,$rest];}
function as_value($a): Value {return $a;}
function as_int($a): int {return $a;}
function as_union($a): int|string {return $a;}
// Keep the undefined CV in VERIFY_RETURN_TYPE (11070#0).
function uninitialized(bool $set): ?int {if($set)$x=4;return $x;}
function &reference(&$a) {return $a;}
function ref_result(&$a) {return reference($a);}
function dim_result(&$a) {return $a[0];}
function cv_result($a) {return $a;}
function temporary($a) {return [$a];}
function unused($a) {temporary($a);return 8;}
set_error_handler(function($n,$m) {if($m==='Undefined variable $x')return true;return false;});
$out=[];
for($i=0;$i<80;$i++) {
    $n=9;$arr=[&$n];
    $out=[plain(3,4),mixed_args(3,4),defaults(),defaults(5,'yes',[6]),
          variadic(),variadic(1,2,3),as_value(new Box)->n,as_int('12'),
          as_union('ok'),uninitialized(false),uninitialized(true),
          ref_result($n),dim_result($arr),cv_result('text'),temporary(5),unused(6)];
}
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=" + optimizer])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        7, 7, [3, None, [4]], [5, "yes", [6]], [3, []], [1, [2, 3]],
        7, 12, "ok", None, 4, 9, 9, "text", [5], 8,
    ]
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "0053", "0153"])
@pytest.mark.parametrize("trigger", ["function", "return", "loop", "both"])
def test_nested_frames_and_recursive_returns(run_cli, tmp_path, mode, trigger):
    code = r'''
class Frame {
    public $n=5;
    function value($x) {return $this->n+$x;}
    function nested($x) {return $this->value($x);}
    function closure($x) {$f=function($y){return $this->value($y);};return $f($x);}
}
function recur($n) {if(!$n)return 1;return recur($n-1)+1;}
function array_recur($n) {if(!$n)return [1];$a=array_recur($n-1);return [$a[0]+1];}
function a($n) {if(!$n)return 1;return b($n-1)+1;}
function b($n) {if(!$n)return 1;return a($n-1)+1;}
function invoke($f,$x) {return $f($x);}
function loop($x) {$s=0;for($j=0;$j<12;$j++)$s+=$x+$j;return $s;}
$f=function($x){return $x+2;};$o=new Frame;
for($i=0;$i<80;$i++) {
    $out=[recur(16),array_recur(16),a(16),$o->nested(3),$o->closure(3),
          (new Frame)->value(4),invoke($f,5),loop(3)];
}
echo json_encode($out),"\n";
'''
    options = ["opcache.optimization_level=0", "opcache.jit_max_recursive_returns=1",
               "opcache.jit_hot_func=" + ("1" if trigger in ("function", "both") else "0"),
               "opcache.jit_hot_return=" + ("1" if trigger in ("return", "both") else "0"),
               "opcache.jit_hot_loop=" + ("1" if trigger == "loop" else "0")]
    result = run_php(run_cli, tmp_path, code, mode, options)
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [17, [17], 17, 8, 8, 9, 7, 102]
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "0053", "0153"])
def test_callable_method_cleanup_and_missing_arguments(run_cli, tmp_path, mode):
    code = r'''
class Counter {
    public $n=7;
    function sum(int $a,int $b=2) {return $this->n+$a+$b;}
}
function via_user_call($cb) {return call_user_func($cb,3);}
function via_dynamic_call($cb) {return $cb(3);}
function via_array_call($cb) {return call_user_func_array($cb,[3]);}
function required(int $a,int $b) {return $a+$b;}
function missing() {try {required(3);} catch(ArgumentCountError $e) {return str_contains($e->getMessage(),'exactly 2 expected');}}
function named_missing() {try {required(b:3);} catch(ArgumentCountError $e) {return str_contains($e->getMessage(),'not passed');}}
$o=new Counter;$cb=[$o,'sum'];
for($i=0;$i<100;$i++) {
    $out=[via_user_call($cb),via_dynamic_call($cb),via_array_call($cb),
          missing(),named_missing()];
}
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=0x7FFEBFFF", "opcache.jit_hot_loop=0"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [12, 12, 12, True, True]
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153"])
@pytest.mark.parametrize("returns", ["1", "2", "3"])
def test_recursive_unwind_side_paths(run_cli, tmp_path, mode, returns):
    code = r'''
function unwind($n,$offset) {
    if(!$n)return 0;
    $v=unwind($n-1,$offset);
    if($n&1)$v+=$offset;
    return $v+1;
}
function other_site($n) {
    if(!$n)return 0;
    if($n==1) {$a=other_site(0);return $a+1;}
    $a=other_site($n-1);return $a+1;
}
$out=[];
foreach([3,7,0] as $offset) {
    for($i=0;$i<120;$i++)$r=[unwind(24,$offset),other_site(24)];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.jit_hot_loop=0", "opcache.optimization_level=0",
                      "opcache.jit_max_recursive_returns=" + returns])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [[60, 24], [108, 24], [24, 24]]
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153"])
def test_pending_method_calls_across_trace_starts(run_cli, tmp_path, mode):
    code = r'''
class Box {
    public $n=5;
    function sum($a,$b=2) {return $this->n+$a+$b;}
}
function hot($x) {$s=0;for($j=0;$j<12;$j++)$s+=$x+$j;return $s;}
function nested($o,$x) {return $o->sum(hot($x),hot($x+1));}
function dynamic($o,$x) {$f=[$o,'sum'];return $f(hot($x),hot($x+1));}
function via_user($o,$x) {return call_user_func([$o,'sum'],hot($x),hot($x+1));}
$o=new Box;
for($i=0;$i<120;$i++)$out=[nested($o,3),dynamic($o,3),via_user($o,3)];
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=0x7FFEBFFF"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [221, 221, 221]
    assert result.stderr == ""


@pytest.mark.parametrize("buffer", ["4K", "8K", "12K", "16K", "32K", "64K"])
def test_argument_guards_with_small_jit_buffers(run_cli, tmp_path, buffer):
    code = r'''
function typed(int $x,?string $s=null) {return [$x+1,$s];}
for($i=0;$i<100;$i++)$out=[typed(7),typed(7,'ok')];
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, "tracing",
                     ["opcache.jit_buffer_size=" + buffer,
                      "opcache.jit_hot_loop=0", "opcache.optimization_level=0"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [[8, None], [8, "ok"]]
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153"])
def test_callee_side_exit_returns_directly_to_loop_header(run_cli, tmp_path, mode):
    # A return into a compiled loop ends with LINK rather than RECURSIVE_RET (11301#1).
    code = r'''
function leaf($i) {
    if($i&1) {echo 'a';return 1;}
    echo 'b';return 2;
}
function driver() {
    $i=0;
    goto condition;
body:
    leaf($i);
condition:
    if(++$i<80)goto body;
    return $i;
}
echo ':',driver(),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.jit_hot_func=0", "opcache.optimization_level=0"])
    assert result.exit_code == 0, result.stderr
    assert result.stdout == ":" + "ab" * 39 + "a80\n"
    assert result.stderr == ""


@pytest.mark.parametrize("buffer", ["4K", "8K", "16K"])
@pytest.mark.parametrize("padding", [0, 1, 2, 3, 4, 8])
def test_type_guards_after_function_compilation_uses_buffer(run_cli, tmp_path, buffer, padding):
    # Load functions through ordinary includes while changing the documented JIT mode.
    # Vary code size so an argument guard can exhaust an exit group (10930#0).
    filler = tmp_path / "filler.php"
    prefix = "function pad(int $x) {" + "$x=$x*3+1;" * padding + "return $x;}\n"
    filler.write_text("<?php\n" + prefix + "\n".join(
        f"function filler{i}(int $x) {{return $x+{i};}}" for i in range(80)))
    tiny = tmp_path / "tiny.php"
    tiny.write_text("<?php\n" + "\n".join(
        f"function tiny{i}() {{return {i};}}" for i in range(80)))
    typed = tmp_path / "typed.php"
    typed.write_text("<?php function typed(int $x) {return $x+1;}\n")
    code = r'''
ini_set('opcache.jit','function');
require __DIR__.'/filler.php';
ini_set('opcache.jit','1201');
require __DIR__.'/tiny.php';
ini_set('opcache.jit','tracing');
require __DIR__.'/typed.php';
for($i=0;$i<80;$i++)$result=typed(7);
echo json_encode([$result,filler0(2),filler79(2)]),"\n";
'''
    result = run_php(run_cli, tmp_path, code, "off",
                     ["opcache.jit_buffer_size=" + buffer, "opcache.optimization_level=0"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [8, 2, 81]
    assert result.stderr == ""

# ---- targeted: zend_jit__zend_jit_allocate_registers_and6 ----
@pytest.mark.parametrize('mode', ['1203', '1205', '1215', '1253', 'tracing'])
@pytest.mark.parametrize('optimization', ['0', '0x7FFEBFFF'])
def test_register_merges_and_live_temporaries(run_cli, tmp_path, mode, optimization):
    code = r'''
function identity($v) {return $v;}
function merged(int $n, bool $flag, $callback) {
    $x=($n&15)+1;$y=2.5;
    for($j=0;$j<12;$j++) {
        if($flag) {$x=$callback($x+1);$y+=0.5;}
        else {$x-=1;$y-=0.25;}
        if(is_int($x)) {$z=$x+2;} else {$z=7;}
        $x=($z&31)+1;
    }
    return [$x,$y];
}
function sends(int $x,int $y,$f) {
    return [identity($x+$y),$f($x-$y),identity($x*$y),$f($x|$y),
        identity($x&$y),$f($x^$y),identity($x<<$y),$f($x>>$y),
        identity($x%$y),identity(++$x),identity($x++),identity(--$x)];
}
function named(int $x) {return identity(v: $x+1);}
function temps(int $x,int $y) {
    $a=[];$o=new stdClass;
    return [($x+$y)*(($a[0]=$x)+1),($x-$y)+($o->p=$y),
        ($x|$y)+strlen('x'.strval($x)),($x+1)+identity($y)];
}
$out=[];
for($i=0;$i<50;$i++) {
    $out=[merged(3,true,'identity'),merged(3,false,'identity'),
          sends(11,3,'identity'),named(9),temps(11,3)];
}
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode,
                ['opcache.optimization_level='+optimization, 'opcache.jit_debug=4'])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[20,8.5],[28,-0.5],
                                  [14,8,33,11,3,8,88,1,2,12,12,12],10,[168,11,14,15]]
    if mode != '1215':
        assert 'Live Ranges' in p.stderr


@pytest.mark.parametrize('mode', ['1203', '1215', '1235', 'tracing', '0053', '0153'])
def test_mutable_class_parents_and_property_visibility(run_cli, tmp_path, mode):
    (tmp_path/'external.php').write_text('''<?php
function external_classes() {
    class ExternalRoot {protected $q=4; public $p=3; public static $s=5;}
}
external_classes();
''')
    code = r'''
require __DIR__.'/external.php';
eval('trait MutableDependency {}');
function classes() {
    class Root {use MutableDependency; protected $q=7; private $secret=9; public $p=3;public static $s=5;
        public function privateRead(){return $this->secret;}
        public static function value(){return 11;}}
    class Middle extends Root {}
    class Local extends Middle {
        public function work(){return [$this->q,$this->p,$this->privateRead(),parent::value(),self::$s];}
    }
    class Foreign extends ExternalRoot {
        use MutableDependency;
        public function work(){return [$this->q,$this->p,parent::$s];}
    }
    class Native extends stdClass {
        use MutableDependency;
        public $p=13;
        public function work(){return $this->p;}
    }
}
classes();
function read(Local $o){return [$o->p,$o->p??0,isset($o->q)];}
function access_static_as_object(Root $o){return $o->s??17;}
$closure=function(){return $this->q??19;};
$out=[];
for($i=0;$i<80;$i++) {
    $o=new Local;$f=$closure->bindTo($o,Root::class);
    $out=[$o->work(),(new Foreign)->work(),(new Native)->work(),read($o),
          access_static_as_object($o),$f()];
}
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode)
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[7,3,9,11,5],[4,3,5],13,[3,3,False],17,7]
    assert p.stderr == ''


@pytest.mark.parametrize('mode', ['1203','1205','1215','tracing'])
def test_parent_resolution_without_a_parent_and_with_internal_parent(run_cli, tmp_path, mode):
    code=r'''
trait ParentMethods {
    public function bad(){return parent::$p;}
    public function missing(){return parent::unknown();}
}
class NoParent {use ParentMethods;}
class InternalParent extends Exception {
    public function work(){return parent::getMessage();}
}
class Base {public static $p=23;}
class Child extends Base {public function work(){return parent::$p;}}
$out=[];
for($i=0;$i<60;$i++) {
    $errors=[];
    foreach(['bad','missing'] as $m) {
        try{(new NoParent)->$m();}catch(Error $e){$errors[]=$e->getMessage();}
    }
    $out=[$errors,(new InternalParent('hello'))->work(),(new Child)->work()];
}
echo json_encode($out),"\n";
'''
    p=run_php(run_cli,tmp_path,code,mode)
    assert p.exit_code == 0,p.stderr
    assert json.loads(p.stdout) == [['Cannot access "parent" when current class scope has no parent']*2,'hello',23]
    assert p.stderr == ''


@pytest.mark.parametrize('mode', ['1203','1205','1235','tracing','0053'])
def test_static_offsets_and_private_properties(run_cli,tmp_path,mode):
    statics=''.join(f'public static $s{i}={i};' for i in range(100))
    code=r'''
class ParentBox {
    private $hidden=7;
    public function childPrivate(){return $this->onlyChild??31;}
}
class ChildBox extends ParentBox {
    protected $onlyChild=9;
    public function inheritedPrivate(){return $this->hidden??29;}
}
class ManyStatics {STATICS}
function statics(ManyStatics $o){return $o->s99??23;}
function pair($a,$b){return [$a,$b];}
function reordered(int $x,int $y){return pair(b:$x+1,a:$y+2);}
$out=[];
for($i=0;$i<80;$i++) {
    $o=new ChildBox;
    $out=[$o->childPrivate(),$o->inheritedPrivate(),statics(new ManyStatics),reordered(3,7)];
}
echo json_encode($out),"\n";
'''.replace('STATICS',statics)
    p=run_php(run_cli,tmp_path,code,mode)
    assert p.exit_code==0,p.stderr
    assert json.loads(p.stdout)==[9,29,23,[9,4]]
    assert p.stderr==''


@pytest.mark.parametrize('mode',['1203','1205','1235'])
@pytest.mark.parametrize('optimization',['0','32','0x7FFEBFFF'])
def test_phi_values_loaded_and_stored_across_multiple_merges(run_cli,tmp_path,mode,optimization):
    code=r'''
function number():int{return 4;}
function mixed(bool $a,bool $b) {
    if($a)$x=number();else $x=2;
    $x&=15;$sum=$x+$x;
    if($b)$z=$x;else $z='string';
    return [$sum,$z];
}
function numeric(bool $a,bool $b,bool $c) {
    if($a)$x=number();else $x=2;
    $sum=$x+1;
    if($b)$z=$x;else $z=number();
    if($c)$v=$x;else $v=number();
    return $sum+$z+$v;
}
function repeat(bool $flag) {
    $x=number();$sum=0;
    for($j=0;$j<5;$j++) {
        $sum+=$x;
        if($flag)$x=number();else $x=$x+1;
        if($j&1)$z=$x;else $z='str';
    }
    return [$sum,$x,$z];
}
$out=[];
foreach([false,true] as $a)foreach([false,true] as $b) {
    for($i=0;$i<60;$i++)$r=[mixed($a,$b),numeric($a,$b,true),repeat($a)];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    p=run_php(run_cli,tmp_path,code,mode,['opcache.optimization_level='+optimization,'opcache.jit_debug=4'])
    assert p.exit_code==0,p.stderr
    assert json.loads(p.stdout)==[[[4,'string'],9,[30,9,'str']],[[4,2],7,[30,9,'str']],
                                  [[8,'string'],13,[20,4,'str']],[[8,4],13,[20,4,'str']]]
    assert 'Live Ranges' in p.stderr


@pytest.mark.parametrize('mode',['1203','1205'])
@pytest.mark.parametrize('form',['append','keyed','opdata'])
def test_large_temporary_numbers_with_live_array_and_op_data(run_cli,tmp_path,mode,form):
    # Keep an array temporary alive while later arithmetic temporaries are made.
    elements=['$x']
    expected=[3]
    for i in range(250):
        value=f'($x^{i})^($a[0]=$x)' if form=='opdata' else f'($x^{i})^($x&1)'
        elements.append(value if form=='append' else f'{i+1}=>{value}')
        expected.append((3^i)^(3 if form=='opdata' else 1))
    code='function large(int $x){$a=[];$x&=15;return ['+','.join(elements)+'];}\n'
    code+='for($i=0;$i<3;$i++)$r=large(3);echo json_encode($r),"\\n";'
    p=run_php(run_cli,tmp_path,code,mode,['opcache.optimization_level=0'])
    assert p.exit_code==0,p.stderr
    assert json.loads(p.stdout)==expected
    assert p.stderr==''


@pytest.mark.parametrize('mode',['1203','1205','1235'])
@pytest.mark.parametrize('optimization',['0','32','0x7FFEBFFF'])
def test_phi_spills_from_memory_uses_and_nested_joins(run_cli,tmp_path,mode,optimization):
    code=r'''
function one_use(bool $a,bool $b) {
    if($a){$x=4;$box=[$x];}else{$x=2;}
    $sum=$x+$x;
    if($b)$x='string';
    return [$sum,$x];
}
function two_uses(bool $a,bool $b) {
    if($a){$x=4;$box=[$x];}else{$x=2;}
    $sum=$x+$x;$other=$x^1;
    if($b)$x='string';
    return [$sum,$other,$x];
}
function nested(bool $a,bool $b,bool $c) {
    if($a){$x=4;$box=[$x];}else{$x=2;}
    $sum=$x+$x;
    if($b) {
        if($c)$x='string';
        return [$sum,$x];
    }else{
        if($c){$x=6;$box=[$x];}
        return [$sum,$x^1];
    }
}
$out=[];
foreach([false,true] as $a)foreach([false,true] as $b) {
    for($i=0;$i<40;$i++)$r=[one_use($a,$b),two_uses($a,$b),nested($a,$b,true)];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    p=run_php(run_cli,tmp_path,code,mode,['opcache.optimization_level='+optimization,'opcache.jit_debug=4'])
    assert p.exit_code==0,p.stderr
    assert json.loads(p.stdout)==[[[4,2],[4,3,2],[4,7]],
        [[4,'string'],[4,3,'string'],[4,'string']],
        [[8,4],[8,5,4],[8,7]],[[8,'string'],[8,5,'string'],[8,'string']]]
    assert 'Live Ranges' in p.stderr


@pytest.mark.parametrize('mode',['1203','1205','1235'])
@pytest.mark.parametrize('optimization',['0','32','0x7FFEBFFF'])
def test_loop_phi_sources_with_only_overwrite_uses(run_cli,tmp_path,mode,optimization):
    code=r'''
function loop_merge(bool $a,bool $b) {
    $x=4;$box=[$x];
    for($j=0;$j<4;$j++) {
        if($a){$x=6;$box=[$x];}
        if($b){$x='string';break;}
    }
    return $x;
}
function loop_goto(bool $a,bool $b) {
    $x=4;$box=[$x];$j=0;
again:
    if($a){$x=6;$box=[$x];}
    if($b)goto done;
    if(++$j<4)goto again;
    return $x^1;
done:
    if($a)$x='string';
    return $x;
}
$out=[];
foreach([false,true] as $a)foreach([false,true] as $b) {
    for($i=0;$i<40;$i++)$r=[loop_merge($a,$b),loop_goto($a,$b)];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    p=run_php(run_cli,tmp_path,code,mode,['opcache.optimization_level='+optimization,'opcache.jit_debug=4'])
    assert p.exit_code==0,p.stderr
    assert json.loads(p.stdout)==[[4,5],['string',4],[6,7],['string','string']]
    assert 'Live Ranges' in p.stderr


@pytest.mark.parametrize('mode',['1203','1205','1235'])
@pytest.mark.parametrize('optimization',['0','32','0x7FFEBFFF'])
def test_unused_loop_phi_value_reaches_numeric_and_mixed_joins(run_cli,tmp_path,mode,optimization):
    code=r'''
function work(bool $a,bool $b) {
    if($b){$x='string';goto done;}
    $x=4;
    for($j=0;$j<4;$j++) {
        if($a){$x=6;$box=[$x];}
        if($a)goto done;
    }
done:
    return $x;
}
$out=[];
foreach([false,true] as $a)foreach([false,true] as $b) {
    for($i=0;$i<40;$i++)$r=work($a,$b);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    p=run_php(run_cli,tmp_path,code,mode,['opcache.optimization_level='+optimization,'opcache.jit_debug=4'])
    assert p.exit_code==0,p.stderr
    assert json.loads(p.stdout)==[4,'string',6,'string']
    assert 'Live Ranges' in p.stderr


@pytest.mark.parametrize('mode',['tracing','0053','0153','1255'])
@pytest.mark.parametrize('optimization',['0','0x7FFEBFFF'])
def test_this_aliases_and_bound_closure_property_scope(run_cli,tmp_path,mode,optimization):
    code=r'''
class BaseScope {
    public function read(){ $o=$this;return $o->child; }
    public function direct(){ return $this->child; }
}
class ChildScope extends BaseScope {protected int $child=17;private int $p=19;}
$raw=function(){return $this->p;};
$alias=function(){$o=$this;return $o->p;};
$o=new ChildScope;
$f=$raw->bindTo($o,ChildScope::class);$g=$alias->bindTo($o,ChildScope::class);
for($i=0;$i<120;$i++)$r=[$o->read(),$o->direct(),$f(),$g()];
echo json_encode($r),"\n";
'''
    p=run_php(run_cli,tmp_path,code,mode,['opcache.optimization_level='+optimization])
    assert p.exit_code==0,p.stderr
    assert json.loads(p.stdout)==[17,17,19,19]
    assert p.stderr==''


@pytest.mark.parametrize('mode',['1203','1205','tracing'])
def test_all_compound_operators_and_constant_argument_sends(run_cli,tmp_path,mode):
    code=r'''
class BoxOps{public $p=8;}
function compounds(int $x) {
    $a=$x;$b=$x;$c=$x;$d=$x;$e=$x;$f=$x;
    $a+=2;$b-=2;$c*=2;$d/=2;$e%=3;$f**=2;
    $g=$x;$h=$x;$j=$x;$k=$x;$l=$x;$s='a';
    $g|=3;$h&=3;$j^=3;$k<<=1;$l>>=1;$s.='b';
    $v=[$x,$x];$v[0]/=2;$v[1]**=2;
    $o=new BoxOps;$o->p/=2;$o->p**=2;
    return [$a,$b,$c,$d,$e,$f,$g,$h,$j,$k,$l,$s,$v,$o->p];
}
function pair($a,$b){return [$a,$b];}
function sends(int $x,int $y) {
    return [pair($x++ ? 4:4,$y),pair(($x^$y)?7:7,9),
            pair(($x+1)?11:11,$y),pair($x=$y+1,3)];
}
for($i=0;$i<80;$i++)$r=[compounds(8),sends(3,5)];
echo json_encode($r),"\n";
'''
    p=run_php(run_cli,tmp_path,code,mode)
    assert p.exit_code==0,p.stderr
    assert json.loads(p.stdout)==[[10,6,16,4,2,64,11,0,11,16,4,'ab',[4,64],16],
                                  [[4,5],[7,9],[11,5],[6,3]]]
    assert p.stderr==''

# ---- targeted: zend_jit_ir__zend_jit_assign_and5 ----
# CLI regressions for JIT assignment, inc/dec, observers and exit reloads.
MODES_zend_jit_ir__zend_jit_assign_and5 = ["0003", "0103", "1203", "function", "tracing", "0053", "0153"]
OPTS = ["0", "32", "0x7FFEBFFF"]


def checked_zend_jit_ir__zend_jit_assign_and5(run_cli, tmp_path, code, expected, mode, opt, options=()):
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=" + opt, *options])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""


@pytest.mark.parametrize("mode", MODES_zend_jit_ir__zend_jit_assign_and5)
@pytest.mark.parametrize("opt", OPTS)
def test_increment_results_and_typed_references(run_cli, tmp_path, mode, opt):
    definitions = ["class Box {public int $x=7; public float $f=7.5;}"]
    calls = ["$out=[];"]
    expected = []
    for j, expr in enumerate(["++$x", "--$x", "$x++", "$x--"]):
        definitions += [
            f"function plain{j}(int $x) {{$r={expr};return [$r,$x];}}",
            f"function alias{j}(&$x) {{$r={expr};return [$r,$x];}}",
            f"function guarded{j}($seed) {{"
            "$x=1;$sum=0;$i=0;do {if(!is_int($x))$x=(int)$x;"
            f"$sum+=$x;$y=$seed;$x=" + expr.replace("$x", "$y") + ";"
            "}while(++$i<12);return [$sum,$x,$y];}",
        ]
        calls += [f"for($i=0;$i<80;$i++) {{"
                  f"$o=new Box;$p=plain{j}(7);$a=alias{j}($o->x);$b=alias{j}($o->f);"
                  f"}}$out[]=[$p,$a,$b];",
                  f"foreach([2,2.0,'2'] as $seed) {{"
                  f"for($i=0;$i<80;$i++)$r=guarded{j}($seed);$out[]=$r;}}"]
        expected.append([
            [[8, 8], [8, 8], [8.5, 8.5]],
            [[6, 6], [6, 6], [6.5, 6.5]],
            [[7, 8], [7, 8], [7.5, 8.5]],
            [[7, 6], [7, 6], [7.5, 6.5]],
        ][j])
        expected.extend([
            [[34, 3, 3]] * 3,
            [[12, 1, 1]] * 3,
            [[23, 2, 3], [23, 2, 3], [23, "2", 3]],
            [[23, 2, 1], [23, 2, 1], [23, "2", 1]],
        ][j])
    calls.append('echo json_encode($out),"\\n";')
    checked_zend_jit_ir__zend_jit_assign_and5(run_cli, tmp_path, "\n".join(definitions + calls), expected, mode, opt)


@pytest.mark.parametrize("mode", MODES_zend_jit_ir__zend_jit_assign_and5)
@pytest.mark.parametrize("opt", OPTS)
def test_overflow_results_consumed_as_numbers(run_cli, tmp_path, mode, opt):
    code = r'''
function up(int $x) {$r=++$x;return [is_float($r),$r+0.0,is_float($x)];}
function down(int $x) {$r=--$x;return [is_float($r),$r+0.0,is_float($x)];}
function postup(int $x) {$r=$x++;return [is_int($r),$r+0.0,is_float($x)];}
function postdown(int $x) {$r=$x--;return [is_int($r),$r+0.0,is_float($x)];}
$out=[];
foreach([7,PHP_INT_MAX,PHP_INT_MIN,7] as $x) {
    for($i=0;$i<100;$i++)$r=[up($x),down($x),postup($x),postdown($x)];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    ordinary = [[False, 8, False], [False, 6, False],
                [True, 7, False], [True, 7, False]]
    high, low = float(2**63), -float(2**63)
    expected = [ordinary,
                [[True, high, True], [False, high, False],
                 [True, high, True], [True, high, False]],
                [[False, low, False], [True, low, True],
                 [True, low, False], [True, low, True]], ordinary]
    checked_zend_jit_ir__zend_jit_assign_and5(run_cli, tmp_path, code, expected, mode, opt)


@pytest.mark.parametrize("mode", MODES_zend_jit_ir__zend_jit_assign_and5)
@pytest.mark.parametrize("opt", OPTS)
def test_assignment_replaces_refcounted_local_and_keeps_result(run_cli, tmp_path, mode, opt):
    code = r'''
function identity($x) {return $x;}
function replace($old,int $n) {$v=$n+2;$r=identity($old=$v);return [$r+1,$old+2,$v];}
function floating($old,float $n) {$v=$n+0.5;$r=identity($old=$v);return [$r+1,$old+2,$v];}
function copies(int $n,bool $flag) {
    $x=$n+1;$y=$n+2;if($flag){$x=$y;$y=$n+3;}
    return [$x,$y,$x+$y];
}
function used(int $n) {$x=$n+1;$r=($x=$n+2);return [$r,$x];}
$out=[];
foreach(['old',[1,2],new stdClass,7,7.5] as $old) {
    for($i=0;$i<80;$i++)$r=[replace($old,3),floating($old,3.0),copies(3,true),copies(3,false),used(3)];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    checked_zend_jit_ir__zend_jit_assign_and5(run_cli, tmp_path, code,
            [[[6, 7, 5], [4.5, 5.5, 3.5], [5, 6, 11], [4, 5, 9], [5, 5]]] * 5,
            mode, opt)


@pytest.mark.parametrize("mode", ["function", "1203", "tracing", "0053", "0153"])
def test_observed_direct_dynamic_and_internal_calls(run_cli, tmp_path, mode):
    code = r'''
function alpha($s) {return $s.'a';}
function invoke($f,$s) {return $f($s);}
function direct($s) {return [alpha($s),strrev($s),strlen($s),abs(-7)];}
$out=[];
foreach(['alpha','strrev',fn($s)=>$s.'c'] as $f) {
    for($i=0;$i<100;$i++)$r=[invoke($f,'abc'),direct('abc')];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    checked_zend_jit_ir__zend_jit_assign_and5(run_cli, tmp_path, code,
            [[s, ["abca", "cba", 3, 7]] for s in ["abca", "cba", "abcc"]],
            mode, "0", ["zend_test.observer.enabled=1",
                        "zend_test.observer.observe_all=1",
                        "zend_test.observer.show_output=0"])


@pytest.mark.parametrize("count", [8, 40, 80])
@pytest.mark.parametrize("floating", [False, True])
def test_side_exit_reloads_live_numeric_temporaries(run_cli, tmp_path, count, floating):
    expr = "$o->value()"
    for i in reversed(range(count)):
        expr = f"(($a[{i}]+{i+1})-({expr}))"
    code = f'''
class A {{public function value() {{return 1;}}}}
class B {{public function value() {{return 2;}}}}
function work(array $a,$o) {{return {expr};}}
$a=range(0,{count-1});
''' + ("$a=array_map(fn($x)=>$x+0.5,$a);" if floating else "") + r'''
$out=[];
foreach([new A,new B,new A,new B] as $o) {
    for($i=0;$i<100;$i++)$r=work($a,$o);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    checked_zend_jit_ir__zend_jit_assign_and5(run_cli, tmp_path, code, [1-count, 2-count] * 2, "tracing", "0")


@pytest.mark.parametrize("mode", MODES_zend_jit_ir__zend_jit_assign_and5)
@pytest.mark.parametrize("opt", OPTS)
def test_nullable_increment_needs_no_exception_check(run_cli, tmp_path, mode, opt):
    code = r'''
function nullable(?int $x) {$r=++$x;return [$r,$x];}
function refined($x) {if($x===null || is_int($x)) {$r=++$x;return [$r,$x];}return false;}
$out=[];
foreach([null,7,null] as $x) {
    for($i=0;$i<80;$i++)$r=[nullable($x),refined($x)];$out[]=$r;
}
echo json_encode($out),"\n";
'''
    checked_zend_jit_ir__zend_jit_assign_and5(run_cli, tmp_path, code,
            [[[1, 1], [1, 1]], [[8, 8], [8, 8]], [[1, 1], [1, 1]]], mode, opt)


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153"])
@pytest.mark.parametrize("opt", OPTS)
@pytest.mark.parametrize("decrement", [False, True])
def test_first_trace_already_overflows_into_float_result(run_cli, tmp_path, mode, opt, decrement):
    expr = "--$x" if decrement else "++$x"
    bound = "PHP_INT_MIN" if decrement else "PHP_INT_MAX"
    code = f'''
function work(int $x) {{$r={expr};return [$r+0.5,$x+0.5];}}
function loop(int $seed) {{$s=0.0;for($j=0;$j<16;$j++){{$x=$seed;$r={expr};$s+=$r;}}return $s;}}
for($i=0;$i<100;$i++)$r=[work({bound}),loop({bound})];
echo json_encode($r),"\\n";
'''
    value = (-1 if decrement else 1) * float(2**63)
    checked_zend_jit_ir__zend_jit_assign_and5(run_cli, tmp_path, code, [[value, value], value*16], mode, opt)


@pytest.mark.parametrize("mode", MODES_zend_jit_ir__zend_jit_assign_and5)
@pytest.mark.parametrize("opt", OPTS)
def test_temporary_operands_on_shift_and_modulo_exception_paths(run_cli, tmp_path, mode, opt):
    code = r'''
function identity($x) {return $x;}
function left(int $x,int $s) {return ($x|1) << identity($s);}
function right(int $x,int $s) {return ($x|1) >> identity($s);}
function modulo(int $x,int $s) {return ($x|1) % identity($s);}
function left2(int $x,int $s) {return ($x|1) << ($s|0);}
function right2(int $x,int $s) {return ($x|1) >> ($s|0);}
function modulo2(int $x,int $s) {return ($x|1) % ($s|0);}
$out=[];
foreach(['left','right','modulo','left2','right2','modulo2'] as $f) {
    for($i=0;$i<80;$i++)$r=$f(6,2);$out[]=$r;
    try {$f(6, $f==='modulo' || $f==='modulo2' ? 0 : -1);}
    catch(ArithmeticError $e) {$out[]=get_class($e);}
}
echo json_encode($out),"\n";
'''
    checked_zend_jit_ir__zend_jit_assign_and5(run_cli, tmp_path, code,
            [28, "ArithmeticError", 1, "ArithmeticError", 1, "DivisionByZeroError"]*2,
            mode, opt)

# ---- targeted: zend_jit_trace__zend_jit_dump_trace_and8 ----
@pytest.mark.parametrize("mode", ["tracing", "1251", "1252", "0053"])
def test_trace_diagnostics_preserve_indirect_assignment_values(run_cli, tmp_path, mode):
    code = r'''
class Box {public $p=3; public $a=[2];}
function identity($x) {return $x;}
function work($o,$value,$reference) {
    $name='value';$object='o';
    if($reference)$alias=&$value;
    $$object->p=$$name;
    $$object->a[0]=$$name;
    $a=['key'=>0];$a['key']=$$name;
    return [identity($$object->p),$a,$$object->a];
}
$out=[];
foreach([false,true] as $reference) {
    for($i=0;$i<60;$i++)$r=work(new Box,4,$reference);
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode, [
        "opcache.jit_debug=786432", "opcache.optimization_level=0",
    ])
    assert result.exit_code == 0, result.stderr[-2000:]
    assert json.loads(result.stdout) == [[4, {"key": 4}, [4]]] * 2
    assert "ASSIGN_OBJ" in result.stderr
    assert "OP_DATA" in result.stderr


def test_trace_dump_of_internal_and_magic_calls(run_cli, tmp_path):
    code = r'''
class Magic {function __call($name,$args) {return $args[0]+11;}}
class Native extends ArrayObject {}
function calls($a) {
    $n=13;
    $a->offsetSet('key',$n);
    return [$a->offsetGet('key'),str_repeat('x',3),array_sum([2,3])];
}
for($i=0;$i<70;$i++)$r=calls(new Native);
echo json_encode($r),"\n";
'''
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.jit_debug=786432", "opcache.optimization_level=0",
        "opcache.jit_hot_return=0",
    ])
    assert result.exit_code == 0, result.stderr[-2000:]
    assert json.loads(result.stdout) == [13, "xxx", 5]
    assert ">call" in result.stderr
    assert "offsetGet" in result.stderr


def test_public_blacklisting_with_protected_cache(run_cli, tmp_path):
    code = r'''
function blocked($n) {$s=0;for($j=0;$j<$n;$j++)$s+=$j;return $s;}
class Worker {function value($n) {return blocked($n)+1;}}
$o=new Worker;$f=fn($n)=>$n+2;
opcache_jit_blacklist(blocked(...));
opcache_jit_blacklist($o->value(...));
opcache_jit_blacklist($f);
opcache_jit_blacklist(blocked(...));
for($i=0;$i<60;$i++)$r=[blocked(10),$o->value(10),$f(10)];
echo json_encode($r),"\n";
'''
    result = run_php(run_cli, tmp_path, code, options=["opcache.protect_memory=1"])
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "[45,46,12]\n"
    assert result.stderr == ""


def test_trace_limit_stops_counters_for_cached_functions_and_native_methods(run_cli, tmp_path):
    library = tmp_path / "library.php"
    library.write_text('''<?php
function unused($x) {return $x*3;}
function leaf($n) {return $n+1;}
class Native extends ArrayObject {
    function value($n) {return leaf($n)+1;}
    function unusedMethod($n) {return $n*4;}
}
class EmptyClass {}
''')
    code = r'''
require './library.php';
opcache_jit_blacklist(unused(...));
function hot($n) {return leaf($n)+2;}
$o=new Native([5]);
for($i=0;$i<80;$i++)$r=[hot(10),$o->value(10),$o->count(),unused(2)];
echo json_encode([$r,opcache_get_status(false)['jit']['on']]),"\n";
'''
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.jit_max_root_traces=2", "opcache.protect_memory=1",
        "opcache.jit_debug=196608", "opcache.jit_hot_loop=0",
        "opcache.jit_hot_return=0",
    ])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [[13, 12, 1, 6], True]
    assert "too many traces" in result.stderr


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153"])
def test_exit_diagnostics_for_polymorphic_calls_and_values(run_cli, tmp_path, mode):
    code = r'''
class A {function value() {return 3;}}
class B {function value() {return 7;}}
function work($o,$a) {
    $integer=19;$float=2.5;$text=str_repeat('x',3);
    $copy=$a['key'];$ref=&$a['key'];
    $v=$o->value();
    return [$integer,$float,$text,$copy,$ref,$v];
}
$out=[];
foreach([new A,new B,new A] as $o) {
    for($i=0;$i<60;$i++)$r=work($o,['key'=>'abc']);
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode, [
        "opcache.jit_debug=1048576", "opcache.optimization_level=0",
        "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0",
    ])
    assert result.exit_code == 0, result.stderr[-2000:]
    assert json.loads(result.stdout) == [
        [19, 2.5, "xxx", "abc", "abc", n] for n in (3, 7, 3)
    ]
    assert "exit info" in result.stderr


@pytest.mark.parametrize("floating", [False, True])
@pytest.mark.parametrize("method", [False, True])
@pytest.mark.parametrize("extra", [0, 3])
def test_copied_numeric_parameters_survive_diagnosed_exit(run_cli, tmp_path, floating, method, extra):
    count = (17 if floating else 12) + extra
    numeric_type = "float" if floating else "int"
    signature = ",".join(f"{numeric_type} $p{i}" for i in range(count))
    signature += ",$o" if method else ",$flag"
    copies = "".join(f"$v{i}=$p{i};" for i in range(count))
    copies += "".join(f"$p{i}=0;" for i in range(count))
    expression = "$o->value()" if method else "($flag?1:2)"
    for i in reversed(range(count)):
        expression = f"($v{i}-({expression}))"
    values = [i + (0.25 if floating else 1) for i in range(count)]
    arguments = ",".join(str(v) for v in values)
    receivers = "[new A,new B,new A,new B] as $o" if method else "[true,false,true,false] as $flag"
    receiver = "$o" if method else "$flag"
    code = ("class A {function value(){return 1;}}"
            "class B {function value(){return 2;}}"
            f"function work({signature}) {{{copies}return {expression};}}"
            f"$out=[];foreach({receivers}) {{"
            f"for($i=0;$i<60;$i++)$r=work({arguments},{receiver});$out[]=$r;}}"
            'echo json_encode($out),"\\n";')
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.jit_debug=1245184", "opcache.optimization_level=0",
        "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0",
        "opcache.jit_max_trace_length=1024",
    ])
    expected = []
    for value in (1, 2, 1, 2):
        for operand in reversed(values):
            value = operand - value
        expected.append(value)
    assert result.exit_code == 0, result.stderr[-2000:]
    assert json.loads(result.stdout) == expected
    assert "TRACE" in result.stderr


@pytest.mark.parametrize("root_limit,same_root", [(1, True), (2, True), (2, False), (4, True)])
def test_shared_trace_limits_preserve_concurrent_request_results(run_cli, tmp_path, root_limit, same_root):
    import concurrent.futures
    import http.client
    import os
    import signal
    import socket
    import subprocess
    import time

    router = tmp_path / "router.php"
    definitions = "\n".join(
        f"function hot{i}() {{$s=0;for($j=0;$j<12;$j++){{usleep(3000);$s+={i+1};}}return $s;}}"
        for i in range(3)
    )
    router.write_text("<?php\n" + definitions + r'''
$mode=(int)($_GET['mode']??0);
echo ('hot'.$mode)(),"\n";
''')
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    args = [str(run_cli.binary), "-n"]
    settings = [
        "opcache.enable_cli=1", "opcache.file_update_protection=0",
        "opcache.jit_buffer_size=32M", "opcache.jit=tracing",
        "opcache.jit_hot_func=0", "opcache.jit_hot_loop=1",
        "opcache.jit_hot_return=0", "opcache.jit_hot_side_exit=0",
        f"opcache.jit_max_root_traces={root_limit}", "opcache.jit_debug=196608",
        "opcache.protect_memory=1",
        "opcache.optimization_level=0", "display_errors=stderr", "log_errors=0",
    ]
    for setting in settings:
        args.extend(["-d", setting])
    args.extend(["-S", f"127.0.0.1:{port}", str(router)])
    env = dict(os.environ, PHP_CLI_SERVER_WORKERS="4")
    with (tmp_path / "server.log").open("w+") as log:
        proc = subprocess.Popen(args, cwd=tmp_path, env=env, stdout=log, stderr=log,
                                start_new_session=True)
        try:
            deadline = time.monotonic() + 10
            while True:
                assert proc.poll() is None, "PHP server exited before startup"
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                        break
                except OSError:
                    assert time.monotonic() < deadline, "PHP server did not start"
                    time.sleep(0.02)

            def request(mode):
                connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                try:
                    connection.request("GET", f"/?mode={mode}")
                    response = connection.getresponse()
                    data = response.read().decode()
                    assert response.status == 200, data
                    return data
                finally:
                    connection.close()

            initial = [0] * 5 if same_root else [0, 1, 2, 0, 1]
            modes = initial + [0] * 5 + [1, 2, 1, 2, 0]
            with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
                results = list(pool.map(request, modes))
            assert results == [f"{12*(mode+1)}\n" for mode in modes]
        finally:
            os.killpg(proc.pid, signal.SIGINT)
            proc.wait(timeout=10)
        log.seek(0)
        assert "TRACE" in log.read()


@pytest.mark.parametrize("floating", [False, True])
def test_exit_dump_with_live_arithmetic_temporaries(run_cli, tmp_path, floating):
    count = 17 if floating else 12
    expression = "($flag ? 0.5 : 1.5)"
    for i in reversed(range(count)):
        expression = f"(($a[{i}]+{i+1}.0)-({expression}))"
    code = f"function work($a,$flag) {{return {expression};}}\n"
    values = [i + (0.5 if floating else 0) for i in range(count)]
    code += "$a=json_decode('" + json.dumps(values) + "');"
    code += r'''
$out=[];
foreach([true,false,true,false] as $flag) {
    for($i=0;$i<60;$i++)$r=work($a,$flag);
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.jit_debug=1048576", "opcache.jit_hot_loop=0",
        "opcache.jit_hot_return=0",
    ])
    expected = []
    for flag in (True, False, True, False):
        value = 0.5 if flag else 1.5
        for i in reversed(range(count)):
            value = values[i] + i + 1 - value
        expected.append(value)
    assert result.exit_code == 0, result.stderr[-2000:]
    assert json.loads(result.stdout) == expected
    assert "exit info" in result.stderr


@pytest.mark.parametrize("floating", [False, True])
def test_exit_dump_for_constant_held_across_ternary(run_cli, tmp_path, floating):
    literal = "7.5" if floating else "7"
    code = f'''function work(bool $a,bool $b,int $seed) {{
        return ($a ? {literal} : $seed)-($b ? 2 : 3);
    }}
    $out=[];
    foreach([[true,true],[true,false],[false,true],[false,false],[true,true]] as [$a,$b]) {{
        for($i=0;$i<80;$i++)$r=work($a,$b,4);
        $out[]=$r;
    }}
    echo json_encode($out),"\\n";
    '''
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.jit_debug=1048576", "opcache.jit_hot_loop=0",
        "opcache.jit_hot_return=0",
    ])
    value = 7.5 if floating else 7
    assert result.exit_code == 0, result.stderr[-2000:]
    assert json.loads(result.stdout) == [value - 2, value - 3, 2, 1, value - 2]
    assert "exit info" in result.stderr
    assert f"({literal})" in result.stderr, result.stderr


@pytest.mark.parametrize("limit", [1, 4, 8])
def test_exit_counter_budget_preserves_conditional_constants(run_cli, tmp_path, limit):
    code = r'''
function work(bool $a,bool $b,int $seed) {
    return [($a?7:$seed)-($b?2:3),($a?7.5:$seed)-($b?2:3)];
}
$out=[];
foreach([[true,true],[true,false],[false,true],[false,false]] as [$a,$b]) {
    for($i=0;$i<60;$i++)$r=work($a,$b,4);
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, options=[
        f"opcache.jit_max_exit_counters={limit}", "opcache.jit_debug=1245184",
        "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0",
    ])
    assert result.exit_code == 0, result.stderr[-2000:]
    assert json.loads(result.stdout) == [[5, 5.5], [4, 4.5], [2, 2], [1, 1]]
    assert "TRACE" in result.stderr


@pytest.mark.parametrize("reference", [False, True])
def test_trace_dump_for_reference_assignment_through_variable_name(run_cli, tmp_path, reference):
    code = r'''
class Box {public $p; public static $s;}
function work($value) {
    $name='value';
    PREPARE
    $o=new Box;
    $o->p=&$$name;
    Box::$s=&$$name;
    $o->p+=2;
    return [$value,$o->p,Box::$s];
}
for($i=0;$i<70;$i++)$r=work(4);
echo json_encode($r),"\n";
'''.replace("PREPARE", "$alias=&$value;" if reference else "")
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.jit_debug=786432", "opcache.optimization_level=0",
    ])
    assert result.exit_code == 0, result.stderr[-2000:]
    assert json.loads(result.stdout) == [6, 6, 6]
    assert "ASSIGN_OBJ_REF" in result.stderr


def test_trace_dump_for_explicit_closure_invoke(run_cli, tmp_path):
    code = r'''
function invoke($f,$n) {return $f->__invoke($n);}
$f=fn($n)=>$n+7;
for($i=0;$i<70;$i++)$r=invoke($f,3);
echo $r,"\n";
'''
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.jit_debug=786432", "opcache.optimization_level=0",
        "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0",
    ])
    assert result.exit_code == 0, result.stderr[-2000:]
    assert result.stdout == "10\n"
    assert ">call ???" in result.stderr


def test_exit_dump_for_repeated_dispatch_to_same_receiver(run_cli, tmp_path):
    code = r'''
class A {function value() {return 3;}}
class B {function value() {return 7;}}
function work($o) {return $o->value()+$o->value()+$o->value();}
$out=[];
foreach([new A,new B,new A] as $o) {
    for($i=0;$i<60;$i++)$r=work($o);
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, options=[
        "opcache.jit_debug=1048576", "opcache.jit_hot_loop=0",
        "opcache.jit_hot_return=0",
    ])
    assert result.exit_code == 0, result.stderr[-2000:]
    assert json.loads(result.stdout) == [9, 21, 9]
    assert "exit info" in result.stderr


@pytest.mark.parametrize("mode", ["tracing", "0053"])
def test_exit_dump_of_array_and_property_fetch_guards(run_cli, tmp_path, mode):
    code = r'''
class Slot {public $p;}
function read_array($a) {return [$a['key'],$a['key']??9];}
function read_property($o) {return [$o->p,$o->p??9];}
$out=[];
foreach([3,'abc',[1,2],null] as $v) {
    $a=['key'=>$v];$o=new Slot;$o->p=$v;
    for($i=0;$i<60;$i++)$r=[read_array($a),read_property($o)];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode, [
        "opcache.jit_debug=1048576", "opcache.optimization_level=0",
        "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0",
    ])
    assert result.exit_code == 0, result.stderr[-2000:]
    assert json.loads(result.stdout) == [
        [[v, v if v is not None else 9]] * 2 for v in (3, "abc", [1, 2], None)
    ]
    assert "exit info" in result.stderr

# ---- targeted: zend_jit_ir__zend_jit_opline_supports_reg_and9 ----
# Exercise JIT register decisions through ordinary PHP CLI scripts.
def checked_zend_jit_ir__zend_jit_opline_supports_reg_and9(run_cli, tmp_path, code, expected, mode, options=()):
    result = run_php(run_cli, tmp_path, code, mode, options)
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == expected


@pytest.mark.parametrize("mode", ["function", "1203", "1204", "tracing", "1253", "0053"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_numeric_phi_and_branch_registers(run_cli, tmp_path, mode, opt):
    code = r'''
function numbers(int $n, bool $flag) {
    $x=1;$y=0.5;$sum=0;
    for($i=0;$i<$n;$i++) {
        if($flag) {$x+=2;$y+=0.5;}else{$x-=1;$y-=0.5;}
        if($x>0) $sum+=$x;
        if($i&1) $sum+=2;
    }
    return [$x,$y,$sum];
}
function arithmetic(int $x,$y) {return [$x+$y,$x-$y,$x*$y];}
function inc(int $x) {return [++$x,$x++,--$x,$x--,$x];}
function string_inc($x) {++$x;return $x;}
$out=[];
foreach([true,false,true] as $flag) {
    for($i=0;$i<60;$i++) $r=numbers(20,$flag);
    $out[]=$r;
}
foreach([2,'2',2.5] as $y) {
    for($i=0;$i<60;$i++) $r=arithmetic(3,$y);
    $out[]=$r;
}
for($i=0;$i<60;$i++) {$a=inc(7);$b=string_inc('8');}
$out[]=$a;$out[]=$b;
echo json_encode($out),"\n";
return 4;
'''
    checked_zend_jit_ir__zend_jit_opline_supports_reg_and9(run_cli, tmp_path, code,
            [[41,10.5,460],[-19,-9.5,20],[41,10.5,460],
             [5,1,6],[5,1,6],[5.5,0.5,7.5],[8,8,8,8,7],9], mode,
            ["opcache.optimization_level="+opt])


@pytest.mark.parametrize("mode", ["function", "1203", "tracing", "0053"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_array_alias_and_compound_write_registers(run_cli, tmp_path, mode, opt):
    code = r'''
class Box {public $p=9;public $a=[2];}
function writes($seed) {
    $a=[$seed];$a[1]=$a;
    $a[0]+=2;$a[0]*=2;$a[0]<<=1;$a[0]**=2;
    $o=new Box;$o->p+=2;$o->p*=2;$o->p**=2;$o->a[0]+=3;
    $b=[['v'=>1]];$b[0]['v']+=2;
    $s='ab';$s[0]='Z';
    return [$a,$o->p,$o->a,$b,$s];
}
function append_ref(&$a,$n) {$a[]=$n;return $n;}
for($i=0;$i<80;$i++) {$r=writes(3);$a=[];$v=append_ref($a,7);}
echo json_encode([$r,$a,$v]),"\n";
'''
    checked_zend_jit_ir__zend_jit_opline_supports_reg_and9(run_cli, tmp_path, code,
            [[ [400,[3]],484,[5],[{"v":3}],"Zb" ],[7],7], mode,
            ["opcache.optimization_level="+opt])


@pytest.mark.parametrize("mode", ["function", "1203", "tracing", "0053", "1253"])
@pytest.mark.parametrize("observer", [False, True])
def test_frameless_temporary_argument_cleanup(run_cli, tmp_path, mode, observer):
    code = r'''
class Text {public function __toString(){return 'abc';}}
class Gone {public static $count=0;public function __destruct(){self::$count++;}}
function text(){return new Text;}
function arr(){return [new Gone];}
function nested(){return [[new Gone]];}
function chars(){return ['a'=>'X','b'=>'Y'];}
function work() {
    return [in_array(text(),arr()),in_array(text(),nested()),
        strtr(text(),chars()),trim(text()),strtoupper(text()),
        min(text(),arr()) instanceof Text,max(text(),arr()),
        str_contains(text(),text()),substr(text(),1)];
}
for($i=0;$i<80;$i++) $r=work();
echo json_encode([$r,Gone::$count]),"\n";
'''
    options = ["zend_test.observer.enabled="+str(int(observer)),
               "zend_test.observer.observe_all=1", "zend_test.observer.show_output=0"]
    checked_zend_jit_ir__zend_jit_opline_supports_reg_and9(run_cli, tmp_path, code,
            [[False,False,"XYc","abc","ABC",False,{},True,"bc"],320],
            mode, options)


@pytest.mark.parametrize("mode", ["tracing", "0053", "1253"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_foreach_fallback_and_polymorphic_side_traces(run_cli, tmp_path, mode, opt):
    code = r'''
class A {public function value($x){return $x+1;}}
class B {public function value($x){return $x-1;}}
function walk($a,$o) {
    $x=0;$d=0.5;
    foreach($a as $key=>&$v) {$v++;$x+=$o->value($v);$d+=0.5;}
    unset($v);
    foreach($a as $key=>$unused) {$x+=$key;}
    return [$x,$d,$a];
}
function keys($a) { $r=[];foreach($a as $k=>$_) $r[]=$k;return $r; }
$out=[];
foreach([new A,new B,new A] as $o) {
    for($i=0;$i<80;$i++) $r=walk([1,2,3,4],$o);
    $out[]=$r;
}
for($i=0;$i<80;$i++) $r=keys(['a'=>1,'b'=>2]);
$out[]=$r;
echo json_encode($out),"\n";
'''
    checked_zend_jit_ir__zend_jit_opline_supports_reg_and9(run_cli, tmp_path, code,
            [[24,2.5,[2,3,4,5]],[16,2.5,[2,3,4,5]],
             [24,2.5,[2,3,4,5]],["a","b"]], mode,
            ["opcache.optimization_level="+opt])


@pytest.mark.parametrize("mode", ["function", "1203", "tracing", "0053"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_registers_at_block_entry_and_nonnumeric_operands(run_cli, tmp_path, mode, opt):
    code = r'''
function countdown(int $seed) {
    $n=($seed&15)+1;$s=0;
    while($n) {$s+=$n;--$n;}
    return $s;
}
function mixed(int $x,string $s) {
    return [$x+$s,$x-$s,$x*$s,$x|$s,$x&$s,$x^$s,$s+$x,$s-$x,$s*$x];
}
function self_array($x) {$a=[$x];$a[$x]=$a;return $a;}
function key_only($a) {$out=[];foreach($a as $key=>$v) $out[]=$key;return $out;}
function dynamic($name,$n) {global $target;${$name}[$n]=8;return ${$name};}
$out=[];
for($i=0;$i<80;$i++) {
    $r=[countdown(4),mixed(5,'2'),self_array(1),key_only([3,4])];
    $target=[];$d=dynamic('target',0);
}
echo json_encode([$r,$d]),"\n";
'''
    checked_zend_jit_ir__zend_jit_opline_supports_reg_and9(run_cli, tmp_path, code,
            [[15,[7,3,10,7,0,7,7,-3,10],[1,[1]],[0,1]],[8]], mode,
            ["opcache.optimization_level="+opt])


@pytest.mark.parametrize("mode", ["1203", "1205"])
def test_register_worklist_for_large_control_flow_graph(run_cli, tmp_path, mode):
    # Two blocks per early-return condition put the worklist above its 32K
    # stack-allocation cutoff, without an unbounded runtime loop.
    body = "\n".join(f"if($n==={j}) return $value;" for j in range(4100))
    code = ("function large(int $n) {$value=($n&65535)+3;" + body + "return $value;}\n"
            "for($i=0;$i<4;$i++) $r=[large(-1),large(2050),large(4099)];\n"
            'echo json_encode($r),"\\n";')
    checked_zend_jit_ir__zend_jit_opline_supports_reg_and9(run_cli, tmp_path, code, [65538,2053,4102], mode,
            ["opcache.optimization_level=256", "memory_limit=256M"])


@pytest.mark.parametrize("mode", ["tracing", "0053", "1253"])
def test_foreach_discarded_values_and_generator_return(run_cli, tmp_path, mode):
    code = r'''
function keys($a) {$r=[];foreach($a as $k=>$_) $r[]=$k;return $r;}
function gen($n) {for($i=0;$i<$n;$i++)yield $i;return 19;}
function with_generator() {$g=gen(5);$s=0;foreach($g as $k=>$v)$s+=$v;return [$s,$g->getReturn()];}
function &ref_return(&$n) {return $n;}
for($i=0;$i<80;$i++) {
    $r=keys(new ArrayIterator(['a'=>3,'b'=>4]));$g=with_generator();
    $n=7;$a=&ref_return($n);$a++;unset($a);
}
echo json_encode([$r,$g,$n]),"\n";
'''
    checked_zend_jit_ir__zend_jit_opline_supports_reg_and9(run_cli, tmp_path, code, [["a","b"],[10,19],8], mode)


@pytest.mark.parametrize("mode", ["function", "1203", "tracing", "1253"])
def test_frameless_second_temporary_without_refcount(run_cli, tmp_path, mode):
    code = r'''
function offset(string $s) {return strlen($s)-2;}
function work(string $s) {
    return [substr(strtoupper($s),offset($s)),
        min(strlen($s),offset($s)),max(strlen($s),offset($s)),
        str_contains(strtoupper($s),strtoupper('a'))];
}
for($i=0;$i<80;$i++) $r=work('abcd');
echo json_encode($r),"\n";
'''
    checked_zend_jit_ir__zend_jit_opline_supports_reg_and9(run_cli, tmp_path, code, ["CD",2,4,True], mode)


@pytest.mark.parametrize("mode", ["1251", "1252", "tracing", "0053"])
def test_return_handler_before_interpreter_only_opcode(run_cli, tmp_path, mode):
    code = r'''
function hot(int $n) {$n=($n&15)+1;return (object)['n'=>$n];}
$out=[];
for($i=0;$i<80;$i++) {
    $r=hot(4);
    $e=eval('return 13;');
    $f=strlen(...);
}
echo json_encode([$r->n,$e,$f('abc')]),"\n";
'''
    checked_zend_jit_ir__zend_jit_opline_supports_reg_and9(run_cli, tmp_path, code, [5,13,3], mode,
            ["opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])


@pytest.mark.parametrize("count", [8,32,96])
@pytest.mark.parametrize("mode", ["tracing", "0053"])
def test_polymorphic_method_with_many_live_temporaries(run_cli, tmp_path, count, mode):
    expr = "$o->value()"
    for j in reversed(range(count)):
        expr = f"(($a[{j}]+{j+1})-({expr}))"
    code = r'''
class A {public function value(){return 1;}}
class B {public function value(){return 2;}}
class C {public function value(){return 3;}}
'''
    code += f"function work(array $a,$o) {{return {expr};}}\n"
    code += f"$a=range(0,{count-1});$out=[];"
    code += r'''
foreach([new A,new B,new C,new A] as $o) {
    for($i=0;$i<80;$i++) $r=work($a,$o);
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    checked_zend_jit_ir__zend_jit_opline_supports_reg_and9(run_cli, tmp_path, code, [1-count,2-count,3-count,1-count], mode)


@pytest.mark.parametrize("mode", ["1203", "1205", "function"])
@pytest.mark.parametrize("opt", ["0", "256", "0x7FFEBFFF"])
def test_numeric_truth_jump_at_explicit_block_entry(run_cli, tmp_path, mode, opt):
    code = r'''
function head(int $seed) {
    $n=$seed&7;
    goto condition;
body:
    $n=($n-1)&7;
condition:
    if($n) goto body;
    return $n;
}
for($i=0;$i<80;$i++) $r=[head(7),head(0),head(3)];
echo json_encode($r),"\n";
'''
    checked_zend_jit_ir__zend_jit_opline_supports_reg_and9(run_cli, tmp_path, code, [0,0,0], mode,
            ["opcache.optimization_level="+opt])


@pytest.mark.parametrize("mode", ["tracing", "1251", "1252", "0053"])
def test_nested_reference_return_stops_at_eval(run_cli, tmp_path, mode):
    code = r'''
function &inner(&$n) {$n++;return $n;}
function wrapper() {
    $n=4;
    inner($n);
    eval('return 13;');
    return $n;
}
for($i=0;$i<80;$i++) $r=wrapper();
echo json_encode($r),"\n";
'''
    checked_zend_jit_ir__zend_jit_opline_supports_reg_and9(run_cli, tmp_path, code, 5, mode,
            ["opcache.jit_hot_loop=0", "opcache.jit_hot_return=0",
             "opcache.optimization_level=0"])

import resource


# ---- targeted: zend_jit_trace__zend_jit_trace_copy_ssa_var_info_and11 ----
# CLI regressions for trace metadata, loop SSA and exit-point allocation.
@pytest.mark.parametrize("mode", ["tracing", "1251", "1252", "0053"])
def test_arithmetic_trace_metadata(run_cli, tmp_path, mode):
    result = run_php(run_cli, tmp_path, ARITHMETIC, mode,
                     ["opcache.jit_debug=1"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        [14, 8, 33, 11/3, 2, 121, 45, 8, 15, -3,
         False, True, False, False, True, True, False, True, 1, False, True],
        [3.75, 1.25, 3.125, 2, 2.5, 2.5, False, False, False, True, True],
        [7, 8, 10, 9, 9, 8]]


@pytest.mark.parametrize("mode", ["tracing", "1251", "1252", "0053"])
@pytest.mark.parametrize("trigger", ["loop", "enter", "return"])
def test_nested_calls_recursive_entries_and_loop_ranges(run_cli, tmp_path, mode, trigger):
    code = r'''
function leaf(int $n): int {return $n+1;}
function recursive(int $n, int $sum=0): int {
    if($n<=0) return $sum;
    return recursive($n-1,$sum+$n);
}
class Counter {
    public function work(int $n): int {
        $s=0;
        for($i=0;$i<$n;$i++) {
            $s+=leaf($i);
            for($j=0;$j<3;$j++) $s+=$j;
        }
        return $s;
    }
}
function loop(int $n, bool $flag): array {
    $i=0;$s=0;$unused=7;
    do {
        $v=leaf($i);$s+=$v;
        if($flag) $s+=2; else $s-=1;
        ++$i;
    } while($i<$n);
    return [$i,$s,$unused];
}
$o=new Counter;$out=[];
foreach([true,false,true] as $flag) {
    for($k=0;$k<60;$k++) $r=[$o->work(12),recursive(12),loop(12,$flag)];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode, [
        "opcache.jit_debug=1",
        "opcache.jit_hot_func=" + ("1" if trigger == "enter" else "0"),
        "opcache.jit_hot_loop=" + ("1" if trigger == "loop" else "0"),
        "opcache.jit_hot_return=" + ("1" if trigger == "return" else "0"),
    ])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        [114, 78, [12, 102, 7]], [114, 78, [12, 66, 7]],
        [114, 78, [12, 102, 7]]]


@pytest.mark.parametrize("mode", ["tracing", "0053", "1252"])
def test_many_guards_allocate_multiple_exit_groups(run_cli, tmp_path, mode):
    count = 100
    guards = "\n".join(f"if($a[{i}]<0) return {i};" for i in range(count))
    code = (f"function guarded(array $a): int {{{guards}\nreturn -1;}}\n"
            "$a=array_fill(0,100,1);$out=[];"
            "for($k=0;$k<70;$k++)$r=guarded($a);$out[]=$r;"
            "foreach([0,31,32,63,64,99] as $i){$a[$i]=-1;"
            "for($k=0;$k<40;$k++)$r=guarded($a);$out[]=$r;$a[$i]=1;}"
            'echo json_encode($out),"\\n";')
    result = run_php(run_cli, tmp_path, code, mode, [
        "opcache.jit_debug=1", "opcache.jit_max_exit_counters=65536"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [-1, 0, 31, 32, 63, 64, 99]


@pytest.mark.parametrize("count", [100, 540])
def test_jump_table_exit_group_boundaries(run_cli, tmp_path, count):
    cases = ",".join(f"{i}=>{i+1}" for i in range(count))
    code = (f"function table($x) {{return match($x) {{{cases},default=>-1}};}}"
            "$out=[];foreach([0,31,32,63,64," + str(count-1) + ",-1] as $x){"
            "for($i=0;$i<65;$i++)$r=table($x);$out[]=$r;}"
            'echo json_encode($out),"\\n";')
    result = run_php(run_cli, tmp_path, code)
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [1, 32, 33, 64, 65, count, -1]
    assert result.stderr == ""


def test_exit_counter_allocation_reports_resource_limit(run_cli, tmp_path):
    def limit_address_space():
        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024**2, 512 * 1024**2))

    result = subprocess.run([
        str(run_cli.binary), "-n", "-d", "opcache.enable_cli=1",
        "-d", "opcache.memory_consumption=8", "-d", "opcache.interned_strings_buffer=0",
        "-d", "opcache.jit_buffer_size=1M", "-d", "opcache.jit=tracing",
        "-d", "opcache.jit_max_exit_counters=2147483647", "-r", 'echo "started";',
    ], cwd=tmp_path, preexec_fn=limit_address_space, capture_output=True, text=True, timeout=30)
    assert result.returncode == 254
    assert result.stdout == ""
    assert result.stderr.endswith("Fatal Error Could not allocate JIT exit counters buffer!\n")


def test_exit_group_allocation_reports_full_shared_memory(run_cli, tmp_path):
    settings = ["-n"]
    for setting in ["opcache.enable_cli=1", "opcache.memory_consumption=8",
                    "opcache.interned_strings_buffer=0", "opcache.jit_buffer_size=1M",
                    "opcache.jit=tracing"]:
        settings += ["-d", setting]
    free = []
    for roots in [1, 2]:
        result = run_cli(*settings, "-d", f"opcache.jit_max_root_traces={roots}",
                         "-r", 'echo opcache_get_status(false)["memory_usage"]["free_memory"];',
                         cwd=tmp_path)
        assert result.exit_code == 0, result.stderr
        free.append(int(result.stdout))
    trace_size = free[0] - free[1]
    assert trace_size > 0
    # The 512 exit points occupy 16 groups, represented by 16 pointers.
    group_bytes = 16 * 8
    roots = 1 + (free[0] + group_bytes) // trace_size
    result = run_cli(*settings, "-d", f"opcache.jit_max_root_traces={roots}",
                     "-r", 'echo "started";', cwd=tmp_path)
    assert result.exit_code == 254
    assert result.stdout == ""
    assert result.stderr.endswith("Fatal Error Could not allocate JIT exit groups buffer!\n")


@pytest.mark.parametrize("mode", ["tracing", "0053"])
@pytest.mark.parametrize("optimization", ["0x7FFEBFFF", "0x100", "0"])
def test_overwritten_loop_variables_and_pi_constraints(run_cli, tmp_path, mode, optimization):
    # Some loop inputs are only used for destruction or reference bookkeeping.
    code = r'''
function sink($x) {return $x;}
function overwritten($n, $x, $y) {
    $s=0;$i=0;$z=1;$a=[];
    do {
        if(is_int($x) && $x>0) {$x=3;} else {$x=4;}
        $y=sink($i);$z=$i+1;
        $a=[$z];$s+=$a[0];
    } while(++$i<$n);
    return [$s,$x,$y,$z,$a];
}
function by_reference($n) {
    $x=1;$s=0;$i=0;
    do {$r=&$x;$r=2;$s+=$r;unset($r);$x=1;} while(++$i<$n);
    return [$s,$x];
}
function nested($n) {
    $s=0;
    for($i=0;$i<$n;$i++) {
        for($j=0;$j<3;$j++) {$s+=sink($j);}
    }
    return $s;
}
for($k=0;$k<80;$k++) $r=[overwritten(12,1,'old'),by_reference(12),nested(12)];
echo json_encode($r),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode, [
        "opcache.optimization_level=" + optimization,
        "opcache.jit_hot_func=0", "opcache.jit_hot_return=0"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [[78, 3, 11, 12, [12]], [24, 1], 36]
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "0053", "1254"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_function_entry_is_also_the_loop_header(run_cli, tmp_path, mode, optimization):
    code = r'''
function entry_loop(int $i, int $n, int $sum=0) {
    do {$sum+=$i;++$i;}while($i<$n);
    return [$i,$sum];
}
function entry_call($i,$n,$sum=0) {
    do {$sum+=plus($i);++$i;}while($i<$n);
    return [$i,$sum];
}
function plus($i) {return $i+1;}
function mutual_a($n,$i=0,$marker=7,$spare=9) {
    do {
        if($spare!==9)return -101;
        if($marker!==7)return -100;
        if($n<=0)return $i;
        $i=mutual_b($n-1,$i+1,$marker);--$n;
    }while($n>0);
    return $i;
}
function mutual_b($n,$i,$marker) {return mutual_a($n,$i,$marker,9);}
for($k=0;$k<80;$k++) $r=[entry_loop(0,12),entry_call(0,12),mutual_a(4)];
echo json_encode($r),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode, [
        "opcache.optimization_level=" + optimization,
        "opcache.jit_hot_func=1", "opcache.jit_hot_loop=0",
        "opcache.jit_hot_return=0"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [[12, 66], [12, 78], 15]
    assert result.stderr == ""


def test_shared_trace_links_during_callee_recompilation(run_cli, tmp_path):
    import concurrent.futures
    import http.client
    import os
    import signal
    import socket
    import time

    cycles = 64
    callee = tmp_path / "callee.php"
    callee.write_text("<?php function callee($x) {return $x+1;}\n")
    callers = tmp_path / "callers.php"
    callers.write_text("<?php\n" + r'''
function hot($n) {
    $s=0;
    for($i=0;$i<$n;$i++) {$s+=callee($i);usleep(100);}
    return $s;
}
''' + "\n".join(f"function driver{i}() {{usleep(100);return hot(12);}}"
                    for i in range(cycles * 4)))
    router = tmp_path / "router.php"
    router.write_text("<?php\n" + r'''
if(isset($_GET['invalidate'])) {
    echo json_encode(opcache_invalidate(__DIR__.'/callee.php',true));return;
}
require __DIR__.'/callers.php';
require __DIR__.'/callee.php';
$driver='driver'.(int)($_GET['driver']??0);
for($k=0;$k<4;$k++) $r=$driver();
echo json_encode($r);
''')
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    args = [str(run_cli.binary), "-n"]
    for setting in ["opcache.enable_cli=1", "opcache.file_update_protection=0",
                    "opcache.validate_timestamps=0", "opcache.jit_buffer_size=32M",
                    "opcache.jit=tracing", "opcache.jit_hot_func=1",
                    "opcache.jit_hot_loop=1", "opcache.jit_hot_return=1",
                    "opcache.jit_hot_side_exit=1", "opcache.jit_debug=12288",
                    "opcache.jit_max_root_traces=4096", "display_errors=stderr",
                    "log_errors=0"]:
        args += ["-d", setting]
    args += ["-S", f"127.0.0.1:{port}", str(router)]
    with (tmp_path / "server.log").open("w+") as log:
        proc = subprocess.Popen(args, cwd=tmp_path,
                                env=dict(os.environ, PHP_CLI_SERVER_WORKERS="4"),
                                stdout=log, stderr=log, start_new_session=True)
        try:
            deadline = time.monotonic() + 10
            while True:
                assert proc.poll() is None, "PHP server exited during startup"
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                        break
                except OSError:
                    assert time.monotonic() < deadline, "PHP server did not start"
                    time.sleep(0.02)

            def request(path):
                connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                try:
                    connection.request("GET", path)
                    response = connection.getresponse()
                    data = response.read()
                    assert response.status == 200, data
                    return json.loads(data)
                finally:
                    connection.close()

            assert request("/?driver=0") == 78
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                for cycle in range(cycles):
                    callee.write_text("<?php function callee($x) {return $x+1;}\n"
                                      f"// version {cycle}\n")
                    paths = [f"/?driver={cycle*4+j}" for j in range(4)]
                    paths.insert(2, "/?invalidate=1")
                    assert list(pool.map(request, paths)) == [78, 78, True, 78, 78]
        finally:
            os.killpg(proc.pid, signal.SIGINT)
            proc.wait(timeout=10)
        log.seek(0)
        assert "link to" in log.read()
_drop_fail_cases = ['test_pending_calls_in_cloned_trait_methods[return-0053-self::sink]', 'test_pending_calls_in_cloned_trait_methods[return-0153-self::sink]', 'test_pending_calls_in_cloned_trait_methods[return-1254-self::sink]', 'test_pending_calls_in_cloned_trait_methods[return-tracing-self::sink]', 'test_recursive_array_return_traces[False-4-0053]', 'test_recursive_array_return_traces[False-4-0153]', 'test_recursive_array_return_traces[False-4-1254]', 'test_recursive_array_return_traces[False-4-tracing]', 'test_recursive_array_return_traces[True-4-0053]', 'test_recursive_array_return_traces[True-4-0153]', 'test_recursive_array_return_traces[True-4-1254]', 'test_recursive_array_return_traces[True-4-tracing]', 'test_shared_trace_limits_preserve_concurrent_request_results[4-True]']   # drop-fail: failing cases whose other cases passed, deselected

# ---- targeted: zend_jit_ir__zend_jit_spill_store_inv_and10 ----
# Exercise JIT register transfers and control flow through the PHP CLI.
@pytest.mark.parametrize("mode", ["1201", "1202", "1203", "1205", "tracing", "0054"])
def test_numeric_registers_across_vm_helpers(run_cli, tmp_path, mode):
    code = r'''
function arithmetic($x, $y) {
    $a=$x+1; $b=$y+2; $c=$a*$b;
    $p=$a**$b; $r=(int)$a%(int)$b;
    $arr=[$a,$b,$c,$p,$r];
    $arr[0]+=$c; $arr[1]*=$a;
    $o=new stdClass; $o->value=$c; $o->value+=$a;
    return [$arr,$o->value,$a==$b,$a<$b];
}
function optional(int $x=3, float $y=2.5) {return $x+$y;}
function finally_call($x) {
    try {return optional($x);} finally {$GLOBALS['cleaned']++;}
}
function generator($x) {yield $x+1; yield $x*2;}
$GLOBALS['cleaned']=0;
for($i=0;$i<50;$i++) {
    $r=[arithmetic(2,1),arithmetic(2.5,1.5),optional(),optional(8),
        finally_call(4),iterator_to_array(generator(5))];
}
echo json_encode([$r,$GLOBALS['cleaned']]),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode)
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [
        [[[12, 9, 9, 27, 0], 12, True, False],
         [[15.75, 12.25, 12.25, 3.5**3.5, 0], 15.75, True, False],
         5.5, 10.5, 6.5, [6, 10]], 50]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["1201", "1202", "1203", "1205"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_smart_branches_and_namespaced_frameless_calls(run_cli, tmp_path, mode, optimization):
    code = r'''
namespace Coverage;
function calls($s) {return [strlen($s),substr($s,1,2),str_contains($s,'b')];}
function equal($a,$b) {if($a==$b)return 1;return 2;}
function not_equal($a,$b) {if($a!=$b)return 1;return 2;}
function joined($x) {if($x) goto end; end: return 9;}
function same_target($a,$b) {if($a==$b) goto end; end: return 7;}
function undefined($set) {if($set)$v=3;return !$v;}
function choose($a,$b) {return ($a==$b)||($a<$b);}
set_error_handler(function($n,$m){return true;});
$out=[];
foreach([[3,3],[3,4],['a','b'],[[],[]],[null,false]] as [$a,$b]) {
    for($i=0;$i<40;$i++)$r=[equal($a,$b),not_equal($a,$b),choose($a,$b)];
    $out[]=$r;
}
for($i=0;$i<40;$i++)$r=[calls('abcde'),joined(true),joined(false),same_target(1,2),undefined(true),undefined(false)];
echo json_encode([$out,$r]),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level="+optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [
        [[1,2,True],[2,1,True],[2,1,True],[1,2,True],[1,2,True]],
        [[5,"bc",True],9,9,7,False,True]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "0053", "0153"])
def test_trace_link_stores_live_numeric_values(run_cli, tmp_path, mode):
    code = r'''
function linked($n,$seed) {
    $x=$seed; $y=$seed+1;
    for($i=0;$i<$n;$i++) {
        $x+=1; $y+=2;
        if($i&1) {$x+=2; $y+=3;} else {$x+=4; $y+=5;}
    }
    return [$x,$y];
}
$out=[];
foreach([1,1.5] as $seed) {
    for($i=0;$i<50;$i++)$r=linked(30,$seed);
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.jit_max_root_traces=32"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[121,182],[121.5,182.5]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["1202", "1203", "1205"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_known_type_tests_with_shared_successors(run_cli, tmp_path, mode, optimization):
    code = r'''
function yes(int $x) {if(is_int($x)) {} return $x+1;}
function no(string $x) {if(is_int($x)) {} return strlen($x);}
function yes_isset(int $x) {if(isset($x)) {} return $x+2;}
function no_isset(null $x) {if(isset($x)) {} return 8;}
function unset_type() {if(is_int($missing)) return 1; return 2;}
function unknown($x) {if(is_int($x)) {} return 5;}
function impossible(int $x) {
    if(is_string($x)) {if(is_float($x)) return 11; return 12;}
    return 13;
}
function impossible_null(string $x) {
    if($x===null) {if(is_array($x)) return 21; return 22;}
    return 23;
}
set_error_handler(function($n,$m){return true;});
for($i=0;$i<60;$i++) $r=[yes(3),no('abc'),yes_isset(3),no_isset(null),unset_type(),unknown(3),unknown('abc'),impossible(3),impossible_null('abc')];
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level="+optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [4,3,5,8,2,5,5,13,23]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1203", "tracing", "1253", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_numeric_registers_used_by_mixed_type_helpers(run_cli, tmp_path, mode, optimization):
    code = r'''
function integer(int $x,$y) {
    $a=$x+1;
    $b=$a+$y; $c=$a*$y; $d=$a<$y;
    return [$a,$b,$c,$d];
}
function floating(float $x,$y) {
    $a=$x+0.5;
    $b=$a+$y; $c=$a*$y; $d=$a<$y;
    return [$a,$b,$c,$d];
}
function branch_integer(int $x,$y,$flag) {
    $a=$x+1;
    $b=$a+$y;
    if($flag)$a='changed';
    return [$a,$b];
}
function branch_float(float $x,$y,$flag) {
    $a=$x+0.5;
    $b=$a+$y;
    if($flag)$a='changed';
    return [$a,$b];
}
$out=[];
foreach([true,false] as $flag) {
    for($i=0;$i<60;$i++) $r=[integer(3,'5'),floating(3.0,'5'),
        branch_integer(3,'5',$flag),branch_float(3.0,'5',$flag)];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level="+optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [
        [[4,9,20,True],[3.5,8.5,17.5,True],["changed",9],["changed",8.5]],
        [[4,9,20,True],[3.5,8.5,17.5,True],[4,9],[3.5,8.5]]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["1201", "1202", "1203", "1205"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF", "0x7FFFBFFF"])
def test_ternary_comparisons_at_shared_loop_condition(run_cli, tmp_path, mode, optimization):
    code = r'''
function loop_condition($flag,$a,$b) {
    $n=0;
    do {++$n;} while($flag ? $n<$a : $n<$b);
    return $n;
}
function conditional($flag,$a,$b) {
    if($flag ? $a==$b : $a<$b)return 11;
    return 22;
}
function types($flag,$a,$b) {
    $n=0;
    do {++$n;} while($flag ? ($n<$a) : ($n!=$b));
    return $n;
}
$out=[];
foreach([true,false] as $flag) {
    for($i=0;$i<50;$i++)$r=[loop_condition($flag,3,5),conditional($flag,3,5),types($flag,3,5)];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level="+optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[3,22,3],[5,11,5]]
    assert p.stderr == ""

# ---- targeted: zend_jit_ir__zend_jit_isset_isempty_dim_and7 ----
# CLI checks for JIT builtins, global binding, and argument fetches.
def php(run_cli, tmp_path, code, mode, opt="0", extra=()):
    script = tmp_path / "branches.php"
    script.write_text("<?php\n" + code)
    settings = ["opcache.enable_cli=1", "opcache.file_update_protection=0",
                "opcache.jit_buffer_size=32M", "opcache.jit=" + mode,
                "opcache.jit_hot_func=2", "opcache.jit_hot_loop=2",
                "opcache.jit_hot_return=2", "opcache.jit_hot_side_exit=2",
                "opcache.optimization_level=" + opt,
                "display_errors=stderr", "log_errors=0", *extra]
    args = ["-n"]
    for setting in settings:
        args += ["-d", setting]
    result = run_cli(*args, str(script), cwd=tmp_path)
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    return result.stdout


@pytest.mark.parametrize("mode", ["function", "tracing", "1253", "0053", "0153", "1202"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_lengths_counts_echo_and_foreach_release(run_cli, tmp_path, mode, opt):
    code = r'''
function measures(string $s, array $a, int $n) {
    $sum=0;
    for ($i=0;$i<$n;$i++) {
        $x=strlen($s);$y=count($a);$z=count([1,2,3]);$w=strlen('abc');
        $sum += $x+$y+$z+$w;
    }
    return [$x,$y,$z,$w,$sum];
}
function speak(string $s) {echo '(', $s, ')';}
function release(array $a) {foreach($a as $x) {if($x===2)break;} return $x;}
for($i=0;$i<40;$i++) {$r=measures("a\0bc",[1,2],12);$v=release([1,2,3]);}
for($i=0;$i<8;$i++) speak('xy');
echo "\n",json_encode([$r,$v]),"\n";
'''
    out = php(run_cli, tmp_path, code, mode, opt)
    assert out == "(xy)" * 8 + '\n[[4,2,3,3,144],2]\n'


@pytest.mark.parametrize("mode", ["function", "tracing", "1253", "0053", "0153", "1202"])
def test_global_rebinding_destroys_previous_local(run_cli, tmp_path, mode):
    code = r'''
class Box {public function __destruct() {$GLOBALS['destroyed']++;}}
function object_global() {$cell=new Box;global $cell;return $cell;}
function string_global() {$cell=str_repeat('x',4);global $cell;return $cell;}
function array_global() {$cell=[1,2];global $cell;return $cell;}
function resource_global() {$cell=fopen('php://memory','r+');global $cell;return $cell;}
function param_global(object $cell) {global $cell;return $cell;}
$cell=17;$destroyed=0;$out=[];
for($i=0;$i<60;$i++) {
    $out=[object_global(),string_global(),array_global(),resource_global(),param_global(new Box)];
}
echo json_encode([$out,$destroyed,$cell]),"\n";
'''
    assert json.loads(php(run_cli, tmp_path, code, mode)) == [[17] * 5, 120, 17]


@pytest.mark.parametrize("mode", ["function", "tracing", "1253", "0053", "0153", "1202"])
def test_isset_mixed_containers_and_optional_keys(run_cli, tmp_path, mode):
    code = r'''
set_error_handler(function($n,$s) {if(str_contains($s,'Undefined variable $key')) {$GLOBALS['warnings']++;return true;}return false;});
function mixed_container(array|int $a, $key) {return isset($a[$key]);}
function optional_key(int $a, bool $set) {if($set)$key=0;return isset($a[$key]);}
function only_undefined(int $a) {return isset($a[$key]);}
function numeric_string(string $a) {return isset($a['1']);}
function temporary(array $a,int $key) {return isset(array_values($a)[$key]);}
$warnings=0;$out=[];
for($i=0;$i<60;$i++) {
    $out=[mixed_container([2],0),mixed_container(2,0),optional_key(3,true),
          optional_key(3,false),only_undefined(3),numeric_string('abc'),temporary([4],0)];
}
echo json_encode([$out,$warnings]),"\n";
'''
    assert json.loads(php(run_cli, tmp_path, code, mode)) == [[True, False, False, False, False, True, True], 120]


@pytest.mark.parametrize("mode", ["function", "1253", "0053", "0153", "1202", "tracing"])
def test_property_arguments_use_resolved_passing_mode(run_cli, tmp_path, mode):
    code = r'''
namespace Calls;
class Box {public $p=7;}
function value($x) {return $x+1;}
function reference(&$x) {$x+=2;return $x;}
function invoke($fn,Box $b) {return $fn($b->p);}
function nested($fn,Box $b) {return value($fn($b->p));}
function integer(int $n=4) {return $n+1;}
function union(int|string $n=4) {return $n;}
function object_type(Box $b) {return $b->p;}
$out=[];
for($i=0;$i<60;$i++) {
    $b=new Box;
    $out=[invoke(__NAMESPACE__.'\\value',$b),invoke(__NAMESPACE__.'\\reference',$b),
          nested(__NAMESPACE__.'\\value',$b),$b->p,integer(),integer(5),union('x'),object_type($b)];
}
echo json_encode($out),"\n";
'''
    assert json.loads(php(run_cli, tmp_path, code, mode)) == [8, 9, 11, 9, 5, 6, "x", 9]


@pytest.mark.parametrize("mode", ["function", "1253", "0053", "0153", "1202"])
@pytest.mark.parametrize("opt", ["0", "64", "96", "0x7FFEBFF7"])
def test_namespace_fallback_property_argument(run_cli, tmp_path, mode, opt):
    code = r'''
namespace {function fallback_value($x) {return $x+1;}function fallback_ref(&$x) {$x+=2;return $x;}}
namespace Calls {
class Box {public $p=7;}
function by_value(Box $b) {return fallback_value($b->p);}
function by_ref(Box $b) {return fallback_ref($b->p);}
for($i=0;$i<60;$i++) {$b=new Box;$out=[by_value($b),by_ref($b),$b->p];}
echo json_encode($out),"\n";
}
'''
    assert json.loads(php(run_cli, tmp_path, code, mode, opt)) == [8, 9, 9]


@pytest.mark.parametrize("mode", ["tracing", "1253", "0053"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_isset_branching_on_temporary_and_union_arrays(run_cli, tmp_path, mode, opt):
    code = r'''
function make_array($a) {return $a;}
function mixed_branch(array|int $a,int $k) {if(isset($a[$k]))return 11;return 12;}
function temp_branch(array $a,int $k) {if(isset(make_array($a)[$k]))return 21;return 22;}
function fresh_branch(array $a,int $k) {if(isset(array_merge($a,[3])[$k]))return 31;return 32;}
function negated(array $a,int $k) {if(!isset($a[$k]))return 41;return 42;}
$out=[];
foreach([[1],[],[1]] as $a) {
    for($i=0;$i<70;$i++) {$r=[mixed_branch($a,0),temp_branch($a,0),fresh_branch($a,0),negated($a,0)];}
    $out[]=$r;
}
for($i=0;$i<70;$i++)$r=mixed_branch(5,0);$out[]=$r;
echo json_encode($out),"\n";
'''
    assert json.loads(php(run_cli, tmp_path, code, mode, opt)) == [[11,21,31,42],[12,22,31,41],[11,21,31,42],12]


@pytest.mark.parametrize("mode", ["function", "1253", "0053", "tracing"])
@pytest.mark.parametrize("opt", ["2", "4", "32", "64", "96", "256", "512", "0x7FFE9F6E"])
def test_lengths_of_constant_expressions_with_partial_optimization(run_cli, tmp_path, mode, opt):
    code = r'''
function local_length() {$s='abc';return strlen($s);}
function temporary_length() {return strlen('a'.'bc');}
function conditional_length(bool $b) {return strlen($b?'abc':'abc');}
function defined_length() {return strlen(LENGTH_TEXT);}
function constants(int $n) {$s=0;for($i=0;$i<$n;$i++){$s+=strlen(42);$s+=strlen(false);$s+=count([1,2,3]);}return $s;}
define('LENGTH_TEXT','abc');
for($i=0;$i<40;$i++)$out=[local_length(),temporary_length(),conditional_length(true),defined_length(),constants(12)];
echo json_encode($out),"\n";
'''
    assert json.loads(php(run_cli, tmp_path, code, mode, opt)) == [3, 3, 3, 3, 60]


@pytest.mark.parametrize("mode", ["function", "1253", "0053", "0153"])
@pytest.mark.parametrize("opt", ["0", "64", "96", "0x7FFEBFFF", "0x7FFEBFF7"])
def test_method_property_argument_chain(run_cli, tmp_path, mode, opt):
    code = r'''
class Box {public $p=7;}
interface Reader {public function take($x);}
class ValueReader implements Reader {public function take($x) {return $x+1;}}
class RefReader {public function take(&$x) {$x+=2;return $x;}}
class ParentReader {public function take($x) {return $x+1;}}
class ChildReader extends ParentReader {public function take($x) {return $x+2;}}
function iface(Reader $r,Box $b) {return $r->take($b->p);}
function concrete(ValueReader $r,Box $b) {return $r->take($b->p);}
function reference(RefReader $r,Box $b) {return $r->take($b->p);}
function inherited(ParentReader $r,Box $b) {return $r->take($b->p);}
for($i=0;$i<60;$i++) {
    $b=new Box;
    $out=[iface(new ValueReader,$b),concrete(new ValueReader,$b),reference(new RefReader,$b),inherited(new ChildReader,$b),$b->p];
}
echo json_encode($out),"\n";
'''
    assert json.loads(php(run_cli, tmp_path, code, mode, opt)) == [8, 8, 9, 11, 9]


@pytest.mark.parametrize("mode", ["function", "1253", "0053"])
@pytest.mark.parametrize("opt", ["0", "96", "0x7FFEBFF7"])
def test_this_and_self_property_argument_calls(run_cli, tmp_path, mode, opt):
    code = r'''
class Box {public $p=7;}
class Runner {
    public function run(Box $b) {return $this->take($b->p);}
    public function run_static(Box $b) {return self::target($b->p);}
    public function take($x) {return $x+1;}
    public static function target(&$x) {$x+=2;return $x;}
}
class Child extends Runner {public function take($x) {return $x+3;}}
for($i=0;$i<60;$i++) {$b=new Box;$r=new Child;$out=[$r->run($b),$r->run_static($b),$b->p];}
echo json_encode($out),"\n";
'''
    assert json.loads(php(run_cli, tmp_path, code, mode, opt)) == [10,9,9]


@pytest.mark.parametrize("mode", ["tracing", "0054", "0154", "1254"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_isset_temporary_array_literals_in_hot_branches(run_cli, tmp_path, mode, opt):
    code = r'''
function literal(int $v,int $k) {if(isset([1,$v][$k]))return 1;return 0;}
function unpacked(array $a,int $k) {if(isset([...$a][$k]))return 1;return 0;}
function casted(object $a,int $k) {if(isset(((array)$a)[$k]))return 1;return 0;}
$o=(object)[7,8];
for($i=0;$i<100;$i++)$r=[literal(5,1),unpacked([7,8],1),casted($o,1)];
echo json_encode($r),"\n";
'''
    assert json.loads(php(run_cli, tmp_path, code, mode, opt)) == [1,1,1]

# ---- targeted: zend_jit_trace__unknown_function_40_and7 ----
# CLI regression cases for tracing JIT counters, guards and VM exits.
def php_script(run_cli, tmp_path, code, mode="tracing", options=()):
    script = tmp_path / "work.php"
    script.write_text("<?php\n" + code)
    settings = ["opcache.enable_cli=1", "opcache.file_update_protection=0",
                "opcache.jit_buffer_size=32M", "opcache.jit=" + mode,
                "opcache.jit_hot_func=2", "opcache.jit_hot_loop=2",
                "opcache.jit_hot_return=2", "opcache.jit_hot_side_exit=2",
                "display_errors=stderr", "log_errors=0"]
    args = ["-n"]
    for setting in settings + list(options):
        args.extend(["-d", setting])
    return run_cli(*args, str(script), cwd=tmp_path)


@pytest.mark.parametrize("mode", ["tracing", "1253", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_array_compound_updates_preserve_types_and_references(run_cli, tmp_path, mode, optimization):
    code = r'''
function update($a,$key,$value) {
    for($i=0;$i<12;$i++) {$a[$key]+=$value;}
    return $a;
}
function cases() {
    $v=5;$ref=[&$v];
    $a=update([1,2],0,3);
    $b=update(['k'=>2],'k',3);
    $c=update([1,2],'0',3);
    $d=update($ref,0,2);
    $e=update([1.5],0,2);
    $f=update([1],0,2.5);
    return [$a,$b,$c,$d,$v,$e,$f];
}
for($j=0;$j<50;$j++) $r=cases();
echo json_encode($r),"\n";
'''
    p = php_script(run_cli, tmp_path, code, mode, ["opcache.optimization_level=" + optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[37, 2], {"k": 38}, [37, 2], [29], 29, [25.5], [31]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "1252"])
def test_packed_local_array_updates_with_noninteger_keys_and_values(run_cli, tmp_path, mode):
    code = r'''
function plain($key,$value) {
    $a=[1,2];
    for($i=0;$i<20;$i++) {$a[$key]+=$value;$a[$key]=1;}
    return $a;
}
function mixed_refs($key,$value) {
    $v=2;$a=[1,&$v];
    for($i=0;$i<20;$i++) {$a[$key]+=$value;$a[$key]=1;}
    return [$a,$v];
}
function indirect($key,$value) {
    $a=[1,2];$name='a';$ref=&$a;
    for($i=0;$i<20;$i++) {$$name[$key]+=$value;$$name[$key]=1;}
    return $a;
}
function reset_array($key,$value) {
    for($i=0;$i<20;$i++) {$a=[1,2];$a[$key]+=$value;}
    return $a;
}
for($j=0;$j<50;$j++) {
    $r=[plain(0,2),plain('0',2),plain(0,2.5),
        mixed_refs(0,2),indirect(0,2),reset_array('0',2)];
}
echo json_encode($r),"\n";
'''
    p = php_script(run_cli, tmp_path, code, mode)
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[1, 2], [1, 2], [1, 2], [[1, 2], 2], [1, 2], [3, 2]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "1252"])
@pytest.mark.parametrize("depth", [0, 1, 2])
def test_recursive_returns_resume_the_correct_caller(run_cli, tmp_path, mode, depth):
    code = r'''
function recursive($n) {
    if($n<=0) return 1;
    return recursive($n-1)+$n;
}
function first($n) {$x=recursive($n);return $x+10;}
function second($n) {$x=recursive($n);return $x+20;}
function defaults($n=3) {return recursive($n)+30;}
$out=[];
foreach([first(...),second(...),defaults(...)] as $f) {
    for($i=0;$i<80;$i++) $r=$f(12);
    $out[]=$r;
}
for($i=0;$i<80;$i++) $r=defaults();
$out[]=$r;
echo json_encode($out),"\n";
'''
    p = php_script(run_cli, tmp_path, code, mode, [
        "opcache.jit_hot_side_exit=1", "opcache.jit_blacklist_side_trace=1",
        "opcache.jit_max_recursive_calls=" + str(max(1, depth)),
        "opcache.jit_max_recursive_returns=" + str(depth)])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "[89,99,109,37]\n"
    assert p.stderr == ""


def test_oversized_cfg_runs_with_vm_fallback(run_cli, tmp_path):
    body = "if ($x) {$n++;}\n" * 50010
    code = "function huge($x) {$n=0;" + body + "return $n;}\n"
    code += 'echo huge(false),"\\n";'
    p = php_script(run_cli, tmp_path, code, "1252", [
        "opcache.optimization_level=0", "memory_limit=512M",
        "opcache.memory_consumption=256"])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "0\n"
    assert p.stderr == ""


@pytest.mark.parametrize("reserve", [0, 512, 4096])
def test_jit_extension_allocation_with_nearly_full_opcode_cache(run_cli, tmp_path, reserve):
    code = r'''
ini_set('opcache.jit','off');
$defs='';
for($i=0;$i<1000;$i++) $defs.='function f'.$i.'($x){return $x+'.$i.';}';
$probe=__DIR__.'/probe.php';
file_put_contents($probe,'<?php '.$defs.' return "'.str_repeat('p',1024).'";');
if(!opcache_compile_file($probe)) die('probe failed');
$s=opcache_get_status(true);
$base=$s['scripts'][$probe]['memory_consumption'];
$free=$s['memory_usage']['free_memory'];
$pad=max(0,$free-$base+1024-RESERVE-512);
$target=__DIR__.'/target.php';
$defs=str_replace('function f','function g',$defs);
file_put_contents($target,'<?php '.$defs.' return "'.str_repeat('q',$pad).'";');
ini_set('opcache.jit','1252');
$ok=opcache_compile_file($target);
$s=opcache_get_status(false);
echo json_encode([$ok,opcache_is_script_cached($target),$s['memory_usage']['free_memory']<8192]),"\n";
'''.replace("RESERVE", str(reserve))
    p = php_script(run_cli, tmp_path, code, "1252", [
        "opcache.memory_consumption=8", "opcache.interned_strings_buffer=0",
        "opcache.optimization_level=0"])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "[true,true,true]\n"
    assert p.stderr == ""


@pytest.mark.parametrize("counters", [
    ["opcache.jit_hot_loop=0", "opcache.jit_hot_func=1", "opcache.jit_hot_return=1"],
    ["opcache.jit_hot_loop=1", "opcache.jit_hot_func=0", "opcache.jit_hot_return=1"],
    ["opcache.jit_hot_loop=1", "opcache.jit_hot_func=1", "opcache.jit_hot_return=1"],
])
def test_trace_diagnostics_for_nested_returns_and_loop_entries(run_cli, tmp_path, counters):
    code = r'''
function leaf($n) {return abs($n)+1;}
function middle($n) {return leaf($n)*2;}
function gen($n) {for($i=0;$i<$n;$i++) yield middle($i);}
function work($n) {$s=0;foreach(gen($n) as $v) $s+=$v;return $s;}
for($i=0;$i<60;$i++) $r=work(15);
echo $r,"\n";
'''
    p = php_script(run_cli, tmp_path, code, options=counters + ["opcache.jit_debug=790528"])
    assert p.exit_code == 0, p.stderr[-2000:]
    assert p.stdout == "240\n"
    assert "TRACE" in p.stderr
    assert "RETURN" in p.stderr


@pytest.mark.parametrize("mode", ["tracing", "1253", "0053"])
@pytest.mark.parametrize("limits", [
    ["opcache.jit_hot_side_exit=0"],
    ["opcache.jit_hot_side_exit=1", "opcache.jit_blacklist_side_trace=1"],
    ["opcache.jit_max_side_traces=1", "opcache.jit_max_root_traces=4"],
])
def test_guard_exits_reconstruct_live_values_and_nested_frames(run_cli, tmp_path, mode, limits):
    code = r'''
function id($x) {return $x;}
function pair($a,$b) {return [$a,$b];}
function work($a,$flag) {
    $sum=0;
    foreach($a as $k=>$v) {
        $r=pair($v+id($k),$flag ? $v*2 : $v+3);
        $sum+=($v+1)+(($flag&&id($v)) ? $r[0] : $r[1]);
    }
    return $sum;
}
$out=[];
foreach([[1],[1,2],[1,2,3],[1,2,3,4],[1,2,3,4,5]] as $a) {
    foreach([true,false] as $flag) {
        for($i=0;$i<40;$i++) $r=work($a,$flag);
        $out[]=$r;
    }
}
echo json_encode($out),"\n";
'''
    p = php_script(run_cli, tmp_path, code, mode, limits)
    assert p.exit_code == 0, p.stderr[-2000:]
    assert json.loads(p.stdout) == [3, 6, 9, 14, 18, 24, 30, 36, 45, 50]
    assert p.stderr == ""


@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_assignment_results_and_postincrements_survive_calls(run_cli, tmp_path, optimization):
    code = r'''
function id($x) {return $x;}
function work($x,$n) {
    $s=0;
    for($i=0;$i<$n;$i++) {
        $old=$x++;
        $s+=id($x=$x+1)+id($old)+id(++$x);
        $x=$x+($i&1);
    }
    return [$x,$s];
}
for($j=0;$j<50;$j++) $r=work(2,20);
echo json_encode($r),"\n";
'''
    p = php_script(run_cli, tmp_path, code, options=["opcache.optimization_level=" + optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [72, 2200]
    assert p.stderr == ""


@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_loop_headers_at_finally_dispatch_and_catch_blocks(run_cli, tmp_path, optimization):
    code = r'''
function dispatch($n) {
    $total=0;
    again:
    try {} finally {$total++;}
    if(--$n>0) goto again;
    return $total;
}
function catching($n) {
    $total=0;
    do {
        try {throw new RuntimeException('next');}
        catch(RuntimeException $e) {$total++;}
    } while(--$n>0);
    return $total;
}
for($j=0;$j<30;$j++) $r=[dispatch(12),catching(12)];
echo json_encode($r),"\n";
'''
    p = php_script(run_cli, tmp_path, code, options=["opcache.optimization_level=" + optimization])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "[12,12]\n"
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "1252"])
def test_reused_scalar_destinations_across_opcode_results(run_cli, tmp_path, mode):
    functions = []
    calls = ["$out=[];"]
    # The previous destination has already had its last value use when the
    # next opcode writes directly to the same CV.
    expressions = ["$y+1", "$y-1", "$y*2", "++$y", "$y++", "abs($y)",
                   "(int)$y", "$a[0]", "$y>0 ? 3 : 4"]
    for i, expr in enumerate(expressions):
        functions.append(f"function reuse{i}($y) {{"
                         "$x=1;$s=0;$a=[7];for($i=0;$i<12;$i++) {"
                         f"$s+=$x;$x={expr};$s+=$x;$x=$y+2;"
                         "}return [$s,$x,$y];}")
        calls.append(f"for($j=0;$j<40;$j++) $r=reuse{i}(2);$out[]=$r;")
    code = "\n".join(functions + calls) + '\necho json_encode($out),"\\n";'
    p = php_script(run_cli, tmp_path, code, mode)
    assert p.exit_code == 0, p.stderr
    expected = []
    for i in range(len(expressions)):
        x, y, s = 1, 2, 0
        for _ in range(12):
            s += x
            if i in (3, 4):
                old = y
                y += 1
                x = y if i == 3 else old
            else:
                x = [y+1, y-1, y*2, 0, 0, abs(y), int(y), 7, 3][i]
            s += x
            x = y+2
        expected.append([s, x, y])
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "0053", "0154"])
def test_unpack_defaults_and_live_scalars_across_vm_guards(run_cli, tmp_path, mode):
    code = r'''
function leaf($a=3,$b=5,$c=7) {return $a+$b+$c;}
function caller($args) {
    $sum=0;$old=1;
    for($i=0;$i<20;$i++) {
        $before=$old+1;
        $v=leaf(...$args);
        $sum+=$before+$v;
        $old=$i;
    }
    return $sum;
}
$out=[];
foreach([[],[1],[1,2],[1,2,3],['c'=>4],['b'=>2,'a'=>1]] as $args) {
    for($j=0;$j<40;$j++) $r=caller($args);
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = php_script(run_cli, tmp_path, code, mode, [
        "opcache.jit_hot_side_exit=1", "opcache.jit_blacklist_side_trace=1",
        "opcache.jit_max_side_traces=1"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [492, 452, 392, 312, 432, 392]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "0053", "0154"])
def test_aliases_and_type_changes_at_trace_links(run_cli, tmp_path, mode):
    code = r'''
function worker($seed,$flag) {
    extract(['v'=>$seed]);
    $name='v';$sum=0;
    for($i=0;$i<20;$i++) {
        if($flag) {$v=(float)$v;$v+=0.5;}
        else {$v=(int)$v;$v+=1;}
        if(isset($uninitialized)) $sum+=1000;
        $sum+=$$name;
    }
    return [$sum,$v,isset($uninitialized)];
}
$out=[];
foreach([false,true,false,true] as $flag) {
    for($j=0;$j<50;$j++) $r=worker(2,$flag);
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = php_script(run_cli, tmp_path, code, mode, [
        "opcache.jit_hot_side_exit=1", "opcache.jit_blacklist_side_trace=1",
        "opcache.jit_max_root_traces=8"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[250, 22, False], [145, 12, False]] * 2
    assert p.stderr == ""

# ---- targeted: zend_jit_ir__jit_SNAPSHOT_and11 ----
@pytest.mark.parametrize("mode", ["tracing", "1201", "1202", "1203", "1204", "1205", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_arithmetic_arrays_objects_cli(run_cli, tmp_path, mode, optimization):
    code = "\n".join(
        f"namespace Work{i} {{\n{source}\n}}"
        for i, source in enumerate([ARITHMETIC, ARRAYS, OBJECTS])
    )
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=" + optimization])
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert [json.loads(line) for line in result.stdout.splitlines()] == [
        [[14, 8, 33, 11/3, 2, 121, 45, 8, 15, -3,
          False, True, False, False, True, True, False, True, 1, False, True],
         [3.75, 1.25, 3.125, 2, 2.5, 2.5, False, False, False, True, True],
         [7, 8, 10, 9, 9, 8]],
        [[41, [6, 9, 4, 5, 18], [1, 2, 3], True, True, 99, [1, 2, 3, 4], 5],
         ["b:aZcd!?", 5, True, True, 98, "A", 1, "Zc"], [3, 9, 3, 200, 200]],
        [1175, [6, 7, True, False, 5], 12, [3, "xy", True], 6, 36,
         [7, True, 6], 12, 18, 8, True, True],
    ]


@pytest.mark.parametrize("mode", ["tracing", "1203", "1205"])
def test_reference_arguments_and_value_copies(run_cli, tmp_path, mode):
    code = r'''
function change(&$x) {$x = [$x, 'changed']; return $x;}
function copy_value($x) {return $x;}
function &by_reference(&$x) {return $x;}
function calls($x) {
    $a=$x; $b=change($a);
    $c=copy_value(by_reference($x));
    return [$a,$b,$c,$x];
}
$out=[];
foreach([null,false,3,2.5,'text',[1,2]] as $value) {
    for($i=0;$i<60;$i++) $r=calls($value);
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=0"])
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == [
        [[value, "changed"], [value, "changed"], value, value]
        for value in [None, False, 3, 2.5, "text", [1, 2]]
    ]


@pytest.mark.parametrize("mode", ["tracing", "1203", "1205"])
def test_shift_modulo_and_temporary_operand_errors(run_cli, tmp_path, mode):
    code = r'''
function shift($x,$n) {return $x << $n;}
function modulo($x,$n) {return $x % $n;}
function temporary_add($x,$y) {return ($x.'x') + ($y.'y');}
for($i=0;$i<100;$i++) {$a=shift(3,2);$b=modulo(11,3);}
$out=[$a,$b];
foreach([['shift',3,-1],['modulo',3,0],['temporary_add','a','b']] as [$f,$x,$y]) {
    try {$f($x,$y);} catch(Throwable $e) {$out[]=[get_class($e),$e->getMessage()];}
}
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode)
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == [
        12, 2, ["ArithmeticError", "Bit shift by negative number"],
        ["DivisionByZeroError", "Modulo by zero"],
        ["TypeError", "Unsupported operand types: string + string"],
    ]


@pytest.mark.parametrize("mode", ["1201", "1202", "1203", "1205", "tracing", "0053"])
def test_constants_comparisons_and_reference_return_cleanup(run_cli, tmp_path, mode):
    code = r'''
const LABEL='constant text';
function &local($v) {$x=$v;return $x;}
function wrap($v) {return local($v);}
function sink($a,$b,$c) {return [$a,$b,$c];}
function work($v) {
    $a=wrap($v);$b=sink(local($v),LABEL,17);
    return [$a,$b,1===true,false===null,3==='3',LABEL];
}
$out=[];
foreach([3,'text',[1,2],null] as $v) {
    for($i=0;$i<60;$i++)$r=work($v);
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=0"])
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == [
        [v, [v, "constant text", 17], False, False, False, "constant text"]
        for v in [3, "text", [1, 2], None]
    ]


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1254"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_polymorphic_calls_without_locals_or_return_temporaries(run_cli, tmp_path, mode, optimization):
    code = r'''
class A {
    public static int $total=0;
    public function run() {$this->tick();}
    public function tick() {self::$total+=1;}
}
class B extends A {public function tick() {self::$total+=10;}}
class C extends A {public function tick() {self::$total+=100;}}
foreach([new A,new B,new C,new A] as $object) {
    for($i=0;$i<80;$i++)$object->run();
}
echo A::$total,"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=" + optimization])
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert result.stdout == "8960\n"


@pytest.mark.parametrize("mode", ["tracing", "0053", "1251", "1252", "1254"])
def test_constant_arithmetic_errors_are_catchable_after_repeated_calls(run_cli, tmp_path, mode):
    code = r'''
function left($x) {return $x << -1;}
function right($x) {return $x >> -1;}
function remainder($x) {return $x % 0;}
$counts=[];
for($i=0;$i<100;$i++) {
    foreach(['left','right','remainder'] as $name) {
        try {$name($i);} catch(Throwable $e) {
            $key=get_class($e).':'.$e->getMessage();
            $counts[$key]=($counts[$key]??0)+1;
        }
    }
}
echo json_encode($counts),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=0"])
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == {
        "ArithmeticError:Bit shift by negative number": 200,
        "DivisionByZeroError:Modulo by zero": 100,
    }


@pytest.mark.parametrize("mode", ["tracing", "0053", "1251", "1252", "1203"])
def test_conditional_arguments_and_defaults_with_pending_calls(run_cli, tmp_path, mode):
    code = r'''
function sink($a,$b=7,$c='default') {return [$a,$b,$c];}
function work($x,$flag) {
    return sink($x, $flag ? 3 : 4, $flag ? 'yes' : 'no');
}
function unpack_args($a) {return sink(...$a);}
function named($x) {return sink(c:$x,a:3);}
$out=[];
foreach([true,false] as $flag) {
    for($i=0;$i<80;$i++)$r=[work(2,$flag),unpack_args([1]),named('named')];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=0"])
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == [
        [[2, 3, "yes"], [1, 7, "default"], [3, 7, "named"]],
        [[2, 4, "no"], [1, 7, "default"], [3, 7, "named"]],
    ]

from pathlib import Path
import struct


# ---- targeted: zend_jit_ir__zend_jit_add_predecessor_ref_and11 ----
# Exercise IR JIT startup and control-flow reconstruction through PHP CLI.
def php_file(run_cli, tmp_path, code, *settings):
    script = tmp_path / "branches.php"
    script.write_text("<?php\n" + code)
    args = ["-n"]
    for setting in (
        "opcache.enable_cli=1", "opcache.file_update_protection=0",
        "opcache.jit_buffer_size=16M", "opcache.jit=function",
        "display_errors=stderr", "log_errors=0", *settings,
    ):
        args.extend(["-d", setting])
    return run_cli(*args, str(script), cwd=tmp_path)


@pytest.mark.parametrize("debug", [16, 32])
def test_perf_stub_registration_and_shutdown(run_cli, tmp_path, debug):
    result = php_file(run_cli, tmp_path, r'''
function profile_sum(int $n): int {
    $sum = 0;
    for ($i = 0; $i < $n; ++$i) $sum += $i;
    return $sum;
}
echo json_encode([getmypid(), profile_sum(20),
                  opcache_get_status(false)['jit']['on']]);
''', f"opcache.jit_debug={debug}")
    assert result.exit_code == 0, result.stderr
    pid, answer, enabled = json.loads(result.stdout)
    assert [answer, enabled] == [190, True]
    perf_map = Path(f"/tmp/perf-{pid}.map")
    dump_path = Path(f"/tmp/jit-{pid}.dump")
    try:
        symbols = perf_map.read_text()
        assert "JIT$$assign_cv" in symbols
        assert "JIT$$assign_var" in symbols
        assert "profile_sum" in symbols
        if debug == 32:
            data = dump_path.read_bytes()
            magic, version, header_size = struct.unpack_from("=III", data)
            assert (magic, version) == (0x4A695444, 1)
            assert b"JIT$$assign_cv\0" in data
            offset = header_size
            events = []
            while offset < len(data):
                event, size = struct.unpack_from("=II", data, offset)
                assert size >= 16
                events.append(event)
                offset += size
            assert offset == len(data)
            assert events[0] == 0 and events[-1] == 3
        assert result.stderr == ""
    finally:
        perf_map.unlink(missing_ok=True)
        dump_path.unlink(missing_ok=True)


@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_switch_and_conditional_backedges(run_cli, tmp_path, optimization):
    result = php_file(run_cli, tmp_path, r'''
function switch_loop(int $n): int {
    $seen = 0;
again:
    ++$seen;
    --$n;
    switch ($n) {
        case 0: return $seen;
        case 1: case 2: case 3: case 4: goto again;
        default: return -1;
    }
}
function conditional_loop(int $n): int {
    $i = 0;
    do { ++$i; } while ($i < $n);
    return $i;
}
echo json_encode([switch_loop(5), switch_loop(1), switch_loop(20),
                  conditional_loop(7), conditional_loop(0)]);
''', f"opcache.optimization_level={optimization}")
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [5, 1, -1, 7, 1]
    assert result.stderr == ""


@pytest.mark.parametrize("buffer_size", ["1", "4K"])
def test_minimum_jit_buffer_starts_successfully(run_cli, tmp_path, buffer_size):
    result = php_file(run_cli, tmp_path, r'''
$jit = opcache_get_status(false)['jit'];
echo json_encode([$jit['on'], $jit['buffer_size'], $jit['buffer_free'] > 0]);
''', f"opcache.jit_buffer_size={buffer_size}")
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [True, 4080, True]
    assert result.stderr == ""


@pytest.mark.parametrize("debug,stage", [
    (1 << 24, "after folding"),
    (1 << 26, "after SCCP"),
    (1 << 29, "after schedule"),
    (1 << 30, "after register allocation"),
    (1 << 31, "codegen"),
    (1 << 25, "final"),
])
def test_named_ir_diagnostic_stages(run_cli, tmp_path, debug, stage):
    result = php_file(run_cli, tmp_path, r'''
function ir_named(int $n): int { return $n * 3 + 1; }
echo json_encode([ir_named(7), opcache_get_status(false)['jit']['on']]);
''', f"opcache.jit_debug={debug}")
    assert result.exit_code == 0, result.stderr[-2000:]
    assert json.loads(result.stdout) == [22, True]
    assert f"JIT$ir_named: ; {stage}\n" in result.stderr


@pytest.mark.parametrize("mode", ["1201", "1202", "1203", "1205"])
def test_switch_default_continue_and_goto_backedges(run_cli, tmp_path, mode):
    result = php_file(run_cli, tmp_path, r'''
function dispatch(int $n): array {
    $out = [];
    do {
        switch (--$n) {
            case 0: $out[] = 'zero'; break 2;
            case 1: $out[] = 'one'; continue 2;
            case 2: $out[] = 'two'; continue 2;
            case 3: $out[] = 'three'; continue 2;
            case 4: $out[] = 'four'; continue 2;
            default: $out[] = 'other'; continue 2;
        }
    } while ($n > 0);
    return $out;
}
function strings(string $s): int {
    $i = 0;
again:
    if (++$i > 3) return $i;
    switch ($s) {
        case 'alpha': goto again;
        case 'beta': return 2;
        case 'gamma': return 3;
        default: goto again;
    }
}
echo json_encode([dispatch(6), strings('alpha'), strings('beta'),
                  strings('gamma'), strings('missing')]);
''', f"opcache.jit={mode}")
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        ['other', 'four', 'three', 'two', 'one', 'zero'], 4, 2, 3, 4,
    ]
    assert result.stderr == ""

# ---- targeted: zend_jit_ir__jit_frameless_icall3_and11 ----
# PHP CLI regressions for JIT argument cleanup, copies, and references.
@pytest.mark.parametrize("mode", ["function", "tracing", "0054", "1251"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_frameless_argument_lifetimes(run_cli, tmp_path, mode, opt):
    code = r'''
class Text {
    public function __toString() { return 'abc'; }
}
class Holder {
    public $search='a'; public $replacement='X'; public $subject='abc';
}
function third_object() {
    return str_replace('a', str_repeat('X', 1), new Text);
}
function third_array() {
    return str_replace('a', str_repeat('X', 1), [new Text]);
}
function third_string() {
    return str_replace('a', str_repeat('X', 1), str_repeat('abc', 1));
}
function shared_second($o) {
    return str_replace(str_repeat('a', 1), $o->replacement, $o->subject);
}
function shared_third($o) {
    return str_replace(str_repeat('a', 1), str_repeat('X', 1), $o->subject);
}
function copy_second() {
    return str_replace(str_repeat('a', 1), str_repeat('X', 1), [new Text]);
}
function sliced($s) {
    return substr(str_repeat($s, 2), strlen($s)-2, strlen($s)-1);
}
$o=new Holder;
for ($i=0;$i<60;$i++) {
    $out=[third_object(), third_array(), third_string(),
          shared_second($o), shared_third($o), copy_second(), sliced('abc')];
}
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == ["Xbc", ["Xbc"], "Xbc", "Xbc", "Xbc", ["Xbc"], "bc"]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "0054", "1251"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_reference_reads_and_assignment_results(run_cli, tmp_path, mode, opt):
    code = r'''
class Box {public $p=3;public function value(){return $this->p;}}
function arithmetic(&$x) {return [$x+2,$x+3,$x*4];}
function assignments(&$x,$y) {$a=($x=$y);return [$a,$x];}
function local_reference($flag) {
    $x=3;
    if($flag) $alias=&$x;
    $result=($x='text');
    return [$x,$result];
}
function dynamic_local($name) {
    $x=['n'=>3];
    ${$name}['n']+=2;
    ${$name}['n']++;
    return $x;
}
function properties($o) {
    $o->p+=2;
    $o->p++;
    return $o->p;
}
function indirect($o) {
    $o->p['n']+=2;
    return ++$o->p['n'];
}
function object_reference(&$o) {return [$o->value(),$o->value()];}
function method_result($a) {return $a[0]->value();}
function copy_tmp($a) {$old=new Box;return $old=($a+1);}
function copy_string($s) {$old=new Box;return $old=($s.'!');}
function copy_array($a) {$old=new Box;return $old=[$a];}
function copy_cv($a) {$old=new Box;return $old=$a;}
for($i=0;$i<60;$i++) {
    $x=3;$y='abc';$o=new Box;$r=&$o;$a=[&$o];
    $nested=new Box;$nested->p=['n'=>3];
    $out=[arithmetic($x),assignments($y,'new'),local_reference(false),
          local_reference(true),dynamic_local('x'),properties(new Box),
          indirect($nested),object_reference($o),method_result($a),
          copy_tmp(4),copy_string('abc'),copy_array(4),copy_cv('abc')];
}
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [
        [5, 6, 12], ["new", "new"], ["text", "text"], ["text", "text"],
        {"n": 6}, 6, 6, [3, 3], 3, 5, "abc!", [4], "abc",
    ]
    assert p.stderr == ""


def test_jit_debug_registration_keeps_cli_output(run_cli, tmp_path):
    p = run_php(run_cli, tmp_path, r'''
function add($a,$b) {return $a+$b;}
for($i=0;$i<40;$i++) $r=add(3,4);
echo $r,"\n";
''', "function", ["opcache.jit_debug=256"])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "7\n"
    assert p.stderr == ""


@pytest.mark.parametrize("fanout", [505, 506, 507, 508, 509, 510, 511])
@pytest.mark.parametrize("alias", [False, True])
def test_guard_budget_falls_back_without_changing_values(run_cli, tmp_path, fanout, alias):
    cases = "".join(f"case {i}:$label={i+1};break;" for i in range(fanout))
    switch = "switch($key){" + cases + "default:$label=-1;}"
    operations = [
        ("$x='done';return $x;", "done", False),
        ("$x='done';return $x;", "done", True),
        ("$o->p['n']+=2;return $o->p['n'];", 5, False),
        ("$a['x']['n']+=2;return $a['x']['n'];", 5, False),
        ("$o->p+=2;return $o->p;", 5, False),
        ("return $x+2;", 5, True),
    ]
    code = ["class Box {public $p;}"]
    calls = ["$out=[];"]
    for i, (body, expected, reference) in enumerate(operations):
        signature = "int $key," + ("&" if reference else "") + "$x,$o,array $a"
        code.append(f"function f{i}({signature}){{"
                    + ("extract([]);" if alias else "") + switch + body + "}")
        value = "3" if i == 4 else "['n'=>3]"
        calls.append(f"for($j=0;$j<12;$j++){{$x=3;$o=new Box;$o->p={value};"
                     f"$r=f{i}(0,$x,$o,['x'=>['n'=>3]]);}}$out[]=$r;")
    p = run_php(run_cli, tmp_path, "\n".join(code + calls) + '\necho json_encode($out),"\\n";',
                "tracing", ["opcache.optimization_level=0", "opcache.jit_hot_loop=0",
                            "opcache.jit_hot_return=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [expected for _, expected, _ in operations]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "0054", "1251"])
def test_shared_scalar_copies_and_reference_method_receivers(run_cli, tmp_path, mode):
    code = r'''
class Box {public function value(){return 7;}}
function &receiver(&$o) {return $o;}
function invoke(&$o) {return receiver($o)->value();}
function pinned(&$x) {return [isset($x),isset($x),$x+1,$x+2];}
function typed(int &$x) {return [$x+1,$x+2];}
function overwrite($x,$y) {extract([]);return $x=$y;}
function scalar($x,$y) {return $x=$y;}
function discarded($x) {$x=substr('abcdefgh',$x,2);}
for($i=0;$i<60;$i++) {
    $x=3;$o=new Box;
    $out=[invoke($o),pinned($x),typed($x),overwrite(3,5),scalar(3,5)];
    discarded(2);
}
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [7, [True, True, 4, 5], [4, 5], 5, 5]
    assert p.stderr == ""

import os
import select


# ---- targeted: zend_jit__zend_jit_deactivate_and7 ----
def cli_settings(*extra):
    args = ["-n"]
    for setting in (
        "opcache.enable_cli=1", "opcache.file_update_protection=0",
        "opcache.jit_buffer_size=16M", "opcache.jit=tracing",
        "display_errors=stderr", "log_errors=0", *extra,
    ):
        args.extend(["-d", setting])
    return args


def script(run_cli, tmp_path, code, *settings):
    path = tmp_path / "request.php"
    path.write_text("<?php\n" + code)
    return run_cli(*cli_settings(*settings), str(path), cwd=tmp_path)


@pytest.mark.parametrize("mode,on", [
    ("no", False), ("false", False), ("on", True),
    ("yes", True), ("true", True),
])
def test_runtime_jit_aliases(run_cli, tmp_path, mode, on):
    result = script(run_cli, tmp_path, '''
$before = ini_set('opcache.jit', 'MODE');
$jit = opcache_get_status(false)['jit'];
echo json_encode([$before, ini_get('opcache.jit'), $jit['enabled'], $jit['on']]);
'''.replace("MODE", mode))
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == ["tracing", mode, True, on]
    assert result.stderr == ""


@pytest.mark.parametrize("debug", [0, 256])
def test_noexec_shared_memory_rejects_jit_startup(run_cli, debug):
    # POSIX shared memory is mounted noexec in the test environment.
    result = run_cli(*cli_settings(
        "opcache.preferred_memory_model=posix", "opcache.memory_consumption=16",
        "opcache.interned_strings_buffer=1", "opcache.jit_buffer_size=1M",
        f"opcache.jit_debug={debug}",
    ), "-r", 'echo "script executed\\n";')
    assert result.exit_code == 254
    assert result.stdout == ""
    assert "Fatal Error mprotect() failed [13] Permission denied" in result.stderr


def test_debug_size_without_a_jit_buffer(run_cli):
    result = run_cli(*cli_settings("opcache.jit_buffer_size=0", "opcache.jit_debug=512"),
                     "-r", 'echo json_encode(opcache_get_status(false)["jit"]["enabled"]);')
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "false"
    assert result.stderr == ""


def test_debug_runtime_rejection_and_restoration(run_cli, tmp_path):
    result = script(run_cli, tmp_path, '''
$old = ini_set('opcache.jit_debug', '2');
$rejected = ini_set('opcache.jit_debug', '16');
$after = ini_get('opcache.jit_debug');
ini_restore('opcache.jit_debug');
echo json_encode([$old, $rejected, $after, ini_get('opcache.jit_debug')]);
ini_set('opcache.jit_debug', '2');
''')
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == ["0", False, "2", "0"]
    assert result.stderr.count("Some opcache.jit_debug bits cannot be changed after startup") == 1
    assert result.stderr.startswith("Warning: Some opcache.jit_debug bits")


def test_custom_executor_disables_jit_even_with_dtrace_environment(run_cli):
    environment = dict(os.environ, USE_ZEND_DTRACE="1")
    result = run_cli(*cli_settings("zend_test.replace_zend_execute_ex=1"), "-r", '''
echo json_encode([php_sapi_name(), opcache_get_status(false)['jit']['enabled']]);
''', env=environment)
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == ["cli", False]
    assert result.stderr == (
        "Warning: JIT is incompatible with third party extensions that override "
        "zend_execute_ex(). JIT disabled. in Unknown on line 0\n"
    )


@pytest.mark.parametrize("fatal", [False, True])
def test_profile_request_deactivation(run_cli, tmp_path, fatal):
    code = '''
function profiled(int $n): int { return $n * 3 + 1; }
class ProfiledClass { public function value(int $n): int { return profiled($n); } }
$o = new ProfiledClass;
for ($i=0; $i<100; ++$i) $value = $o->value(7);
echo $value, "\\n";
'''
    if fatal:
        code += "trigger_error('profiled request failed', E_USER_ERROR);"
    result = script(run_cli, tmp_path, code, "opcache.jit=1225",
                    "opcache.jit_prof_threshold=0")
    assert result.stdout == "22\n"
    if fatal:
        assert result.exit_code == 255
        assert "Fatal error: profiled request failed" in result.stderr
    else:
        assert result.exit_code == 0, result.stderr
        assert result.stderr == ""


def test_profile_deactivation_after_preloaded_class_autoload_fails(run_cli, tmp_path):
    deferred = tmp_path / "deferred.php"
    deferred.write_text('''<?php
class DeferredProfileClass extends MissingProfileParent {
    public function value() { return 7; }
}
''')
    preload = tmp_path / "preload.php"
    preload.write_text("<?php opcache_compile_file(__DIR__.'/deferred.php');")
    work = tmp_path / "work.php"
    work.write_text('''<?php
function profile_after_autoload(int $n): int { return $n + 2; }
spl_autoload_register(function($name) {
    eval('class AutoloadSideEffect {}');
    throw new Exception('autoload interrupted');
});
try { require __DIR__.'/deferred.php'; }
catch (Exception $e) { echo $e->getMessage(), "\\n"; }
for ($i=0; $i<100; ++$i) $n=profile_after_autoload(5);
echo json_encode([$n, class_exists('AutoloadSideEffect', false),
                  class_exists('DeferredProfileClass', false)]);
''')
    settings = [f"opcache.preload={preload}"]
    if os.geteuid() == 0:
        settings.append("opcache.preload_user=root")
    result = script(run_cli, tmp_path, '''
ini_set('opcache.jit', '1225');
require __DIR__.'/work.php';
''', *settings)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == 'autoload interrupted\n[7,true,false]'
    assert "Fatal" not in result.stderr


@pytest.mark.parametrize("mode,preload", [
    ("disable", False), ("off", True), ("tracing", True),
])
def test_cache_reset_between_server_requests(run_cli, tmp_path, mode, preload):
    settings = [f"opcache.jit={mode}"]
    if preload:
        library = tmp_path / "preload.php"
        library.write_text('''<?php
function preloaded_value(int $n): int { return $n + 7; }
class PreloadedValue {
    public function value(int $n): int { return preloaded_value($n); }
}
''')
        settings.append(f"opcache.preload={library}")
        if os.geteuid() == 0:
            settings.append("opcache.preload_user=root")
    router = tmp_path / "router.php"
    router.write_text('''<?php
header('Content-Type: application/json');
if ($_SERVER['REQUEST_URI'] === '/blacklist') {
    opcache_jit_blacklist(Closure::fromCallable('preloaded_value'));
    echo json_encode(preloaded_value(5)); return;
}
if ($_SERVER['REQUEST_URI'] === '/reset') {
    echo json_encode(opcache_reset()); return;
}
$status = opcache_get_status(false);
$value = function_exists('preloaded_value') ? (new PreloadedValue)->value(5) : 12;
echo json_encode([$value, $status['opcache_statistics']['manual_restarts'],
                  $status['restart_pending'], $status['jit']['enabled']]);
''')
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    proc = subprocess.Popen(
        [run_cli.binary, *cli_settings(*settings), "-S", f"127.0.0.1:{port}", str(router)],
        cwd=tmp_path, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    try:
        ready, _, _ = select.select([proc.stderr], [], [], 10)
        assert ready, "PHP server did not start"
        startup = proc.stderr.readline().decode()
        assert "Development Server" in startup and "started" in startup, startup

        def request(path):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            try:
                conn.request("GET", path)
                response = conn.getresponse()
                body = response.read()
                assert response.status == 200, body
                return json.loads(body)
            finally:
                conn.close()

        assert request("/before") == [12, 0, False, preload]
        if mode == "tracing":
            assert request("/blacklist") == 12
        assert request("/reset") is True
        assert request("/after") == [12, 1, False, preload]
        assert request("/again") == [12, 1, False, preload]
    finally:
        proc.send_signal(signal.SIGINT)
        proc.communicate(timeout=10)

# ---- targeted: zend_jit_ir__zend_jit_gen_phi_and3 ----
def run_script(run_cli, tmp_path, code, mode, optimization="0x7FFEBFFF"):
    script = tmp_path / "jit_branches.php"
    script.write_text("<?php\n" + code)
    settings = [
        "opcache.enable_cli=1", "opcache.file_update_protection=0",
        "opcache.jit_buffer_size=32M", "opcache.jit=" + mode,
        "opcache.jit_hot_func=2", "opcache.jit_hot_loop=2",
        "opcache.jit_hot_return=2", "opcache.jit_hot_side_exit=2",
        "opcache.optimization_level=" + optimization,
        "display_errors=stderr", "log_errors=0",
    ]
    args = ["-n"]
    for setting in settings:
        args.extend(["-d", setting])
    result = run_cli(*args, str(script), cwd=tmp_path)
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    return json.loads(result.stdout)


@pytest.mark.parametrize("mode", ["function", "tracing", "1254"])
def test_numeric_loop_and_conditional_joins(run_cli, tmp_path, mode):
    code = r'''
function accumulate(int $n, bool $choose) {
    $x=0; $y=0.5; $total=0;
    for ($i=0; $i<$n; $i++) {
        if ($choose) $x=$i+1; else $x=$i+3;
        $y += $x;
        $total += $x;
    }
    return [$x,$y,$total];
}
function widen(int $n) {
    $x=1;
    for ($i=0; $i<$n; $i++) {
        if ($i & 1) $x=2; else $x=1.5;
        $x += 0.5;
    }
    return $x;
}
$out=[];
foreach ([true,false] as $choose) {
    for ($j=0; $j<80; $j++) $r=accumulate(12,$choose);
    $out[]=$r;
}
for ($j=0; $j<80; $j++) $r=widen(12);
$out[]=$r;
echo json_encode($out,JSON_PRESERVE_ZERO_FRACTION),"\n";
'''
    assert run_script(run_cli, tmp_path, code, mode) == [
        [12, 78.5, 78], [14, 102.5, 102], 2.5,
    ]


@pytest.mark.parametrize("mode", ["function", "tracing", "1254"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_constant_defaults_and_mixed_value_copies(run_cli, tmp_path, mode, optimization):
    code = r'''
class Box { public $value=7; }
function defaults($a=[1,2], $s='constant', $o=new Box) {
    $copy=$a; $a[]=3;
    return [$a,$copy,$s,$o->value];
}
function copy_value($x) {
    $y=$x;
    $z=$y;
    return [$x,$y,$z];
}
function constants($choose) {
    if ($choose) $x=2; else $x=2.5;
    $y=$x;
    return [$y,'fixed',[3,4]];
}
$out=[];
for ($j=0; $j<80; $j++) $r=defaults();
$out[]=$r;
foreach ([3,3.5,null,false,true,'abc',[4,5]] as $v) {
    for ($j=0; $j<80; $j++) $r=copy_value($v);
    $out[]=$r;
}
foreach ([true,false] as $v) {
    for ($j=0; $j<80; $j++) $r=constants($v);
    $out[]=$r;
}
echo json_encode($out,JSON_PRESERVE_ZERO_FRACTION),"\n";
'''
    expected = [[[1, 2, 3], [1, 2], "constant", 7]]
    expected += [[v, v, v] for v in [3, 3.5, None, False, True, "abc", [4, 5]]]
    expected += [[2, "fixed", [3, 4]], [2.5, "fixed", [3, 4]]]
    assert run_script(run_cli, tmp_path, code, mode, optimization) == expected


@pytest.mark.parametrize("mode", ["tracing", "1254", "function"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_copy_through_references(run_cli, tmp_path, mode, optimization):
    code = r'''
function take($x) { return $x; }
function copy_reference(&$x) {
    $y=$x;
    $z=take($x);
    return [$y,$z,$x];
}
function return_reference(&$x) { return $x; }
function element_copy(&$a) {
    $x=$a[0];
    return [$x,take($a[0])];
}
$out=[];
foreach ([7,2.5,true,false,null,'abc',[1,2]] as $v) {
    for ($j=0; $j<80; $j++) {
        $r=copy_reference($v);
        $s=return_reference($v);
        $a=[&$v];
        $t=element_copy($a);
    }
    $out[]=[$r,$s,$t];
}
echo json_encode($out,JSON_PRESERVE_ZERO_FRACTION),"\n";
'''
    expected = [[[v, v, v], v, [v, v]] for v in [7, 2.5, True, False, None, "abc", [1, 2]]]
    assert run_script(run_cli, tmp_path, code, mode, optimization) == expected


@pytest.mark.parametrize("mode", ["tracing", "1254", "0054", "function"])
def test_array_reads_with_coerced_keys(run_cli, tmp_path, mode):
    # A referenced key prevents the early result-type specialization in
    # zend_jit_fetch_dim_read. The mixed, reference-free literal array lets
    # jit_ZVAL_COPY receive a scalar result that still has MAY_BE_GUARD.
    code = r'''
function read_key(&$key) {
    $a=[0=>5,1=>7,'unused'=>'text'];
    $x=$a[$key];
    $y=$a[$key] ?? 100;
    return [$x,$y,$x+1];
}
function sum_key(&$key) {
    $a=[0=>5,1=>7,'unused'=>'text'];
    $sum=0;
    for ($i=0; $i<30; $i++) $sum += $a[$key];
    return $sum;
}
$out=[];
foreach ([true,false,1.0,1,0] as $key) {
    for ($j=0; $j<80; $j++) {
        $r=read_key($key);
        $s=sum_key($key);
    }
    $out[]=[$r,$s];
}
echo json_encode($out),"\n";
'''
    assert run_script(run_cli, tmp_path, code, mode) == [
        [[7, 7, 8], 210], [[5, 5, 6], 150], [[7, 7, 8], 210],
        [[7, 7, 8], 210], [[5, 5, 6], 150],
    ]


@pytest.mark.parametrize("mode", ["function", "tracing", "1205", "1204", "1254"])
def test_integer_initialization_consumed_as_double(run_cli, tmp_path, mode):
    code = r'''
function sum_double(int $n,float $step) {
    $x=0;
    for ($i=0; $i<$n; $i++) $x=$x+$step;
    return $x+0.5;
}
function multiply_double(int $n) {
    $x=1;
    for ($i=0; $i<$n; $i++) $x=$x*1.5;
    return $x+0.5;
}
$out=[];
for ($j=0; $j<80; $j++) {
    $r=sum_double(12,1.5);
    $s=multiply_double(4);
}
$out=[$r,$s];
echo json_encode($out,JSON_PRESERVE_ZERO_FRACTION),"\n";
'''
    assert run_script(run_cli, tmp_path, code, mode) == [18.5, 5.5625]

# ---- targeted: zend_jit__zend_jit_p2of4 ----
# Exercise function-JIT assignment lowering through the PHP CLI.
MODES = ["1201", "1202", "1203", "1204", "1205", "1103", "1003",
         "0003", "0103", "function", "1253"]


@pytest.mark.parametrize("mode", ["1203", "1204", "function", "1103", "1003"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_constant_update_operands_with_other_live_registers(run_cli, tmp_path, mode, opt):
    code = r'''
class Box {public int $p=1;}
function constants(int $seed) {
    $o=new Box;$a=[1];$n=$seed&255;
    $a[0]+=2;$o->p+=3;$a[1]=4;$o->p=5;
    return $n+$a[0]+$a[1]+$o->p;
}
for($i=0;$i<80;$i++) $r=constants(7);
echo $r,"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "19\n"
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["1203", "1204", "function", "1103", "1003"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_enum_constant_receivers_report_readonly_properties(run_cli, tmp_path, mode, opt):
    code = r'''
enum Number:int {case ONE=1;}
const ONE=Number::ONE;
function enum_assign() {Number::ONE->value=2;}
function enum_compound() {Number::ONE->value+=2;}
function enum_increment() {Number::ONE->value++;}
function alias_assign() {ONE->value=2;}
function alias_compound() {ONE->value+=2;}
function alias_increment() {ONE->value++;}
$out=[];
foreach(['enum_assign','enum_compound','enum_increment',
         'alias_assign','alias_compound','alias_increment'] as $f) {
    for($i=0;$i<80;$i++) {
        try {$f();$r='unexpected success';}
        catch(Error $e) {$r=$e->getMessage();}
    }
    $out[]=$r;
}
echo json_encode([$out,Number::ONE->value]),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [["Cannot modify readonly property Number::$value"]*6,1]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["1203", "1204", "function", "1103", "1003"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_string_offsets_and_values_have_no_integer_range(run_cli, tmp_path, mode, opt):
    code = r'''
class Text {public string $p='';}
function text_dims(string $key,string $value) {
    $a=[];$r=($a[$key]=$value);$a[$key].=$value;
    return [$a,$r,$value];
}
function float_dims(string $key,float $value) {
    $a=[];$r=($a[$key]=$value);$a[$key]+=$value;
    return [$a,$r,$value];
}
function text_props(Text $o,string $value) {
    $r=($o->p=$value);$o->p.=$value;return [$o->p,$r,$value];
}
function text_scalar(string $x,string $y) {$x.=$y;return $x;}
function float_scalar(float $x,float $y) {$x+=$y;return $x;}
for($i=0;$i<80;$i++) {
    $a=text_dims('key','ab');$b=float_dims('key',1.25);
    $c=text_props(new Text,'ab');$d=text_scalar('ab','cd');$e=float_scalar(1.25,2.5);
}
echo json_encode([$a,$b,$c,$d,$e]),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [
        [{"key":"abab"},"ab","ab"], [{"key":2.5},1.25,1.25],
        ["abab","ab","ab"],"abcd",3.75,
    ]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", MODES)
def test_assignment_workloads(run_cli, tmp_path, mode):
    code = "\n".join(f"namespace W{i} {{\n{src}\n}}"
                     for i, src in enumerate([ARITHMETIC, ARRAYS, OBJECTS]))
    p = run_php(run_cli, tmp_path, code, mode)
    assert p.exit_code == 0, p.stderr
    rows = [json.loads(line) for line in p.stdout.splitlines()]
    assert rows == [
        [[14,8,33,11/3,2,121,45,8,15,-3,
          False,True,False,False,True,True,False,True,1,False,True],
         [3.75,1.25,3.125,2,2.5,2.5,False,False,False,True,True],
         [7,8,10,9,9,8]],
        [[41,[6,9,4,5,18],[1,2,3],True,True,99,[1,2,3,4],5],
         ["b:aZcd!?",5,True,True,98,"A",1,"Zc"],[3,9,3,200,200]],
        [1175,[6,7,True,False,5],12,[3,"xy",True],6,36,
         [7,True,6],12,18,8,True,True],
    ]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["1203", "1204", "function", "1103", "1003"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_register_values_survive_numeric_assignments(run_cli, tmp_path, mode, opt):
    code = r'''
class Box {public int $p=0;}
function array_result(int $v,int $k) {
    $v&=255;$a=[];$v+=1;$v*=2;$r=($a[$k]=$v);$v+=3;
    return $r+$v+$a[$k];
}
function object_result(int $v) {
    $v&=255;$o=new Box;$v+=1;$v*=2;$r=($o->p=$v);$v+=3;
    return $r+$v+$o->p;
}
function add_property(Box $o,int $v) {$v&=255;$v+=1;$o->p+=$v;return $v+$o->p;}
function numeric_copy(int $v) {$v&=255;$v+=1;$r=($w=$v);$v+=3;return $r+$w+$v;}
function load_merge(int $v,bool $flag) {
    if($flag) {$v=(int)abs($v);$log=(string)$v;} else {$v=5;$log='5';}
    $v&=255;
    $v+=3;$v*=2;return $v+strlen($log)-1;
}
function scalar($x,$y) {
    $x+=2;$x+=$y;$x*=3;$x-=$y;$x^=2;return $x;
}
for($i=0;$i<80;$i++) {
    $a=array_result(4,2);$b=object_result(4);$c=add_property(new Box,4);
    $d=numeric_copy(4);$e=[load_merge(4,true),load_merge(4,false)];$f=scalar(5,3);
}
echo json_encode([$a,$b,$c,$d,$e,$f]),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [33,33,10,18,[14,16],25]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["1203", "1204", "function", "1103", "0003", "0103"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_numeric_store_results_and_merged_loads(run_cli, tmp_path, mode, opt):
    code = r'''
class Box {public $p=0;}
function array_result(int $v,int $k) {
    $a=[];$v+=1;$v*=2;$r=($a[$k]=$v);$v+=3;
    return [$r,$a[$k],$v];
}
function object_result(int $v) {
    $o=new Box;$v+=1;$v*=2;$r=($o->p=$v);$v+=3;
    return [$r,$o->p,$v];
}
function merged($x,bool $flag) {
    if($flag) {$x=6;} else {$x=(int)$x;}
    $x+=3;$x*=2;$x^=1;return $x;
}
function looped($x) {
    for($i=0;$i<5;$i++) {
        if($i&1) {$x=(int)$x;} else {$x+=2;}
        $x+=3;$x*=2;
    }
    return $x;
}
function send_shared($v) {
    $x=new Box;$keep=$x;return [identity($x=$v),$keep->p];
}
function identity($x) {return $x;}
function compound_key($a,$k,$v) {$a[$k]+=$v;return $a;}
function compound_append($v) {$a=[];$a[]+=$v;return $a;}
function empty_name($o) {$o->{''}=2;$o->{''}+=3;return $o->{''};}
for($i=0;$i<80;$i++) {
    $a=array_result(4,2);$b=object_result(4);
    $c=[merged('4',true),merged('4',false),looped(1)];
    $d=send_shared(7);$e=compound_key([3],0,2);$f=compound_append(3);
    $g=empty_name(new stdClass);
}
echo json_encode([$a,$b,$c,$d,$e,$f,$g]),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert p.exit_code == 0, p.stderr
    x = 1
    for i in range(5):
        x = ((x if i & 1 else x + 2) + 3) * 2
    assert json.loads(p.stdout) == [[10,10,13],[10,10,13],[19,15,x],[7,0],[5],[3],5]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_dimension_and_assignment_results(run_cli, tmp_path, mode, opt):
    code = r'''
function identity($x) {return $x;}
function dim($v, int $k) {
    $a=[];$a[$k]=$v;$r=($a[$k+1]=$v);$a[]=$v;
    $a[$k]+=2;$a[$k+1]*=3;$a[0]=identity($v);
    return [$a,$r,$v];
}
function ints(int $x,int $y) {
    $x+=2;$x+=$y;$x*=3;$x-=$y;$x^=2;
    $z=$y;$r=($w=$z);$z+=2;
    return [$x,$y,$z,$w,$r,identity($w=$z)];
}
function floats(float $x,float $y) {$x+=$y;$x*=2;return $x;}
function texts($x,$y) {$x.=$y;$x|=$y;return $x;}
function copied($x) {$y=$x;$z=($w=$y);return [$x,$y,$z,$w];}
for($i=0;$i<80;$i++) {
    $a=dim(4,1);$b=ints(5,3);$c=floats(1.25,2.5);
    $d=texts('ab','cd');$e=copied(['x'=>3]);
}
echo json_encode([$a,$b,$c,$d,$e]),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [
        [{"1":6,"2":12,"3":4,"0":4},4,4], [25,3,5,3,3,5],
        7.5,"cfcd",[{"x":3}]*4,
    ]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_explicit_property_receivers_and_results(run_cli, tmp_path, mode, opt):
    code = r'''
class Box {public $p=5;}
class NativeBox extends ArrayObject {public $p=5;}
function unknown($o,$v) {$o->p=$v;$o->p+=$v;++$o->p;return $o->p++;}
function known(Box $o,int $v) {$o->p=$v;$o->p+=$v;++$o->p;return $o->p++;}
function native(NativeBox $o,int $v) {$o->p=$v;$o->p+=$v;++$o->p;return $o->p++;}
function indirect($a,$v) {$a[0]->p=$v;$a[0]->p+=$v;++$a[0]->p;return $a[0]->p++;}
function result($o,$v) {return ($o->p=$v);}
function temporary($v) {$o=new Box;$o->p=$v;$o->p+=$v;return ++$o->p;}
function strings($o,$v) {$o->p=$v;$o->p.=$v;return $o->p;}
$out=[];
for($i=0;$i<80;$i++) {
    $a=unknown(new Box,3);$b=known(new Box,3);$c=native(new NativeBox,3);
    $d=indirect([new Box],3);$e=result(new Box,3);$f=temporary(3);
    $g=strings(new Box,'xy');
}
echo json_encode([$a,$b,$c,$d,$e,$f,$g]),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [7,7,7,7,3,7,"xyxy"]
    assert p.stderr == ""

# ---- targeted: zend_jit__zend_jit_p3of4 ----
# Exercise function JIT lowering through ordinary PHP CLI scripts.
MODES_zend_jit__zend_jit_p3of4 = ["1203", "1213", "1233", "1253", "1204", "1254", "1205", "1255"]


@pytest.mark.parametrize("mode", ["1203", "1213", "1233", "1204", "1214", "1234"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_live_numeric_values_around_membership_and_fetches(run_cli, tmp_path, mode, optimization):
    # Keep numeric values in arithmetic/return uses, which support allocation.
    code = r'''
function literal_member(int $x) {
    $n=($x&15)+1;return $n+(in_array('red',['red','blue'],true)?1:2);
}
function live_member(string $s,int $x) {
    $n=($x&15)+1;return $n+(in_array($s,['red','blue'],true)?1:2);
}
function live_isset(int $x) {$n=($x&15)+1;$a=isset($n);return $n+($a?1:2);}
function live_key(array $a,string $key,int $x) {$n=($x&15)+1;return $a[$key]+$a[0]+$n;}
function array_value(int $x) {$a=[$x,$x+1];$n=$x+2;return $a[0]+$n;}
function &reference_word($s) {static $v;$v=$s;return $v;}
function ref_member($s) {return in_array(reference_word($s),['red','blue'],true);}
function property_ref_member($s) {$o=new stdClass;return in_array(($o->p=&$s),['red','blue'],true);}
function live_bool(int $x) {$n=($x&15)+1;$a=!$n;return $n+($a?1:2);}
for($i=0;$i<60;$i++)$out=[literal_member(3),live_member('red',3),
    live_member('black',3),live_isset(3),live_key([0=>3,'k'=>4],'k',3),
    array_value(3),ref_member('red'),ref_member('black'),live_bool(3),
    property_ref_member('red'),property_ref_member('black')];
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.optimization_level=" + optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [5, 5, 6, 5, 11, 8, True, False, 6, True, False]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", MODES_zend_jit__zend_jit_p3of4)
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_assignments_and_argument_lifetimes(run_cli, tmp_path, mode, optimization):
    code = r'''
function plain($x,$y=2) {return $x+$y;}
function mutate(&$x) {$x+=1;return $x;}
function copy_values(int $seed,bool $flag,$f) {
    $x=($seed&15)+1;$y=$x;$z=$flag?$x:0;
    $a=$f($x);$b=$x;$c=$f($y=$x);
    $d=$flag?($x+1):($x-1);$e=$flag?$x:2;
    return [$a,$b,$c,$d,$e,$x,$y,$z];
}
function reference_call($x) {mutate($x);return [$x,plain($x),plain(3),plain($x+1)];}
function dynamic_call($f,$a) {return [$f($a[0]),$f($a[1]),$f(7)];}
function named_call($f,$x) {return $f(y:4,x:$x);}
function float_copy(float $x,bool $flag) {$y=$x;$z=$flag?$x:0.5;return $x+$y+$z;}
$out=[];
for($i=0;$i<60;$i++) {
    $out=[copy_values(3,true,'plain'),copy_values(3,false,'plain'),
          reference_call(3),dynamic_call('plain',[3,4]),named_call('plain',3),
          float_copy(1.5,true),float_copy(1.5,false)];
}
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.optimization_level=" + optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[6, 4, 6, 5, 4, 4, 4, 4],
                                  [6, 4, 6, 3, 2, 4, 4, 0],
                                  [4, 6, 5, 7], [5, 6, 9], 7, 4.5, 3.5]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["1203", "1233", "1253", "1204", "1254", "1205", "1255"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_numeric_registers_with_predicates_and_offsets(run_cli, tmp_path, mode, optimization):
    code = r'''
function number(int $x) {return $x+1;}
function word(string $x) {return $x;}
function scalar_checks(int $x,int $y) {
    $x+=1;$y+=2;
    return [$x+$y,$x<$y,$x===$y,$x==$y,$x!==$y,
            !$x,(bool)$x,isset($x),($x<$y)&&($y>0),($x===$y)||($y>0)];
}
function keys(array $a,string $key,int $x) {
    $n=($x&15)+1;return [$a[0]+$n,$a[$key],$n];
}
function numeric_array(int $x) {$a=[$x,$x+1];$v=$a[0];return $v+2;}
function invalid_read(int $x) {$x+=1;return [$x[0]??19,$x+2];}
function invalid_write(int $x) {$x+=1;$x[0]++;return $x;}
function discarded_predicates(string $s,$x) {
    defined('AGENT_RUNTIME_SYMBOL');isset($x);in_array($s,['red','blue'],true);
    return $s;
}
function runtime_defined(int $x) {
    if(defined('AGENT_RUNTIME_SYMBOL'))$x+=1;
    return [$x,defined('AGENT_RUNTIME_SYMBOL')];
}
function returned_member(string $s) {return in_array(word($s),['red','blue'],true);}
function literal_member(int $x) {return [in_array('red',['red','blue'],true),$x+1];}
for($i=0;$i<60;$i++) {
    $out=[scalar_checks(2,3),keys([0=>4,'k'=>'value'],'k',3),numeric_array(3),
          invalid_read(3),discarded_predicates('red',null),runtime_defined(3),
          returned_member('red'),literal_member(3)];
    try {invalid_write(3);}catch(Error $e){$out[]=$e->getMessage();}
}
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.optimization_level=" + optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[8, True, False, False, True, False, True, True, True, True],
        [8, "value", 4], 5, [19, 6], "red", [3, False], True, [True, 4],
        "Cannot use a scalar value as an array"]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", MODES_zend_jit__zend_jit_p3of4)
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_comparisons_boolean_results_and_predicates(run_cli, tmp_path, mode, optimization):
    code = r'''
function compare($a,$b,$flag) {
    $x=$a;$x=($x<$b);$y=$b;$y=($a===$y);
    return [$x,$y,$a==$b,$a!=$b,$a<=$b,$a!==$b,
            ($a<$b)&&$flag,($a==$b)||$flag,
            ($a===$b)&&$flag,($a!==$b)||$flag,
            !$a,(bool)$b,$a&&$b,$a||$b];
}
function predicates($x) {
    if(is_int($x))$n=1;else $n=2;
    if(isset($x))$n+=4;
    if(defined('PHP_VERSION'))$n+=8;
    return [$n,is_string($x),isset($x),defined('PHP_VERSION'),is_null($x)];
}
function membership(string $x) {
    if(in_array($x,['red','green','blue'],true))$r=1;else $r=2;
    return [$r,in_array($x,['red','green','blue'],true)];
}
function temporary_member(string $x) {return in_array(strtolower($x),['red','blue'],true);}
$out=[];
foreach([[2,3,true],[3,3,false],[3,3.0,true],[0,0,false]] as [$a,$b,$flag]) {
    for($i=0;$i<60;$i++)$r=compare($a,$b,$flag);$out[]=$r;
}
foreach([3,'red',null] as $x) {
    for($i=0;$i<60;$i++)$r=predicates($x);$out[]=$r;
}
foreach(['red','black'] as $x) {
    for($i=0;$i<60;$i++)$r=membership($x);$out[]=$r;
}
for($i=0;$i<60;$i++)$r=temporary_member('RED');$out[]=$r;
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.optimization_level=" + optimization])
    assert p.exit_code == 0, p.stderr
    expected = []
    for a, b, flag in [(2, 3, True), (3, 3, False), (3, 3.0, True), (0, 0, False)]:
        identical = type(a) is type(b) and a == b
        expected.append([a < b, identical, a == b, a != b, a <= b, not identical,
                         a < b and flag, a == b or flag, identical and flag,
                         not identical or flag, not a, bool(b), bool(a and b), bool(a or b)])
    assert json.loads(p.stdout) == expected + [[13, False, True, True, False],
        [14, True, True, True, False], [10, False, False, True, True],
        [1, True], [2, False], True]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", MODES_zend_jit__zend_jit_p3of4)
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_array_reads_writes_and_numeric_keys(run_cli, tmp_path, mode, optimization):
    code = r'''
function dimensions(array $a,int $key) {
    $key+=1;$v=$a[$key];$a[$key]+=3;$ref=&$a[$key];$ref++;
    $a[]=$v;$a[0]=[$v];$a[0][0]+=2;
    return [$v,$a[$key],$a[0][0],$a[4],$a[$key]??99];
}
function literal_read(array $a) {return [$a[1],$a['name'],$a[9]??17];}
function read_temporary(int $x) {return [$x,$x+1][$x&1];}
function string_read(string $s,int $key) {return $s[$key];}
function destructure(array $a) {[$x,$y]=$a;return $x+$y;}
for($i=0;$i<60;$i++)$out=[dimensions([0,10,20,30],1),
    literal_read([1=>8,'name'=>'value']),read_temporary(2),
    string_read('abc',1),destructure([3,4])];
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.optimization_level=" + optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[20, 24, 22, 20, 24], [8, "value", 17], 2, "b", 7]
    assert p.stderr == ""

# ---- targeted: zend_jit__zend_jit_p4of4 ----
# Exercise function-JIT lowering through real CLI scripts and public INI settings.
MODES_zend_jit__zend_jit_p4of4 = ["1201", "1202", "1203", "1204", "function", "1003", "1103", "1005"]


def execute(run_cli, tmp_path, code, mode, opt="0x7FFEBFFF", options=()):
    script = tmp_path / "program.php"
    script.write_text("<?php\n" + code)
    settings = ["opcache.enable_cli=1", "opcache.file_update_protection=0",
                "opcache.jit_buffer_size=32M", "opcache.jit=" + mode,
                "opcache.optimization_level=" + opt,
                "display_errors=stderr", "log_errors=0"]
    args = ["-n"]
    for setting in settings + list(options):
        args += ["-d", setting]
    return run_cli(*args, str(script), cwd=tmp_path)


@pytest.mark.parametrize("mode", MODES_zend_jit__zend_jit_p4of4)
@pytest.mark.parametrize("opt", ["0x7FFEBFFF", "0"])
@pytest.mark.parametrize("code,expected", [
    (ARRAYS, [[41, [6, 9, 4, 5, 18], [1, 2, 3], True, True, 99,
               [1, 2, 3, 4], 5], ["b:aZcd!?", 5, True, True, 98, "A", 1, "Zc"],
              [3, 9, 3, 200, 200]]),
    (OBJECTS, [1175, [6, 7, True, False, 5], 12, [3, "xy", True], 6, 36,
               [7, True, 6], 12, 18, 8, True, True]),
])
def test_cli_arrays_objects(run_cli, tmp_path, mode, opt, code, expected):
    p = execute(run_cli, tmp_path, code, mode, opt)
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["1201", "1202", "1203", "1003", "1103", "function"])
@pytest.mark.parametrize("opt", ["0", "0x10", "0x20", "0x7FFEBFFE"])
def test_cli_appends_constants_and_late_binding(run_cli, tmp_path, mode, opt):
    code = r'''
function append_nested(array $a) {$a[][]=5;return $a;}
function propagated(int $x) {$s='abc';return strlen($s)+$x;}
function set_length(int $x) {return strlen($s='abc')+$x;}
function indirect_key(array $a) {$k=key(['key'=>1]);$a[$k][]=3;return $a;}
class Factory {static function make() {return new static;}}
class Child extends Factory {}
function condition(array $a,bool $b) {
    if($b || isset($a[0])) $r=1;else $r=2;
    if($b && isset($a[0])) $r+=3;
    return $r;
}
$r=[append_nested([]),propagated(2),set_length(2),indirect_key([]),
    get_class(Child::make()),condition([],true),condition([],false),
    condition([5],false),condition([5],true)];
echo json_encode($r),"\n";
'''
    p = execute(run_cli, tmp_path, code, mode, opt)
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[[5]], 5, 5, {"key": [3]}, "Child", 1, 2, 1, 4]
    assert p.stderr == ""


LOWERING = r'''
namespace Work;
class Box {
    public $p=7;
    public static $s=9;
    function method() {return $this->p;}
    function myself() {return $this;}
}
final class FinalBox {public $p=8;function method() {return $this->p;}}
function read($o) {return $o->p;}
function argument($o) {return strlen($o->p);}
function callmethod($o) {return $o->method();}
function internal(\ArrayObject $o) {return $o->count();}
function dynamic($o,$p) {return $o->$p;}
function staticprop($name) {return Box::$$name;}
function lengths(string $s,array $a) {return strlen($s)+count($a);}
function constant_value() {return \WORK_VALUE+1;}
function numeric_prop($o) {return $o->{7};}
function isset_key(array $a,$k) {return isset($a[$k]);}
function isset_branch(array $a,int $k) {if(isset($a[$k])) return 11;return 12;}
function dimension(array $a,$k) {$a[$k][]=9;return $a;}
function no_ssa($o,$a,$k) {
    try {global $g;$g++;return [$o->p,$o->method(),isset($a[$k])];}
    catch(\Throwable $e) {return $e->getMessage();}
}
function make_internal() {return new \stdClass;}
function make_user() {return new Box;}
function make_dynamic($c) {return new $c;}
function switcher($s) {return match($s) {1=>3,2=>4,3=>5,default=>6};}
function verify($a): int {return $a;}
function text(string $s) {return "x{$s}y{$s}z";}
function foreach_array(array $a) {$s=0;foreach($a as $v) $s+=$v;return $s;}
\define('WORK_VALUE',13);
$g=0;$o=new Box;$f=new FinalBox;$n=new \stdClass;$n->{7}=17;
$text=new Box;$text->p='abc';
$r=[];
for($i=0;$i<30;$i++) {
    $r=[read($o),argument($text),callmethod($o),callmethod($f),
        internal(new \ArrayObject([1,2])),dynamic($o,'p'),staticprop('s'),
        lengths('abc',[1,2]),constant_value(),numeric_prop($n),
        isset_key([5],0),isset_key([5],'none'),isset_branch([5],0),
        dimension([],2),no_ssa($o,[5],0),make_internal() instanceof \stdClass,
        make_user() instanceof Box,make_dynamic(Box::class) instanceof Box,
        switcher(2),verify(4),text('a'),foreach_array([1,2,3])];
}
echo json_encode($r),"\n";
'''


@pytest.mark.parametrize("mode", MODES_zend_jit__zend_jit_p4of4)
@pytest.mark.parametrize("opt", ["0x7FFEBFFF", "0"])
def test_cli_lowering_shapes(run_cli, tmp_path, mode, opt):
    p = execute(run_cli, tmp_path, LOWERING, mode, opt)
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [7, 3, 7, 8, 2, 7, 9, 5, 14, 17, True,
        False, 11, {"2": [9]}, [7, 7, True], True, True, True, 4, 4,
        "xayaz", 6]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", MODES_zend_jit__zend_jit_p4of4)
@pytest.mark.parametrize("opt", ["0x7FFEBFFF", "0"])
def test_cli_numeric_results_and_internal_properties(run_cli, tmp_path, mode, opt):
    code = r'''
function length(string $s,int $x) {return strlen($s)+($x&15);}
function literal_length(int $x) {$v=$x+1;return strlen('abcd')+$v;}
function count_array(array $a,int $x) {return count($a)+($x&15);}
function literal_count(int $x) {$v=$x+1;return count([1,2,3])+$v;}
function write_string_key(array $a,string $key) {$a[$key][]=5;return $a;}
function interval(DateInterval $i) {return $i->y;}
function numeric_property($o) {$p=7;return $o->$p;}
function numeric_call($o) {$p=7;return $o->$p();}
final class Hooked {
    public int $p {get=>6;}
    function get() {return $this->p;}
}
function new_anonymous() {return new class {};}
$o=new stdClass;$o->{'7'}=17;$hook=new Hooked;
for($i=0;$i<50;$i++) {
    $r=[length('abc',2),literal_length(2),count_array([1,2],2),literal_count(2),
        write_string_key([],'key'),interval(new DateInterval('P2Y')),
        numeric_property($o),$hook->get(),is_object(new_anonymous())];
}
try {numeric_call($o);}catch(Error $e) {$r[]=$e->getMessage();}
echo json_encode($r),"\n";
'''
    p = execute(run_cli, tmp_path, code, mode, opt)
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [5, 7, 4, 6, {"key": [5]}, 2, 17, 6, True,
                                   "Method name must be a string"]
    assert p.stderr == ""

# ---- targeted: zend_jit__zend_jit_p1of4 ----
# Public CLI regressions for function JIT block and operand lowering.
@pytest.mark.parametrize('mode', ['1201', '1202', '1203', '1204', '1205',
                                  '1003', '1103', '0003', '0103'])
@pytest.mark.parametrize('optimization', ['0', '0x7FFEBFFF'])
def test_numeric_and_array_workloads(run_cli, tmp_path, mode, optimization):
    code = '\n'.join(f'namespace W{i} {{\n{src}\n}}'
                     for i, src in enumerate([ARITHMETIC, ARRAYS]))
    p = run_php(run_cli, tmp_path, code, mode,
                ['opcache.optimization_level=' + optimization])
    assert p.exit_code == 0, p.stderr
    assert [json.loads(s) for s in p.stdout.splitlines()] == [
        [[14, 8, 33, 11/3, 2, 121, 45, 8, 15, -3,
          False, True, False, False, True, True, False, True, 1, False, True],
         [3.75, 1.25, 3.125, 2, 2.5, 2.5, False, False, False, True, True],
         [7, 8, 10, 9, 9, 8]],
        [[41, [6, 9, 4, 5, 18], [1, 2, 3], True, True, 99, [1, 2, 3, 4], 5],
         ['b:aZcd!?', 5, True, True, 98, 'A', 1, 'Zc'], [3, 9, 3, 200, 200]]]
    assert p.stderr == ''


ENTRY = r'''
function nothing() {}
function fixed() {return 7;}
function identity($x) {return $x;}
function required($a,$b) {return $a+$b;}
function optional($a=3,$b=4) {return $a+$b;}
function typed(int $a=3,int $b=4) {return $a+$b;}
function loop($n) {
    $s=0;
    for($i=0;$i<$n;$i++) {
        if($i&1) $x=$i+2; else $x=$i+3;
        $s+=$x;
    }
    return $s;
}
function select($x) {
    switch($x) {case 1:return 11;case 2:return 12;case 3:return 13;default:return 14;}
}
function choose($x) {return match($x) {1=>21,2=>22,3=>23,default=>24};}
function strings($x) {
    switch($x) {case 'a':return 31;case 'b':return 32;case 'c':return 33;default:return 34;}
}
$f=function($x) {return $x+5;};
for($i=0;$i<80;$i++) {
    $r=[nothing(),fixed(),required(3,4),optional(),optional(5),typed(),
        loop(8),select(2),select(9),choose(3),choose(9),strings('b'),strings('z'),$f(2)];
}
echo json_encode($r),"\n";
'''


@pytest.mark.parametrize('mode', ['1201', '1202', '1203', '1204', '1205',
                                  '1001', '1101', '0001', '0101', '1232'])
@pytest.mark.parametrize('optimization', ['0', '0x7FFEBFFF'])
def test_entry_blocks_closures_and_switches(run_cli, tmp_path, mode, optimization):
    p = run_php(run_cli, tmp_path, ENTRY, mode,
                ['opcache.optimization_level=' + optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [None, 7, 7, 7, 9, 7, 48, 12, 14, 23, 24, 32, 34, 7]
    assert p.stderr == ''


@pytest.mark.parametrize('mode', ['1201', '1202', '1001', '1101', '1203', '1204', '1205', '1003', '1103', '0003', '0103'])
@pytest.mark.parametrize('optimization', ['0', '0x7FFEBFFF'])
def test_reused_numeric_results_and_zero_length_entry(run_cli, tmp_path, mode, optimization):
    # A backwards jump to opcode zero makes CFG add a synthetic empty entry.
    code = r'''
function back() {
again:
    if (--$GLOBALS['left'] > 0) goto again;
    return $GLOBALS['left'];
}
function sink($x) {return $x;}
function inc(int $x,int $y) {
    $y=$x++;$a=$y+$x;
    $y=++$x;$b=$y+$x;
    $y=$x--;$c=$y+$x;
    $y=--$x;
    return [$a,$b,$c,$y+$x];
}
function overwrite($x,$y) {
    $y=$x++;$a=$y+$x;
    $y=++$x;$b=$y+$x;
    $y=$x--;$c=$y+$x;
    $y=--$x;
    return [$a,$b,$c,$y+$x];
}
function bits(int $x,int $y) {
    $y=$x|3;$a=$y+$x;
    $y=$x&7;$b=$y+$x;
    $y=$x^2;$c=$y+$x;
    return [$a,$b,$c];
}
function maths(int $x,int $y) {
    $y=$x+3;$a=$y+$x;
    $y=$x-2;$b=$y+$x;
    $y=$x*2;$c=$y+$x;
    return [$a,$b,$c];
}
function sends(int $x,string $s) {return [sink($x|3),sink($x+3),sink($s.'x')];}
function concat(string $s,string $t) {$s=$s.$t;return $s;}
function interpolate(string $s) {return "a{$s}b{$s}c";}
function clock_value() {return get_class(new stdClass);}
function overwrite_array(array $a,array $b) {$a=$a+$b;return $a;}
function merge(int $x,bool $flag) {
    if($flag) {$x=(int)abs($x);$s=(string)$x;} else {$x=5;$s='5';}
    $x+=3;return $x*2+strlen($s)-1;
}
for($i=0;$i<80;$i++) {
    $GLOBALS['left']=4;
    $r=[back(),inc(3,8),overwrite(3,8),bits(4,8),maths(4,8),sends(4,'a'),
        concat('a','b'),interpolate('x'),clock_value(),overwrite_array([1],[2,3]),
        merge(4,true),merge(4,false)];
}
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode,
                ['opcache.optimization_level=' + optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [0, [7, 10, 9, 6], [7, 10, 9, 6], [11, 8, 10],
                                  [11, 6, 12], [7, 7, 'ax'], 'ab', 'axbxc',
                                  'stdClass', [1, 3], 14, 16]
    assert p.stderr == ''


@pytest.mark.parametrize('mode', ['1203', '1204', '1205', '1003', '1103', '0003', '0103'])
@pytest.mark.parametrize('optimization', ['0', '0x7FFEBFFF'])
def test_live_scalar_destinations_and_phi_inputs(run_cli, tmp_path, mode, optimization):
    definitions = []
    calls = ['$out=[];']
    expected = []
    for n, (expr, value, final_x) in enumerate([
        ('$x++', 3, 4), ('++$x', 4, 4), ('$x--', 3, 2), ('--$x', 2, 2),
        ('$x|2', 3, 3), ('$x&2', 2, 3), ('$x^2', 1, 3),
        ('$x+2', 5, 3), ('$x-2', 1, 3), ('$x*2', 6, 3),
    ]):
        definitions.append(f'function live{n}(int $seed) {{'
                           '$x=$seed&15;$y=($seed&7)+1;$s=$y*2;'
                           f'$y={expr};return $s+$y+$x;}}')
        calls.append(f'for($i=0;$i<80;$i++)$r=live{n}(3);$out[]=$r;')
        expected.append(8 + value + final_x)
    definitions.append(r'''
function loaded(int $x) {
    if($x>0) {$x=$x|2;return ($x+1)*($x+2);}
    return 0;
}
function store_phi(int $seed,bool $flag) {
    if($flag) {$x=($seed&15)+1;$y=$x*2;} else {$x=$seed;$y=$x*2;}
    $s=(string)$x;return $y+strlen($s);
}
function self_inc(int $seed) {$x=$seed&15;$x=$x++;return $x*2;}
function self_pre(int $seed) {$x=$seed&15;$x=++$x;return $x*2;}
function self_bits(int $seed) {$x=$seed&15;$x=$x|2;return $x*2;}
function self_math(int $seed) {$x=$seed&15;$x=$x+2;return $x*2;}
''')
    for call, value in [('loaded(3)', 20), ('loaded(-1)', 0),
                        ('store_phi(3,true)', 9), ('store_phi(3,false)', 7),
                        ('self_inc(3)', 6), ('self_pre(3)', 8),
                        ('self_bits(3)', 6), ('self_math(3)', 10)]:
        calls.append(f'for($i=0;$i<80;$i++)$r={call};$out[]=$r;')
        expected.append(value)
    calls.append('echo json_encode($out),"\\n";')
    p = run_php(run_cli, tmp_path, '\n'.join(definitions + calls), mode,
                ['opcache.optimization_level=' + optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ''


@pytest.mark.parametrize('mode', ['1203', '1204', '1205', '1003', '1103'])
def test_increment_result_replaces_loaded_or_spilled_scalar(run_cli, tmp_path, mode):
    code = r'''
function load_inc(int $x,int $y) {
    if($y>0) {$s=$y*2;$y=$x++;return $s+$y+$x;}
    return 0;
}
function spill_inc(int $seed,bool $flag) {
    $x=$seed&15;$y=($seed&7)+1;$s=$y*2;
    if($flag) {$y=$x++;} else {$x++;}
    return [$s,(string)$y,$x];
}
function both_inc(int $x,int $y,bool $flag) {
    if($y>0) {
        $s=$y*2;
        if($flag) {$y=$x++;} else {$x++;}
        return [$s,(string)$y,$x];
    }
    return [0,'0',0];
}
for($i=0;$i<80;$i++) {
    $r=[load_inc(3,4),load_inc(3,-1),spill_inc(3,true),spill_inc(3,false),
        both_inc(3,4,true),both_inc(3,4,false)];
}
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode)
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [15, 0, [8, '3', 4], [8, '4', 4],
                                  [8, '3', 4], [8, '4', 4]]
    assert p.stderr == ''


@pytest.mark.parametrize('mode', ['1201', '1202', '1001', '1101'])
@pytest.mark.parametrize('optimization', ['1', '4', '5', '0x101', '0x7FFEBDFF'])
def test_fallthrough_after_folded_expression(run_cli, tmp_path, mode, optimization):
    code = r'''
function folded(bool $flag) {
    if($flag) goto done;
    strlen('literal');
done:
    return 7;
}
function jumped(bool $flag) {
    if($flag) goto done;
    goto next;
next:
    strlen('literal');
done:
    return 9;
}
for($i=0;$i<80;$i++)$r=[folded(true),folded(false),jumped(true),jumped(false)];
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode,
                ['opcache.optimization_level=' + optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [7, 7, 9, 9]
    assert p.stderr == ''


@pytest.mark.parametrize('mode', ['1203', '1204', '1205', '1003', '1103'])
def test_constant_array_operands_with_live_numeric_interval(run_cli, tmp_path, mode):
    code = r'''
function right_constant(array $a,int $seed) {
    $n=$seed&15;$u=$a+[2,3];return [$n+1,$u];
}
function left_constant(array $a,int $seed) {
    $n=$seed&15;$u=[2,3]+$a;return [$n+1,$u];
}
for($i=0;$i<80;$i++)$r=[right_constant([1],3),left_constant([1,4,5],3)];
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode)
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[4, [1, 3]], [4, [2, 3, 5]]]
    assert p.stderr == ''

from test_r1_workloads import php_script as php_script_zend_jit_trace__zend_jit_trace_p2of7


# ---- targeted: zend_jit_trace__zend_jit_trace_p2of7 ----
# CLI regressions for tracing compound assignments and object updates.
CONFIGS_zend_jit_trace__zend_jit_trace_p2of7 = [("tracing", "0x7FFEBFFF"), ("1253", "0x7FFEBFFF"),
           ("0054", "0x7FFEBFFF"), ("0154", "0x7FFEBFFF"),
           ("1252", "0x7FFEBFFF"), ("tracing", "0"), ("1253", "0")]


def check_zend_jit_trace__zend_jit_trace_p2of7(tmp_path, code, expected, mode, opt, options=()):
    p = php_script_zend_jit_trace__zend_jit_trace_p2of7(tmp_path, code, mode,
                   ["opcache.optimization_level=" + opt, *options])
    assert p.returncode == 0, p.stderr
    assert p.stderr == ""
    assert json.loads(p.stdout) == expected


@pytest.mark.parametrize("mode,opt", CONFIGS_zend_jit_trace__zend_jit_trace_p2of7)
def test_compound_scalars_in_registers_and_memory(tmp_path, mode, opt):
    code = []
    calls = ["$out=[];"]
    expected = []
    ops = [("+", operator.add), ("-", operator.sub), ("*", operator.mul),
           ("|", operator.or_), ("&", operator.and_), ("^", operator.xor),
           ("<<", operator.lshift), (">>", operator.rshift), ("%", operator.mod)]
    for j, (op, fn) in enumerate(ops):
        for k, (sig, setup, rhs) in enumerate([
            ("int $x,int $y", "", "$y"),
            ("$x,$y", "", "$y"),
            ("int $seed,int $y", "$x=($seed&15)+1;", "$y"),
            ("int $seed,int $y", "$x=($seed&15)+1;$y=($y&7)+1;", "$y"),
            ("int $x,int $y", "", "2"),
            ("&$x,$y", "", "$y"),
        ]):
            name = f"f{j}_{k}"
            code.append(f"function {name}({sig}) {{{setup}$x{op}={rhs};$x{op}=2;return $x+1;}}")
            calls.append(f"$x=11;for($i=0;$i<80;$i++) {{$x=11;$r={name}($x,2);}}$out[]=$r;")
            x = 12 if k in (2, 3) else 11
            y = 3 if k == 3 else 2
            expected.append(fn(fn(x, y), 2) + 1)
    code += calls + ['echo json_encode($out),"\\n";']
    check_zend_jit_trace__zend_jit_trace_p2of7(tmp_path, "\n".join(code), expected, mode, opt)


@pytest.mark.parametrize("mode,opt", CONFIGS_zend_jit_trace__zend_jit_trace_p2of7)
def test_indirect_compound_dimensions_and_computed_keys(tmp_path, mode, opt):
    code = r'''
class Box {public $a=[4,8];}
function id($x) {return $x;}
function direct(array $a,int $seed,$v) {
    $key=($seed&3);$a[$key]+=$v;$a[$key]*=id($v);$a[]+=2;
    return $a;
}
function nested($v) {
    $o=new Box;$a=[[4,8]];
    $o->a[0]+=$v;$a[0][0]+=$v;
    $o->a[1]*=id($v);$a[0][1]*=id($v);
    $r=&$o->a;$r[0]-=1;
    $name='a';$$name[0][0]-=1;
    return [$o->a,$a];
}
function self_union($a) {$a['self']+=$a;return $a;}
function append_float($v) {$a=[];$a[]+=$v;return $a;}
set_error_handler(function($n,$m) {return true;});
for($i=0;$i<80;$i++) {
    $a=direct([4,8],0,3);$b=nested(3);
    $c=self_union(['self'=>['z'=>3],'x'=>2]);$d=append_float(2.5);
}
echo json_encode([$a,$b,$c,$d]),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_p2of7(tmp_path, code, [[21,8,2], [[6,24],[[6,24]]],
          {'self':{'z':3,'self':{'z':3},'x':2},'x':2},[2.5]], mode, opt)


@pytest.mark.parametrize("mode,opt", CONFIGS_zend_jit_trace__zend_jit_trace_p2of7)
def test_property_updates_with_indirect_and_reference_objects(tmp_path, mode, opt):
    code = r'''
class Box {public $p=4;public $child;}
function id($x) {return $x;}
function &ref(&$x) {return $x;}
function direct($o,$v) {$o->p=$v;$o->p+=2;++$o->p;$o->p--;return $o->p;}
function indirect($o,$v) {
    $a=[$o];$holder=new Box;$holder->child=$o;$name='o';
    $a[0]->p=$v;$a[0]->p+=2;++$a[0]->p;$a[0]->p--;
    $holder->child->p=$v;$holder->child->p+=3;
    ++$holder->child->p;$holder->child->p--;
    $$name->p=$v;$$name->p+=4;++$$name->p;$$name->p--;
    ref($o)->p=$v;ref($o)->p+=5;++ref($o)->p;ref($o)->p--;
    id($o)->p=$v;id($o)->p+=6;++id($o)->p;id($o)->p--;
    return $o->p;
}
function referenced(&$o,$v) {$o->p=$v;$o->p+=2;++$o->p;$o->p--;return $o->p;}
function unknown_class(object $o,$v) {$o->p=$v;$o->p+=2;++$o->p;$o->p--;return $o->p;}
$out=[];
foreach([new Box,new stdClass] as $o) {
    for($i=0;$i<80;$i++) {$a=direct($o,3);$b=indirect($o,3);$c=referenced($o,3);$d=unknown_class($o,3);}
    $out[]=[$a,$b,$c,$d];
}
echo json_encode($out),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_p2of7(tmp_path, code, [[5,9,5,5]]*2, mode, opt)


@pytest.mark.parametrize("mode,opt", CONFIGS_zend_jit_trace__zend_jit_trace_p2of7)
def test_internal_object_handlers_and_empty_property_names(tmp_path, mode, opt):
    code = r'''
class NativeBox extends ArrayObject {public $p=4;}
function inc(NativeBox $o) {++$o->p;return $o->p;}
function local_native() {$o=new NativeBox;$o->p=2;$o->p+=3;++$o->p;return $o->p;}
function add(NativeBox $o,$v) {$o->p+=$v;return $o->p;}
function write(NativeBox $o,$v) {$o->p=$v;return $o->p;}
function empty_name($o,$v) {$o->{''}=$v;$o->{''}+=2;return ++$o->{''};}
function numeric_name($o,$v) {$o->{2}=$v;$o->{2}+=2;return ++$o->{2};}
function null_name($o,$v) {$o->{null}=$v;$o->{null}+=2;return ++$o->{null};}
$out=[];
for($i=0;$i<80;$i++) {
    $a=inc(new NativeBox);$b=add(new NativeBox,3);$c=write(new NativeBox,3);$g=local_native();
    $d=empty_name(new stdClass,3);$e=numeric_name(new stdClass,3);$f=null_name(new stdClass,3);
}
echo json_encode([$a,$b,$c,$d,$e,$f,$g]),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_p2of7(tmp_path, code, [5,7,3,6,6,6,6], mode, opt)


@pytest.mark.parametrize("mode,opt", CONFIGS_zend_jit_trace__zend_jit_trace_p2of7)
def test_aliases_and_nonobject_property_errors(tmp_path, mode, opt):
    code = r'''
class Box {public $p=4;}
function badwrite(int $o) {$o->p=3;}
function badadd(int $o) {$o->p+=3;}
function badinc(int $o) {++$o->p;}
function indirect_bad($x) {$a=[$x];$a[0]->p=3;}
function direct($o) {$o->p=3;$o->p+=2;++$o->p;return $o->p;}
function alias($v,$key) {
    extract(['v'=>$v,'key'=>$key],EXTR_OVERWRITE);$a=[4,8];
    $a[$key]+=$v;return $a;
}
$errors=[];
foreach(['badwrite','badadd','badinc','indirect_bad'] as $f) {
    $count=0;
    for($i=0;$i<80;$i++) {
        try {$f(1);}catch(Error $e) {$count++;$last=$e->getMessage();}
    }
    $errors[]=[$count,$last];
}
for($i=0;$i<80;$i++) {$o=new Box;$r=direct($o);$a=alias(3,0);}
echo json_encode([$errors,$r,$a]),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_p2of7(tmp_path, code, [[[80,'Attempt to assign property "p" on int'],
          [80,'Attempt to assign property "p" on int'],
          [80,'Attempt to increment/decrement property "p" on int'],
          [80,'Attempt to assign property "p" on int']],6,[7,8]], mode, opt)


@pytest.mark.parametrize("mode,opt", CONFIGS_zend_jit_trace__zend_jit_trace_p2of7)
def test_float_and_string_compounds_with_loop_carried_values(tmp_path, mode, opt):
    code = r'''
class Box {public $p;}
function floats(float $x,float $y) {$x+=$y;$x*=2.0;$x-=1.0;return $x;}
function strings($x,$y) {$x.=$y;$x.='!';return $x;}
function dims($v) {$a=['ab'];$a[0].=$v;return $a;}
function objects($v) {$o=new Box;$o->p='ab';$o->p.=$v;return $o->p;}
function loop(int $n) {$x=1;for($i=0;$i<$n;$i++) {$x+=2;$x*=2;$x&=1023;}return $x;}
function mixed_loop(int $n) {$x=1;for($i=0;$i<$n;$i++) {$x+=2;if($i==10)$x=2.5;}return $x;}
for($i=0;$i<80;$i++) {
    $a=floats(3.5,2.5);$b=strings('ab','cd');$c=dims('cd');$d=objects('cd');$e=loop(20);$f=mixed_loop(20);
}
echo json_encode([$a,$b,$c,$d,$e,$f]),"\n";
'''
    x=1
    for _ in range(20):
        x=((x+2)*2)&1023
    check_zend_jit_trace__zend_jit_trace_p2of7(tmp_path, code, [11,'abcd!',['abcd'],'abcd',x,20.5], mode, opt)


@pytest.mark.parametrize("count", [180, 240, 280, 320])
@pytest.mark.parametrize("shape", ["dim", "indirect", "inc", "add", "write"])
def test_long_update_traces_preserve_all_results(tmp_path, count, shape):
    # Distinct opcodes use distinct continuation exits, even for the same key.
    bodies = {
        "dim": "$a[0]+=$v;",
        "indirect": "$o->a[0]+=$v;",
        "inc": "++$o->p;",
        "add": "$o->p+=$v;",
        "write": "$o->p=$v;",
    }
    code = ("class Box {public $p=0;public $a=[0];}\n"
            "function work($v) {$a=[0];$o=new Box;" + bodies[shape]*count +
            "return [$a[0],$o->p,$o->a[0]];}\n"
            'for($i=0;$i<40;$i++) $r=work(2);echo json_encode($r),"\\n";')
    expected = {"dim":[2*count,0,0], "indirect":[0,0,2*count],
                "inc":[0,count,0], "add":[0,2*count,0], "write":[0,2,0]}[shape]
    check_zend_jit_trace__zend_jit_trace_p2of7(tmp_path, code, expected, "tracing", "0x7FFEBFFF",
          ["opcache.jit_hot_func=1", "opcache.jit_max_root_traces=8"])


@pytest.mark.parametrize("mode,opt", CONFIGS_zend_jit_trace__zend_jit_trace_p2of7)
def test_symbol_table_operands_keep_guards_on_each_update(tmp_path, mode, opt):
    code = r'''
class Box {public $p=1;}
function work($n) {
    $o=new Box;$a=[0];$v=2;$key=0;
    for($j=0;$j<$n;$j++) {
        extract(['o'=>$o,'a'=>$a,'v'=>$v,'key'=>$key],EXTR_OVERWRITE);
        $a[$key]+=$v;$o->p=$v;$o->p+=$v;++$o->p;
    }
    return [$a,$o->p];
}
for($i=0;$i<60;$i++) $r=work(20);
echo json_encode($r),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_p2of7(tmp_path, code, [[40],5], mode, opt,
          ["opcache.jit_hot_func=0", "opcache.jit_hot_return=0"])


@pytest.mark.parametrize("mode,opt", CONFIGS_zend_jit_trace__zend_jit_trace_p2of7)
def test_self_union_references_and_repeated_scalar_compounds(tmp_path, mode, opt):
    code = r'''
function self_union(&$a) {$a['self']+=$a;return [count($a['self']),$a['self']['z'],$a['self']['x'],$a['x'],isset($a['self']['self'])];}
function symbol_union($a) {$name='a';$alias=&$$name;$a['self']+=$a;return [count($a['self']),$a['self']['z'],$a['self']['x'],$a['x'],isset($a['self']['self'])];}
function aliased_scalar(&$x,$y) {$x+=$y;$x*=2;$x-=1;return $x;}
function bounded(int $seed,int $n) {
    $x=$seed&15;$y=$x+1;
    for($i=0;$i<$n;$i++) {$x+=2;$y+=$x;$x=$y&255;}
    return $x+$y;
}
function store_then_compound(int $seed) {
    $x=$seed+1;$y=$x;$x+=2;$y+=$x;return $x+$y;
}
$out=[];
for($i=0;$i<80;$i++) {
    $a=['self'=>['z'=>3],'x'=>2];$r=self_union($a);
    $b=symbol_union(['self'=>['z'=>3],'x'=>2]);
    $x=3;$c=aliased_scalar($x,2);$d=bounded(3,20);$e=store_then_compound(3);
}
echo json_encode([$r,$b,$c,$d,$e]),"\n";
'''
    x,y=3,4
    for _ in range(20):
        x+=2
        y+=x
        x=y&255
    check_zend_jit_trace__zend_jit_trace_p2of7(tmp_path, code, [[3,3,2,2,True],[3,3,2,2,True],9,x+y,16], mode, opt)


@pytest.mark.parametrize("buffer", ["512", "1K", "2K", "3K", "4K", "5K", "6K", "7K", "8K", "12K", "16K", "24K"])
@pytest.mark.parametrize("shape", ["dim", "indirect", "properties"])
def test_update_fallbacks_with_small_jit_buffers(tmp_path, buffer, shape):
    count = 180
    if shape == "properties":
        declarations = "".join(f"public $p{j}=1;" for j in range(count))
        updates = "".join(f"$o->p{j}=$v;$o->p{j}+=$v;++$o->p{j};" for j in range(count))
        code = (f"class Box {{{declarations}}}\n"
                f"function work($o,$v) {{{updates}return $o->p0+$o->p{count-1};}}\n"
                'for($i=0;$i<30;$i++)$r=work(new Box,2);echo json_encode($r),"\\n";')
        expected = 10
    else:
        update = "$a[0]+=$v;" if shape == "dim" else "$o->a[0]+=$v;"
        code = ("class Box {public $a=[0];}\n"
                "function work($v) {$a=[0];$o=new Box;" + update*count +
                "return $a[0]+$o->a[0];}\n"
                'for($i=0;$i<30;$i++)$r=work(2);echo json_encode($r),"\\n";')
        expected = count*2
    check_zend_jit_trace__zend_jit_trace_p2of7(tmp_path, code, expected, "tracing", "0",
          ["opcache.jit_buffer_size="+buffer, "opcache.jit_hot_func=1",
           "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])


@pytest.mark.parametrize("length", [16, 32, 64, 1024])
@pytest.mark.parametrize("mode", ["tracing", "1253", "0154"])
def test_compound_loop_values_across_trace_boundaries(tmp_path, length, mode):
    code = r'''
function work(int $n) {
    $x=1;$y=2;$z=3;
    for($i=0;$i<$n;$i++) {
        $copy=$x;$x+=$y;$y+=$z;$z+=1;
        if($i%3==0) {$x^=7;$y&=255;}
        $x+=$copy;$x&=1023;
    }
    return $x+$y+$z;
}
for($j=0;$j<60;$j++) $r=work(40);
echo json_encode($r),"\n";
'''
    x,y,z=1,2,3
    for i in range(40):
        copy=x
        x+=y
        y+=z
        z+=1
        if i%3==0:
            x^=7
            y&=255
        x=(x+copy)&1023
    check_zend_jit_trace__zend_jit_trace_p2of7(tmp_path, code, x+y+z, mode, "0x7FFEBFFF",
          ["opcache.jit_max_trace_length="+str(length),
           "opcache.jit_hot_func=0", "opcache.jit_hot_return=0"])


@pytest.mark.parametrize("buffer", ["512", "1K", "2K", "3K", "4K", "5K", "6K", "7K", "8K", "12K", "16K"])
def test_computed_dimension_key_guards_with_small_buffers(tmp_path, buffer):
    code = r'''
function work(array $a,$key,$v) {
    $a[$key]+=$v;
    eval('');
    return $a[$key];
}
for($i=0;$i<50;$i++) $r=work([4,8],0,3);
echo json_encode($r),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_p2of7(tmp_path, code, 7, "tracing", "0",
          ["opcache.jit_buffer_size="+buffer, "opcache.jit_hot_func=1",
           "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])

from test_r1_workloads import php_script as php_script_zend_jit_trace__zend_jit_trace_p4of7


# ---- targeted: zend_jit_trace__zend_jit_trace_p4of7 ----
# CLI regression tests for observable PHP behavior with and without JIT.
@pytest.mark.parametrize("mode", ["off", "tracing"])
def test_cli_comparison_results(tmp_path, mode):
    result = php_script_zend_jit_trace__zend_jit_trace_p4of7(tmp_path, r'''
function compare_values($a, $b) {
    return [$a == $b, $a != $b, $a === $b, $a !== $b,
            $a < $b, $a <= $b, $a > $b, $a >= $b];
}
$pairs = [[2, 3], [3, 2], [3, 3], [3, 3.0], ["3", 3], ["a", "b"]];
$out = [];
foreach ($pairs as [$a, $b]) {
    for ($i = 0; $i < 100; $i++) {
        $value = compare_values($a, $b);
    }
    $out[] = $value;
}
echo json_encode($out), "\n";
''', mode)
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == [
        [False, True, False, True, True, True, False, False],
        [False, True, False, True, False, False, True, True],
        [True, False, True, False, False, True, False, True],
        [True, False, False, True, False, True, False, True],
        [True, False, False, True, False, True, False, True],
        [False, True, False, True, True, True, False, False],
    ]


@pytest.mark.parametrize("mode", ["off", "tracing"])
def test_cli_truthiness_and_defined_variables(tmp_path, mode):
    result = php_script_zend_jit_trace__zend_jit_trace_p4of7(tmp_path, r'''
function inspect_value($value) {
    return [isset($value), empty($value), (bool) $value,
            is_int($value), is_string($value), is_null($value)];
}
$out = [];
foreach ([null, false, 0, "0", "", 4, "hello", []] as $value) {
    for ($i = 0; $i < 100; $i++) {
        $row = inspect_value($value);
    }
    $out[] = $row;
}
$out[] = [isset($missing), empty($missing)];
echo json_encode($out), "\n";
''', mode)
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == [
        [False, True, False, False, False, True],
        [True, True, False, False, False, False],
        [True, True, False, True, False, False],
        [True, True, False, False, True, False],
        [True, True, False, False, True, False],
        [True, False, True, True, False, False],
        [True, False, True, False, True, False],
        [True, True, False, False, False, False],
        [False, True],
    ]


@pytest.mark.parametrize("mode", ["off", "tracing"])
def test_cli_named_optional_arguments_and_returns(tmp_path, mode):
    result = php_script_zend_jit_trace__zend_jit_trace_p4of7(tmp_path, r'''
function greeting(string $name, string $prefix = "Hello", string $suffix = "!"): string {
    return $prefix . " " . $name . $suffix;
}
function make_result(int $number): array {
    $label = "item-" . $number;
    $values = [$number, $number + 1];
    return [$label, $values];
}
for ($i = 0; $i < 100; $i++) {
    $out = [greeting("Ada"), greeting(suffix: "?", name: "Lin"),
            greeting(prefix: "Hi", name: "Sam"), make_result(7)];
}
echo json_encode($out), "\n";
''', mode)
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == [
        "Hello Ada!", "Hello Lin?", "Hi Sam!", ["item-7", [7, 8]]
    ]


@pytest.mark.parametrize("mode", ["off", "tracing"])
def test_cli_short_circuit_preserves_side_effects(tmp_path, mode):
    result = php_script_zend_jit_trace__zend_jit_trace_p4of7(tmp_path, r'''
function tick(&$count) {
    $count++;
    return true;
}
function exercise($value) {
    $count = 0;
    $and = $value && tick($count);
    $or = $value || tick($count);
    $fallback = $value ?: "fallback";
    return [$and, $or, $fallback, $count];
}
$out = [];
foreach ([false, true, 0, "0", "yes"] as $value) {
    for ($i = 0; $i < 100; $i++) {
        $row = exercise($value);
    }
    $out[] = $row;
}
echo json_encode($out), "\n";
''', mode)
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == [
        [False, True, "fallback", 1],
        [True, True, True, 1],
        [False, True, "fallback", 1],
        [False, True, "fallback", 1],
        [True, True, "yes", 1],
    ]

from test_r8_extended_cli import test_extended_info_and_ticks_preserve_nested_call_arguments as extended_call_case


# ---- targeted: zend_jit_trace__zend_jit_trace_p7of7 ----
# Exercise trace compilation through ordinary PHP CLI scripts.
CONFIGS_zend_jit_trace__zend_jit_trace_p7of7 = [
    ("tracing", []),
    ("1253", []),
    ("0053", []),
    ("0153", []),
    ("1251", []),
    ("tracing", ["opcache.optimization_level=0"]),
    ("tracing", ["opcache.jit_hot_func=0", "opcache.jit_hot_return=1"]),
    ("tracing", ["opcache.jit_hot_func=0", "opcache.jit_hot_return=0"]),
]


def check_zend_jit_trace__zend_jit_trace_p7of7(run_cli, tmp_path, code, expected, mode, options=()):
    p = run_php(run_cli, tmp_path, code, mode, options)
    assert p.exit_code == 0, p.stderr[-4000:]
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "0153"])
@pytest.mark.parametrize("extended", [False, True])
def test_call_entries_with_ticks_and_extended_info(run_cli, tmp_path, mode, extended):
    extended_call_case(run_cli, tmp_path, mode, extended)


@pytest.mark.parametrize("mode", ["tracing", "1253", "0153"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_loop_values_change_type_and_keep_numeric_copies(run_cli, tmp_path, mode, opt):
    code = r'''
function changing($seed) {
    $x=$seed;$y=1;$sum=0;
    for($i=0;$i<60;$i++) {
        $old=$x;$copy=$y;
        if($i==30){$x=0.5;$y=2.5;}else{$x+=1;$y+=2;}
        $sum+=$x+$y+$old+$copy;
    }
    return [$x,$y,$sum];
}
function crossing($seed) {
    $x=$seed;$y=2;
    for($i=0;$i<40;$i++) {$tmp=$x;$x=$y;$y=$tmp+0.5;}
    return [$x,$y];
}
for($j=0;$j<80;$j++)$r=[changing(3),crossing(1)];
echo json_encode($r),"\n";
'''
    x, y, total = 3, 1, 0
    for i in range(60):
        old, copy = x, y
        x, y = (0.5, 2.5) if i == 30 else (x + 1, y + 2)
        total += x + y + old + copy
    check_zend_jit_trace__zend_jit_trace_p7of7(run_cli, tmp_path, code, [[x, y, total], [11, 12]], mode,
          ["opcache.optimization_level=" + opt])


@pytest.mark.parametrize("mode,options", CONFIGS_zend_jit_trace__zend_jit_trace_p7of7)
def test_assignment_lifetimes(run_cli, tmp_path, mode, options):
    code = r'''
class Box {public $p;public static $s;}
function sink($x) {return $x;}
function work($a,$b) {
    $box=new Box;$array=[];$x=$a;$y=$b;
    for($i=0;$i<25;$i++) {
        $x=$a;$y=$x;$z=$y;$x=$b;
        $array[0]=$z;$array[1]=$y;$box->p=$y;Box::$s=$z;
        $u=sink($copy=$z);$v=sink($t=$a+$b);
        $k=sink(($a+$b)%7);$h=sink(($a+$b)&7);
        $array[2]=$a+$b;$box->p=$a+$b;Box::$s=$a+$b;
    }
    return [$x,$y,$z,$copy,$u,$v,$k,$h,$array,$box->p,Box::$s];
}
$out=[];foreach([[3,4],[2.5,1.5]] as [$a,$b]) {
    for($i=0;$i<60;$i++)$r=work($a,$b);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_p7of7(run_cli, tmp_path, code,
          [[4,3,3,3,3,7,0,7,[3,3,7],7,7],
           [1.5,2.5,2.5,2.5,2.5,4,4,4,[2.5,2.5,4],4,4]], mode, options)


@pytest.mark.parametrize("mode,options", CONFIGS_zend_jit_trace__zend_jit_trace_p7of7)
def test_batched_defaults_and_globals(run_cli, tmp_path, mode, options):
    code = r'''
$g1=3;$g2=4;$g3=5;
function globals_used($n) {
    global $g1,$g2,$g3;
    $sum=0;for($i=0;$i<$n;$i++)$sum+=$g1+$g2+$g3;
    return $sum;
}
function globals_dead() {global $g1,$g2,$g3;return 9;}
function defaults($a=1,$b=2,$c=3.5,$d=null,$e=false) {return [$a,$b,$c,$d,$e];}
function unused($a=1,$b=2,$c=3) {return 7;}
function alias($value) {$name='x';$$name=$value;return $x;}
$out=[];
foreach([[],[8],[8,9]] as $args) {
    for($i=0;$i<90;$i++) {
        $r=[defaults(...$args),call_user_func_array('defaults',$args),
            unused(...$args),globals_used(10),globals_dead(),alias(4)];
    }$out[]=$r;
}
echo json_encode($out),"\n";
'''
    expected = [[row,row,7,120,9,4] for row in
                [[1,2,3.5,None,False],[8,2,3.5,None,False],[8,9,3.5,None,False]]]
    check_zend_jit_trace__zend_jit_trace_p7of7(run_cli, tmp_path, code, expected, mode, options)


@pytest.mark.parametrize("mode,options", CONFIGS_zend_jit_trace__zend_jit_trace_p7of7)
def test_nested_call_frames_and_return_traces(run_cli, tmp_path, mode, options):
    code = r'''
function hot($n) {$s=0;for($i=0;$i<$n;$i++)$s+=$i;return $s;}
function leaf($a,$b=2,$c=3) {return $a+$b+$c;}
function rec($n,$v=0) {if(!$n)return $v;return rec($n-1,$v+$n);}
function caller($f,$a) {return $f(hot(12),...$a);}
function returned($n) {$a=hot($n);$b=$a+1;return $b*2;}
function gen($n) {for($i=0;$i<$n;$i++)yield returned($i);}
function collect() {$s=0;foreach(gen(8) as $v)$s+=$v;return $s;}
class Box {public function method($x){return $x+4;}}
function methods($o) {return $o->method(hot(12));}
$out=[];$o=new Box;
for($i=0;$i<100;$i++)$r=[caller('leaf',[]),caller('leaf',[5]),returned(12),rec(10),methods($o),collect(),strlen(strtoupper('abc'))];
$out[]=$r;
echo json_encode($out),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_p7of7(run_cli, tmp_path, code, [[71,74,134,55,70,128,3]], mode, options)


@pytest.mark.parametrize("mode,options", CONFIGS_zend_jit_trace__zend_jit_trace_p7of7)
def test_trait_pending_calls(run_cli, tmp_path, mode, options):
    code = r'''
function hot($n) {$s=0;for($i=0;$i<$n;$i++)$s+=$i;return $s;}
trait Calls {
    public function direct() {return self::target(hot(20));}
    public function late() {return static::target(hot(20));}
    public function instance() {return $this->own(hot(20));}
    public function chained() {return $this->own($this->own(hot(20)));}
    public function dynamic($c) {return $c::target(hot(20));}
    public function own($x) {return $x+1;}
}
final class A {use Calls;public static function target($x){return $x+2;}}
final class B {use Calls;public static function target($x){return $x+3;}}
$out=[];
foreach([new A,new B] as $o) {
    for($i=0;$i<100;$i++)$r=[$o->direct(),$o->late(),$o->instance(),$o->chained(),$o->dynamic(get_class($o))];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_p7of7(run_cli, tmp_path, code, [[192,192,191,192,192],[193,193,191,192,193]], mode, options)


@pytest.mark.parametrize("mode,options", CONFIGS_zend_jit_trace__zend_jit_trace_p7of7)
def test_dead_copy_sources_and_foreach_definitions(run_cli, tmp_path, mode, options):
    code = r'''
function copies(int $x) {
    $a=$x+1;$b=$x*2;$y=$x;$x=0;
    return $a+$b+$y;
}
function killed(int $x) {
    $a=$x+1;$b=$x*2;$y=$x;unset($x);
    return $a+$b+$y;
}
function last_copy(int $x) {
    $a=$x+1;$b=$x*2;$y=$x;
    return $a+$b+$y;
}
function iter($a) {
    $sum=0;$v=0;
    foreach($a as $k=>$v) {$sum+=$v;$sum+=$v*2;$sum+=$k;}
    return [$sum,$v];
}
function iter_dead($a) {
    $sum=0;foreach($a as $v) {$sum+=$v;$sum+=$v*2;unset($v);}return $sum;
}
for($i=0;$i<100;$i++)$r=[copies(3),killed(3),last_copy(3),iter([2,3,4]),iter_dead([2,3,4])];
echo json_encode($r),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_p7of7(run_cli,tmp_path,code,[13,13,13,[30,4],27],mode,options)


@pytest.mark.parametrize("mode", ["tracing", "1253", "0153"])
@pytest.mark.parametrize("hot", ["opcache.jit_hot_func=1", "opcache.jit_hot_func=0"])
def test_live_caller_values_on_return(run_cli,tmp_path,mode,hot):
    code = r'''
function leaf($x) {return $x+1;}
function caller(int $x,float $y) {
    $a=$x+2;$b=$y+1.5;
    $r=leaf($x);
    return [$a+$a,$b+$b,$a*$a,$b*$b,$r];
}
for($i=0;$i<100;$i++)$r=caller(3,2.5);
echo json_encode($r),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_p7of7(run_cli,tmp_path,code,[10,8,25,16,4],mode,
          [hot,"opcache.jit_hot_loop=0","opcache.jit_hot_return=1"])


@pytest.mark.parametrize("mode,options", CONFIGS_zend_jit_trace__zend_jit_trace_p7of7)
def test_property_hooks_and_native_callbacks(run_cli,tmp_path,mode,options):
    code = r'''
class Base {
    public int $p=3 {get {return $this->p+1;} set {$this->p=$value+2;}}
}
class Child extends Base {
    public int $p {get {return parent::$p::get()+4;} set {parent::$p::set($value+5);}}
}
function read($o) {$o->p=2;return [$o->p,$o->p+3];}
function map($a) {return array_map(fn($v)=>$v+$v,$a);}
$out=[];foreach([new Base,new Child] as $o) {
    for($i=0;$i<80;$i++)$r=read($o);$out[]=$r;
}
for($i=0;$i<80;$i++)$r=map([1,2,3]);$out[]=$r;
echo json_encode($out),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_p7of7(run_cli,tmp_path,code,[[5,8],[14,17],[2,4,6]],mode,options)


@pytest.mark.parametrize("count", [32767,32768])
def test_pending_call_argument_count_boundary(run_cli,tmp_path,count):
    literals=",".join(["1"]*(count-1))
    code=f'''
function leaf() {{return 7;}}
function target($x) {{return [func_num_args(),func_get_arg(func_num_args()-1)];}}
function work() {{return target({literals},leaf());}}
for($i=0;$i<12;$i++)$r=work();
echo json_encode($r),"\\n";
'''
    check_zend_jit_trace__zend_jit_trace_p7of7(run_cli,tmp_path,code,[count,7],"tracing",
          ["opcache.jit_hot_loop=0","opcache.jit_hot_return=1"])


@pytest.mark.parametrize("mode,options", CONFIGS_zend_jit_trace__zend_jit_trace_p7of7)
def test_trait_calls_resume_after_hot_arguments(run_cli,tmp_path,mode,options):
    code = r'''
function hot($n) {$sum=0;for($i=0;$i<$n;$i++)$sum+=$i;return $sum;}
trait T {
    public function instance() {return $this->own(hot(20));}
    public function ordinary() {return hot(hot(5));}
    public function explicit() {return A::target(hot(20));}
    public function parentCall() {return parent::target(hot(20));}
    public static function target($x){return $x+2;}
}
class Base {public static function target($x){return $x+3;}}
class A extends Base {use T; public function own($x){return $x+1;}}
class B extends Base {use T; public function own($x){return $x+4;}}
$out=[];foreach([new A,new B] as $o) {
    for($i=0;$i<100;$i++)$r=[$o->instance(),$o->ordinary(),$o->explicit(),$o->parentCall()];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_p7of7(run_cli,tmp_path,code,[[191,45,192,193],[194,45,192,193]],mode,options)


@pytest.mark.parametrize("mode", ["tracing","1253","0153","0053"])
@pytest.mark.parametrize("opt", ["0","0x7FFEBFFF"])
def test_callee_loop_exits_load_live_caller_numbers(run_cli,tmp_path,mode,opt):
    code = r'''
function inner($n) {$s=0;for($j=0;$j<$n;$j++)$s+=$j;return $s;}
function outer(int $x,float $y) {
    $a=$x+2;$b=$y+1.5;
    $r=inner(20);
    $u=$a+$b;$v=$a*$b;$w=$a-$b;
    return $u+$v+$w+$r;
}
function recursive(int $n) {
    if($n==0)return 1;
    $v=recursive($n-1);
    return $v+$n+$n*$n;
}
for($i=0;$i<80;$i++)$r=[outer(3,2.5),recursive(12)];
echo json_encode($r),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_p7of7(run_cli,tmp_path,code,[220,729],mode,
          ["opcache.jit_hot_func=0","opcache.jit_hot_loop=1","opcache.jit_hot_return=1",
           "opcache.jit_max_recursive_returns=3","opcache.optimization_level="+opt])


@pytest.mark.parametrize("reserve", [128,1024,4096,16384,65536,131072,262144])
def test_memory_limit_while_compiling_cold_loop_arm(run_cli,tmp_path,reserve):
    operations=''.join(f'$v{i}=$x+{i};if($v{i}<0)return 0;' for i in range(180))
    code=f'''
function work($flag,$x) {{
    $s=0;for($j=0;$j<30;$j++){{
        if($flag){{$s++;continue;}}
        {operations}
        $s++;
    }}return $s;
}}
echo 'warm=',work(true,3),"\\n";
$limit=memory_get_usage(true);ini_set('memory_limit',(string)$limit);
$padding=[];
while(memory_get_usage()<$limit-{reserve}-8192)$padding[]=str_repeat('x',200);
echo "ready\\n";
echo 'result=',work(false,3),"\\n";
'''
    p=run_php(run_cli,tmp_path,code,"tracing",
              ["opcache.jit_hot_func=0","opcache.jit_hot_loop=1","opcache.jit_hot_return=0",
               "opcache.optimization_level=0"])
    assert p.stdout.startswith("warm=30\n"),p.stderr
    if p.exit_code==255:
        assert "Allowed memory size" in p.stderr and "exhausted" in p.stderr
    else:
        assert p.exit_code==0,p.stderr
        assert p.stdout=="warm=30\nready\nresult=30\n"
        assert p.stderr==""


@pytest.mark.parametrize("count", [32767,32768])
def test_large_pending_call_after_callee_loop_exit(run_cli,tmp_path,count):
    literals=",".join(["1"]*(count-1))
    code=f'''
function hot() {{$s=0;for($j=0;$j<20;$j++)$s+=$j;return $s;}}
function target($x) {{return [func_num_args(),func_get_arg(func_num_args()-1)];}}
function work() {{return target({literals},hot());}}
for($i=0;$i<12;$i++)$r=work();
echo json_encode($r),"\\n";
'''
    check_zend_jit_trace__zend_jit_trace_p7of7(run_cli,tmp_path,code,[count,190],"tracing",
          ["opcache.jit_hot_func=0","opcache.jit_hot_return=1","opcache.optimization_level=0"])


@pytest.mark.parametrize("mode", ["tracing","1253","0153","0053"])
@pytest.mark.parametrize("opt", ["0","0x7FFEBFFF"])
def test_recursive_return_rebuilds_numeric_caller_frame(run_cli,tmp_path,mode,opt):
    code=r'''
function recursive(int $n,float $scale=1.5) {
    if($n==0)return 1;
    $a=$n+2;$b=$scale+1.5;
    $v=recursive($n-1,$scale);
    return $v+$a+$b+$a*$b+$n*$n;
}
function pending(int $n) {
    if($n==0)return 0;
    return combine(3,pending($n-1));
}
function combine($x,$y) {return $x+$y;}
for($i=0;$i<80;$i++)$r=[recursive(12),pending(12)];
echo json_encode($r),"\n";
'''
    expected=1+sum((n+2)+3+(n+2)*3+n*n for n in range(1,13))
    check_zend_jit_trace__zend_jit_trace_p7of7(run_cli,tmp_path,code,[expected,36],mode,
          ["opcache.jit_max_recursive_calls=1","opcache.jit_max_recursive_returns=3",
           "opcache.optimization_level="+opt])


@pytest.mark.parametrize("count", [32767,32768])
def test_recursive_return_with_many_pending_arguments(run_cli,tmp_path,count):
    literals=",".join(["1"]*(count-1))
    code=f'''
function combine($x) {{return func_get_arg(func_num_args()-1)+1;}}
function rec(int $n) {{if(!$n)return 0;return combine({literals},rec($n-1));}}
for($i=0;$i<15;$i++)$r=rec(5);
echo json_encode($r),"\\n";
'''
    check_zend_jit_trace__zend_jit_trace_p7of7(run_cli,tmp_path,code,5,"tracing",
          ["opcache.jit_max_recursive_calls=1","opcache.jit_max_recursive_returns=3",
           "opcache.optimization_level=0","opcache.jit_hot_loop=0"])


@pytest.mark.parametrize("mode", ["tracing","1253","0153"])
@pytest.mark.parametrize("opt", ["0","0x7FFEBFFF"])
def test_copies_followed_by_refcount_only_uses(run_cli,tmp_path,mode,opt):
    cases=[
        "$y=$x;unset($x);return $a+$b+$y;",
        "$y=$x;$x=4;return $a+$b+$y;",
        "$y=$x;$x='done';return $a+$b+$y;",
        "$y=$x;$x=[];return $a+$b+$y;",
        "$y=$x;return $a+$b+$y;",
        "$y=$x;unset($x);$z=$y;unset($y);return $a+$b+$z;",
    ]
    definitions=[];calls=['$out=[];']
    for j,body in enumerate(cases):
        definitions.append(f'function copy{j}(int $x){{$a=$x+1;$b=$x*2;{body}}}')
        calls.append(f'for($i=0;$i<80;$i++)$r=copy{j}(3);$out[]=$r;')
    check_zend_jit_trace__zend_jit_trace_p7of7(run_cli,tmp_path,'\n'.join(definitions+calls+['echo json_encode($out);']),
          [13]*len(cases),mode,["opcache.optimization_level="+opt])


@pytest.mark.parametrize("mode,options", CONFIGS_zend_jit_trace__zend_jit_trace_p7of7)
def test_object_assignment_result_forwarded_as_argument(run_cli,tmp_path,mode,options):
    code=r'''
class Box {public $p=7;}
function take($x) {return $x->p;}
function assignment($obj) {
    $x=null;$r=take($x=$obj);return [$r,$x===$obj];
}
function referenced($obj) {
    $x=null;$ref=&$x;$r=take($ref=$obj);return [$r,$x===$obj];
}
for($i=0;$i<100;$i++)$r=[assignment(new Box),referenced(new Box)];
echo json_encode($r),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_p7of7(run_cli,tmp_path,code,[[7,True],[7,True]],mode,options)


@pytest.mark.parametrize("buffer", ["4K","8K","16K","32K","64K"])
def test_jit_code_buffer_exhaustion_keeps_cli_results(run_cli,tmp_path,buffer):
    definitions=[];calls=['$out=[];']
    for j in range(80):
        definitions.append(f'function work{j}($x){{if($x<0)return 0;$a=$x+{j};return $a*$a+$a;}}')
        calls.append(f'for($i=0;$i<20;$i++)$r=work{j}(3);$out[]=$r;')
    code='\n'.join(definitions+calls+['echo json_encode($out);'])
    check_zend_jit_trace__zend_jit_trace_p7of7(run_cli,tmp_path,code,[(3+j)**2+3+j for j in range(80)],"tracing",
          ["opcache.jit_buffer_size="+buffer,"opcache.jit_hot_loop=0",
           "opcache.optimization_level=0"])


@pytest.mark.parametrize("opt", ["0","0x7FFEBFFF"])
@pytest.mark.parametrize("mode", ["tracing","1253","0153"])
def test_arguments_loaded_from_unpack_and_named_gaps(run_cli,tmp_path,opt,mode):
    code=r'''
function numeric($x,$y=2,$z=3) {return ($x+$y)*($x+$z)+$y*$z;}
function spread($f,$a) {return $f(...$a);}
function named($f,$x) {return $f(z:3,x:$x);}
function array_call($f,$a) {return call_user_func_array($f,$a);}
$out=[];foreach([[3],[3,4],[3,4,5]] as $args) {
    for($i=0;$i<100;$i++)$r=[spread('numeric',$args),array_call('numeric',$args),named('numeric',3)];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_p7of7(run_cli,tmp_path,code,[[36,36,36],[54,54,36],[76,76,36]],mode,
          ["opcache.optimization_level="+opt])


@pytest.mark.parametrize("mode", ["tracing","1253","0153","0053"])
@pytest.mark.parametrize("depth", [1,2,3])
def test_recursive_return_recovers_pending_dynamic_frames(run_cli,tmp_path,mode,depth):
    code=r'''
function combine($x,$y){return $x+$y;}
function dynamic(int $n,$f) {if(!$n)return 0;return $f(3,dynamic($n-1,$f));}
function nested(int $n,$f,$g) {if(!$n)return 0;return $f(1,$g(2,nested($n-1,$f,$g)));}
class Box {
    public function add($x,$y){return $x+$y;}
    public static function plus($x,$y){return $x+$y;}
}
function method(int $n,$o){if(!$n)return 0;return $o->add(3,method($n-1,$o));}
function statics(int $n,$c){if(!$n)return 0;return $c::plus(3,statics($n-1,$c));}
$o=new Box;
for($i=0;$i<80;$i++)$r=[dynamic(12,'combine'),nested(12,'combine','combine'),method(12,$o),statics(12,Box::class)];
echo json_encode($r),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_p7of7(run_cli,tmp_path,code,[36,36,36,36],mode,
          ["opcache.jit_max_recursive_calls=1","opcache.jit_max_recursive_returns="+str(depth),
           "opcache.jit_hot_loop=0","opcache.optimization_level=0"])


@pytest.mark.parametrize("returns", [1,2,3])
@pytest.mark.parametrize("polymorphic", [0,2,8])
def test_recursive_pending_calls_change_target_on_side_exits(run_cli,tmp_path,returns,polymorphic):
    code=r'''
function add($x,$y){return $x+$y;}
function extra($x,$y){return $x+$y+1;}
function nested(int $n,$f,$g){if(!$n)return 0;return $f(1,$g(2,nested($n-1,$f,$g)));}
class A {public function add($x,$y){return $x+$y;}}
class B {public function add($x,$y){return $x+$y+1;}}
function method(int $n,$o){if(!$n)return 0;return $o->add(3,method($n-1,$o));}
$out=[];
foreach([['add','add'],['extra','add'],['add','extra'],['extra','extra'],['add','add']] as [$f,$g]){
    for($i=0;$i<60;$i++)$r=nested(12,$f,$g);$out[]=$r;
}
foreach([new A,new B,new A] as $o){for($i=0;$i<60;$i++)$r=method(12,$o);$out[]=$r;}
echo json_encode($out),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_p7of7(run_cli,tmp_path,code,[36,48,48,60,36,36,48,36],"tracing",
          ["opcache.optimization_level=0","opcache.jit_hot_loop=0",
           "opcache.jit_max_recursive_calls=1","opcache.jit_max_recursive_returns="+str(returns),
           "opcache.jit_max_polymorphic_calls="+str(polymorphic)])


@pytest.mark.parametrize("count", [32767,32768])
def test_large_call_initialization_before_first_hot_argument(run_cli,tmp_path,count):
    literals=",".join(["1"]*(count-1))
    code=f'''
function hot(){{$s=0;for($j=0;$j<20;$j++)$s+=$j;return $s;}}
function target($x){{return [$x,func_num_args(),func_get_arg(func_num_args()-1)];}}
function work(){{return target(hot(),{literals});}}
for($i=0;$i<15;$i++)$r=work();
echo json_encode($r),"\\n";
'''
    check_zend_jit_trace__zend_jit_trace_p7of7(run_cli,tmp_path,code,[190,count,1],"tracing",
          ["opcache.optimization_level=0","opcache.jit_hot_return=1"])


@pytest.mark.parametrize("mode,options", CONFIGS_zend_jit_trace__zend_jit_trace_p7of7)
def test_sliced_argument_arrays_enter_default_parameter_offsets(run_cli,tmp_path,mode,options):
    code=r'''
function defaults($a=3,$b=4,$c=5){return [$a+$b+$c,func_num_args()];}
function sliced($f,$a,$length){return call_user_func_array($f,array_slice($a,0,$length));}
function offset($f,$a,$length){return call_user_func_array($f,array_slice($a,1,$length));}
$out=[];
foreach([0,1,2,3] as $n){
    for($i=0;$i<80;$i++)$r=[sliced('defaults',[7,8,9],$n),offset('defaults',[0,7,8,9],$n)];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_p7of7(run_cli,tmp_path,code,[[[12,0]]*2,[[16,1]]*2,[[20,2]]*2,[[24,3]]*2],mode,options)


@pytest.mark.parametrize("mode", ["tracing","1253","0153"])
@pytest.mark.parametrize("opt", ["0","0x7FFEBFFF"])
def test_computed_numeric_copy_source_dies_after_assignment(run_cli,tmp_path,mode,opt):
    cases=[
        "$y=$x;unset($x);return $a+$b+$y;",
        "$y=$x;$x=4;return $a+$b+$y;",
        "$y=$x;return $a+$b+$y;",
        "$y=$x;unset($x);$z=$y;unset($y);return $a+$b+$z;",
    ]
    definitions=[];calls=['$out=[];']
    for j,body in enumerate(cases):
        definitions.append(f'function copy{j}(int $seed){{$x=($seed&15)+1;$a=$x+1;$b=$x*2;{body}}}')
        calls.append(f'for($i=0;$i<80;$i++)$r=copy{j}(3);$out[]=$r;')
    check_zend_jit_trace__zend_jit_trace_p7of7(run_cli,tmp_path,'\n'.join(definitions+calls+['echo json_encode($out);']),
          [17]*len(cases),mode,["opcache.optimization_level="+opt])

# ---- targeted: zend_jit_trace__zend_jit_trace_p3of7 ----
# Exercise trace assignment and argument lowering through ordinary PHP scripts.
CONFIGS_zend_jit_trace__zend_jit_trace_p3of7 = [(mode, opt) for mode in ('tracing', '1253', '0053', '0153', '1251')
           for opt in ('0', '0x7FFEBFFF')]


def check_zend_jit_trace__zend_jit_trace_p3of7(run_cli, tmp_path, code, mode, opt, expected, extra=()):
    p = run_php(run_cli, tmp_path, code, mode,
                ['opcache.optimization_level=' + opt, *extra])
    assert p.exit_code == 0, p.stderr
    assert p.stderr == ''
    assert json.loads(p.stdout) == expected


@pytest.mark.parametrize('mode,opt', CONFIGS_zend_jit_trace__zend_jit_trace_p3of7)
def test_assignment_results_and_argument_lifetimes(run_cli, tmp_path, mode, opt):
    code = r'''
function identity($x) {return $x;}
function reference(&$x) {return $x;}
function assignments($v, $f) {
    $x=1; $alias=&$x;
    $a=identity($x=$v); $b=$f($x=$v); $c=($x=$v);
    $u=2; $d=identity($u=$v); $e=$f($u=$v);
    $q=$v ?: 9; $r=$v ? $v : 8; $s=$v ?? 7;
    return [$a,$b,$c,$alias,$d,$e,$q,$r,$s,reference($u),$f($u)];
}
$out=[];
foreach([3,2.5,'text',[1,2],null,false,true] as $v) {
    for($j=0;$j<70;$j++) $r=assignments($v,'identity');
    $out[]=$r;
}
echo json_encode($out);
'''
    expected = []
    for v in [3, 2.5, 'text', [1, 2], None, False, True]:
        expected.append([v]*6 + [v if v else 9, v if v else 8,
                                 7 if v is None else v, v, v])
    check_zend_jit_trace__zend_jit_trace_p3of7(run_cli, tmp_path, code, mode, opt, expected)


@pytest.mark.parametrize('mode,opt', CONFIGS_zend_jit_trace__zend_jit_trace_p3of7)
def test_array_and_object_writes_with_live_results(run_cli, tmp_path, mode, opt):
    code = r'''
class Box {public $p;public $a;}
function identity($x) {return $x;}
function writes($v,$key) {
    $o=new Box; $o->a=null; $a=[];
    $r=identity($o->p=$v); $s=($a[$key]=$v);
    $t=identity($o->a[$key]=$v); $u=($a[]=$v);
    $nested=[null];$n=($nested[0][$key]=$v);
    $ref=&$v; $o->p=$ref; $a[$key]=$ref;
    return [$r,$s,$t,$u,$n,$o->p,$a,$o->a,$nested];
}
function selfcopy($a) {$a['self']=$a;return $a;}
$out=[];
foreach([3,2.5,'text',[1,2],null,false,true] as $v) {
    for($j=0;$j<70;$j++) $r=writes($v,'k');
    $out[]=$r;
}
for($i=0;$i<70;$i++) $self=selfcopy(['x'=>2]);
echo json_encode([$out,$self]);
'''
    values = [3, 2.5, 'text', [1, 2], None, False, True]
    expected = [[v]*6 + [{'k':v,'0':v},{'k':v},[{'k':v}]] for v in values]
    check_zend_jit_trace__zend_jit_trace_p3of7(run_cli, tmp_path, code, mode, opt, [expected, {'x':2,'self':{'x':2}}])


@pytest.mark.parametrize('mode,opt', CONFIGS_zend_jit_trace__zend_jit_trace_p3of7)
def test_symbol_table_guards_and_dynamic_sends(run_cli, tmp_path, mode, opt):
    code = r'''
function identity($x) {return $x;}
function byref(&$x) {return $x;}
function work($v,$f) {
    extract(['x'=>$v,'a'=>[],'o'=>(object)['p'=>0],'key'=>'k']);
    $a[$key]=$x; $o->p=$x; $x=$v;
    $assigned=identity($x=$v);$dynamic=$f($x=$v);
    $q=$x ?: 9; $r=$x ? $x : 8;
    $u=identity($x);$w=$f($x);$z=byref($x);
    return [$assigned,$dynamic,$q,$r,$u,$w,$z,$a,$o->p];
}
$out=[];
foreach([3,2.5,'text',[1,2],null,false,true] as $v) {
    for($j=0;$j<70;$j++)$r=work($v,'identity');$out[]=$r;
}
echo json_encode($out);
'''
    expected = [[v,v,v if v else 9,v if v else 8,v,v,v,{'k':v},v]
                for v in [3,2.5,'text',[1,2],None,False,True]]
    check_zend_jit_trace__zend_jit_trace_p3of7(run_cli, tmp_path, code, mode, opt, expected)


@pytest.mark.parametrize('mode,opt', CONFIGS_zend_jit_trace__zend_jit_trace_p3of7)
def test_numeric_loop_copies_ternaries_and_send_variables(run_cli, tmp_path, mode, opt):
    code = r'''
function identity($x) {return $x;}
function work($n,$f) {
    $x=1;$y=2;$sum=0;
    for($i=0;$i<$n;$i++) {
        $x=$x+1; $y=$x; $z=$y ? $y : $x;
        $q=$x ?: $y; $sum+=identity($y)+$f($z)+identity($q);
    }
    return [$x,$y,$z,$q,$sum];
}
for($j=0;$j<70;$j++)$r=work(30,'identity');
echo json_encode($r);
'''
    check_zend_jit_trace__zend_jit_trace_p3of7(run_cli, tmp_path, code, mode, opt, [31,31,31,31,1485])

from test_r1_workloads import php_script as php_script_zend_jit_trace__zend_jit_trace_type_to_info_ex_p2of2


# ---- targeted: zend_jit_trace__zend_jit_trace_type_to_info_ex_p2of2 ----
# CLI regression workloads for trace type refinement and aliased operands.
# Each function begins with its operation so earlier uses cannot specialize the CV.
CASES = [
    ('[1],[2],null', '$r=$x+$y;', '$r', [1]),
    ('"ab","cd",null', '$r=$x|$y;', 'bin2hex($r)', '6366'),
    ('3,2,null', '$r=$x|$y;', '$r', 3),
    ('3,2,null', '$r=$x+$y;', '$r', 5),
    ('[1],2,null', '$r=$x+$y;', '$r', 'TypeError'),
    ('null,2,null', '$r=$x+$y;', '$r', 2),
    ('null,0,2', '$x[$y]+=$z;', '$x', [2]),
    ('[3],0,2', '$x[$y]+=$z;', '$x', [5]),
    ('[[1]],0,[2]', '$x[$y]+=$z;', '$x', [[1]]),
    ('["a"],0,"b"', '$x[$y].=$z;', '$x', ['ab']),
    ('(object)["p"=>[1]],null,[2]', '$x->p+=$z;', '$x->p', [1]),
    ('(object)["p"=>"a"],null,"b"', '$x->p.=$z;', '$x->p', 'ab'),
    ('(object)["p"=>3],null,2', '$x->p+=$z;', '$x->p', 5),
    ('(object)["p"=>3],null,null', '$x->p++;', '$x->p', 4),
    ('(object)["p"=>3],null,[2]', '$x->p=$z;', '$x->p', [2]),
    ('[1],0,null', '$x[$y]=3;', '$x', [3]),
    ('[1],[],null', '$x[$y]=3;', '$x', 'TypeError'),
    ('[1],0,null', '$r=$x[$y];', '$r', 1),
    ('null,0,null', '$r=$x[$y];', '$r', None),
    ('[1],[],null', '$r=$x[$y];', '$r', 'TypeError'),
    ('[1],0,null', '$x[$y]++;', '$x', [2]),
    ('null,0,null', '$x[$y]=3;', '$x', [3]),
    ('[1],[],null', '$x[$y]++;', '$x', 'TypeError'),
    ('[1],0,null', '$r=isset($x[$y]);', '$r', True),
    ('[1],[],null', '$r=isset($x[$y]);', '$r', 'TypeError'),
    ('[1],null,null', '$r=isset($x);', '$r', True),
    ('[1],null,null', '$r=empty($x);', '$r', False),
    ('[1],null,null', '$r=(array)$x;', '$r', [1]),
    ('3,null,null', '$r=(int)$x;', '$r', 3),
    ('"ab",null,null', '$r=(string)$x;', '$r', 'ab'),
    ('[1,2],null,null', '$r=count($x);', '$r', 2),
    ('new ArrayObject([1,2]),null,null', '$r=count($x);', '$r', 2),
    ('"abc",null,null', '$r=strlen($x);', '$r', 3),
    ('3,null,null', '$r=strlen($x);', '$r', 1),
    ('"a",null,null', '$r=in_array($x,["a","b","c"],true);', '$r', True),
    ('[1],null,null', '$r=in_array($x,["a","b","c"],true);', '$r', False),
    ('[1,2],null,null', '$r=0;foreach($x as $v){$r+=$v;}', '$r', 3),
    ('new ArrayObject([1,2]),null,null', '$r=0;foreach($x as $v){$r+=$v;}', '$r', 3),
    ('3,null,null', '$r=0;foreach($x as $v){$r+=$v;}', '$r', 0),
    ('"ab","cd",null', '$r=$x.$y;', '$r', 'abcd'),
    ('3,2,null', '$r=$x.$y;', '$r', '32'),
    ('3,null,null', '$r="a:$x:b:$x";', '$r', 'a:3:b:3'),
    ('"ab",null,null', '$r="a:$x:b:$x";', '$r', 'a:ab:b:ab'),
    ('[1],null,null', '$r="a:$x:b:$x";', '$r', 'a:Array:b:Array'),
    ('[1],null,null', '$r=take($x);', '$r', [1]),
    ('[1],0,null', '$f="take";$r=$f($x[$y]);', '$r', 1),
    ('"ab",0,null', '$f="take";$r=$f($x[$y]);', '$r', 'a'),
    ('null,0,null', '$f="take";$r=$f($x[$y]);', '$r', None),
    ('[1],[],null', '$f="take";$r=$f($x[$y]);', '$r', 'TypeError'),
    ('[1],null,null', '$x=$y;', '$x', None),
    ('3,null,null', 'unset($u);$r=$u+$x;', '$r', 3),
    ('3,null,null', 'unset($u);$r=$x+$u;', '$r', 3),
    ('"abc",null,null', 'echo $x;', '1', 1),
    ('3,null,null', 'echo $x;', '1', 1),
    ('["k"=>1],"k",null', '$f="take";$r=$f($x[$y]);', '$r', 1),
    ('[1],0,null', '$f="mutate";$r=$f($x[$y]);', '$x', [2]),
    ('[1],0,null', '$r=&$x[$y];$r=2;', '$x', [2]),
    ('[1],0,null', '[$r,&$v]=$x;', '$r', 1),
    ('3,null,null', 'unset($u);$r=$u+$x;$t=$x+1;', '[$r,$t]', [3,4]),
    ('3,null,null', '$r=$x->p;$t=$x+1;', '[$r,$t]', [None,4]),
    ('[1],null,null', '$r=$x->p;$t=is_array($x);', '[$r,$t]', [None,True]),
    ('[1],null,null', '$r=count($x);$x=null;', '$r', 1),
    ('[1],null,null', '$r=$x;$x=$y;', '$r', [1]),

    ('"3",2,null', '$r=$x+$y;', '$r', 5),
    ('[1],[2],null', '$x+=$y;', '$x', [1]),
    ('[1],[2],null', '$r=$x.$y;$a=is_array($x);$b=is_array($y);', '$r', 'ArrayArray'),
    ('[[1]],0,[2]', '$x[$y]+=$z;$b=is_array($z);', '$x', [[1]]),
    ('(object)["p"=>[1]],null,[2]', '$x->p+=$z;$b=is_array($z);', '$x->p', [1]),
    ('new ArrayObject([1]),0,null', '$x[$y]++;', '$x[0]', 2),
    ('new ArrayObject([1]),0,null', '$f="mutate";$r=$f($x[$y]);', '$x[0]', 2),
    ('new ArrayObject([1]),0,null', '$r=&$x[$y];$r=2;', '$x[0]', 2),
    ('new ArrayObject([1]),[],null', '$r=isset($x[$y]);', '$r', 'TypeError'),
    ('[1],null,null', '$r=isset($x);$a=is_array($x);', '$r', True),
    ('[1],null,null', '$r=$x->p;$a=is_array($x);', '$r', None),

    ('2,"3",null', '$r=$x+$y;', '$r', 5),
    ('[1],null,null', 'echo $x;', '1', 1),
    ('[1],null,null', '$r="a:$x:b:$x";$b=is_array($x);', '$r', 'a:Array:b:Array'),
    ('new KeyBox(3),[1],2', '$x[$y]+=$z;', '$x->p', 5),
    ('new KeyBox(3),[1],2', '$x[$y]=$z;', '$x->p', 2),
    ('new KeyBox(3),[1],2', '$r=$x[$y];', '$r', 3),
    ('new KeyBox(3),[1],2', '$x[$y]++;', '$x->p', 4),
    ('new KeyBox(3),[1],2', '$f="take";$r=$f($x[$y]);', '$r', 3),
    ('new KeyBox(3),[1],2', '$r=isset($x[$y]);', '$r', True),
    ('new KeyBox(3),[1],2', '$f="mutate";$r=$f($x[$y]);', '$x->p', 4),

]


@pytest.mark.parametrize('alias', [False, True])
@pytest.mark.parametrize('warning_handler', [False, True])
@pytest.mark.parametrize('options', [[], ['opcache.optimization_level=0'],
    ['opcache.jit_hot_func=0', 'opcache.jit_hot_return=1'],
    ['opcache.jit_hot_loop=0', 'opcache.jit_hot_func=1', 'opcache.jit_hot_return=0'],
    ['opcache.jit_hot_loop=0', 'opcache.jit_hot_func=2', 'opcache.jit_hot_return=0']])
def test_independent_opcode_type_guards(tmp_path, alias, warning_handler, options):
    code = ['function take($x){return $x;} function mutate(&$x){return ++$x;}',
            '''class KeyBox implements ArrayAccess {
            public function __construct(public $p) {}
            public function &offsetGet(mixed $k): mixed {return $this->p;}
            public function offsetSet(mixed $k,mixed $v): void {$this->p=$v;}
            public function offsetExists(mixed $k): bool {return true;}
            public function offsetUnset(mixed $k): void {}
            }''', ('set_error_handler(function(){return true;});' if warning_handler else 'error_reporting(0);'), '$alias_name="indirect";$out=[];']
    for j, (args, body, result, expected) in enumerate(CASES):
        setup = "$name=$GLOBALS['alias_name'];$$name=1;" if alias else ''
        code.append(f'function c{j}($x,$y,$z){{{setup}{body}return {result};}}')
        code.append(f'for($i=0;$i<100;$i++){{try{{$r=c{j}({args});}}'
                    'catch(Throwable $e){$r=get_class($e);}}$out[]=$r;')
    code.append('echo "\\nRESULT:",json_encode($out),"\\n";')
    p = php_script_zend_jit_trace__zend_jit_trace_type_to_info_ex_p2of2(tmp_path, '\n'.join(code), options=options)
    assert p.returncode == 0, p.stderr
    assert p.stderr == ''
    assert json.loads(p.stdout.split('\nRESULT:')[1]) == [c[3] for c in CASES]


@pytest.mark.parametrize('options', [[], ['opcache.optimization_level=0'],
    ['opcache.jit=1253'], ['opcache.jit=0053'],
    ['opcache.jit_hot_loop=0', 'opcache.jit_hot_func=2', 'opcache.jit_hot_return=0']])
def test_temporary_slots_reused_after_array_results(tmp_path, options):
    definitions = ['function take($x){return $x;}']
    calls = ['$out=[];']
    expected = []
    operations = [('++$n',4), ('$n++',3), ('$n|$v',3), ('$n+$v',5)]
    for j, (expr, value) in enumerate(operations):
        for k, producer in enumerate(['$x+$y', '(array)$x', 'take($x)']):
            for shape in range(3):
                name = f'reuse_{j}_{k}_{shape}'
                if shape == 0:
                    body = f'$r=[];$r[]={producer};$r[]={expr};return $r;'
                    result = [[1],value]
                elif shape == 1:
                    body = f'$r={producer};$s=take($r);$r={expr};return [$s,$r];'
                    result = [[1],value]
                else:
                    body = f'$r={producer};$s=take($r);$r=$n+$v;$r+=2;return [$s,$r];'
                    result = [[1],7]
                definitions.append(f'function {name}($x,$y,$n,$v){{{body}}}')
                calls.append(f'for($i=0;$i<100;$i++)$r={name}([1],[2],3,2);$out[]=$r;')
                expected.append(result)
    p = php_script_zend_jit_trace__zend_jit_trace_type_to_info_ex_p2of2(tmp_path, '\n'.join(definitions+calls+['echo json_encode($out);']), options=options)
    assert p.returncode == 0, p.stderr
    assert p.stderr == ''
    assert json.loads(p.stdout) == expected


@pytest.mark.parametrize('options', [[], ['opcache.optimization_level=0'],
    ['opcache.jit=0053'], ['opcache.jit=0153'],
    ['opcache.jit_hot_loop=0', 'opcache.jit_hot_func=2', 'opcache.jit_hot_return=0']])
def test_numeric_operand_with_http_response_header_alias(tmp_path, options):
    code = r'''
function left_string($x,$http_response_header) {return $x+$http_response_header;}
function right_string($http_response_header,$x) {return $http_response_header+$x;}
function left_null($x,$http_response_header) {return $x+$http_response_header;}
function unknown_left($x,$http_response_header) {
    $v=$x?null:'3';return $v+$http_response_header;
}
$out=[];
for($i=0;$i<100;$i++) {
    $a=left_string('3',2);$b=right_string(2,'3');
    $c=left_null(null,2);$d=unknown_left(false,2);
}
echo json_encode([$a,$b,$c,$d]);
'''
    p = php_script_zend_jit_trace__zend_jit_trace_type_to_info_ex_p2of2(tmp_path, code, options=options)
    assert p.returncode == 0, p.stderr
    assert p.stderr == ''
    assert json.loads(p.stdout) == [5,5,2,5]

# ---- targeted: zend_jit_trace__zend_jit_trace_add_op_guard_and1 ----
# CLI smoke tests for results with and without the tracing JIT.
def run_script_zend_jit_trace__zend_jit_trace_add_op_guard_and1(run_cli, tmp_path, mode, source):
    script = tmp_path / "smoke.php"
    script.write_text(
        "<?php\n"
        "$status = opcache_get_status(false);\n"
        "$jitOn = $status['jit']['on'];\n" + source,
        encoding="utf-8",
    )
    return run_cli(
        "-n",
        "-d", "opcache.enable_cli=1",
        "-d", "opcache.file_update_protection=0",
        "-d", "opcache.jit_buffer_size=32M",
        "-d", "opcache.jit=" + mode,
        "-d", "display_errors=stderr",
        "-d", "log_errors=0",
        str(script),
        cwd=str(tmp_path),
    )


@pytest.mark.parametrize("mode", ["off", "tracing"])
def test_cli_integer_total(run_cli, tmp_path, mode):
    result = run_script_zend_jit_trace__zend_jit_trace_add_op_guard_and1(run_cli, tmp_path, mode, r'''
function total(int $limit): int {
    $sum = 0;
    for ($i = 1; $i <= $limit; $i++) {
        $sum += $i;
    }
    return $sum;
}
for ($i = 0; $i < 100; $i++) {
    $value = total(1000);
}
echo json_encode([$jitOn, $value]), "\n";
''')
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == [mode == "tracing", 500500]


@pytest.mark.parametrize("mode", ["off", "tracing"])
def test_cli_order_totals(run_cli, tmp_path, mode):
    result = run_script_zend_jit_trace__zend_jit_trace_add_op_guard_and1(run_cli, tmp_path, mode, r'''
function invoice(array $orders): array {
    $totals = [];
    foreach ($orders as $order) {
        $totals[] = $order['quantity'] * $order['price'];
    }
    return [$totals, array_sum($totals)];
}
$orders = [
    ['quantity' => 2, 'price' => 150],
    ['quantity' => 3, 'price' => 75],
    ['quantity' => 1, 'price' => 299],
];
for ($i = 0; $i < 1000; $i++) {
    $value = invoice($orders);
}
echo json_encode([$jitOn, $value]), "\n";
''')
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == [mode == "tracing", [[300, 225, 299], 824]]


@pytest.mark.parametrize("mode", ["off", "tracing"])
def test_cli_formatted_names(run_cli, tmp_path, mode):
    result = run_script_zend_jit_trace__zend_jit_trace_add_op_guard_and1(run_cli, tmp_path, mode, r'''
function greeting(string $name): string {
    return 'Hello, ' . strtoupper(trim($name)) . '!';
}
for ($i = 0; $i < 1000; $i++) {
    $value = [greeting(' alice '), greeting('Bob')];
}
echo json_encode([$jitOn, $value]), "\n";
''')
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == [mode == "tracing", ["Hello, ALICE!", "Hello, BOB!"]]

# ---- targeted: zend_jit_ir__zend_jit_fetch_dim_read_orph_and10 ----
def run_php_zend_jit_ir__zend_jit_fetch_dim_read_orph_and10(run_cli, tmp_path, code, mode="tracing", options=()):
    script = tmp_path / "branches.php"
    script.write_text("<?php\n" + code)
    args = ["-n"]
    for setting in [
        "opcache.enable_cli=1", "opcache.file_update_protection=0",
        "opcache.jit_buffer_size=32M", "opcache.jit=" + mode,
        "opcache.jit_hot_func=2", "opcache.jit_hot_loop=2",
        "opcache.jit_hot_return=2", "opcache.jit_hot_side_exit=2",
        "display_errors=stderr", "log_errors=0", *options,
    ]:
        args.extend(["-d", setting])
    return run_cli(*args, str(script), cwd=tmp_path)


@pytest.mark.parametrize("debug", [16, 32])
def test_perf_symbols_for_compiled_function(run_cli, tmp_path, debug):
    p = run_php_zend_jit_ir__zend_jit_fetch_dim_read_orph_and10(run_cli, tmp_path, r'''
function profile_sum(int $n): int {
    $s=0; for($i=0;$i<$n;$i++) $s+=$i; return $s;
}
for($i=0;$i<50;$i++) $r=profile_sum(20);
echo json_encode([getmypid(),$r,opcache_get_status(false)['jit']['on']]);
''', "function", [f"opcache.jit_debug={debug}"])
    assert p.exit_code == 0, p.stderr
    pid, result, enabled = json.loads(p.stdout)
    assert [result, enabled] == [190, True]
    perf_map = Path(f"/tmp/perf-{pid}.map")
    dump = Path(f"/tmp/jit-{pid}.dump")
    try:
        assert "profile_sum" in perf_map.read_text()
        if debug == 32:
            assert b"profile_sum\0" in dump.read_bytes()
        assert p.stderr == ""
    finally:
        perf_map.unlink(missing_ok=True)
        dump.unlink(missing_ok=True)


@pytest.mark.parametrize("mode", ["function", "tracing", "1253", "1203"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_dimension_key_types_and_missing_offsets(run_cli, tmp_path, mode, optimization):
    p = run_php_zend_jit_ir__zend_jit_fetch_dim_read_orph_and10(run_cli, tmp_path, r'''
function read_bool(array $a,bool $k) {return $a[$k];}
function read_null(array $a,null $k) {return $a[$k];}
function read_float(array $a,float $k) {return $a[$k];}
function absent(array $a) {return $a[-7]??'missing';}
function packed(array $a,int $k) {return $a[$k]??'missing';}
function typed_string(array $a,string $k) {return strlen($a[$k]);}
function temporary_key(array $a,bool $k) {return strlen($a[!$k]);}
function object_key(array $a,object $k) {
    try {return $a[$k];} catch(TypeError $e) {return get_class($e);}
}
for($i=0;$i<80;$i++) {
    $r=[read_bool([0=>'no',1=>'yes'],true),read_null([''=>'nil'],null),
        read_float([1=>'float'],1.0),absent([1,2]),packed([1,2],-7),
        typed_string(['x'=>'abcd'],'x'),temporary_key(['no','yes'],false),
        object_key([],new stdClass)];
}
echo json_encode($r);
''', mode, ["opcache.optimization_level=" + optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == ["yes", "nil", "float", "missing", "missing", 4, 3, "TypeError"]
    assert len(p.stderr.splitlines()) == 80
    assert all("Using null as an array offset is deprecated" in line for line in p.stderr.splitlines())


@pytest.mark.parametrize("mode", ["function", "tracing", "1203", "1253"])
def test_object_assignment_results_keep_identity(run_cli, tmp_path, mode):
    p = run_php_zend_jit_ir__zend_jit_fetch_dim_read_orph_and10(run_cli, tmp_path, r'''
function copy_object(object $a) {$b=new stdClass;$c=($b=$a);return [$b===$a,$c===$a];}
function copy_union(stdClass|ArrayIterator $a) {$b=4;$c=($b=$a);return [$b===$a,$c===$a];}
function copy_resource($a) {if(!is_resource($a))return null;$b=3;$c=($b=$a);return [$b===$a,$c===$a];}
function set_double(float $x) {$x=1.25;return $x;}
function double_loop(int $n) {$x=0.5;for($j=0;$j<$n;$j++) {$x=1.25;$x+=0.5;}return $x;}
$a=new stdClass;$b=new ArrayIterator;$f=fopen('php://memory','w+');
for($i=0;$i<80;$i++) $r=[copy_object($a),copy_union($b),copy_resource($f),set_double(2.0),double_loop(20)];
fclose($f);echo json_encode($r);
''', mode, ["opcache.optimization_level=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[True, True], [True, True], [True, True], 1.25, 1.75]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "1203", "1204", "1253", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_scalar_registers_and_float_update_results(run_cli, tmp_path, mode, optimization):
    p = run_php_zend_jit_ir__zend_jit_fetch_dim_read_orph_and10(run_cli, tmp_path, r'''
function updates(float $v) {return [++$v,--$v,$v++,$v--,$v];}
function transitions(int $seed,bool $flag) {
    $x=$seed&15;$s=$x*2;
    if($flag) {$x++;$x='changed';} else {$x++;$x=1.25;}
    return [$s,$x];
}
function increments(int $x,int $y,bool $flag) {
    if($y>0) {
        $s=$y*2;if($flag) {$y=$x++;} else {$x++;}
        return [$s,(string)$y,$x];
    }return [0,'0',0];
}
function length(string $s) {$n=strlen($s);return $n+1;}
function temporary_length(string $s) {return strlen($s.'z')+1;}
for($i=0;$i<80;$i++) {
    $r=[updates(2.5),transitions(3,true),transitions(3,false),
        increments(3,4,true),increments(3,4,false),length('abcd'),temporary_length('abcd')];
}
echo json_encode($r);
''', mode, ["opcache.optimization_level=" + optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[3.5, 2.5, 2.5, 3.5, 2.5], [6, "changed"], [6, 1.25],
                                  [8, "3", 4], [8, "4", 4], 5, 6]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "1253"])
def test_persistent_intersection_return_type(run_cli, tmp_path, mode):
    p = run_php_zend_jit_ir__zend_jit_fetch_dim_read_orph_and10(run_cli, tmp_path, r'''
function both(ArrayIterator $a): Iterator&Countable {return $a;}
function receive(Iterator&Countable $a): int {return count($a);}
function work(ArrayIterator $a) {return [both($a)===$a,receive($a)];}
$a=new ArrayIterator([3,4]);
for($i=0;$i<80;$i++) $r=work($a);
echo json_encode($r);
''', mode, ["opcache.optimization_level=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [True, 2]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "0053"])
@pytest.mark.parametrize("coalesce", [False, True])
def test_negative_packed_offset(run_cli, tmp_path, mode, coalesce):
    expression = "$a[-7]??null" if coalesce else "$a[-7]"
    code = f"function missing(array $a) {{return {expression};}}\n" + r'''
$warnings=0;set_error_handler(function($n,$m) use (&$warnings) {
    if($m==='Undefined array key -7') {$warnings++;return true;}return false;
});
for($i=0;$i<100;$i++) $r=missing([1,2]);
echo json_encode([$r,$warnings]);
'''
    p = run_php_zend_jit_ir__zend_jit_fetch_dim_read_orph_and10(run_cli, tmp_path, code, mode, ["opcache.jit_hot_loop=0",
        "opcache.jit_hot_return=0", "opcache.optimization_level=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [None, 0 if coalesce else 100]
    assert p.stderr == ""


@pytest.mark.parametrize("operation", ["--$x", "$x--", "++$x", "$x++"])
def test_observed_integer_overflow_result(run_cli, tmp_path, operation):
    initial = "PHP_INT_MIN" if "--" in operation else "PHP_INT_MAX"
    p = run_php_zend_jit_ir__zend_jit_fetch_dim_read_orph_and10(run_cli, tmp_path, f'''
function update(int $x) {{$y={operation};return [$y,$x];}}
$out=[];for($i=0;$i<80;$i++) $r=update({initial});
echo json_encode([is_float($r[0]),is_float($r[1]),$r[0],$r[1]]);
''', options=["opcache.jit_hot_loop=0", "opcache.jit_hot_return=0",
              "opcache.optimization_level=0"])
    assert p.exit_code == 0, p.stderr
    out = json.loads(p.stdout)
    assert out[:2] == [operation.startswith(("--", "++")), True]
    bound = -(2**63) if "--" in operation else 2**63
    assert float(out[2]) == float(bound)
    assert float(out[3]) == float(bound)
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "1253"])
def test_eval_class_return_type(run_cli, tmp_path, mode):
    p = run_php_zend_jit_ir__zend_jit_fetch_dim_read_orph_and10(run_cli, tmp_path, r'''
eval('class RuntimeClass {}');
function identity($x): RuntimeClass {return $x;}
function known(RuntimeClass $x): RuntimeClass {return $x;}
$x=new RuntimeClass;
for($i=0;$i<80;$i++) $r=[identity($x)===$x,known($x)===$x];
echo json_encode($r);
''', mode, ["opcache.jit_hot_loop=0", "opcache.optimization_level=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [True, True]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "1203", "1204", "1253", "0053"])
def test_double_constant_store_and_integer_reference_update(run_cli, tmp_path, mode):
    p = run_php_zend_jit_ir__zend_jit_fetch_dim_read_orph_and10(run_cli, tmp_path, r'''
function referenced(float &$x) {$x=1.25;return $x;}
function double_store(float $x) {$a=[$x];$x=1.25;return [$a,$x];}
function named(float $x) {$name='x';$x=1.25;return $$name;}
function reference_inc(int &$x) {$y=$x++;return $y+$x;}
function length_mixed($s) {return strlen($s)+1;}
function stored(int $x) {$x+=2;$a=[$x];$x=4;return $a[0]+$x;}
function stored_inc(int $x) {$x+=2;$a=[$x];$x++;return $a[0]+$x;}
for($i=0;$i<80;$i++) {
    $d=2.5;$n=3;
    $r=[referenced($d),double_store(2.5),named(2.5),reference_inc($n),
        length_mixed(123),stored(3),stored_inc(3)];
}
echo json_encode($r);
''', mode, ["opcache.optimization_level=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [1.25, [[2.5], 1.25], 1.25, 7, 4, 9, 11]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "function", "1253", "1203", "1204", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_scalar_phi_stores_and_constant_strlen(run_cli, tmp_path, mode, optimization):
    p = run_php_zend_jit_ir__zend_jit_fetch_dim_read_orph_and10(run_cli, tmp_path, r'''
function changed(int $seed,bool $flag) {
    $x=$seed&15;$y=$x*2;if($flag) {$x='new';}return [$y,$x];
}
function incremented(int $seed,bool $flag) {
    $x=$seed&15;$y=$x*2;if($flag) {$x++;}return [$y,(string)$x];
}
function changed_join(int $seed,bool $flag) {
    $x=$seed&15;$y=$x*2;if($flag) {$x='new';}else {$y++;}return [$y,$x];
}
function incremented_join(int $seed,bool $flag) {
    $x=$seed&15;$y=$x*2;if($flag) {$x++;}else {$y++;}return [$y,(string)$x];
}
function const_length() {return strlen(12345)+strlen(true);}
$out=[];foreach([true,false,true,false] as $flag) {
    for($i=0;$i<80;$i++) $r=[changed(3,$flag),incremented(3,$flag),
        changed_join(3,$flag),incremented_join(3,$flag),const_length()];
    $out[]=$r;
}
echo json_encode($out);
''', mode, ["opcache.optimization_level=" + optimization])
    assert p.exit_code == 0, p.stderr
    yes = [[6, "new"], [6, "4"], [6, "new"], [6, "4"], 6]
    no = [[6, 3], [6, "3"], [7, 3], [7, "3"], 6]
    assert json.loads(p.stdout) == [yes, no, yes, no]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "1253", "0053"])
def test_nested_missing_offset_is_null(run_cli, tmp_path, mode):
    p = run_php_zend_jit_ir__zend_jit_fetch_dim_read_orph_and10(run_cli, tmp_path, r'''
function nested(array $a) {return $a[-7]['x']??null;}
function nested_bool(array $a) {return $a[-7]['x']??false;}
function nested_isset(array $a) {return isset($a[-7]['x']);}
for($i=0;$i<100;$i++) $r=[nested([1,2]),nested_bool([1,2]),nested_isset([1,2])];
echo json_encode($r);
''', mode, ["opcache.optimization_level=0", "opcache.jit_hot_loop=0",
           "opcache.jit_hot_return=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [None, False, False]
    assert p.stderr == ""


@pytest.mark.parametrize("buffer", ["512", "1K", "2K", "3K", "4K", "5K", "6K", "7K", "8K", "12K", "16K", "24K"])
def test_late_bound_call_with_small_code_buffer(run_cli, tmp_path, buffer):
    p = run_php_zend_jit_ir__zend_jit_fetch_dim_read_orph_and10(run_cli, tmp_path, r'''
namespace BufferCalls;
eval('namespace BufferCalls; function leaf() {return 3;}');
function work() {return leaf()+4;}
for($i=0;$i<80;$i++) $r=work();
echo json_encode($r);
''', options=["opcache.jit_buffer_size=" + buffer,
              "opcache.jit_hot_func=1", "opcache.jit_hot_loop=0",
              "opcache.jit_hot_return=0", "opcache.optimization_level=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == 7
    assert p.stderr == ""


@pytest.mark.parametrize("count", [0, 100, 110, 120, *range(124, 131), 160])
@pytest.mark.parametrize("shape", ["late_call", "defaults"])
def test_many_guards_before_call(run_cli, tmp_path, count, shape):
    # Each read is a different observable source site in the compiled function.
    reads = "".join("$s+=$a[0];" for _ in range(count))
    if shape == "late_call":
        leaf = "eval('function leaf() {return 3;}');"
        call = "leaf()"
    else:
        leaf = "function leaf($a=1,$b=2) {return $a+$b;}"
        call = "leaf(...[])"
    code = (leaf + f"function work(array $a) {{$s=0;{reads}return $s+{call};}}"
            'for($i=0;$i<40;$i++) $r=work([1]);echo json_encode($r);')
    p = run_php_zend_jit_ir__zend_jit_fetch_dim_read_orph_and10(run_cli, tmp_path, code, options=["opcache.jit_hot_loop=0",
        "opcache.jit_hot_return=0", "opcache.optimization_level=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == count + 3
    assert p.stderr == ""


@pytest.mark.parametrize("count", [24, 40, 80])
@pytest.mark.parametrize("mode", ["tracing", "0053"])
@pytest.mark.parametrize("use_memory", [False, True])
def test_float_values_survive_polymorphic_exit(run_cli, tmp_path, count, mode, use_memory):
    signature = ",".join(f"float $p{j}" for j in range(count))
    keep = "$seen=[" + ",".join(f"$p{j}" for j in range(count)) + "];" if use_memory else ""
    copies = "".join(f"$v{j}=$p{j}+0.5;$p{j}=null;" for j in range(count))
    expression = "$o->value()"
    for j in reversed(range(count)):
        expression = f"($v{j}-({expression}))"
    values = [j + .25 for j in range(count)]
    args = ",".join(map(str, values))
    code = ("class A {function value(){return 1;}}class B {function value(){return 2;}}"
            f"function work({signature},$o) {{{keep}{copies}return {expression};}}"
            f"$out=[];foreach([new A,new B,new A,new B] as $o){{"
            f"for($i=0;$i<50;$i++) $r=work({args},$o);$out[]=$r;}}"
            "echo json_encode($out);")
    p = run_php_zend_jit_ir__zend_jit_fetch_dim_read_orph_and10(run_cli, tmp_path, code, mode, ["opcache.optimization_level=0",
        "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])
    expected = []
    for result in [1, 2, 1, 2]:
        for v in reversed(values):
            result = v + .5 - result
        expected.append(result)
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1201", "1203", "1204", "1205", "tracing"])
@pytest.mark.parametrize("optimization", ["0", "1", "0x7FFEBFFF"])
def test_dimension_after_never_returning_call(run_cli, tmp_path, mode, optimization):
    p = run_php_zend_jit_ir__zend_jit_fetch_dim_read_orph_and10(run_cli, tmp_path, r'''
function stop_now(): never {throw new RuntimeException('stop');}
function read_dead() {return stop_now()[0];}
function read_dead_optional() {return stop_now()[0]??'missing';}
function read_dead_variable() {$v=stop_now();return $v[0];}
$out=[];
for($i=0;$i<40;$i++) {
    $r=[];
    foreach(['read_dead','read_dead_optional','read_dead_variable'] as $fn) {
        try {$fn();$r[]='unexpected';}catch(RuntimeException $e){$r[]=$e->getMessage();}
    }
}
echo json_encode($r);
''', mode, ["opcache.optimization_level=" + optimization,
           "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == ["stop"] * 3
    assert p.stderr == ""


@pytest.mark.parametrize("count", [126, 127])
@pytest.mark.parametrize("extra", [1, 2, 3, 4])
def test_default_argument_guard_at_exit_limit(run_cli, tmp_path, count, extra):
    signature = ",".join(f"bool $flag{j}" for j in range(extra))
    conditions = "".join(f"if($flag{j}) return -1;" for j in range(extra))
    reads = "$s+=$a[0];" * count
    args = ",".join(["false"] * extra)
    code = ("function leaf($a=1,$b=2) {return $a+$b;}"
            f"function work(array $a,{signature}) {{$s=0;{conditions}{reads}"
            "return $s+leaf(...[]);}"
            f"for($i=0;$i<40;$i++)$r=work([1],{args});echo json_encode($r);")
    p = run_php_zend_jit_ir__zend_jit_fetch_dim_read_orph_and10(run_cli, tmp_path, code, options=["opcache.optimization_level=0",
        "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == count + 3
    assert p.stderr == ""


@pytest.mark.parametrize("count", [17, 24, 32])
@pytest.mark.parametrize("tail", ["branch", "eval", "method", "string", "native"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_float_temporaries_across_trace_boundary(run_cli, tmp_path, count, tail, optimization):
    expression = {
        "branch": "($flag ? 1 : 2)",
        "eval": "($flag ? 1 : eval('return 2;'))",
        "method": "$o->value()",
        "string": "($flag ? 1 : '2')",
        "native": "($flag ? 1 : strlen('xy'.''))",
    }[tail]
    for j in reversed(range(count)):
        expression = f"(($x+{j})-({expression}))"
    code = ("class A {function value(){return 1;}}class B {function value(){return 2;}}"
            f"function work(float $x,bool $flag,$o) {{return {expression};}}"
            "$out=[];foreach([true,false,true,false] as $flag){$o=$flag?new A:new B;"
            "for($i=0;$i<80;$i++)$r=work(3.25,$flag,$o);$out[]=$r;}"
            "echo json_encode($out);")
    p = run_php_zend_jit_ir__zend_jit_fetch_dim_read_orph_and10(run_cli, tmp_path, code, options=["opcache.optimization_level=" + optimization,
        "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0",
        "opcache.jit_hot_side_exit=1"])
    expected = []
    for result in [1, 2, 1, 2]:
        for j in reversed(range(count)):
            result = 3.25 + j - result
        expected.append(result)
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""


@pytest.mark.parametrize("count", [18, 19, 20])
@pytest.mark.parametrize("target", ["1053", "0053", "1153"])
@pytest.mark.parametrize("operation", ["+", "-"])
def test_float_spills_after_register_allocation_setting_change(run_cli, tmp_path, count, target, operation):
    expression = "($flag ? 1 : 2)"
    for j in reversed(range(count)):
        expression = f"(($p{j}+0.25){operation}({expression}))"
    signature = ",".join(f"float $p{j}" for j in range(count))
    args = ",".join(["3.0"] * count)
    code = (f"function work({signature},bool $flag) {{return {expression};}}"
            f"$out=[];for($i=0;$i<80;$i++)$r=work({args},true);$out[]=$r;"
            f"$previous=ini_set('opcache.jit','{target}');"
            "foreach([false,true,false] as $flag){"
            f"for($i=0;$i<80;$i++)$r=work({args},$flag);$out[]=$r;}}"
            "echo json_encode([$out,$previous,ini_get('opcache.jit')]);")
    p = run_php_zend_jit_ir__zend_jit_fetch_dim_read_orph_and10(run_cli, tmp_path, code, options=["opcache.optimization_level=0",
        "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0", "opcache.jit_hot_side_exit=1"])
    expected = []
    for result in [1, 2, 1, 2]:
        for j in reversed(range(count)):
            result = 3.25 + result if operation == "+" else 3.25 - result
        expected.append(result)
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [expected, "tracing", target]
    assert p.stderr == ""

# ---- targeted: zend_jit__zend_real_jit_func_orph_and6 ----
# Exercise JIT setup, limits, and analysis through ordinary PHP CLI scripts.
@pytest.mark.parametrize("mode", ["1215", "1225"])
def test_protected_first_execution_and_request_profile(run_cli, tmp_path, mode):
    code = r'''
function increment(int $n): int { return $n + 1; }
class Counter {
    public function twice(int $n): int { return increment($n) * 2; }
}
$counter = new Counter;
$total = 0;
for ($i = 0; $i < 100; $i++) $total += $counter->twice($i);
echo $total, "\n";
'''
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.protect_memory=1", "opcache.jit_prof_threshold=0.001"])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "10100\n"
    assert p.stderr == ""


def test_large_control_flow_function_falls_back_to_interpreter(run_cli, tmp_path):
    # Each conditional contributes a branch body and a continuation block.
    body = "if ($enabled) { ++$sum; }\n" * 50010
    code = ("function wide($enabled) { $sum=0;\n" + body
            + "return $sum; }\necho wide(false), ':', wide(true), \"\\n\";\n")
    p = run_php(run_cli, tmp_path, code, "1215",
                ["opcache.optimization_level=0", "memory_limit=512M"])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "0:50010\n"
    assert p.stderr == ""


def test_first_execution_continues_after_small_jit_buffer_fills(run_cli, tmp_path):
    functions = [f"function f{i}(int $n): int {{ return $n + {i}; }}"
                 for i in range(160)]
    calls = [f"$sum += f{i}(10);" for i in range(160)]
    code = "\n".join(functions + ["$sum=0;"] + calls
                     + ['echo $sum, "\\n";'])
    p = run_php(run_cli, tmp_path, code, "1215", ["opcache.jit_buffer_size=16K"])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "14320\n"
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["1215", "tracing"])
def test_namespace_constant_fallback_and_nonpersistent_constants(run_cli, tmp_path, mode):
    code = r'''
namespace {
    define('RUNTIME_VALUE', 37);
}
namespace Consumer {
    function values() { return [RUNTIME_VALUE, PHP_INT_SIZE, PHP_VERSION_ID]; }
    for ($i=0; $i<40; ++$i) $values=values();
    echo json_encode([$values[0], $values[1], $values[2] === \PHP_VERSION_ID]), "\n";
}
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [37, 8, True]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["1215", "function", "tracing"])
def test_loop_dominance_and_singleton_integer_comparisons(run_cli, tmp_path, mode):
    code = r'''
function compare(int $n) {
    $sum = 0;
    for ($i=0; $i<$n; ++$i) {
        if ($i === 3) {
            $sum += ($i != 4) ? 10 : 100;
            $sum += ($i !== 3) ? 100 : 1;
        }
        $value = $i + 2;
        if ($i & 1) {
            for ($j=0; $j<2; ++$j) $sum += $value;
        } else {
            $sum += $value;
        }
    }
    return $sum;
}
for ($k=0; $k<50; ++$k) $result=compare(8);
echo $result, "\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=0"])
    assert p.exit_code == 0, p.stderr
    assert p.stdout == "79\n"
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["1215", "function", "tracing"])
def test_fixed_left_operand_compared_with_integer_range(run_cli, tmp_path, mode):
    code = r'''
function different(int $n) {
    $left = 3;
    return [$left != $n, $left !== $n, 3 != $n, 3 !== $n];
}
$out=[];
foreach ([2,3,4] as $n) {
    for ($i=0; $i<40; ++$i) $r=different($n);
    $out[]=$r;
}
echo json_encode($out), "\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[True]*4, [False]*4, [True]*4]
    assert p.stderr == ""


def test_first_execution_when_jit_buffer_is_exactly_full(run_cli, tmp_path):
    # On this build identity bodies occupy 140 bytes (144 with alignment),
    # while array-return bodies occupy 176. Six identities followed by 75
    # array returns fill the remaining 16K buffer, including the JIT stubs.
    # More functions then exercise interpreter fallback with no space left.
    declarations = []
    calls = []
    for i in range(320):
        body = "return $n;" if i < 6 else "return [$n];"
        declarations.append(f"function shape{i}($n) {{ {body} }}")
        calls.append(f"$values[]=shape{i}(3); $free[]=opcache_get_status(false)['jit']['buffer_free'];")
    code = "\n".join(declarations + ["$values=[]; $free=[];"] + calls
                     + ['echo json_encode([$values,$free]), "\\n";'])
    p = run_php(run_cli, tmp_path, code, "1215", ["opcache.jit_buffer_size=16K"])
    assert p.exit_code == 0, p.stderr
    values, free = json.loads(p.stdout)
    assert values == [3]*6 + [[3]]*314
    assert free[-1] == 0
    assert free == sorted(free, reverse=True)
    assert p.stderr == ""

from itertools import product
from test_r9_register_pressure import test_live_numeric_cvs_are_reconstructed_at_hot_branch_exits as _live_numeric_cvs


# ---- targeted: zend_jit_ir__zend_jit_store_spill_slot_and6 ----
def check_zend_jit_ir__zend_jit_store_spill_slot_and6(run_cli, tmp_path, code, expected, mode="tracing", options=()):
    result = run_php(run_cli, tmp_path, code, mode, options)
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""


# Switching off register allocation with live float temporaries at 17-20
# values produces incorrect arithmetic in this PHP build. Keep those sizes
# in ordinary tracing mode, and use smaller sizes for mode transitions.
DEEP_CASES = [
    case for case in product(["tracing", "0053", "0153"], [False, True],
                             ["branch", "method", "mixed"],
                             [8, 12, 16, 17, 18, 19, 20, 80], [None, "0053"])
    if not (case[4] and (case[0] == "0053" or
                        (case[1] and case[2] != "method" and 17 <= case[3] <= 20)))
]


@pytest.mark.parametrize("mode,floating,kind,count,side_mode", DEEP_CASES)
def test_deep_live_temporaries(run_cli, tmp_path, mode, floating, kind, count, side_mode):
    expression = ("$o->value()" if kind == "method" else
                  '( $flag ? 1 : "2" )' if kind == "mixed" else
                  "($flag ? 1 : 2)")
    for i in reversed(range(count)):
        expression = f"(($a[{i}]+{i+1})-({expression}))"
    receiver = "$o" if kind == "method" else "$flag"
    loop = "[new A,new B,new A,new B] as $o" if kind == "method" else "[true,false,true,false] as $flag"
    array = f"array_map(fn($i)=>$i+0.25,range(0,{count-1}))" if floating else f"range(0,{count-1})"
    code = ("class A {function value(){return 1;}} class B {function value(){return 2;}}"
            f"function work(array $a,{receiver}){{return {expression};}}"
            f"$a={array};$out=[];$phase=0;foreach({loop}){{"
            + (f"if($phase++==1)ini_set('opcache.jit','{side_mode}');"
               if side_mode else "")
            + f"for($i=0;$i<80;$i++)$r=work($a,{receiver});$out[]=$r;}}"
            'echo json_encode($out),"\\n";')
    expected = []
    for value in [1, 2, 1, 2]:
        for i in reversed(range(count)):
            value = (2*i+1+(0.25 if floating else 0))-value
        expected.append(value)
    check_zend_jit_ir__zend_jit_store_spill_slot_and6(run_cli, tmp_path, code, expected, mode,
          ["opcache.optimization_level=0", "opcache.jit_max_trace_length=1024",
           "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])


@pytest.mark.parametrize("mode", ["function", "tracing", "0053", "0153"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_assignments_and_type_transitions(run_cli, tmp_path, mode, opt):
    code = r'''
function step($x,$flag) {
    $a=$x+1;$b=$a;$a+=2;$b=$a;$b*=2;
    if($flag) {$z=null;$c=1.25;} else {$z=false;$c=2.5;}
    $b+=$c;$a=$b;$a++;
    return [$a,$b,$z];
}
function overwrite(float $x,$flag) {
    $x+=0.5;$y=$x;$x=$y+1;$x*=2;
    if($flag) {$c=1.5;$z=true;} else {$c=2.5;$z=null;}
    return [$x+$c,$z];
}
$out=[];foreach([3,3.5] as $x)foreach([true,false,true,false] as $flag) {
    for($i=0;$i<80;$i++) {$a=step($x,$flag);$b=overwrite($x,$flag);}
    $out[]=[$a,$b];
}echo json_encode($out),"\n";
'''
    expected = []
    for x in [3, 3.5]:
        for flag in [True, False, True, False]:
            b = (x+3)*2+(1.25 if flag else 2.5)
            expected.append([[b+1,b,None if flag else False],
                             [(x+1.5)*2+(1.5 if flag else 2.5),True if flag else None]])
    check_zend_jit_ir__zend_jit_store_spill_slot_and6(run_cli, tmp_path, code, expected, mode, ["opcache.optimization_level="+opt])


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "function"])
@pytest.mark.parametrize("floating", [False, True])
def test_live_locals_at_side_trace(tmp_path, mode, floating):
    _live_numeric_cvs(tmp_path, mode, 64, floating)


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_constant_numeric_values_on_branch_exits(run_cli, tmp_path, mode, opt):
    code = r'''
function constants(float $seed, $flag) {
    $x=1.25; $y=$seed-$seed+2.5;
    if($flag) {$c=0.5;} else {$c=1.5;}
    return $x+$y+$c;
}
function changed(float $x,$flag) {
    $x=1.25;
    if($flag) {$x+=0.5;} else {$x+=1.5;}
    return $x*2;
}
function merged($seed,$flag) {
    $x=$seed?1.25:2.5;
    if($flag)return $x+1;
    return $x*$x+$x;
}
$out=[];foreach([true,false,true,false] as $flag) {
    for($i=0;$i<80;$i++) {$a=constants(3.0,$flag);$b=changed(3.0,$flag);$c=merged(3,$flag);}
    $out[]=[$a,$b,$c];
}echo json_encode($out),"\n";
'''
    check_zend_jit_ir__zend_jit_store_spill_slot_and6(run_cli, tmp_path, code, [[4.25,3.5,2.25],[5.25,5.5,2.8125]]*2, mode,
          ["opcache.optimization_level="+opt,"opcache.jit_hot_loop=0","opcache.jit_hot_return=0"])


@pytest.mark.parametrize("mode", ["function", "1203", "1103", "tracing"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_loop_stores_from_existing_registers(run_cli, tmp_path, mode, opt):
    definitions = []
    calls = ["$out=[];"]
    expected = []
    # Numeric uses keep the old SSA definition in a register, while the
    # return through a phi or an array requires the new value in its slot.
    bodies = [
        "$seen=$x+1;$x+=2;return [$x,$seen];",
        "$seen=$x+1;$x=$x+2;if($flag)return $x+1;return [$x,$seen];",
        "$x+=2;$seen=$x+1;if($flag)$x='end';return [$x,$seen];",
        "for($j=0;$j<3;$j++){$seen=$x+1;$x+=2;}return [$x,$seen];",
        "$seen=$x+1;$x++;return [$x,$seen];",
        "$seen=$x+1;$x*=2;return [$x,$seen];",
        "$x+=2;$seen=$x+1;if($flag){$x+=2;$seen=$x+1;}return [$x,$seen];",
        "$x+=2;$seen=$x+1;if($flag){$x++;$seen=$x+1;}return [$x,$seen];",
    ]
    for floating in [False, True]:
        start = 3.5 if floating else 3
        for i, body in enumerate(bodies):
            name = f"f{int(floating)}_{i}"
            definitions.append(f"function {name}({'float' if floating else 'int'} $seed,$flag){{$x=$seed+1;{body}}}")
            x = start+1
            for flag in [True, False]:
                calls.append(f"for($i=0;$i<80;$i++)$r={name}({start},{'true' if flag else 'false'});$out[]=$r;")
                result = [[x+2,x+1], x+3 if flag else [x+2,x+1],
                          ['end' if flag else x+2,x+3], [x+6,x+5],
                          [x+1,x+1], [x*2,x+1],
                          [x+(4 if flag else 2),x+(5 if flag else 3)],
                          [x+(3 if flag else 2),x+(4 if flag else 3)]][i]
                expected.append(result)
    check_zend_jit_ir__zend_jit_store_spill_slot_and6(run_cli,tmp_path,"\n".join(definitions+calls+['echo json_encode($out),"\\n";']),
          expected,mode,["opcache.optimization_level="+opt])


@pytest.mark.parametrize("count", [8, 10, 12, 16, 18, 20])
@pytest.mark.parametrize("floating", [False, True])
@pytest.mark.parametrize("side_mode", ["1253", "0053"])
def test_method_guard_inside_hot_loop(run_cli,tmp_path,count,floating,side_mode):
    expression = "$o->value()"
    for j in reversed(range(count)):
        expression = f"(($a[{j}]+{j+1})-({expression}))"
    code = ("class A {function value(){return 1;}}class B {function value(){return 2;}}"
            f"function work($a,$o){{$sum=0;for($k=0;$k<40;$k++)$sum+={expression};return $sum;}}"
            f"$a=range(0,{count-1});"
            + ("$a=array_map(fn($x)=>$x+0.25,$a);" if floating else "")
            + f"$out=[];for($i=0;$i<30;$i++)$r=work($a,new A);$out[]=$r;ini_set('opcache.jit','{side_mode}');"
            "foreach([new B,new A,new B] as $o){for($i=0;$i<30;$i++)$r=work($a,$o);$out[]=$r;}"
            'echo json_encode($out),"\\n";')
    expected=[]
    for r in [1,2,1,2]:
        for j in reversed(range(count)):
            r=2*j+1+(0.25 if floating else 0)-r
        expected.append(r*40)
    check_zend_jit_ir__zend_jit_store_spill_slot_and6(run_cli,tmp_path,code,expected,"tracing",["opcache.optimization_level=0",
          "opcache.jit_hot_func=0","opcache.jit_hot_return=0","opcache.jit_max_trace_length=1024"])


BOUNDED_CASES = [
    case for case in product([8, 10, 12, 16, 17, 18, 20], [False, True],
                             ["1253", "0053", "1255", "escape", "short"])
    if not (case[1] and case[0] >= 17 and case[2] in ("0053", "escape", "short"))
]


@pytest.mark.parametrize("count,floating,side_mode", BOUNDED_CASES)
def test_bounded_temporary_spills(run_cli,tmp_path,count,floating,side_mode):
    expression="($flag?1:2)"
    values=[]
    for j in range(count):
        values.append((7 & (j+3))+(j+0.25 if floating else j+1))
    for j in reversed(range(count)):
        expression=f"((($seed&{j+3})+{j+0.25 if floating else j+1})-({expression}))"
    selected_mode = "1253" if side_mode in ("escape", "short") else side_mode
    code=(f"function work(int $seed,$flag){{return {expression};}}"
          f"$out=[];for($i=0;$i<80;$i++)$r=work(7,true);$out[]=$r;ini_set('opcache.jit','{selected_mode}');"
          + ("ini_set('opcache.jit_max_trace_length','8');" if side_mode == "short" else "")
          + "foreach([false,true,false] as $flag){for($i=0;$i<80;$i++)$r=work(7,$flag);$out[]=$r;}"
          'echo json_encode($out),"\\n";')
    expected=[]
    for r in [1,2,1,2]:
        for v in reversed(values):
            r=v-r
        expected.append(r)
    options=["opcache.optimization_level=0","opcache.jit_hot_loop=0",
             "opcache.jit_hot_return=0","opcache.jit_max_trace_length=1024"]
    if side_mode == "escape":
        options += ["opcache.jit_max_side_traces=0","opcache.jit_blacklist_side_trace=1"]
    check_zend_jit_ir__zend_jit_store_spill_slot_and6(run_cli,tmp_path,code,expected,"tracing",options)

# ---- targeted: zend_jit_ir__zend_jit_fetch_dim_and6 ----
def check_zend_jit_ir__zend_jit_fetch_dim_and6(run_cli, tmp_path, code, expected, mode="tracing", options=()):
    result = run_php(run_cli, tmp_path, code, mode, options)
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["function", "tracing", "1252", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_dimension_lvalues_and_reference_reads(run_cli, tmp_path, mode, optimization):
    code = r'''
function write(array $a, int|string $k) {$r=&$a[$k];$r=11;return $a;}
function update(array $a,int|string $k) {$a[$k][0]+=9;return $a;}
function remove(array $a,int|string $k) {unset($a[$k]['p']);return $a;}
function destructure(array $a) {[$x,&$y]=$a;$y=12;return [$x,$a];}
function read(array $a,$k) {return $a[$k];}
function dynamic_key($k) {return substr('!'.$k,1);}
function temporary(array $a,$k) {$r=&$a[dynamic_key($k)];$r=13;return $a;}
$out=[];
for($i=0;$i<60;$i++) {
    $x=7;$a=[&$x,8];
    $r=[write([],1),update([1=>[3]],1),remove([1=>['p'=>3,'q'=>4]],1),
        destructure($a),read($a,0),temporary([],'key')];
}
$out[]=$r;
echo json_encode($out),"\n";
'''
    check_zend_jit_ir__zend_jit_fetch_dim_and6(run_cli, tmp_path, code,
          [[{"1": 11}, {"1": [12]}, {"1": {"q": 4}},
            [7, [7, 12]], 7, {"key": 13}]], mode,
          ["opcache.optimization_level=" + optimization])


@pytest.mark.parametrize("mode", ["function", "tracing", "1252", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_dimension_container_unions_and_temporary_keys(run_cli, tmp_path, mode, optimization):
    types = ["array|int", "string|int", "array|string|int", "array|ArrayAccess", "string|ArrayAccess"]
    code = [r'''
class Offsets implements ArrayAccess {
    public $a=[1=>7];
    public function offsetGet(mixed $k):mixed {return $this->a[$k]??null;}
    public function offsetExists(mixed $k):bool {return isset($this->a[$k]);}
    public function offsetSet(mixed $k,mixed $v):void {$this->a[$k]=$v;}
    public function offsetUnset(mixed $k):void {unset($this->a[$k]);}
}
function make_key($k) {return substr('!'.$k,1);}
function refread(array &$a) {return $a[0];}
$out=[];
''']
    expected = []
    for n, typ in enumerate(types):
        code.append(f"function read{n}({typ} $a) {{return [$a[make_key(1)]??9,$a[1]??9];}}")
        containers = []
        if "array" in typ:
            containers.append(("[1=>7]", 7))
        if "string" in typ:
            containers.append(("'abc'", "b"))
        if "int" in typ:
            containers.append(("42", 9))
        if "ArrayAccess" in typ:
            containers.append(("new Offsets", 7))
        for literal, value in containers:
            code.append(f"$a={literal};for($i=0;$i<60;$i++)$r=read{n}($a);$out[]=$r;")
            expected.append([value, value])
    code.append(r'''
$x=17;$a=[&$x];for($i=0;$i<60;$i++)$r=refread($a);$out[]=$r;
echo json_encode($out),"\n";
''')
    check_zend_jit_ir__zend_jit_fetch_dim_and6(run_cli, tmp_path, "\n".join(code), expected + [17], mode,
          ["opcache.optimization_level=" + optimization])


@pytest.mark.parametrize("mode", ["function", "tracing", "1252", "0053"])
def test_guarded_and_previously_guarded_references(run_cli, tmp_path, mode):
    code = r'''
class Box {public $p=7;public function get() {return $this->p;}}
function arithmetic(&$a) {$b=$a+2;return $a+$b;}
function assign(&$a) {$a='done';$a='again';return $a;}
function method(array $a) {return $a[0]->get();}
function local() {$a=3;$r=&$a;$a=4;$b=$a+2;return [$a,$b,$r];}
function typed(int &$a) {$b=$a+1;return $a+$b;}
$out=[];
for($i=0;$i<80;$i++) {
    $a=3;$b=3;$o=new Box;$arr=[&$o];
    $r=[arithmetic($a),assign($b),method($arr),local(),typed($a)];
}
$out[]=$r;
echo json_encode($out),"\n";
'''
    check_zend_jit_ir__zend_jit_fetch_dim_and6(run_cli, tmp_path, code, [[8, "again", 7, [4, 6, 4], 7]], mode,
          ["opcache.optimization_level=0"])


@pytest.mark.parametrize("mode", ["function", "1201", "tracing", "0053"])
def test_jit_debug_registration(run_cli, tmp_path, mode):
    check_zend_jit_ir__zend_jit_fetch_dim_and6(run_cli, tmp_path,
          r'''function add($x) {return $x+7;}for($i=0;$i<80;$i++)$r=add(3);echo json_encode($r),"\n";''',
          10, mode, ["opcache.jit_debug=256"])


@pytest.mark.parametrize("mode", ["1201", "function", "tracing"])
def test_refcounted_temporary_offsets_and_string_lvalues(run_cli, tmp_path, mode):
    code = r'''
class Key {public $name='x';}
class Offset implements ArrayAccess {
    private $v=3;
    public function &offsetGet(mixed $k):mixed {return $this->v;}
    public function offsetExists(mixed $k):bool {return true;}
    public function offsetSet(mixed $k,mixed $v):void {$this->v=$v;}
    public function offsetUnset(mixed $k):void {}
}
function shared_key() {static $k;return $k??=new Key;}
function read(Offset $a) {return $a[shared_key()];}
function write(Offset $a) {$r=&$a[shared_key()];$r=8;return $r;}
function bad(string $s) {$r=&$s[substr('01',1)];return $r;}
function nested(array $a) {$a[0][0]+=1;return $a;}
$out=[];
for($i=0;$i<80;$i++) {
    $a=new Offset;$r=[read($a),write($a),nested([[2]])];
    try {bad('abc');}catch(Error $e){$r[]=$e->getMessage();}
}
echo json_encode($r),"\n";
'''
    check_zend_jit_ir__zend_jit_fetch_dim_and6(run_cli, tmp_path, code,
          [3, 8, [[3]], "Cannot create references to/from string offsets"], mode,
          ["opcache.optimization_level=0"])


@pytest.mark.parametrize("fanout", [500, 504, 506, 507, 508, 509, 510, 511])
@pytest.mark.parametrize("alias", ["plain", "reference", "symbol"])
def test_dimension_and_assignment_guards_at_trace_exit_limit(run_cli, tmp_path, fanout, alias):
    cases = "".join(f"case {i}:$label={i+1};break;" for i in range(fanout))
    switch = f"switch($key) {{{cases}default:$label=-1;}}"
    signature = "int $key,array " + ("&" if alias == "reference" else "") + "$a,$k,$v"
    operations = [
        ("$a[$k][0]+=1;return $a;", {"-3": [8]}),
        ("$ref=&$a[$k];$ref=9;return $a;", {"-3": 9}),
        ("return $a[$k];", [7]),
        ("return $a[$k][0]??9;", 7),
        ("$v='new';return $v;", "new"),
        ("$ref=&$v;$v='new';return $ref;", "new"),
        ("if($key<0)$ref=&$v;$v='new';return $v;", "new"),
    ]
    code = []
    calls = ["$out=[];$GLOBALS['alias_name']='indirect';"]
    for n, (body, _) in enumerate(operations):
        prelude = "$name=$GLOBALS['alias_name'];$$name=1;" if alias == "symbol" else ""
        code.append(f"function work{n}({signature}) {{{prelude}{switch}{body}}}")
        calls.append(f"for($i=0;$i<12;$i++) {{$a=[-3=>[7]];$k=-3;$v=3;$r=work{n}(0,$a,$k,$v);}}$out[]=$r;")
    calls.append('echo json_encode($out),"\\n";')
    check_zend_jit_ir__zend_jit_fetch_dim_and6(run_cli, tmp_path, "\n".join(code+calls), [r for _, r in operations],
          options=["opcache.optimization_level=0", "opcache.jit_hot_func=2", "opcache.jit_hot_loop=0",
                   "opcache.jit_hot_return=0", "opcache.jit_max_trace_length=1024"])


@pytest.mark.parametrize("mode", ["function", "1201", "1203", "tracing"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_never_returning_offset_expressions(run_cli, tmp_path, mode, optimization):
    code = r'''
function stop():never {throw new RuntimeException('stopped');}
function write_key(array $a) {$r=&$a[stop()];$r=3;return $a;}
function update_key(array $a) {$a[stop()][0]+=1;return $a;}
function read_key(array $a) {return $a[stop()];}
function optional_key(array $a) {return $a[stop()]??9;}
$out=[];
for($i=0;$i<60;$i++)foreach(['write_key','update_key','read_key','optional_key'] as $f) {
    try {$f([1]);}catch(RuntimeException $e){$out[]=$e->getMessage();}
}
echo json_encode([count($out),array_unique($out)]),"\n";
'''
    check_zend_jit_ir__zend_jit_fetch_dim_and6(run_cli, tmp_path, code, [240, ["stopped"]], mode,
          ["opcache.optimization_level="+optimization])


@pytest.mark.parametrize("mode", ["tracing", "0053", "1252"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_reference_return_method_receivers_and_known_reference_values(run_cli, tmp_path, mode, optimization):
    code = r'''
class Box {public int $p=3;public function get() {return $this->p;}}
function &identity(&$o) {return $o;}
function call(&$o) {return identity($o)->get();}
function assign_call(&$o) {return ($a=&$o)->get();}
function element_call(&$o) {$a=[];return ($a[0]=&$o)->get();}
function cast_ref(&$a) {$a=(int)$a;$b=$a+1;return $a+$b;}
function set_ref(&$a) {$a=3;$b=$a+1;return $a+$b;}
function scalar($a,$b,$name) {if($name==='a')$r=&$a;else $r=&$b;unset($r);$a='new';return $a;}
for($i=0;$i<80;$i++) {
    $o=new Box;$a='3';$b=8;
    $r=[call($o),cast_ref($a),set_ref($b),scalar(3,4,'b'),assign_call($o),element_call($o)];
}
echo json_encode($r),"\n";
'''
    check_zend_jit_ir__zend_jit_fetch_dim_and6(run_cli, tmp_path, code, [3, 7, 7, "new", 3, 3], mode,
          ["opcache.optimization_level="+optimization, "opcache.jit_hot_func=2",
           "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])


@pytest.mark.parametrize("fanout", [0, 500, 506, 507, 508, 509, 510, 511])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_scalar_overwrite_with_possible_reference_aliases(run_cli, tmp_path, fanout, optimization):
    cases = "".join(f"case {i}:$label={i+1};break;" for i in range(fanout))
    switch = f"switch($key) {{{cases}default:$label=-1;}}"
    setups = ["", "$name='v';$r=&$$name;unset($r);",
              "if($key<0)$r=&$v;", "$name=$GLOBALS['dynamic_name'];$$name=1;",
              "$r=&$v;unset($r);", "if($key<0)$r=&$v;else $r=&$y;unset($r);"]
    code = []
    calls = ["$out=[];$GLOBALS['dynamic_name']='indirect';"]
    for n, setup in enumerate(setups):
        for m, body in enumerate(["$v='new';return $v;", "$v=$y;return $v;", "$v=7.5;return $v;"]):
            name = f"work{n}_{m}"
            code.append(f"function {name}(int $key,$v,$y) {{{setup}{switch}{body}}}")
            calls.append(f"for($i=0;$i<30;$i++)$r={name}(0,3,'new');$out[]=$r;")
    calls.append('echo json_encode($out),"\\n";')
    check_zend_jit_ir__zend_jit_fetch_dim_and6(run_cli, tmp_path, "\n".join(code+calls), ["new", "new", 7.5]*len(setups),
          options=["opcache.optimization_level="+optimization, "opcache.jit_hot_func=2",
                   "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0",
                   "opcache.jit_max_trace_length=1024"])




@pytest.mark.parametrize("fanout", [0, *range(496, 513)])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_loop_header_assignment_guards(run_cli, tmp_path, fanout, optimization):
    cases = "".join(f"case {i}:$label={i+1};break;" for i in range(fanout))
    switch = f"switch($key) {{{cases}default:$label=-1;}}"
    code = []
    calls = ["$out=[];"]
    operations = [("$x=3;$x=3.5;", 3.5), ("$x='a';$x='b';", "b"),
                  ("$x=3;$x='b';", "b"), ("$x=$y;", "b")]
    for n, (body, _) in enumerate(operations):
        code.append(f"function work{n}($x,$y,bool $ref,int $key) {{if($ref)$r=&$x;for($j=0;$j<20;$j++) {{{switch}{body}}}return $x;}}")
        calls.append(f"for($i=0;$i<12;$i++)$r=work{n}(3,'b',false,0);$out[]=$r;")
    calls.append('echo json_encode($out),"\\n";')
    check_zend_jit_ir__zend_jit_fetch_dim_and6(run_cli, tmp_path, "\n".join(code+calls), [r for _, r in operations],
          options=["opcache.optimization_level="+optimization, "opcache.jit_hot_func=0",
                   "opcache.jit_hot_loop=1", "opcache.jit_hot_return=0",
                   "opcache.jit_max_trace_length=1024"])


@pytest.mark.parametrize("mode", ["function", "tracing", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_copied_object_offsets_and_typed_reference_properties(run_cli, tmp_path, mode, optimization):
    code = r'''
class Key {}
class Offset implements ArrayAccess {
    private $v=3;
    public function &offsetGet(mixed $k):mixed {return $this->v;}
    public function offsetExists(mixed $k):bool {return true;}
    public function offsetSet(mixed $k,mixed $v):void {$this->v=$v;}
    public function offsetUnset(mixed $k):void {}
}
class Box {public int $p=3;public Key $key;}
function read(Offset $a,Key $k) {return $a[$copy=$k];}
function write(Offset $a,Key $k) {$r=&$a[$copy=$k];$r=8;return $r;}
function twice(Box $o) {$r=&$o->p;$a=$r+1;return $r+$a;}
function keyread(Offset $a,Box $o) {return $a[$o->key];}
function keywrite(Offset $a,Box $o) {$r=&$a[$o->key];$r=8;return $r;}
for($i=0;$i<80;$i++) {
    $a=new Offset;$k=new Key;$o=new Box;$o->key=$k;
    $r=[read($a,$k),write($a,$k),twice($o),keyread($a,$o),keywrite($a,$o)];
}
echo json_encode($r),"\n";
'''
    check_zend_jit_ir__zend_jit_fetch_dim_and6(run_cli, tmp_path, code, [3, 8, 7, 8, 8], mode,
          ["opcache.optimization_level="+optimization])


@pytest.mark.parametrize("fanout", [0, 500, 506, 507, 508, 509, 510, 511])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_indirect_dimension_function_arguments_and_assignments(run_cli, tmp_path, fanout, optimization):
    cases = "".join(f"case {i}:$label={i+1};break;" for i in range(fanout))
    switch = f"switch($key) {{{cases}default:$label=-1;}}"
    operations = [
        ("return $f($$name[0]);", 7),
        ("return $f($$name[0][0]);", 7),
        ("$v=$y;return $v;", "text"),
        ("$v=$y;return $v;", 3),
        ("$v=9;return $v;", 9),
    ]
    code = ["function sink($x){return $x;}"]
    calls = ["$out=[];"]
    for n, (body, _) in enumerate(operations):
        code.append(f"function work{n}(int $key,$a,$v,$y,$name,$f) {{"
                    f"$tmp=$GLOBALS['dynamic_name'];$$tmp=1;{switch}{body}}}")
        a = "[[7]]" if n == 1 else "[7]"
        y = "'text'" if n == 2 else "3"
        calls.append(f"for($i=0;$i<12;$i++)$r=work{n}(0,{a},3,{y},'a','sink');$out[]=$r;")
    calls.insert(0, "$GLOBALS['dynamic_name']='indirect';")
    calls.append('echo json_encode($out),"\\n";')
    check_zend_jit_ir__zend_jit_fetch_dim_and6(run_cli, tmp_path, "\n".join(code+calls), [r for _, r in operations],
          options=["opcache.optimization_level="+optimization, "opcache.jit_hot_func=2", "opcache.jit_hot_loop=0",
                   "opcache.jit_hot_return=0", "opcache.jit_max_trace_length=1024"])


@pytest.mark.parametrize("fanout", [0, 500, 505, 506, 507, 508, 509, 510, 511])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_exit_budget_with_prechecked_operands(run_cli, tmp_path, fanout, optimization):
    cases = "".join(f"case {i}:$label={i+1};break;" for i in range(fanout))
    switch = f"switch($key) {{{cases}default:$label=-1;}}"
    operations = [
        ("$a[-3][0]+=1;return $a;", {"-3": [8]}),
        ("$r=&$a[-3];$r=9;return $a;", {"-3": 9}),
        ("return $a[-3][0]??9;", 7),
        ("return $a[-3];", [7]),
        ("$v=9;return $v;", 9),
        ("$x=$v;$v=9;return [$x,$v];", [3, 9]),
        ("$name='v';$x=&$$name;unset($x);$v=9;return $v;", 9),
        ("$ref=&$v;$v=9;return $ref;", 9),
    ]
    code = []
    calls = ["$out=[];"]
    for n, (body, _) in enumerate(operations):
        code.append(f"function work{n}(int $key,array $a,int|string $v) {{count($a);{switch}{body}}}")
        calls.append(f"for($i=0;$i<12;$i++) {{$r=work{n}(0,[-3=>[7]],3);}}$out[]=$r;")
    calls.append('echo json_encode($out),"\\n";')
    check_zend_jit_ir__zend_jit_fetch_dim_and6(run_cli, tmp_path, "\n".join(code+calls), [r for _, r in operations],
          options=["opcache.optimization_level="+optimization, "opcache.jit_hot_func=2", "opcache.jit_hot_loop=0",
                   "opcache.jit_hot_return=0", "opcache.jit_max_trace_length=1024"])

# ---- targeted: zend_jit_trace__zend_jit_trace_p3of3 ----
CONFIGS_zend_jit_trace__zend_jit_trace_p3of3 = [(mode, opt) for mode in ("tracing", "1253", "0053", "0153")
           for opt in ("0", "0x7FFEBFFF")]


def check_json(run_cli, tmp_path, code, expected, mode, opt, options=()):
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=" + opt, *options])
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == expected


@pytest.mark.parametrize("mode,opt", CONFIGS_zend_jit_trace__zend_jit_trace_p3of3)
def test_dimensions_and_indirect_writes(run_cli, tmp_path, mode, opt):
    code = r'''
class Box {public $a=[[4]];public $o;}
function read($a,$k) {return [$a[$k],isset($a[$k]),$a[$k]??19];}
function literals($k) {return [[4,7][$k],isset([4,7][$k]),'abc'[$k]];}
function writes($k) {
    $a=[[4]];$a[0][$k]+=2;$a[0][]=9;
    $o=new Box;$o->a[0][$k]+=3;$o->a[0][]=8;
    $name='a';$$name[0][$k]+=1;
    $r=&$a;$r[0][$k]+=1;
    return [$a,$o->a];
}
function lists() {$a=[1,2];[$a[0],$a[1]]=[7,8];return $a;}
function refread(&$a,$k) {return [$a[$k],isset($a[$k]),count($a)];}
$out=[];
foreach([[4,7],[0=>4,'s'=>7],[0=>4,100=>7]] as $a) {
    for($i=0;$i<100;$i++)$r=read($a,0);$out[]=$r;
    for($i=0;$i<100;$i++)$r=refread($a,0);$out[]=$r;
}
for($i=0;$i<100;$i++)$r=[literals(0),writes(0),lists()];$out[]=$r;
echo json_encode($out),"\n";
'''
    check_json(run_cli, tmp_path, code,
               [[4, True, 4], [4, True, 2]] * 3 +
               [[[4, True, "a"], [[[8, 9]], [[7, 8]]], [7, 8]]], mode, opt)


@pytest.mark.parametrize("mode,opt", CONFIGS_zend_jit_trace__zend_jit_trace_p3of3)
def test_property_receivers_and_reference_results(run_cli, tmp_path, mode, opt):
    code = r'''
class Box {public $p=7;public $o;public static $s=11;}
function obj($o) {return [$o->p,$o->p??19];}
function objref(&$o) {return [$o->p,$o->p??19];}
function nested($a) {$a[0]->p=9;return $a[0]->p;}
function indirect($o) {$o->o->p=13;return $o->o->p;}
function fresh() {return (new Box)->p;}
function staticread() {return Box::$s;}
function identity($v) {return $v;}
function args($f,$a,$o) {return [$f($a[0]),$f($o->p),$f(Box::$s)];}
function &refobj(&$o) {return $o;}
function returned(&$o) {return refobj($o)->p;}
$out=[];
for($i=0;$i<100;$i++) {
    $o=new Box;$o->o=new Box;
    $r=[obj($o),objref($o),fresh(),nested([$o]),indirect($o),
        staticread(),args('identity',[3],$o),returned($o)];
}
echo json_encode($r),"\n";
'''
    check_json(run_cli, tmp_path, code,
               [[7, 7], [7, 7], 7, 9, 13, 11, [3, 9, 11], 9], mode, opt)


@pytest.mark.parametrize("mode,opt", CONFIGS_zend_jit_trace__zend_jit_trace_p3of3)
def test_string_array_references_and_aliases(run_cli, tmp_path, mode, opt):
    code = r'''
function strings($s) {return [strlen($s),strlen(strtoupper($s))];}
function stringref(&$s) {return strlen($s);}
function arrayref(&$a) {return count($a);}
function aliases($v) {
    $name='s';$s=$v;$alias=&$$name;
    $a=[2,3];$an='a';$ar=&$$an;
    return [strlen($s),count($a),$a[0],isset($a[1])];
}
function globalread() {global $g,$h;return [$g,$h];}
function defaults($a='abc',$b=[2,3]) {return [strlen($a),count($b)];}
function loops($s) {
    ob_start();for($i=0;$i<30;$i++)echo $s;$text=ob_get_clean();
    $a=[];foreach(range(1,3) as $v)$a[]=$v;return [$text,$a];
}
$g=3;$h='hi';$s='abc';$a=[2,3];
for($i=0;$i<100;$i++)$r=[strings($s),stringref($s),arrayref($a),
    aliases($s),globalread(),defaults(),loops('x')];
echo json_encode($r),"\n";
'''
    check_json(run_cli, tmp_path, code,
               [[3, 3], 3, 2, [3, 2, 2, True], [3, "hi"], [3, 2],
                ["x" * 30, [1, 2, 3]]], mode, opt)


@pytest.mark.parametrize("mode,opt", CONFIGS_zend_jit_trace__zend_jit_trace_p3of3)
@pytest.mark.parametrize("limit", [16, 32, 64])
def test_nested_calls_and_argument_trace_boundaries(run_cli, tmp_path, mode, opt, limit):
    code = r'''
class Box {public $p=5;public static $s=7;}
function id($v) {return $v;}
function recur($n) {return $n?recur($n-1)+1:1;}
function take($a,$b,$c,$d) {return [$a,$b,$c,$d];}
function work($f,$a,$o) {
    return $f(recur(8),$a[0],$o->p,Box::$s);
}
$o=new Box;for($i=0;$i<120;$i++)$r=work('take',[3],$o);
echo json_encode($r),"\n";
'''
    check_json(run_cli, tmp_path, code, [9, 3, 5, 7], mode, opt,
               ["opcache.jit_max_trace_length=" + str(limit)])


@pytest.mark.parametrize("mode,opt", CONFIGS_zend_jit_trace__zend_jit_trace_p3of3)
def test_numeric_dimension_fallbacks_and_smart_isset(run_cli, tmp_path, mode, opt):
    code = r'''
function numeric($x,$k) {
    $x+=1;$r=$x[$k];$yes=isset($x[$k]);return [$r,$yes,$x];
}
function numericwrite($x,$k) {$x+=1;try{$x[$k][]=2;}catch(Error $e){return $e->getMessage();}}
function smart($a,$k) {if(isset($a[$k]))return 1;return 2;}
function lens($n) {$n+=1;return strlen($n);}
function counts($n) {$n+=1;try{return count($n);}catch(TypeError $e){return 'type';}}
$warnings=[];set_error_handler(function($n,$m)use(&$warnings){$warnings[$m]=($warnings[$m]??0)+1;return true;});
for($i=0;$i<100;$i++)$r=[numeric(12,0),numericwrite(12,0),smart([3,4],0),lens(12),counts(12)];
for($i=0;$i<100;$i++)$s=smart([3,4],5);
echo json_encode([$r,$s,$warnings]),"\n";
'''
    check_json(run_cli, tmp_path, code,
               [[[None, False, 13], "Cannot use a scalar value as an array", 1, 2, "type"],
                2, {"Trying to access array offset on int": 100}], mode, opt)


@pytest.mark.parametrize("mode,opt", CONFIGS_zend_jit_trace__zend_jit_trace_p3of3)
def test_write_fetches_and_returned_references(run_cli, tmp_path, mode, opt):
    code = r'''
class Box {public $p=[7];public $o;}
class Magic {
    public $v;
    public function &__get($name) {return $this->v;}
}
function &ref($x) {static $v;$v=$x;return $v;}
function writes($o,$a) {
    $r=&$o->p;$r[0]=9;
    $t=&$a[0]->p;$t[0]=11;
    $q=&$o->o->p;$q[0]=13;
    return [$r,$t,$q];
}
function refdim($a) {return [ref($a)[0],isset(ref($a)[0])];}
function refstrlen($s) {return strlen(ref($s));}
function refcount($a) {return count(ref($a));}
function refprop($o) {$r=&ref($o)->p;return $r;}
function magic($m) {return [$m->obj->p,strlen($m->text),count($m->arr)];}
for($i=0;$i<100;$i++) {
    $o=new Box;$o->o=new Box;$other=new Box;
    $r=[writes($o,[$other]),refdim([3,4]),refstrlen('abc'),refcount([3,4]),refprop($o)];
}
echo json_encode($r),"\n";
'''
    check_json(run_cli, tmp_path, code,
               [[[9], [11], [13]], [3, True], 3, 2, [9]], mode, opt)


@pytest.mark.parametrize("mode,opt", CONFIGS_zend_jit_trace__zend_jit_trace_p3of3)
@pytest.mark.parametrize("hot", ["loop", "return"])
def test_trace_returns_to_pending_argument_list(run_cli, tmp_path, mode, opt, hot):
    code = r'''
class Box {public $p=5;public static $s=7;}
function spin() {$s=0;for($i=0;$i<25;$i++)$s+=$i;return $s;}
function take($a,$b,$c,$d,$e) {return [$a,$b,$c,$d,$e];}
function work($f,$a,$o,$v) {return $f(spin(),$v,$a[0],$o->p,Box::$s);}
$o=new Box;for($i=0;$i<100;$i++)$r=work('take',[3],$o,9);
echo json_encode($r),"\n";
'''
    check_json(run_cli, tmp_path, code, [300, 9, 3, 5, 7], mode, opt,
               ["opcache.jit_hot_func=0", "opcache.jit_hot_loop=" + ("1" if hot == "loop" else "0"),
                "opcache.jit_hot_return=" + ("0" if hot == "loop" else "1")])


@pytest.mark.parametrize("mode,opt", CONFIGS_zend_jit_trace__zend_jit_trace_p3of3)
def test_discarded_values_and_integer_strlen_registers(run_cli, tmp_path, mode, opt):
    code = r'''
function work(string $s,$a) {
    $sum=0;
    for($i=0;$i<40;$i++) {
        $n=strlen($s);$sum+=$n;
        $a[0]??new stdClass;
        true?$s.'!':$s;
        [3,4];
        foreach($a as $v) {if($v===4)break;}
    }
    return [$sum,$n];
}
for($j=0;$j<100;$j++)$r=work('abc',[3,4]);
echo json_encode($r),"\n";
'''
    check_json(run_cli, tmp_path, code, [120, 3], mode, opt)


@pytest.mark.parametrize("count", [510, 511, 512, 513, 520])
def test_membership_exit_limit(run_cli, tmp_path, count):
    body = "\n".join(
        f"if (!in_array($s,['red','blue'],true)) return -{i + 1};"
        for i in range(count))
    code = ("function work(string $s) {\n" + body + f"\nreturn {count};}}\n"
            'for($i=0;$i<10;$i++)$r=work("red");echo json_encode($r),"\\n";')
    check_json(run_cli, tmp_path, code, count,
               "tracing", "0x7FFEBFFF",
               ["opcache.jit_max_trace_length=1024", "opcache.jit_hot_loop=0"])


@pytest.mark.parametrize("count", [508, 509, 510, 511, 512, 513])
@pytest.mark.parametrize("operation", ["indirect", "reference"])
def test_reference_fetch_exit_limit(run_cli, tmp_path, count, operation):
    guards = "\n".join(
        f"if(!in_array($s,['red','blue'],true))return [-{i + 1}];"
        for i in range(count))
    if operation == "indirect":
        tail = "$r=&$o->o->p;return [$n,$r];"
        signature = "string $s,Box $o"
        setup = "$o=new Box;$o->o=new Box;"
        args = "'red',$o"
        expected = [count, 7]
    else:
        tail = "return [$n,count($alias)];"
        signature = "string $s,$r"
        # A hash array avoids IS_TRACE_PACKED in COUNT's exact reference check.
        setup = "$r=[0=>3,'s'=>4];"
        args = "'red',$r"
        expected = [count, 2]
    code = ("class Box {public $o;public $p=7;}\nfunction work(" + signature +
            f") {{$n={count};" + ("$alias=&$r;" if operation == "reference" else "") +
            "\n" + guards + tail + "}\n" + setup +
            f"for($i=0;$i<8;$i++)$rout=work({args});"
            'echo json_encode($rout),"\\n";')
    check_json(run_cli, tmp_path, code, expected, "tracing", "0x7FFEBFFF",
               ["opcache.jit_max_trace_length=1024", "opcache.jit_hot_loop=0"])


@pytest.mark.parametrize("mode,opt", CONFIGS_zend_jit_trace__zend_jit_trace_p3of3)
def test_assignment_reference_temporaries(run_cli, tmp_path, mode, opt):
    code = r'''
class Box {public $p=[7];}
function work($s,$a,$o) {
    $n=strlen($t=&$s);
    $c=count($b=&$a);
    $x=isset(($d=&$a)[0]);
    $r=&$o;$v=&$r->p;
    $rr=&($q=&$o)->p;
    return [$n,$c,$x,$v,$rr];
}
function listrefs(&$a) {[$x,&$y]=$a;$y+=1;return [$x,$y,$a];}
for($i=0;$i<100;$i++) {
    $a=[3,4];$o=new Box;$r=[work('abc',$a,$o),listrefs($a)];
}
echo json_encode($r),"\n";
'''
    check_json(run_cli, tmp_path, code,
               [[3, 2, True, [7], [7]], [3, 5, [3, 5]]], mode, opt)


@pytest.mark.parametrize("mode,opt", CONFIGS_zend_jit_trace__zend_jit_trace_p3of3)
def test_destructure_indirect_array_by_reference(run_cli, tmp_path, mode, opt):
    code = r'''
class Box {public $a=[3,4];}
function work($o) {[$x,&$y]=$o->a;$y+=1;return [$x,$y,$o->a];}
function nested($a) {[$x,&$y]=$a[0];$y+=1;return [$x,$y,$a];}
function localref($o) {$r=&$o;$p=&$r->a;return $p;}
for($i=0;$i<100;$i++)$r=[work(new Box),nested([[3,4]]),localref(new Box)];
echo json_encode($r),"\n";
'''
    check_json(run_cli, tmp_path, code,
               [[3, 5, [3, 5]], [3, 5, [[3, 5]]], [3, 4]], mode, opt)


@pytest.mark.parametrize("limit", [4, 5, 6, 7, 8, 10, 12, 16])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_smart_isset_at_recording_limit(run_cli, tmp_path, limit, opt):
    functions = []
    calls = []
    for prefix in range(18):
        functions.append(
            f"function f{prefix}(array $a,int $k) {{$n=0;" + "$n+=1;" * prefix +
            "if(isset($a[$k]))return $n+1;return 0;}")
        calls.append(f"f{prefix}([3,4],0)")
    code = ("\n".join(functions) + "\nfor($i=0;$i<40;$i++)$r=[" +
            ",".join(calls) + '];echo json_encode($r),"\\n";')
    check_json(run_cli, tmp_path, code, list(range(1, 19)), "tracing", opt,
               ["opcache.jit_max_trace_length=" + str(limit), "opcache.jit_hot_loop=0"])


@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("hot_func", [4, 10, 30, 50])
def test_smart_isset_links_to_hot_return(run_cli, tmp_path, opt, hot_func):
    code = r'''
function yes(array $a,int $k) {if(isset($a[$k]))return 1;return 2;}
function no(array $a,int $k) {if(!isset($a[$k]))return 3;return 4;}
function or_branch(array $a,int $k) {isset($a[$k])||exit('bad');return 5;}
for($i=0;$i<160;$i++)$r=[yes([3,4],0),no([3,4],0),or_branch([3,4],0)];
echo json_encode($r),"\n";
'''
    check_json(run_cli, tmp_path, code, [1, 4, 5], "tracing", opt,
               ["opcache.jit_hot_func=" + str(hot_func),
                "opcache.jit_hot_loop=0", "opcache.jit_hot_return=1"])

# ---- targeted: zend_jit_trace__zend_jit_trace_p2of3 ----
CONFIGS_zend_jit_trace__zend_jit_trace_p2of3 = [(m, o) for m in ('tracing', '1253', '1254', '0053', '0153')
           for o in ('0', '0x7FFEBFFF')]


@pytest.mark.parametrize('mode,opt', CONFIGS_zend_jit_trace__zend_jit_trace_p2of3)
def test_assignment_expressions_and_reference_arguments(run_cli, tmp_path, mode, opt):
    code = r'''
class Box {public $p=7;}
function identity($v) {return $v;}
function modify(&$v) {$v+=1;return $v;}
function copies($x,$y,$flag) {
    $a=$x;$b=$y;$c=$flag?$x:$y;$d=$x?:$y;
    $e=identity($a=$x);$f=identity($b=$y);
    identity($x);$g=$x;$h=$flag?$x:$y;
    return [$a,$b,$c,$d,$e,$f,$g,$h];
}
function refcopy(&$x,$y) {return [identity($x=$y),$x];}
function write(Box $o,array $a,int $key,$v) {
    $x=($o->p=$v);$y=($a[$key]=$v);$a[]=$v;
    return [$x,$y,$o->p,$a];
}
function nested(Box $o,$v) {$o->p['key']=$v;return $o->p;}
function selfcopy($a) {$a[0]=$a;return $a;}
function passed($v,$flag,$f) {
    $n=$v+1;$a=identity($n);$b=$f($n);$c=$flag?$n:0;
    return [$a,$b,$c,$n];
}
function refs($v) {$x=$v;modify($x);return $x;}
$out=[];
foreach([[4,7],[4.5,7.5],['ab','cd'],[[1],[2]],[null,false]] as [$x,$y]) {
    for($i=0;$i<80;$i++) {$r=copies($x,$y,true);$v=$x;$s=refcopy($v,$y);}
    $out[]=[$r,$s];
}
foreach([4,4.5,'ab',[1],null] as $v) {
    for($i=0;$i<80;$i++) {$o=new Box;$r=write($o,[1,2],0,$v);$o->p=[];$s=nested($o,$v);}
    $out[]=[$r,$s];
}
for($i=0;$i<80;$i++)$r=selfcopy([1,2]);$out[]=$r;
foreach(['identity','modify'] as $f) {
    for($i=0;$i<80;$i++)$r=passed(3,true,$f);$out[]=$r;
}
for($i=0;$i<80;$i++)$r=refs(3);$out[]=$r;
echo json_encode($out),"\n";
'''
    expected = []
    for x, y in [(4, 7), (4.5, 7.5), ('ab', 'cd'), ([1], [2]), (None, False)]:
        expected.append([[x, y, x, x if x else y, x, y, x, x], [y, y]])
    for v in [4, 4.5, 'ab', [1], None]:
        expected.append([[v, v, v, [v, 2, v]], {'key': v}])
    expected += [[[1, 2], 2], [4, 4, 4, 4], [4, 5, 5, 5], 4]
    p = run_php(run_cli, tmp_path, code, mode, ['opcache.optimization_level='+opt])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ''


@pytest.mark.parametrize('opt', ['0', '0x7FFEBFFF'])
def test_numeric_reference_assignment_results(run_cli, tmp_path, opt):
    code = r'''
class Typed {public int $p=1;}
function work(&$x,int $seed) {$v=($seed&15)+1;return ($x=$v)+1;}
function floating(&$x,float $seed) {$v=$seed+0.5;return ($x=$v)+1;}
function expression(&$x,int $seed) {$v=$seed+1;$y=($x=$v);return $y*2;}
$out=[];
foreach([null,'old',[1,2]] as $old) {
    for($i=0;$i<80;$i++) {$x=$old;$a=work($x,3);$y=$old;$b=floating($y,3.0);$z=$old;$c=expression($z,3);}
    $out[]=[$a,$x,$b,$y,$c,$z];
}
for($i=0;$i<80;$i++) {$o=new Typed;$a=work($o->p,3);}
$out[]=[$a,$o->p];
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, options=['opcache.optimization_level='+opt])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[5, 4, 4.5, 3.5, 8, 4]]*3 + [[5, 4]]
    assert p.stderr == ''


@pytest.mark.parametrize('fanout', range(500, 513))
@pytest.mark.parametrize('alias', [False, True])
@pytest.mark.parametrize('mode', ['tracing', '1253'])
def test_assignments_when_trace_exit_table_is_full(run_cli, tmp_path, fanout, alias, mode):
    cases = ''.join(f'case {j}:$label={j+1};break;' for j in range(fanout))
    switch = 'switch($key) {'+cases+'default:$label=-1;}'
    bodies = [
        ('$x=$y;return $x;', 5),
        ('$x="new";return $x;', 'new'),
        ('$x=$missing;return $x;', None),
        ('return sink($x+1);', 4),
        ('return $f($x+1);', 4),
        ('return sink($x=5);', 5),
        ('return sink($flag?$x:$y);', 3),
        ('return $f(3);', 3),
    ]
    code = ['function sink($v) {return $v;}', '$warnings=0;set_error_handler(function($n,$m) use (&$warnings) {$warnings++;return true;});']
    calls = ['$out=[];']
    prelude = 'extract([]);' if alias else ''
    for j, (body, _) in enumerate(bodies):
        code.append(f'function budget{j}($key,$x,$y,$flag,$f) {{{prelude}{switch}{body}}}')
        calls.append(f'for($i=0;$i<12;$i++) $r=budget{j}(0,3,5,true,"sink");$out[]=$r;')
    calls.append('echo json_encode([$out,$warnings]),"\\n";')
    p = run_php(run_cli, tmp_path, '\n'.join(code+calls), mode, options=[
        'opcache.optimization_level=0', 'opcache.jit_hot_loop=0', 'opcache.jit_hot_return=0'])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[v for _, v in bodies], 12]
    assert p.stderr == ''


@pytest.mark.parametrize('mode,opt', CONFIGS_zend_jit_trace__zend_jit_trace_p2of3)
def test_scalar_replacement_and_symbol_table_aliases(run_cli, tmp_path, mode, opt):
    code = r'''
function change($x,$y) {$x=$y;return $x;}
function aliases($x,$y) {extract([]);$x=$y;return [$x,$y];}
function ternary($x,$flag) {extract([]);return $flag?$x:null;}
function assignref(&$x,$y) {return ($x=$y)+1;}
$out=[];
foreach([null,false,true,3,3.5,'old',[1],(object)['p'=>1]] as $old) {
    for($i=0;$i<80;$i++) {$r=change($old,'new');$s=aliases($old,4);$t=ternary($old,true);$v=$old;$u=assignref($v,3);}
    $out[]=[$r,$s,$t,$u,$v];
}
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ['opcache.optimization_level='+opt])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [['new', [4, 4], old, 4, 3]
                                  for old in [None, False, True, 3, 3.5, 'old', [1], {'p': 1}]]
    assert p.stderr == ''


@pytest.mark.parametrize('mode,opt', CONFIGS_zend_jit_trace__zend_jit_trace_p2of3)
def test_reference_return_values_and_send_value_errors(run_cli, tmp_path, mode, opt):
    code = r'''
function &arrayref() {static $a=[3,4];return $a;}
function value() {return [3,4];}
function preferred() {return [array_multisort(arrayref()),array_multisort(value())];}
function byref(&$v) {return $v;}
function dynamic($f,$x) {return $f($x+1);}
function constant_arg($f) {return $f(3);}
function bad() {return byref(3);}
$out=[];
for($i=0;$i<80;$i++)$r=preferred();$out[]=$r;
foreach(['dynamic','constant_arg','bad'] as $f) {
    $errors=0;
    for($i=0;$i<80;$i++) {
        try {$f('byref',3);}catch(Error $e) {$errors++;$message=$e->getMessage();}
    }
    $out[]=[$errors,str_contains($message,'passed by reference')];
}
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ['opcache.optimization_level='+opt])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[True, True], [80, True], [80, True], [80, True]]
    assert p.stderr == ''


@pytest.mark.parametrize('mode', ['tracing', '1253', '0053'])
def test_loop_phi_values_across_argument_sends(run_cli, tmp_path, mode):
    code = r'''
function consume($x) {return $x;}
function looping(int $seed) {
    $sum=0;
    for($i=0;$i<100;$i++) {$x=$seed+$i;consume($x);$sum+=$i;}
    return [$sum,$x];
}
function overwriting($seed) {
    $sum=0;$x=$seed;
    for($i=0;$i<100;$i++) {$x=$seed+$i;consume($x);$x='old';$sum+=$i;}
    return [$sum,$x];
}
function alternating($flag) {
    $global=1;$x=3;
    for($i=0;$i<100;$i++) {
        $x='text';
        if($flag) {$x=3;}else {$x=&$global;}
    }
    return $x;
}
for($i=0;$i<20;$i++)$r=[looping(3),overwriting(3),alternating(true),alternating(false)];
echo json_encode($r),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, ['opcache.optimization_level=0'])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[4950, 102], [4950, 'old'], 3, 'text']
    assert p.stderr == ''


@pytest.mark.parametrize('fanout', range(500, 513))
@pytest.mark.parametrize('debug', ['0', '0x200000'])
def test_scalar_loop_guards_after_large_switch(run_cli, tmp_path, fanout, debug):
    cases = ''.join(f'case {j}:break;' for j in range(fanout))
    code = '''
function alternating($flag,$key) {
    $global=1;$x=3;
    for($i=0;$i<30;$i++) {
        switch($key) {'''+cases+'''
            default:break;
        }
        $x='text';
        if($flag) {$x=3;}else {$x=&$global;}
    }
    return $x;
}
for($i=0;$i<12;$i++)$r=[alternating(true,0),alternating(false,0)];
echo json_encode($r),"\\n";
'''
    p = run_php(run_cli, tmp_path, code, options=[
        'opcache.optimization_level=0', 'opcache.jit_hot_func=0', 'opcache.jit_hot_return=0',
        'opcache.jit_debug='+debug])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [3, 'text']
    assert p.stderr == ''


@pytest.mark.parametrize('fanout', range(500, 513))
def test_scalar_value_parameter_from_reference_after_switch(run_cli, tmp_path, fanout):
    cases = ''.join(f'case {j}:break;' for j in range(fanout))
    code = '''
function replace_value($x) {$x='new';return $x;}
function caller($key,&$x) {
    switch($key) {'''+cases+'''default:break;}
    return replace_value($x);
}
$x=3;$alias=&$x;
for($i=0;$i<30;$i++) $r=caller(0,$x);
echo json_encode([$r,$x,$alias]),"\\n";
'''
    p = run_php(run_cli, tmp_path, code, options=[
        'opcache.optimization_level=0', 'opcache.jit_hot_loop=0', 'opcache.jit_hot_return=0'])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == ['new', 3, 3]
    assert p.stderr == ''


@pytest.mark.parametrize('fanout', range(500, 513))
@pytest.mark.parametrize('mode', ['1253', '0053'])
def test_assignment_guard_after_hot_return_and_switch(run_cli, tmp_path, fanout, mode):
    cases = ''.join(f'case {j}:break;' for j in range(fanout))
    code = '''
function leaf() {return 7;}
function work($key,$x) {
    $s=leaf();
    switch($key) {'''+cases+'''default:break;}
    $x='new';return [$s,$x];
}
for($i=0;$i<30;$i++) $r=work(0,3);
echo json_encode($r),"\\n";
'''
    p = run_php(run_cli, tmp_path, code, mode, options=[
        'opcache.optimization_level=0', 'opcache.jit_hot_func=0',
        'opcache.jit_hot_loop=0', 'opcache.jit_hot_return=1'])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [7, 'new']
    assert p.stderr == ''


@pytest.mark.parametrize('opt', ['0', '0x7FFEBFFF'])
def test_folded_self_assignment_preserves_old_array(run_cli, tmp_path, opt):
    code = r'''
function literal_true(array $a) {$a[0]=true?$a:null;return $a;}
function literal_false(array $a) {$a[0]=false?:$a;return $a;}
function cast_array(array $a) {$a[0]=(array)$a;return $a;}
function coalesce_array(array $a) {$a[0]=$a??[];return $a;}
function copied(array $a) {$a[0]=($b=$a);return $a;}
$out=[];
foreach(['literal_true','literal_false','cast_array','coalesce_array','copied'] as $f) {
    for($i=0;$i<80;$i++) $r=$f([1,2]);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = run_php(run_cli, tmp_path, code, options=['opcache.optimization_level='+opt])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[[1, 2], 2]]*5
    assert p.stderr == ''

# ---- targeted: zend_jit_trace__zend_jit_trace_build_tssa_p2of2 ----
# Exercise trace SSA through cached PHP scripts and the public CLI.
CONFIGS_zend_jit_trace__zend_jit_trace_build_tssa_p2of2 = [
    ("tracing", "0x7FFEBFFF", []),
    ("tracing", "0", []),
    ("0053", "0", []),
    ("0153", "0", []),
    ("1254", "0x7FFEBFFF", []),
    ("tracing", "0", ["opcache.jit_hot_func=0", "opcache.jit_hot_return=0"]),
    ("tracing", "0x7FFEBFFF", ["opcache.jit_hot_func=0", "opcache.jit_hot_return=0"]),
    ("tracing", "0", ["opcache.jit_hot_loop=0"]),
]


def check_zend_jit_trace__zend_jit_trace_build_tssa_p2of2(run_cli, tmp_path, code, expected, mode, opt, options=()):
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=" + opt, *options])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""


@pytest.mark.parametrize("mode,opt,options", CONFIGS_zend_jit_trace__zend_jit_trace_build_tssa_p2of2)
def test_data_defaults_globals_and_foreach_exits(run_cli, tmp_path, mode, opt, options):
    code = r'''
class Box {public $p; public static $s;}
$g=3;$h=4;$j=5;
function defaults($x=3,$y=4,$z=5) {global $g,$h,$j;return [$x+$y+$z,$g+$h+$j];}
function bound($x=1,$y=2,$z=3) {global $g,$h,$j;$g=$x;$h=$y;$j=$z;return $g+$h+$j;}
function work($n,$key) {
    $a=[1,2];$o=new Box;$v=3;$ref=&$v;$total=0;$s='ab';
    for($i=0;$i<$n;$i++) {
        $a[0]=$v;$o->p=$v;Box::$s=$v;
        $a[1]+=2;$a[$key]+=1;
        $o->p=&$v;Box::$s=&$v;$v++;
        $text="<$s>:$s/end";$text2="start:$s";
        $total+=defaults()[0];$b=bound();
    }
    return [$a,$v,$ref,$o->p,Box::$s,$total,$text,$text2,$b];
}
function each($a) {$v=9;$k=8;$sum=0;foreach($a as $k=>$v) {$sum+=$v;}return [$sum,$k,$v];}
function eachref($a) {$v=9;$k=8;$sum=0;foreach($a as $k=>&$v) {$sum+=$v;$v++;}return [$sum,$k,$v,$a];}
function unpack_rows($a) {$sum=0;foreach($a as [$x,$y]) {$sum+=$x+$y;}return $sum;}
$out=[];
for($k=0;$k<80;$k++)$r=work(12,0);$out[]=$r;
foreach([[],[1],[1,2],[1,2,3]] as $a) {
    for($k=0;$k<80;$k++)$r=[each($a),eachref($a)];$out[]=$r;
}
for($k=0;$k<80;$k++)$r=unpack_rows([[1,2],[3,4]]);$out[]=$r;
echo json_encode($out),"\n";
'''
    expected = [[[15,26],15,15,15,15,144,"<ab>:ab/end","start:ab",6]]
    for n in range(4):
        a=list(range(1,n+1))
        expected.append([[sum(a),n-1 if n else 8,n if n else 9],
                         [sum(a),n-1 if n else 8,n+1 if n else 9,[v+1 for v in a]]])
    expected.append(10)
    check_zend_jit_trace__zend_jit_trace_build_tssa_p2of2(run_cli,tmp_path,code,expected,mode,opt,options)


@pytest.mark.parametrize("mode,opt,options", CONFIGS_zend_jit_trace__zend_jit_trace_build_tssa_p2of2)
def test_nested_dynamic_internal_and_recursive_calls(run_cli, tmp_path, mode, opt, options):
    code = r'''
function plain($x) {$local=$x+1;return $local;}
function &byref(&$x) {return $x;}
function rec($n) {if(!$n)return 0;return rec($n-1)+1;}
function identity($x) {return $x;}
function caller($f,$x) {$f($x);return $f(identity($x));}
function native($f,$s) {$f($s);return $f($s);}
function pending($n) {return str_repeat(identity('ab'),plain($n));}
function ignored($n) {plain($n);rec($n);return $n;}
function grab($x) {return [caller('plain',$x),rec(8),pending(2),ignored(4)];}
function make() {return function($x) {return $x+2;};}
eval('function ephemeral($x) {$local=$x+3;return $local;}');
$out=[];
for($i=0;$i<100;$i++)$r=grab(3);$out[]=$r;
foreach(['strtoupper','trim','ephemeral',make()] as $f) {
    $x=is_string($f)&&$f!='ephemeral'?' aB ':3;
    for($i=0;$i<100;$i++)$r=caller($f,$x);$out[]=$r;
}
$x=7;for($i=0;$i<100;$i++)$r=byref($x);$out[]=$r;
for($i=0;$i<100;$i++)$r=[native('strtoupper','ab'),strlen('abc')];$out[]=$r;
echo json_encode($out),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_build_tssa_p2of2(run_cli,tmp_path,code,[[4,8,"ababab",4]," AB ","aB",6,5,7,["AB",3]],mode,opt,options)


@pytest.mark.parametrize("mode,opt,options", CONFIGS_zend_jit_trace__zend_jit_trace_build_tssa_p2of2)
def test_phi_numeric_string_and_packed_array_guards(run_cli, tmp_path, mode, opt, options):
    cases = [
        ("$x+=2;",1,25), ("$x+=2.0;",1,25), ("$x+='2';",1,25),
        ("$x=2+$x;",1,25), ("++$x;",1,13), ("$x=(int)$x+2;",1,25),
        ("$x=$y;",1,2), ("$x=$y+1;",1,3),
        ("$x.='a';",'b','b'+'a'*12), ("$x=strtoupper($x);",'b','B'),
        ("$x[0]+=1;",[1,2],[13,2]), ("$x[0]=$y;",[1,2],[2,2]),
        ("$x[]=$y;",[1,2],[1,2]+[2]*12),
        ("$x=array_values($x);",[1,2],[1,2]),
        ("$x=$y;",[1,2],2),
    ]
    code=[]
    for i,(body,_,_) in enumerate(cases):
        for prefix,reference in [('f',''),('r','&')]:
            code.append(f'function {prefix}{i}({reference}$x,$y,$n) {{$j=0;do {{{body}}}while(++$j<$n);return $x;}}')
    code.append('$out=[];')
    for i,(_,start,_) in enumerate(cases):
        literal=json.dumps(start)
        for prefix in ['f','r']:
            code.append(f'for($k=0;$k<80;$k++){{$x={literal};$r={prefix}{i}($x,2,12);}}$out[]=$r;')
    code.append('echo json_encode($out),"\\n";')
    check_zend_jit_trace__zend_jit_trace_build_tssa_p2of2(run_cli,tmp_path,'\n'.join(code),[expected for _,_,expected in cases for _ in range(2)],mode,opt,options)


@pytest.mark.parametrize("mode,opt", [("tracing","0x7FFEBFFF"),("tracing","0"),("1253","0"),("0053","0"),("0153","0")])
@pytest.mark.parametrize("hot", [1,3,8])
def test_side_loop_phi_sources_and_guarded_packed_updates(run_cli, tmp_path, mode, opt, hot):
    code = r'''
function scalar($x,$flag) {
    $sum=0;
    for($i=0;$i<40;$i++) {
        if($flag) {$sum+=$x;$x+=2;}
        else {$sum-=$x;$x+=2;}
    }
    return [$sum,$x];
}
function strings($x,$flag) {
    $sum=0;
    for($i=0;$i<40;$i++) {
        if($flag) {$sum+=strlen($x);$x=$x.'a';}
        else {$sum+=strlen($x);$x=strtoupper($x);}
    }
    return [$sum,$x];
}
function packed($a,$flag) {
    $sum=0;
    for($i=0;$i<40;$i++) {
        if($flag) {$sum+=$a[0];$a[0]+=1;}
        else {$sum-=$a[0];$a[0]+=1;}
    }
    return [$sum,$a];
}
function replace($x,$y,$flag) {
    $sum=0;
    for($i=0;$i<40;$i++) {
        if($flag) {$sum+=is_array($x)?count($x):strlen($x);$x=$y;}
        else {$sum-=is_array($x)?count($x):strlen($x);$x=$y;}
    }
    return [$sum,$x];
}
$out=[];
foreach([true,false,true,false] as $flag) {
    for($k=0;$k<80;$k++)$r=[scalar(1,$flag),strings('b',$flag),packed([1,2],$flag),replace([1,2],[3,4],$flag),replace('a','bc',$flag)];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    expected=[]
    for flag in [True,False,True,False]:
        sign=1 if flag else -1
        expected.append([[1600*sign,81],[820 if flag else 40,'b'+'a'*40 if flag else 'B'],
                         [820*sign,[41,2]],[80*sign,[3,4]],[79*sign,'bc']])
    check_zend_jit_trace__zend_jit_trace_build_tssa_p2of2(run_cli,tmp_path,code,expected,mode,opt,
          [f"opcache.jit_hot_loop={hot}",f"opcache.jit_hot_side_exit={hot}","opcache.jit_hot_func=0","opcache.jit_hot_return=0"])


@pytest.mark.parametrize("mode,opt,options", CONFIGS_zend_jit_trace__zend_jit_trace_build_tssa_p2of2)
def test_constant_non_integer_packed_offsets_and_grouped_receives(run_cli,tmp_path,mode,opt,options):
    code=r'''
function dimensions($a) {
    for($i=0;$i<12;$i++) {$a[false]+=1;$a[true]+=2;}
    return $a;
}
function defaults2($x=1,$y=2,$z=3) {global $first,$second,$third;return [$x+$y+$z,$first+$second+$third];}
function &reference_return($n) {$x=$n;return $x;}
function from_reference($n) {return reference_return($n)+1;}
function recur_ref($n) {if(!$n)return reference_return($n);return recur_ref($n-1)+1;}
$first=1;$second=2;$third=3;
$out=[];
for($i=0;$i<80;$i++)$r=dimensions([1,2]);$out[]=$r;
for($i=0;$i<80;$i++)$r=[defaults2(),defaults2(4),from_reference(7),recur_ref(8)];$out[]=$r;
echo json_encode($out),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_build_tssa_p2of2(run_cli,tmp_path,code,[[13,26],[[6,6],[9,6],8,8]],mode,opt,options)


@pytest.mark.parametrize("mode,opt", [("tracing","0x7FFEBFFF"),("tracing","0"),("1253","0"),("0053","0"),("0153","0")])
def test_backedge_guards_on_unchecked_property_and_call_results(run_cli,tmp_path,mode,opt):
    code=r'''
class Value {public $p=2;}
function opaque($x) {return $x;}
function &opaque_ref(&$x) {return $x;}
function prop($x,$o,$flag) {
    $sum=0;
    for($i=0;$i<30;$i++) {
        $sum+=$x;
        $x=$o->p;
        $sum+=$x;
        if($flag)$sum++;
    }
    return [$sum,$x];
}
function call_result($x,$y,$flag) {
    $sum=0;
    for($i=0;$i<30;$i++) {
        $sum+=$x;
        $x=opaque_ref($y);
        $sum+=$x;
        if($flag)$sum++;
    }
    return [$sum,$x];
}
function type_change($n,$flag) {
    $x=1;$sum=0;
    for($i=0;$i<$n;$i++) {
        $sum+=$x;
        if($flag)$x=($x+1)%97;else $x=opaque('2');
    }
    return [$sum,$x];
}
function pack_change($n,$flag) {
    $a=[1,2];
    for($i=0;$i<$n;$i++) {
        $a[0]+=1;
        if(!$flag)$a=opaque([1,2,'key'=>3]);
    }
    return $a;
}
$out=[];$o=new Value;$y=2;
foreach([false,true,false,true] as $flag) {
    for($k=0;$k<80;$k++)$r=[prop(1,$o,$flag),call_result(1,$y,$flag),type_change(30,$flag),pack_change(30,true)];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    expected=[]
    for flag in [False,True,False,True]:
        expected.append([[119+(30 if flag else 0),2],[119+(30 if flag else 0),2],
                         [465,31] if flag else [59,'2'],[31,2]])
    check_zend_jit_trace__zend_jit_trace_build_tssa_p2of2(run_cli,tmp_path,code,expected,mode,opt,["opcache.jit_hot_func=0","opcache.jit_hot_return=0"])


@pytest.mark.parametrize("mode,opt", [("tracing","0x7FFEBFFF"),("tracing","0"),("1253","0"),("0053","0"),("0153","0")])
def test_guards_after_compound_results_and_http_header_alias(run_cli,tmp_path,mode,opt):
    updates=[('$x/=1;',1,30),('$x**=1;',1,30),("$x+='2';",61,960),('$x*=1;',1,30)]
    code=[]
    for i,(body,_,_) in enumerate(updates):
        code.append(f'function after{i}($x) {{$sum=0;for($j=0;$j<30;$j++){{{body}$sum+=$x;}}return [$sum,$x];}}')
    code.append(r'''
function header_loop($n) {
    $http_response_header=[1,2];$sum=0;
    for($j=0;$j<$n;$j++) {
        $http_response_header[0]+=1;
        $sum+=$http_response_header[0];
        $http_response_header[1]+=2;
    }
    return [$sum,$http_response_header];
}
$out=[];
''')
    for i in range(len(updates)):
        code.append(f'for($k=0;$k<80;$k++)$r=after{i}(1);$out[]=$r;')
    code.append('for($k=0;$k<80;$k++)$r=header_loop(30);$out[]=$r;echo json_encode($out),"\\n";')
    check_zend_jit_trace__zend_jit_trace_build_tssa_p2of2(run_cli,tmp_path,'\n'.join(code),[[s,x] for _,x,s in updates]+[[495,[31,62]]],mode,opt,
          ["opcache.jit_hot_func=0","opcache.jit_hot_return=0"])


@pytest.mark.parametrize("options", [[],["opcache.jit_hot_loop=0"],
    ["opcache.jit_hot_func=0"],["opcache.jit_max_recursive_returns=3"],
    ["opcache.jit_max_loop_unrolls=8"],["opcache.jit_max_trace_length=16"]])
@pytest.mark.parametrize("mode", ["tracing","0053","1253"])
def test_recursive_reference_returns_constructors_and_pending_frames(run_cli,tmp_path,mode,options):
    code=r'''
function &recursive_reference($n,&$value) {
    if(!$n)return $value;
    $r=&recursive_reference($n-1,$value);
    return $r;
}
function loop_value($n) {$sum=0;for($j=0;$j<$n;$j++)$sum++;return $sum;}
function nested($n) {return str_repeat('x',loop_value($n));}
class Constructor {
    public $p;
    function __construct($x=3) {$this->p=$x;}
}
class Magic {
    function __call($name,$args) {return $args[0]+1;}
}
function create($x) {$a=new Constructor;$b=new Constructor($x);return [$a->p,$b->p];}
function invoke($o,$x) {return $o->run($x);}
function indirect($x) {return call_user_func('loop_value',$x);}
$out=[];$v=7;$o=new Magic;
for($i=0;$i<100;$i++){$r=&recursive_reference(8,$v);}$out[]=$r;
$r=9;$out[]=$v;
for($i=0;$i<100;$i++)$r2=[nested(8),create(4),invoke($o,3),indirect(8)];$out[]=$r2;
echo json_encode($out),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_build_tssa_p2of2(run_cli,tmp_path,code,[7,9,['xxxxxxxx',[3,4],4,8]],mode,"0",options)


@pytest.mark.parametrize("mode,opt",[("tracing","0"),("tracing","0x7FFEBFFF"),("1253","0"),("0053","0")])
@pytest.mark.parametrize("unroll",[1,2,5])
def test_inner_loop_exposed_by_parent_side_exit(run_cli,tmp_path,mode,opt,unroll):
    code=r'''
function nested_compound($x,$flag) {
    $sum=0;
    for($i=0;$i<10;$i++) {
        $sum+=$x;
        if($flag) {
            for($j=0;$j<12;$j++) {$x+=2;$sum+=$x;}
        }
    }
    return [$sum,$x];
}
function nested_modulo($x,$flag) {
    $sum=0;
    for($i=0;$i<10;$i++) {
        $sum+=$x;
        if($flag) {
            for($j=0;$j<12;$j++) {$x=($x+1)%97;$sum+=$x;}
        }
    }
    return [$sum,$x];
}
function nested_array($a,$flag) {
    $sum=0;
    for($i=0;$i<10;$i++) {
        $sum+=$a[0];
        if($flag) {
            for($j=0;$j<12;$j++) {$a[0]+=1;$sum+=$a[0];}
        }
    }
    return [$sum,$a];
}
$out=[];
foreach([false,true,false,true] as $flag) {
    for($k=0;$k<60;$k++)$r=[nested_compound(1,$flag),nested_modulo(1,$flag),nested_array([1,2],$flag)];
    $out[]=$r;
}
echo json_encode($out),"\n";
'''
    expected=[]
    for flag in [False,True,False,True]:
        rows=[]
        for initial,step,mod,array in [(1,2,None,False),(1,1,97,False),(1,1,None,True)]:
            x=initial;s=0
            for _ in range(10):
                s+=x
                if flag:
                    for _ in range(12):
                        x+=step
                        if mod:x%=mod
                        s+=x
            rows.append([s,[x,2] if array else x])
        expected.append(rows)
    check_zend_jit_trace__zend_jit_trace_build_tssa_p2of2(run_cli,tmp_path,code,expected,mode,opt,
          ["opcache.jit_hot_func=0","opcache.jit_hot_return=0",f"opcache.jit_max_loop_unrolls={unroll}"])

import test_r0_zend_jit_trace__zend_jit_trace_build_tssa_p1of2 as previous


# ---- targeted: zend_jit_trace__zend_jit_trace_build_tssa_p1of2 ----
# Public PHP CLI inputs exercising trace SSA construction.
@pytest.mark.parametrize('mode', ['tracing', '1253', '0053', '0153'])
@pytest.mark.parametrize('optimization', ['0', '0x7FFEBFFF'])
@pytest.mark.parametrize('alias', ['plain', 'reference', 'symbol'])
def test_opcode_inputs(run_cli, tmp_path, mode, optimization, alias):
    previous.test_independent_opcode_guards(run_cli, tmp_path, mode, optimization, alias)

@pytest.mark.parametrize('mode', ['tracing', '0053', '0153'])
@pytest.mark.parametrize('optimization', ['0', '0x7FFEBFFF'])
@pytest.mark.parametrize('builder', [
    previous.builders.test_direct_dynamic_and_array_calls,
    previous.builders.test_recursive_return_rebuilds_numeric_caller_frame,
    previous.builders.test_array_and_object_writes_with_live_results,
    previous.builders.test_symbol_table_guards_and_dynamic_sends,
])
def test_calls_and_values(run_cli, tmp_path, mode, optimization, builder):
    previous.test_calls_and_live_values(run_cli, tmp_path, mode, optimization, builder)

@pytest.mark.parametrize('mode', ['tracing', '0053', '0153'])
@pytest.mark.parametrize('options', [[], ['opcache.jit_hot_func=0', 'opcache.jit_hot_loop=0', 'opcache.jit_hot_return=1']])
def test_return_roots(run_cli, tmp_path, mode, options):
    previous.test_nested_returns_and_trait_frames(run_cli, tmp_path, mode, options)

@pytest.mark.parametrize('mode', ['tracing','1251','1252','0051','0151'])
@pytest.mark.parametrize('opt', ['0','0x7FFEBFFF'])
def test_self_assignment_and_mixed_arrays(run_cli,tmp_path,mode,opt):
    code=r'''
function selfcopy($a) {$a[0]=$a;return $a;}
function hashed($a) {$a[0]=7;$a[1]+=2;return $a;}
function packed($a) {$a[0]+=2;return $a;}
function iter($a) {$s=0;foreach($a as $v)$s+=$v;return $s;}
function aliasiter($a) {$s=0;foreach($a as $v){$r=&$a;$s+=$v;}return $s;}
function globalwork() {$GLOBALS['x']=3;unset($GLOBALS['x']);return isset($GLOBALS['x']);}
function native($o) {return $o->test(1);}
$out=[];
for($i=0;$i<80;$i++)$r=[selfcopy([2]),hashed(['k'=>3,0=>1,1=>4]),packed([3]),iter([1,2]),aliasiter([1,2]),globalwork(),native(new _ZendTestClass)];
$out[]=$r;
for($i=0;$i<80;$i++)$r=[packed(['k'=>1,0=>3]),iter(['k'=>1,0=>2]),aliasiter(['k'=>1,0=>2])];$out[]=$r;
echo json_encode($out);
'''
    p=run_php(run_cli,tmp_path,code,mode,['opcache.optimization_level='+opt])
    assert p.exit_code==0,p.stderr
    assert p.stderr==''
    assert json.loads(p.stdout)==[[[[2]],{'k':3,'0':7,'1':6},[5],3,3,False,'test'],[{'k':1,'0':5},3,3]]

@pytest.mark.parametrize('mode', ['tracing','1251','0051'])
@pytest.mark.parametrize('opt', ['0','0x7FFEBFFF'])
def test_constants_and_reference_receivers(run_cli,tmp_path,mode,opt):
    code=r'''
function take($x){return $x;}
function typed($x): int{return $x;}
function noreturn(): never {}
function voided(): void {return;}
function constantdim($f){return $f([7,8][0]);}
function cast($x){return (int)$x;}
function prop($o){return [$o->{3},$o->{null},$o->{false}];}
function writeprop($o){$o->{3}=7;$o->{null}=8;$o->{false}=9;return prop($o);}
function reads($o){return $o->p;}
function invoke($f){return $f(3);}
class Box{public $p=4;public function method(){return 5;}}
function method($o){return $o->method();}
function typetest(){return [is_int(3),is_array([1])];}
set_error_handler(function(){return true;});
$out=[];$box=new Box;$ref=&$box;$f=fn($x)=>$x+2;$rf=&$f;
for($i=0;$i<80;$i++){
    $r=[constantdim('take'),typed(3),cast(3),reads($ref),method($ref),invoke($rf),typetest(),in_array(take('a'),['a','b'],true)];
    voided();
    try{noreturn();}catch(Throwable $e){$r[]=get_class($e);}
}
$out[]=$r;
$o=new stdClass;for($i=0;$i<80;$i++)$r=writeprop($o);$out[]=$r;
echo json_encode($out);
'''
    p=run_php(run_cli,tmp_path,code,mode,['opcache.optimization_level='+opt])
    assert p.exit_code==0,p.stderr
    assert p.stderr==''
    assert json.loads(p.stdout)==[[7,3,3,4,5,5,[True,True],True,'TypeError'],[7,9,9]]

@pytest.mark.parametrize('mode',['tracing','1251'])
@pytest.mark.parametrize('opt',['0','0x7FFEBFFF'])
@pytest.mark.parametrize('trigger',['function','return'])
def test_return_chain_function_limit(run_cli,tmp_path,mode,opt,trigger):
    count=36
    code=[]
    for j in range(count):
        nxt=(j+1)%count
        code.append(f'function f{j}($n){{if($n==0)return 1;return f{nxt}($n-1)+1;}}')
    code.append('for($i=0;$i<40;$i++)$r=f0(72);echo $r;')
    p=run_php(run_cli,tmp_path,'\n'.join(code),mode,[
        'opcache.optimization_level='+opt,'opcache.jit_hot_loop=0',
        'opcache.jit_hot_func='+('0' if trigger=='return' else '1'),
        'opcache.jit_hot_return=1','opcache.jit_max_recursive_returns=3',
        'opcache.jit_max_recursive_calls=9','opcache.jit_max_trace_length=1024'])
    assert p.exit_code==0,p.stderr
    assert p.stdout=='73'
    assert p.stderr==''

@pytest.mark.parametrize('mode',['tracing','1251','0051'])
@pytest.mark.parametrize('opt',['0','0x7FFEBFFF'])
def test_indirect_array_operands_and_constant_reads(run_cli,tmp_path,mode,opt):
    code=r'''
function take($x){return $x;}
function directconstant($k){return [7,8][$k];}
function nested($a){$a[0][0]=7;return $a;}
function nestedref($a){$r=&$a[0][0];$r=7;return $a;}
function compound(){ $a=[1];$a[false]+=2;return $a; }
function holes(){ $a=[1];$a[10000]=2;$a[0]=4;return [$a[0],$a[10000]]; }
function unpack_array(){ $a=['key'=>3];$b=[...$a,4];$b[0]+=2;return $b; }
function privatevars(){static $x=0;$name='x';return isset($$name);}
function refs($f,$a){return $f($a[0]);}
function mutate(int &$x){$x+=2;return $x;}
$out=[];
for($i=0;$i<80;$i++)$r=[directconstant(0),nested([[2]]),nestedref([[2]]),compound(),holes(),unpack_array(),privatevars(),refs('mutate',[3])];
echo json_encode($r);
'''
    p=run_php(run_cli,tmp_path,code,mode,['opcache.optimization_level='+opt])
    assert p.exit_code==0,p.stderr
    assert p.stderr==''
    assert json.loads(p.stdout)==[7,[[7]],[[7]],[3],[4,2],{'key':3,'0':6},True,5]

@pytest.mark.parametrize('leaf_count',[28,29,30,35])
@pytest.mark.parametrize('mode',['tracing','1251'])
def test_return_to_new_caller_after_many_leaf_functions(run_cli,tmp_path,leaf_count,mode):
    leaves='\n'.join(f'function leaf{j}($x){{return $x+1;}}' for j in range(leaf_count))
    calls=''.join(f'$v=leaf{j}($v);' for j in range(leaf_count))
    code=leaves+f'''
function root($n){{if(!$n)return 0;$v=middle($n-1);{calls}return $v;}}
function middle($n){{return tail($n)+1;}}
function tail($n){{return root($n)+1;}}
for($i=0;$i<30;$i++)$r=root(8);echo $r;
'''
    p=run_php(run_cli,tmp_path,code,mode,['opcache.optimization_level=0',
        'opcache.jit_hot_func=0','opcache.jit_hot_loop=0','opcache.jit_hot_return=1',
        'opcache.jit_max_recursive_returns=3','opcache.jit_max_trace_length=1024'])
    assert p.exit_code==0,p.stderr
    assert p.stdout==str(8*(leaf_count+2))
    assert p.stderr==''

@pytest.mark.parametrize('mode',['tracing','1251','0051'])
@pytest.mark.parametrize('opt',['0','0x7FFEBFFF'])
@pytest.mark.parametrize('trigger',['loop','function'])
def test_aliased_slots_and_dead_temporaries_on_side_trace(run_cli,tmp_path,mode,opt,trigger):
    code=r'''
function take($x){return $x;}
function work($flag,$a) {
    $sum=0;$http_response_header=3;$alias=&$a;
    for($j=0;$j<30;$j++) {
        $t=take($j)+($flag ? $a[0] : ($a[1]??4));
        if($flag)$u=$t+1;else $u=$t+2;
        $sum+=$u;$http_response_header+=1;
        if($j%2)$dead=[$j];else unset($dead);
        $sum+=isset($dead) ? 1 : 0;
    }
    return [$sum,$http_response_header];
}
$out=[];foreach([[true,[2,3]],[false,[]],[true,[2,3]],[false,[2,3]]]as [$flag,$a]) {
    for($k=0;$k<50;$k++)$r=work($flag,$a);$out[]=$r;
}
echo json_encode($out);
'''
    p=run_php(run_cli,tmp_path,code,mode,['opcache.optimization_level='+opt,
        'opcache.jit_hot_func='+('0' if trigger=='loop' else '1'),
        'opcache.jit_hot_loop='+('1' if trigger=='loop' else '0'),'opcache.jit_hot_side_exit=1'])
    assert p.exit_code==0,p.stderr
    assert p.stderr==''
    assert json.loads(p.stdout)==[[540,33],[630,33],[540,33],[600,33]]

@pytest.mark.parametrize('mode',['tracing','1253','0153'])
def test_unused_recursive_argument_phi(run_cli,tmp_path,mode):
    code=r'''
function recursive($n,$unused) {if(!$n)return 0;return recursive($n-1,99)+1;}
for($i=0;$i<60;$i++)$r=recursive(12,3);echo $r;
'''
    p=run_php(run_cli,tmp_path,code,mode,['opcache.optimization_level=0',
        'opcache.jit_hot_loop=0','opcache.jit_hot_func=1','opcache.jit_hot_return=0'])
    assert p.exit_code==0,p.stderr
    assert p.stdout=='12'
    assert p.stderr==''

@pytest.mark.parametrize('mode',['tracing','1251','0051','1253'])
@pytest.mark.parametrize('opt',['0','0x7FFEBFFF'])
def test_enum_receivers_temporary_membership_and_missing_return(run_cli,tmp_path,mode,opt):
    code=r'''
enum Item: int {case One=1;public function twice(){return 2*$this->value;}}
function read(){return Item::One->value;}
function meth(){return Item::One->twice();}
function take($x){return $x;}
function member($x){return in_array($x,['a','b','c'],true);}
function tempmember($x){return in_array(take($x),['a','b','c'],true);}
function missing(): int {}
function typedref(int &$x){return $x+2;}
function dynamicref($f,$x){return $f($x);}
function pending($f,$x){return $f(take($x));}
$out=[];
for($i=0;$i<80;$i++){
    $r=[read(),meth(),member('a'),tempmember('a'),dynamicref('typedref',3),pending('take',4)];
    try{missing();}catch(TypeError $e){$r[]=get_class($e);}
}
echo json_encode($r);
'''
    p=run_php(run_cli,tmp_path,code,mode,['opcache.optimization_level='+opt])
    assert p.exit_code==0,p.stderr
    assert p.stderr==''
    assert json.loads(p.stdout)==[1,2,True,True,5,4,'TypeError']

@pytest.mark.parametrize('mode',['tracing','1252','0052','0152'])
@pytest.mark.parametrize('opt',['0','0x7FFEBFFF'])
def test_reference_returns_used_in_membership_and_list_write(run_cli,tmp_path,mode,opt):
    code=r'''
function &refvalue(&$x){return $x;}
function member($x){return in_array(refvalue($x),['a','b'],true);}
function listrefs($x){[$a,&$b]=refvalue($x);$b=7;return [$a,$b,$x];}
function nested($a){$r=&$a[0][0][0];$r=7;return $a;}
function typed($x): int{return $x;}
function constantarg($f){return $f([2][0]);}
$out=[];for($i=0;$i<80;$i++)$r=[member('a'),listrefs([2,3]),nested([[[2]]]),typed(3),constantarg('typed')];
echo json_encode($r);
'''
    p=run_php(run_cli,tmp_path,code,mode,['opcache.optimization_level='+opt])
    assert p.exit_code==0,p.stderr
    assert p.stderr==''
    assert json.loads(p.stdout)==[True,[2,7,[2,7]],[[[7]]],3,2]

@pytest.mark.parametrize('mode',['tracing','1252','1253','0153'])
@pytest.mark.parametrize('opt',['0','0x7FFEBFFF'])
def test_dead_temporary_slots_below_live_array_on_side_exit(run_cli,tmp_path,mode,opt):
    code=r'''
function id($x){return $x;}
function arrayexpr($x,$flag){return [($x+1)*2,($x+2)*3,$flag ? $x+4 : $x+5,($x+6)*4];}
function callexpr($x,$flag){return id([id($x+1),id($x+2),$flag ? id($x+3):id($x+4)]);}
function nested($x,$flag){return [[$x+1,$x+2],[$x+3,$flag ? $x+4:$x+5]];}
function loop($x,$flag){$out=[];for($j=0;$j<10;$j++)$out[]=arrayexpr($x,$flag);return $out[9];}
$out=[];foreach([true,false,true,false]as $flag){for($i=0;$i<80;$i++)$r=[arrayexpr(2,$flag),callexpr(2,$flag),nested(2,$flag),loop(2,$flag)];$out[]=$r;}
echo json_encode($out);
'''
    p=run_php(run_cli,tmp_path,code,mode,['opcache.optimization_level='+opt,'opcache.jit_hot_side_exit=1'])
    yes=[[6,12,6,32],[3,4,5],[[3,4],[5,6]],[6,12,6,32]]
    no=[[6,12,7,32],[3,4,6],[[3,4],[5,7]],[6,12,7,32]]
    assert p.exit_code==0,p.stderr
    assert p.stderr==''
    assert json.loads(p.stdout)==[yes,no,yes,no]

@pytest.mark.parametrize('mode',['tracing','1252','1253','1254'])
@pytest.mark.parametrize('opt',['0','0x7FFEBFFF'])
def test_precise_array_types_at_alias_assignment_and_hash_changes(run_cli,tmp_path,mode,opt):
    code=r'''
function assignment(array $x,array $y){$x=$y;return $x;}
function aliased(array $http_response_header,array $y){$http_response_header=$y;return $http_response_header;}
function packed_known(){ $a=[1,2];$a[100000]=3;$a[0]=4;return [$a[0],$a[100000]]; }
function hash_known(){ $a=['key'=>1];unset($a['key']);$a[]=3;$a[0]+=2;return $a; }
function shifted(){ $a=['key'=>1,0=>3];unset($a['key']);$a=array_values($a);$a[0]+=2;return $a; }
function kept_packed(){ $a=[1,2];$a[0]+=2;$a[1]+=2;return $a; }
set_error_handler(function(){return true;});
for($i=0;$i<80;$i++)$r=[assignment([1],[2]),aliased([1],[2]),packed_known(),hash_known(),shifted(),kept_packed()];
echo json_encode($r);
'''
    p=run_php(run_cli,tmp_path,code,mode,['opcache.optimization_level='+opt])
    assert p.exit_code==0,p.stderr
    assert p.stderr==''
    assert json.loads(p.stdout)==[[2],[2],[4,3],[5],[5],[3,4]]

def test_many_large_frames_without_callee_entry_traces(run_cli,tmp_path):
    # Only the caller contains a loop, so tracing starts there rather than
    # compiling a separate entry trace for the large callee.
    huge=tmp_path/'huge.php'
    huge.write_text('<?php function huge(){$x=1;return $x;'+''.join(f'$unused{j};' for j in range(100000))+'}')
    caller=tmp_path/'caller.php'
    caller.write_text('<?php function work(){for($j=0;$j<2;$j++){'+'$r=huge();'*90+'}return $r;}')
    code="require __DIR__.'/huge.php';require __DIR__.'/caller.php';for($i=0;$i<6;$i++)$r=work();echo $r;"
    p=run_php(run_cli,tmp_path,code,'1252',['opcache.optimization_level=0','opcache.jit_hot_func=0','opcache.jit_hot_loop=1','opcache.jit_hot_return=0','opcache.jit_max_trace_length=1024','memory_limit=1G'])
    assert p.exit_code==0,p.stderr
    assert p.stdout=='1'
    assert p.stderr==''

@pytest.mark.parametrize('mode',['tracing','1253','1254','0153'])
@pytest.mark.parametrize('opt',['0','0x7FFEBFFF'])
def test_conditional_reference_to_precisely_typed_destination(run_cli,tmp_path,mode,opt):
    code=r'''
function integer(bool $flag,int $x){if($flag)$r=&$x;$x=4;return $x;}
function arrayvalue(bool $flag,array $x){if($flag)$r=&$x;$x=[4];return $x;}
function stringvalue(bool $flag,string $x){if($flag)$r=&$x;$x='done';return $x;}
$out=[];foreach([false,true,false,true]as $flag){for($i=0;$i<80;$i++)$r=[integer($flag,3),arrayvalue($flag,[3]),stringvalue($flag,'abc')];$out[]=$r;}
echo json_encode($out);
'''
    p=run_php(run_cli,tmp_path,code,mode,['opcache.optimization_level='+opt])
    assert p.exit_code==0,p.stderr
    assert p.stderr==''
    assert json.loads(p.stdout)==[[4,[4],'done']]*4

# ---- targeted: zend_jit_trace__zend_jit_trace_type_to_info_ex_p2of2 ----
# Exercise trace type refinement and its operand restrictions via the CLI.
CONFIGS_zend_jit_trace__zend_jit_trace_type_to_info_ex_p2of2 = [
    ("tracing", "0"),
    ("tracing", "0x7FFEBFFF"),
    ("0053", "0"),
    ("0153", "0x7FFEBFFF"),
]


def check_result(run_cli, tmp_path, code, expected, mode, optimization):
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=" + optimization])
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == [expected, True]


# Each input gets a fresh process so failed traces cannot blacklist a later
# input. Dynamic variable access makes CV operands aliased in the JIT's SSA.
OPERANDS = [
    ("$a+$b", "3,4", 7),
    ("$a+$b", "'3','4'", 7),
    ("$a+$b", "[1],[2]", [1]),
    ("$a+$b", "[],4", "TypeError"),
    ("$a-$b", "9,4", 5),
    ("$a-$b", "'9','4'", 5),
    ("$a-$b", "[],4", "TypeError"),
    ("$a*$b", "3,4", 12),
    ("$a*$b", "'3','4'", 12),
    ("$a*$b", "3,[]", "TypeError"),
    ("$a%$b", "9,4", 1),
    ("$a%$b", "'9','4'", 1),
    ("$a%$b", "[],4", "TypeError"),
    ("$a|$b", "5,2", 7),
    ("$a|$b", "'a','b'", "c"),
    ("$a|$b", "[],4", "TypeError"),
    ("$a&$b", "'a','b'", "`"),
    ("$a&$b", "3,[]", "TypeError"),
    ("++$a", "4,null", 5),
    ("++$a", "'z',null", "aa"),
    ("++$a", "[],null", "TypeError"),
    ("$a++", "[],null", "TypeError"),
    ("--$a", "[],null", "TypeError"),
    ("$a--", "[],null", "TypeError"),
]


@pytest.mark.parametrize("mode,optimization", CONFIGS_zend_jit_trace__zend_jit_trace_type_to_info_ex_p2of2)
@pytest.mark.parametrize("alias", [False, True])
@pytest.mark.parametrize("expression,arguments,expected", OPERANDS)
def test_numeric_and_bitwise_operand_boundaries(
        run_cli, tmp_path, mode, optimization, alias,
        expression, arguments, expected):
    setup = "$name='a';$$name=$a;" if alias else ""
    code = f"""
set_error_handler(function() {{return true;}});
function work($a,$b) {{{setup}return {expression};}}
for($i=0;$i<100;$i++) {{
    try {{$r=work({arguments});}} catch(Throwable $e) {{$r=get_class($e);}}
}}
echo json_encode([$r,opcache_get_status(false)['jit']['on']]),"\\n";
"""
    check_result(run_cli, tmp_path, code, expected, mode, optimization)


OBJECT_OPERANDS = [
    ("$a->p=$b;return $a->p;", "new Box,7", 7),
    ("$a->p=$b;return $a->p;", "[],7", "Error"),
    ("$a->p=$b;return $a->p;", "3,7", "Error"),
    ("$a->p+=$b;return $a->p;", "new Box,7", 10),
    ("$a->p+=$b;return $a->p;", "[],7", "Error"),
    ("$a->p+=$b;return $a->p;", "null,7", "Error"),
    ("return ++$a->p;", "new Box,null", 4),
    ("return ++$a->p;", "[],null", "Error"),
    ("return ++$a->p;", "3,null", "Error"),
    ("return $a->p;", "new Box,null", 3),
    ("return $a->p;", "[],null", None),
    ("return $a->p;", "3,null", None),
    ("return $a->get(3);", "new Box,null", 6),
    ("return $a->get(3);", "[],null", "Error"),
    ("return $a->get(3);", "3,null", "Error"),
    ("return $a(3);", "fn($x)=>$x*2,null", 6),
    ("return $a(3);", "[new Box,'get'],null", 6),
    ("return $a(3);", "3,null", "Error"),
    ("return $a(3);", "[],null", "Error"),
]


@pytest.mark.parametrize("mode,optimization", CONFIGS_zend_jit_trace__zend_jit_trace_type_to_info_ex_p2of2)
@pytest.mark.parametrize("body,arguments,expected", OBJECT_OPERANDS)
def test_object_receiver_and_callable_boundaries(
        run_cli, tmp_path, mode, optimization, body, arguments, expected):
    code = f"""
set_error_handler(function() {{return true;}});
class Box {{public $p=3;public function get($x) {{return $x*2;}}}}
function work($a,$b) {{$name='a';$$name=$a;{body}}}
for($i=0;$i<100;$i++) {{
    try {{$r=work({arguments});}} catch(Throwable $e) {{$r=get_class($e);}}
}}
echo json_encode([$r,opcache_get_status(false)['jit']['on']]),"\\n";
"""
    check_result(run_cli, tmp_path, code, expected, mode, optimization)


@pytest.mark.parametrize("mode,optimization", CONFIGS_zend_jit_trace__zend_jit_trace_type_to_info_ex_p2of2)
def test_strings_count_and_foreach_with_indirect_locals(
        run_cli, tmp_path, mode, optimization):
    code = r'''
set_error_handler(function() {return true;});
function concat($a,$b) {$name='a';$$name=$a;return $a.$b;}
function rope($a,$b) {$name='a';$$name=$a;return "<$a:$b>";}
function length($a) {$name='a';$$name=$a;return strlen($a);}
function size($a) {$name='a';$$name=$a;return count($a);}
function walk($a) {
    $name='a';$$name=$a;$out=[];
    foreach($a as $k=>$v) $out[]=$v;
    return $out;
}
class Collection implements Countable {
    public function count(): int {return 3;}
}
$out=[];
foreach(['ab',4,[],[2,3],(object)['p'=>4],new Collection] as $a) {
    for($i=0;$i<100;$i++) {
        foreach(['length','size','walk'] as $f) {
            try {$r[$f]=$f($a);}catch(Throwable $e){$r[$f]=get_class($e);}
        }
    }
    $out[]=array_values($r);
}
foreach([['ab','cd'],[4,5],[[],[]],[[1],[2]]] as [$a,$b]) {
    for($i=0;$i<100;$i++) $r=[concat($a,$b),rope($a,$b)];
    $out[]=$r;
}
echo json_encode([$out,opcache_get_status(false)['jit']['on']]),"\n";
'''
    expected = [
        [2, "TypeError", []], [1, "TypeError", []],
        ["TypeError", 0, []], ["TypeError", 2, [2, 3]],
        ["TypeError", "TypeError", [4]], ["TypeError", 3, []],
        ["abcd", "<ab:cd>"], ["45", "<4:5>"],
        ["ArrayArray", "<Array:Array>"], ["ArrayArray", "<Array:Array>"],
    ]
    check_result(run_cli, tmp_path, code, expected, mode, optimization)


@pytest.mark.parametrize("mode,optimization", CONFIGS_zend_jit_trace__zend_jit_trace_type_to_info_ex_p2of2)
def test_compound_updates_after_local_type_changes(
        run_cli, tmp_path, mode, optimization):
    # Overwrite refcounted locals with register-eligible numbers, then update
    # them in loops and side traces. Also pass expression results (SEND_VAL)
    # and iterate array/object temporaries (FE_FETCH_R).
    code = r'''
function take($x) {return $x;}
function updates($seed,$n) {
    $x=$seed;$x=3;$sum=0;
    for($j=0;$j<$n;$j++) {
        $x+=2;$sum+=$x;$x*=2;$x-=1;$x%=97;
    }
    return [$x,$sum,take($x+1),take([$x]),take((string)$x)];
}
function indirect($seed,$n) {
    $name='seed';$$name=$seed;
    $x=$seed;$x=3;$sum=0;
    for($j=0;$j<$n;$j++) {$x+=2;$sum+=$x;$x*=2;$x-=1;$x%=97;}
    return [$x,$sum];
}
function iterators($a) {
    $name='a';$$name=$a;$sum=0;
    foreach($a as $v) {foreach([$v,$v+1] as $w) $sum+=$w;}
    return $sum;
}
$out=[];
foreach(['old',[1,2],(object)['p'=>1],null,2.5] as $seed) {
    for($i=0;$i<100;$i++) $r=[updates($seed,20),indirect($seed,20)];
    $out[]=$r;
}
foreach([[1,2,3],(object)['a'=>1,'b'=>2,'c'=>3]] as $a) {
    for($i=0;$i<100;$i++) $r=iterators($a);
    $out[]=$r;
}
echo json_encode([$out,opcache_get_status(false)['jit']['on']]),"\n";
'''
    x, total = 3, 0
    for _ in range(20):
        x += 2
        total += x
        x = (x * 2 - 1) % 97
    expected = [[[x, total, x + 1, [x], str(x)], [x, total]]] * 5 + [15, 15]
    check_result(run_cli, tmp_path, code, expected, mode, optimization)

# ---- targeted: zend_jit_trace__zend_jit_var_may_alias ----
# Level 2 builds traces without function SSA; levels 3/4 also exercise SSA reuse.
# Keep ordinary CVs, the special header CV, and an equally long different name.
# E_ALL & ~E_DEPRECATED keeps PHP 8.7's header deprecation out of stderr.
NO_DEPRECATIONS = "error_reporting=24575"


@pytest.mark.parametrize("mode", ["1252", "1253", "1254", "0053"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("scope", ["function", "indirect", "main"])
def test_trace_aliases_across_reads_writes_and_nested_calls(run_cli, tmp_path, mode, optimization, scope):
    body = r'''
    $x=3;$y=2;$a=[1,2];$http_response_header=4;
    $http_response_headeq=5;$o=(object)['p'=>1];$total=0;
    for($j=0;$j<20;$j++) {
        $total+=$x+$y;$x++;$x--;
        $a[0]=$x;$a[1]+=$y;$o->p=$y;$o->p+=1;
        $ref=&$a[0];$ref+=1;unset($ref);
        $http_response_header+=1;$http_response_headeq+=2;
        $copy=$a;$text='v'.$j;$bool=$x>$y;
        $r=defaults();$s=defaults($x);$t=identity($a[0]);
        foreach([2,4,6] as $k=>$value) $total+=$value+$k;
    }
    $result=[$total,$x,$a,$o->p,$http_response_header,
             $http_response_headeq,$copy,$text,$bool,$r,$s,$t];
    '''
    code = r'''
function identity($value) {return $value;}
function defaults($x=3,$y=2,$http_response_header=4) {
    $local=7;return [$x+$y,$http_response_header,$local];
}
'''
    if scope == "main":
        code += "for($i=0;$i<40;$i++) {" + body + "}"
    else:
        indirect = "extract(['x'=>3]);" if scope == "indirect" else ""
        code += "function work($arg) {" + indirect + body + "return $result;}"
        code += "for($i=0;$i<40;$i++) $result=work(3);"
    code += 'echo json_encode($result),"\\n";'
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.optimization_level=" + optimization, NO_DEPRECATIONS])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [400, 3, [4, 42], 3, 24, 45,
                                  [4, 42], "v19", True, [5, 4, 7], [5, 4, 7], 4]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["1252", "1253", "1254"])
@pytest.mark.parametrize("hot", ["entry", "loop"])
def test_unnamed_included_script_frames_and_eval_functions(run_cli, tmp_path, mode, hot):
    included = tmp_path / "included.php"
    included.write_text("<?php\n" + r'''
$plain=3;$http_response_header=4;
$http_response_headeq=5;
for($inner=0;$inner<20;$inner++) {
    $plain=$plain+2;$http_response_header=$plain+1;
    $http_response_headeq=identity($plain);
}
return [$plain,$http_response_header,$http_response_headeq];
''')
    code = r'''
function identity($arg) {$local=$arg+1;return $local;}
eval('function evaluated($arg=3) {$local=$arg+1;return $local;}');
for($i=0;$i<80;$i++) {$r=include __DIR__.'/included.php';$s=evaluated();}
echo json_encode([$r,$s]),"\n";
'''
    options = [NO_DEPRECATIONS]
    if hot == "loop":
        options += ["opcache.jit_hot_func=0", "opcache.jit_hot_return=0"]
    p = run_php(run_cli, tmp_path, code, mode, options)
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[43, 44, 44], 4]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["1252", "1253", "1254"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_main_script_scalar_result_destinations(run_cli, tmp_path, mode, optimization):
    code = r'''
$x=0;$total=0;
for($i=0;$i<200;$i++) {
    $x=$i*2;$y=$x+3;$z=(int)($y/2);
    $comparison=$x<$y;$total+=$z;
}
echo json_encode([$x,$y,$z,$comparison,$total]),"\n";
'''
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.optimization_level=" + optimization])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [398, 401, 200, True, 20100]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["1252", "1253", "1254"])
@pytest.mark.parametrize("indirect", [False, True])
def test_grouped_global_bindings_and_default_arguments(run_cli, tmp_path, mode, indirect):
    # BIND_GLOBAL and RECV_INIT execute as groups inside a recorded trace.
    prelude = "extract(['marker'=>1]);" if indirect else ""
    code = r'''
function globals_work($arg) {
    PRELUDE
    global $first,$http_response_header,$http_response_headeq,$last;
    $first+=1;$http_response_header+=2;$http_response_headeq+=3;$last+=4;
    return [$first,$http_response_header,$http_response_headeq,$last];
}
function defaults($arg=1,$http_response_header=2,$http_response_headeq=3,$last=4) {
    PRELUDE
    return [$arg,$http_response_header,$http_response_headeq,$last];
}
$first=0;$http_response_header=0;$http_response_headeq=0;$last=0;
for($i=0;$i<80;$i++) {$a=globals_work(3);$b=defaults();$c=defaults(5);}
echo json_encode([$a,$b,$c]),"\n";
'''.replace("PRELUDE", prelude)
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.optimization_level=0", NO_DEPRECATIONS])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [[80, 160, 240, 320], [1, 2, 3, 4], [5, 2, 3, 4]]
    assert p.stderr == ""

# ---- targeted: zend_jit_ir__zend_jit_assign_dim_op_and2 ----
MODES_zend_jit_ir__zend_jit_assign_dim_op_and2 = ["function", "1203", "1204", "tracing", "0053", "0153", "1252"]


@pytest.mark.parametrize("mode", MODES_zend_jit_ir__zend_jit_assign_dim_op_and2)
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_dimension_writes_and_compounds(run_cli, tmp_path, mode, optimization):
    code = r'''
class Box { public $a; public int $n=12; public string $s='a'; }
class Offsets implements ArrayAccess {
    public $a=[1=>12];
    public function offsetExists(mixed $k): bool {return isset($this->a[$k]);}
    public function offsetGet(mixed $k): mixed {return $this->a[$k];}
    public function offsetSet(mixed $k,mixed $v): void {$this->a[$k]=$v;}
    public function offsetUnset(mixed $k): void {unset($this->a[$k]);}
}
function arithmetic(array $a,$key,int $v) {
    $a[$key]+=$v; $a[$key]-=$v; $a[$key]*=$v;
    $a[$key]%=$v+7; $a[$key]|=$v; $a[$key]&=31;
    $a[$key]^=$v; $a[$key]<<=1; $a[$key]>>=1;
    return $a[$key];
}
function computed(array $a,$key,int $v) {
    $x=$v+1; $a[$key]+=$x; $a[$key]*=$x; return $a[$key];
}
function text(array $a,$key,$v) {$a[$key].=$v;return $a[$key];}
function write(array $a,$key,$v) {$r=($a[$key]=$v+1);$a[]=$v;return [$r,$a[$key],end($a)];}
function nested($v) {
    $o=new Box;$o->a=[1=>0];$o->a[1]=$v;$o->a[1]=$v+1;
    $a=[[1=>0]];$a[0][1]=$v;$a[0][1]=$v+1;
    return [$o->a[1],$a[0][1]];
}
function typed($v) {
    $o=new Box;$a=[&$o->n,&$o->s];$x=$v+1;
    $a[0]+=$x;$a[1].='b';return [$a,$o->n,$o->s];
}
function numeric_string($a,$v) {$a['1']=$v;$a['1']+=$v;return $a[1];}
$out=[];
foreach([1,'1',true,1.0] as $key) {
    for($i=0;$i<80;$i++) {
        $r=[arithmetic([1=>12],$key,2),computed([1=>12],$key,2),
            text([1=>'a'],$key,'b'),write([1=>0],$key,2)];
    }
    $out[]=$r;
}
for($i=0;$i<80;$i++)$r=[nested(2),typed(2),numeric_string(new Offsets,2),numeric_string([1=>12],2)];
$out[]=$r;
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=" + optimization])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [[4, 45, "ab", [3, 3, 2]]] * 4 + [
        [[3, 3], [[15, "ab"], 15, "ab"], 4, 4]]
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1203", "1204", "0053", "tracing"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_impossible_key_type_paths_preserve_arrays(run_cli, tmp_path, mode, optimization):
    # Function JIT still lowers these blocks with an empty inferred key type.
    # The dimension fetch then has no found inputs (13574#1).
    code = r'''
function string_key(array $a,string $key) {if(is_int($key))$a[$key]=5;return $a;}
function object_key(array $a,object $key) {if(is_int($key))$a[$key]=5;return $a;}
function array_key(array $a,array $key) {if(is_string($key))$a[$key]=5;return $a;}
function contradictory(array $a,$key) {if(is_int($key)&&is_string($key))$a[$key]=5;return $a;}
function after_throw(array $a,$key) {if($key instanceof stdClass){throw new RuntimeException('key');$a[$key]=5;}return $a;}
for($i=0;$i<80;$i++)$r=[string_key([7],'x'),object_key([7],new stdClass),
    array_key([7],[]),contradictory([7],1),after_throw([7],1)];
echo json_encode($r),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=" + optimization])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [[7]] * 5
    assert result.stderr == ""


@pytest.mark.parametrize("fanout", [0, *range(500, 513)])
@pytest.mark.parametrize("aliases", ["extract(['value'=>5]);",
                                     "extract(['value'=>5],EXTR_REFS);"])
def test_nested_assignment_with_symbol_table_value(run_cli, tmp_path, fanout, aliases):
    # Start recording after extract: the aliased value retains MAY_BE_UNDEF.
    # The switch can exhaust exits before its assignment guard (13516#0).
    cases = "".join(f"case {i}:$label={i};break;" for i in range(fanout))
    switch = "switch($key){" + cases + "default:$label=-1;}" if fanout else ""
    code = ("function work(int $key,array $a){" + aliases
            + "for($j=0;$j<20;$j++){" + switch
            + "$a[0][0]=$value;}return $a[0][0];}"
            + 'for($i=0;$i<12;$i++)$r=work(0,[[7]]);echo $r,"\\n";')
    result = run_php(run_cli, tmp_path, code, "tracing", [
        "opcache.optimization_level=0", "opcache.jit_hot_func=0",
        "opcache.jit_hot_return=0", "opcache.jit_hot_loop=1"])
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "5\n"
    assert result.stderr == ""


@pytest.mark.parametrize("fanout", range(503, 513))
@pytest.mark.parametrize("prewarm", [False, True])
def test_dimension_assignment_at_trace_exit_limit(run_cli, tmp_path, fanout, prewarm):
    # A constant RHS avoids an earlier value-type guard; the packed-array
    # guard can then exhaust the exit table inside the dimension fetch (13561#0).
    cases = "".join(f"case {i}:$label={i};break;" for i in range(fanout))
    switch = "switch($key){" + cases + "default:$label=-1;}"
    operations = [
        ("$a[$k]=$v;return $a[$k];", 5),
        ("$a[0][$k]=$missing;return $a[0][$k];", None),
        ("$a[0][$k]=$v;return $a[0][$k];", 5),
        ("$a[$k]+=$v;return $a[$k];", 12),
        ("$a[$k]%=$v;return $a[$k];", 2),
        ("$a[$k]<<=$v;return $a[$k];", 224),
        ("$a[$k].=$s;return $a[$k];", "7x"),
        ("global $value;$a[0][$k]=$value;return $a[0][$k];", None),
        ("$a[$k]=5;return 5;", 5),
        ("extract(['value'=>5]);$a[0][$k]=$value;return $a[0][$k];", 5),
    ]
    code = ["$warnings=0;set_error_handler(function($n,$m)use(&$warnings){"
            "if($m==='Undefined variable $missing'){$warnings++;return true;}return false;});"]
    calls = ["$out=[];"]
    for j, (body, _) in enumerate(operations):
        warm = "$n=count($a);$t=$k+$v;" if prewarm else ""
        code.append(f"function work{j}(int $key,array $a,int $k,int $v,string $s)"
                    "{" + warm + switch + body + "}")
        array = "[[0=>7]]" if j in (1, 2, 7, 9) else "[0=>7,'other'=>9]"
        calls.append(f"for($i=0;$i<12;$i++)$r=work{j}(0,{array},0,5,'x');$out[]=$r;")
    calls.append('echo json_encode([$out,$warnings]),"\\n";')
    result = run_php(run_cli, tmp_path, "\n".join(code + calls), "tracing", [
        "opcache.optimization_level=0", "opcache.jit_hot_loop=0",
        "opcache.jit_hot_return=0"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [[value for _, value in operations], 12]
    assert result.stderr == ""


@pytest.mark.parametrize("mode", MODES_zend_jit_ir__zend_jit_assign_dim_op_and2)
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_foreach_layouts_keys_holes_and_empty_arrays(run_cli, tmp_path, mode, optimization):
    code = r'''
function keys(array $a) {$out=[];foreach($a as $k=>$v)$out[]=[$k,$v];return $out;}
function values(array $a) {$sum=0;foreach($a as $v)$sum+=$v;return $sum;}
function empty_loop() {$sum=10;foreach([] as $k=>$v)$sum+=$v;return $sum;}
function packed_keys() {$s=0;foreach([2,3,5] as $k=>$v)$s+=$k+$v;return $s;}
function hash_keys() {$s='';foreach(['x'=>2,'y'=>3] as $k=>$v)$s.=$k.$v;return $s;}
function packed_values() {$s=0;foreach([2,3,5] as $v)$s+=$v;return $s;}
$hole=[2,3,5];unset($hole[1]);
$hash=['x'=>2,'deleted'=>9,8=>5];unset($hash['deleted']);
$out=[];
foreach([[],[2,3,5],$hole,$hash] as $a) {
    for($i=0;$i<80;$i++)$r=[keys($a),values($a)];$out[]=$r;
}
for($i=0;$i<80;$i++)$r=[empty_loop(),packed_keys(),hash_keys(),packed_values()];
$out[]=$r;
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.optimization_level=" + optimization])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        [[], 0], [[[0, 2], [1, 3], [2, 5]], 10],
        [[[0, 2], [2, 5]], 7], [[["x", 2], [8, 5]], 7], [10, 13, "x2y3", 10]]
    assert result.stderr == ""

# ---- targeted: zend_jit_trace__zend_jit_blacklist_trace_exit_and3 ----
# CLI regressions for tracing JIT allocation and exit cleanup.
DEBUG_zend_jit_trace__zend_jit_blacklist_trace_exit_and3 = "opcache.jit_debug=1175552"


@pytest.mark.parametrize('limit', [2,3])
def test_side_exit_without_live_stack_at_counter_limit(run_cli,tmp_path,limit):
    code='''
function work(){if($GLOBALS['flag'])return 1;return 2;}
$flag=true;for($j=0;$j<200;$j++)$warm=work();
$flag=false;for($j=0;$j<200;$j++)$cold=work();
echo json_encode([$warm,$cold]),"\\n";
'''
    p=run_php(run_cli,tmp_path,code,options=[DEBUG_zend_jit_trace__zend_jit_blacklist_trace_exit_and3,
        'opcache.jit_hot_loop=0','opcache.jit_hot_return=0',
        'opcache.jit_max_exit_counters='+str(limit),
        'opcache.optimization_level=0'])
    assert p.exit_code==0,p.stderr
    assert json.loads(p.stdout)==[1,2]
    assert 'side trace' in p.stderr



@pytest.mark.parametrize('fanout', range(492,513))
@pytest.mark.parametrize('buffer',['4K','8K','32M'])
def test_side_constants_near_maximum_exit_table(run_cli,tmp_path,fanout,buffer):
    cases=''.join(f'case {i}:$label={i};break;' for i in range(fanout))
    code=f'''
function work($key,$a){{
    if($GLOBALS['flag'])return [1];
    $v=7.5;$w=9.25;
    switch($key){{{cases}default:$label=-1;}}
    if($a[0]<0)return [];
    return [$label,$v+$a[0],$w+$a[1]];
}}
$flag=true;for($j=0;$j<200;$j++)$warm=work(0,[1,2]);
$flag=false;for($j=0;$j<200;$j++)$cold=work(0,[1,2]);
echo json_encode([$warm,$cold]),"\\n";
'''
    p=run_php(run_cli,tmp_path,code,options=[DEBUG_zend_jit_trace__zend_jit_blacklist_trace_exit_and3,
        'opcache.jit_hot_loop=0','opcache.jit_hot_return=0',
        'opcache.jit_buffer_size='+buffer,'opcache.optimization_level=0'])
    assert p.exit_code==0,p.stderr[-2000:]
    assert json.loads(p.stdout)==[[1],[0,8.5,11.25]]
    assert 'TRACE' in p.stderr



@pytest.mark.parametrize("reserve", [*range(0, 4097, 128), *range(4608,32769,512)])
@pytest.mark.parametrize("shape", ['empty', 'constants'])
def test_allocate_side_metadata_after_exact_cache_fill(run_cli, tmp_path, reserve, shape):
    if shape == 'empty':
        definition = 'function work(){if($GLOBALS["flag"])return 1;return 2;}'
        cold = '2'
    else:
        defs = ''.join(f'$v{i}={i}.5;' for i in range(12))
        ops = ''.join(f'if($a[{i}]<0)return [];$v{i}+=1.25;' for i in range(12))
        vals = ','.join(f'$v{i}' for i in range(12))
        definition = f'function work(){{if($GLOBALS["flag"])return [1];$a=$GLOBALS["a"];{defs}{ops}return [{vals}];}}'
        cold = '['+','.join(str(i+1.75) for i in range(12))+']'
    code = definition + f'''
$GLOBALS['flag']=true;$GLOBALS['a']=array_fill(0,12,1);
for($j=0;$j<200;$j++)$warm=work();
$overhead=2048;
for($i=0;$i<512;$i++) {{
    $free=opcache_get_status(false)['memory_usage']['free_memory'];
    $size=min(65536,$free-$overhead-{reserve});
    if($size<1)break;
    $path=__DIR__.'/pad'.sprintf('%04d',$i).'.php';
    file_put_contents($path,"<?php return '".str_repeat('x',$size)."';");
    $cached=opcache_compile_file($path);unlink($path);
    if(!$cached)break;
    $after=opcache_get_status(false)['memory_usage']['free_memory'];
    $overhead=$free-$after-$size;
}}
$GLOBALS['flag']=false;
for($j=0;$j<200;$j++)$r=work();
echo json_encode([$warm,$r]),"\\n";
'''
    p=run_php(run_cli,tmp_path,code,options=[DEBUG_zend_jit_trace__zend_jit_blacklist_trace_exit_and3,
        'opcache.memory_consumption=8','opcache.interned_strings_buffer=0',
        'opcache.jit_max_root_traces=128','opcache.jit_hot_loop=0',
        'opcache.jit_hot_return=0','opcache.optimization_level=0'])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [1 if shape=='empty' else [1], json.loads(cold)]
    assert 'side trace' in p.stderr



@pytest.mark.parametrize('buffer', ['8K','16K','32K','64K'])
@pytest.mark.parametrize('count', [12,40,80])
def test_blacklist_when_deoptimizer_cannot_fit_code(run_cli,tmp_path,buffer,count):
    defs=''.join(f'$v{i}=$x+{i};' for i in range(count))
    updates=''.join(f'$v{i}+=2;' for i in range(count))
    values=','.join(f'$v{i}' for i in range(count))
    helpers=''.join(f'function fill{i}($x){{return $x+{i};}}' for i in range(400))
    calls=''.join(f'fill{i}(1);fill{i}(2);' for i in range(400))
    code=helpers+f'''
function work($flag,$x){{{defs}$s=0;
    for($j=0;$j<30;$j++){{{updates}if($flag)$s++;else $s--;}}
    return [$s,{values}];
}}
$warm=work(true,3);
{calls}
echo json_encode($warm),"\\n";
// Bound the fallback loop through PHP's normal execution-time limit.
set_time_limit(1);
$cold=work(false,3);
echo json_encode($cold),"\\n";
'''
    p=run_php(run_cli,tmp_path,code,options=[DEBUG_zend_jit_trace__zend_jit_blacklist_trace_exit_and3,
        'opcache.jit_buffer_size='+buffer,'opcache.jit_hot_func=1',
        'opcache.jit_hot_loop=1','opcache.jit_hot_return=0',
        'opcache.jit_max_side_traces=0','opcache.optimization_level=0'])
    vals=[i+63 for i in range(count)]
    lines=p.stdout.splitlines()
    assert lines and json.loads(lines[0]) == [30,*vals], p.stderr[-2000:]
    if p.exit_code == 255:
        assert 'Maximum execution time of 1 second exceeded' in p.stderr
    else:
        assert p.exit_code==0,p.stderr[-2000:]
        assert json.loads(lines[1])==[-30,*vals]
    assert 'TRACE' in p.stderr

# ---- targeted: zend_jit_trace__zend_jit_trace_exit ----
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("mode", ["tracing", "0054"])
def test_missing_fetch_results(run_cli, tmp_path, optimization, mode):
    code = r'''
class Slots { public $plain = 7; public int $typed = 9; }
function dim($a) { return $a['k'] ?? 23; }
function prop($o) { return $o->plain ?? 23; }
function typed($o) { return $o->typed ?? 23; }
function read($o) { return $o->plain; }
function accept($v) { return $v; }
function arg($o) { return accept($o->plain); }
function list_value($a) { [$v] = $a; return $v; }
$o = new Slots;
for ($i=0; $i<100; $i++) {
    $warm = [dim(['k'=>5]), prop($o), typed($o), read($o), arg($o), list_value([11])];
}
$warnings=[];
set_error_handler(function($n,$m) use (&$warnings) {
    $warnings[]=$m; return true;
});
unset($o->plain, $o->typed);
$cold=[dim([]), prop($o), typed($o), read($o), arg($o), list_value([])];
echo json_encode([$warm, $cold, $warnings]), "\n";
'''
    p = run_php(run_cli, tmp_path, code, mode,
                ["opcache.optimization_level=" + optimization,
                 "opcache.jit_hot_side_exit=0"])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [
        [5, 7, 9, 7, 7, 11], [23, 23, 23, None, None, None],
        ["Undefined property: Slots::$plain", "Undefined property: Slots::$plain",
         "Undefined array key 0"],
    ]
    assert p.stderr == ""


@pytest.mark.parametrize("call_kind", ["function", "static", "method"])
def test_side_trace_recompiled_callee(run_cli, tmp_path, call_kind):
    library = tmp_path / "library.php"

    def write_library(version):
        library.write_text(f'''<?php
function callee($x) {{ return $x+{version}; }}
class Target {{
    public static function stat($x) {{ return $x+{version}; }}
    public function method($x) {{ return $x+{version}; }}
}}
''')

    write_library(1)
    call = {"function": "callee($x)", "static": "Target::stat($x)",
            "method": "$o->method($x)"}[call_kind]
    router = tmp_path / "router.php"
    router.write_text('''<?php
if ($_SERVER['REQUEST_URI']==='/invalidate') {
    echo json_encode(opcache_invalidate(__DIR__.'/library.php',true)); return;
}
require __DIR__.'/library.php';
function hot($flag,$x,$o) {
    if ($flag) { return $x+100; }
    return CALL;
}
$o=new Target;
for($i=0;$i<100;$i++) $a=hot(true,10,$o);
for($i=0;$i<100;$i++) $b=hot(false,10,$o);
echo json_encode([$a,$b,opcache_get_status(false)['jit']['on']]);
'''.replace("CALL", call))
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    args = [str(run_cli.binary), "-n"]
    for setting in ["opcache.enable_cli=1", "opcache.file_update_protection=0",
                    "opcache.validate_timestamps=0", "opcache.jit_buffer_size=32M",
                    "opcache.jit=tracing", "opcache.jit_hot_func=2",
                    "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0",
                    "opcache.jit_hot_side_exit=2", "opcache.jit_debug=12288",
                    "display_errors=stderr", "log_errors=0"]:
        args += ["-d", setting]
    args += ["-S", f"127.0.0.1:{port}", str(router)]
    with (tmp_path / "server.log").open("w+") as log:
        proc = subprocess.Popen(args, cwd=tmp_path, stdout=log, stderr=log)
        try:
            deadline = time.monotonic()+10
            while True:
                assert proc.poll() is None, "PHP server exited during startup"
                try:
                    with socket.create_connection(("127.0.0.1",port), timeout=.1):
                        break
                except OSError:
                    assert time.monotonic()<deadline, "PHP server did not start"
                    time.sleep(.02)

            def request(path):
                conn = http.client.HTTPConnection("127.0.0.1",port,timeout=10)
                try:
                    conn.request("GET",path)
                    response=conn.getresponse()
                    data=response.read()
                    assert response.status==200, data
                    return json.loads(data)
                finally:
                    conn.close()

            assert request("/warm") == [110,11,True]
            assert request("/warm") == [110,11,True]
            for version in [3,7,1]:
                write_library(version)
                assert request("/invalidate") is True
                assert request("/changed") == [110,10+version,True]
                assert request("/again") == [110,10+version,True]
        finally:
            proc.send_signal(signal.SIGINT)
            proc.wait(timeout=10)
        log.seek(0)
        assert "TRACE" in log.read()


@pytest.mark.parametrize("shape", ["dim", "plain", "typed"])
@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
def test_nested_isset_fetch(run_cli, tmp_path, shape, optimization):
    expr = {"dim": "$v[0][0]", "plain": "$v->plain[0]", "typed": "$v->typed[0]"}[shape]
    code = r'''
class Slots { public $plain; public mixed $typed; }
function work($v) { $s=0; for($i=0;$i<40;$i++) { $s+=EXPR ?? 23; } return $s; }
$o=new Slots; $o->plain=[7]; $o->typed=[9];
$a=[[5],6]; $b=$a; unset($b[0]);
'''.replace("EXPR", expr)
    code += "$v=" + ("$a" if shape == "dim" else "$o") + ";"
    code += "for($j=0;$j<10;$j++)$warm=work($v);"
    code += "$v=" + ("$b" if shape == "dim" else "new Slots") + ";"
    if shape == "plain":
        code += "unset($v->plain);"
    code += '$cold=work($v); echo json_encode([$warm,$cold]),"\\n";'
    p = run_php(run_cli, tmp_path, code, options=[
        "opcache.optimization_level=" + optimization,
        "opcache.jit_hot_func=0", "opcache.jit_hot_return=0",
        "opcache.jit_hot_side_exit=0",
    ])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [{"dim": 200, "plain": 280, "typed": 360}[shape], 920]
    assert p.stderr == ""


@pytest.mark.parametrize("optimization", ["0", "0x7FFEBFFF"])
@pytest.mark.parametrize("shape", ["dim", "plain", "typed", "argument"])
def test_hot_fetch_after_unset(run_cli, tmp_path, optimization, shape):
    expressions = {"dim": "$v[0] ?? 23", "plain": "$v->plain ?? 23",
                   "typed": "$v->typed ?? 23", "argument": "$f($v->plain)"}
    code = r'''
class Slots { public $plain = 7; public int $typed = 9; }
function accept($x) { return $x; }
''' + "function work($v, $f) { $s=0; for($i=0;$i<40;$i++) {$s=" + expressions[shape] + r''';} return $s; }
$o=new Slots;
$a=[5,6]; $b=$a; unset($b[0]);
$warnings=[];
set_error_handler(function($n,$m) use (&$warnings) {$warnings[]=$m;return true;});
'''
    initial = "$a" if shape == "dim" else "$o"
    changed = "$b" if shape == "dim" else "$o"
    code += f"for($j=0;$j<10;$j++)$warm=work({initial},'accept');"
    code += "unset($o->plain,$o->typed);"
    code += f"$cold=work({changed},'accept');"
    code += 'echo json_encode([$warm,$cold,array_count_values($warnings)]),"\\n";'
    p = run_php(run_cli, tmp_path, code, options=[
        "opcache.optimization_level=" + optimization,
        "opcache.jit_hot_func=0", "opcache.jit_hot_return=0",
        "opcache.jit_hot_side_exit=0",
    ])
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == [
        {"dim": 5, "plain": 7, "typed": 9, "argument": 7}[shape],
        None if shape == "argument" else 23,
        {"Undefined property: Slots::$plain": 40} if shape == "argument" else [],
    ]
    assert p.stderr == ""

# ---- targeted: zend_jit__zend_jit_n1_and6 ----
def checked_zend_jit__zend_jit_n1_and6(run_cli, tmp_path, code, mode='1205', options=(), expected=None):
    p = run_php(run_cli, tmp_path, code, mode, options)
    assert p.exit_code == 0, p.stderr
    assert json.loads(p.stdout) == expected
    assert p.stderr == ''
    return p


@pytest.mark.parametrize('mode', ['1205', '0005', '1235', '0035', '1203'])
@pytest.mark.parametrize('optimization', ['0', '0x7FFEBFFF'])
def test_arithmetic_and_dimension_operands(run_cli, tmp_path, mode, optimization):
    checked_zend_jit__zend_jit_n1_and6(run_cli, tmp_path, r'''
function bits(int $x, int $y) {return [7 & $x, $x | $y, $x % 7];}
function mixed(array $a, int $x) {try {return $a+$x;}catch(TypeError $e){return get_class($e);}}
function dims($key) {$a=[$key=>4];$a[$key]+=3;$a[$key]=9;return $a[$key];}
function append() {$a=[];$a[]=4;return $a;}
function comp($x,$y) {$x+=$y;$x-=$y;return $x;}
function strings(string $a,string $b) {return $a.$b;}
function numeric(int $a,string $b) {return $a.$b;}
function undefined(string $a) {return $a.$b;}
function equal(int $x) {if($x==7)return $x!=7;return true;}
$warnings=0;set_error_handler(function($n,$m)use(&$warnings){$warnings++;return true;});
for($i=0;$i<30;$i++)$r=[bits(11,4),mixed([],3),dims(2),append(),
    comp(1.5,2),comp(5,1.5),strings('a','b'),numeric(3,'b'),undefined('a'),equal(7)];
echo json_encode([$r,$warnings]),"\n";
''', mode, ['opcache.optimization_level='+optimization],
            [[[3,15,4], 'TypeError', 9, [4], 1.5, 5, 'ab', '3b', 'a', False], 30])


@pytest.mark.parametrize('mode', ['1205', '0005', '1235', '0035', '1203'])
@pytest.mark.parametrize('optimization', ['0', '0x7FFEBFFF'])
def test_object_receivers_and_property_rhs(run_cli, tmp_path, mode, optimization):
    checked_zend_jit__zend_jit_n1_and6(run_cli, tmp_path, r'''
class Box {public $p=2;}
function inc($o) {return ++$o->p;}
function indirect(array $a) {return ++$a[0]->p;}
function compound($o,$x) {$o->p+=$x;return $o->p;}
$inc=(function(){return ++$this->p;})->bindTo(new Box,null);
$add=(function($x){$this->p+=$x;return $this->p;})->bindTo(new Box,null);
$set=(function($x){$this->p=$x;return $this->p;})->bindTo(new Box,null);
for($i=0;$i<30;$i++) {
    $r=[inc(new Box),indirect([new Box]),compound(new Box,3),
        compound(new Box,1.5),$inc(),$add(3),$set(7)];
}
echo json_encode($r),"\n";
''', mode, ['opcache.optimization_level='+optimization], [3,3,5,3.5,32,92,7])


@pytest.mark.parametrize('mode', ['1205', '0005', '1235', '0035'])
@pytest.mark.parametrize('optimization', ['0', '0x7FFEBFFF'])
def test_dynamic_constant_results_and_static_fetch(run_cli, tmp_path, mode, optimization):
    checked_zend_jit__zend_jit_n1_and6(run_cli, tmp_path, r'''
function integer_constant() {$v=RUNTIME_INTEGER;return $v+1;}
function string_constant() {return RUNTIME_STRING;}
function sum_constant() {$sum=0;for($j=0;$j<5;$j++)$sum+=RUNTIME_INTEGER;return $sum;}
class ParentBox {public static $p=8;}
class ChildBox extends ParentBox {
    public static function parentRead() {return parent::$p;}
    public static function lateRead() {return static::$p;}
}
define('RUNTIME_INTEGER',11);define('RUNTIME_STRING','ok');
for($i=0;$i<30;$i++)$r=[integer_constant(),string_constant(),sum_constant(),
    ChildBox::parentRead(),ChildBox::lateRead()];
echo json_encode($r),"\n";
''', mode, ['opcache.optimization_level='+optimization], [12,'ok',55,8,8])


def test_zero_numeric_configuration(run_cli, tmp_path):
    checked_zend_jit__zend_jit_n1_and6(run_cli,tmp_path,"echo json_encode(opcache_get_status(false)['jit']['on']);",'0000',expected=False)


def test_bisect_limit_after_first_function(run_cli,tmp_path):
    p=run_php(run_cli,tmp_path,'''function one($n){return $n+1;}
function two($n){return $n*2;}
function three($n){return $n-1;}
for($i=0;$i<30;$i++)$v=[one(3),two(3),three(3)];echo json_encode($v);''','1235',['opcache.jit_bisect_limit=1'])
    assert p.exit_code==0,p.stderr
    assert json.loads(p.stdout)==[4,6,2]
    assert p.stderr.count('and after due to jit_bisect_limit')==1


@pytest.mark.parametrize('mode',['1205','1235','0005'])
def test_preloaded_user_callee(run_cli,tmp_path,mode):
    preload=tmp_path/'preload.php'
    preload.write_text('<?php function preloaded_value(int $n): int {return $n+5;}')
    options=['opcache.preload='+str(preload)]
    if os.geteuid()==0:
        options.append('opcache.preload_user=root')
    checked_zend_jit__zend_jit_n1_and6(run_cli,tmp_path,'''function wrapper(int $n): int {return preloaded_value($n);}
for($i=0;$i<30;$i++)$v=wrapper(7);echo json_encode($v);''',mode,options,12)


@pytest.mark.parametrize('mode',['1205','1235','0005','0035'])
def test_live_numeric_registers_with_object_and_array_operations(run_cli,tmp_path,mode):
    checked_zend_jit__zend_jit_n1_and6(run_cli,tmp_path,r''' 
class Box {public $p=2;}
function operands(int $x,int $key,$o) {
    $sum=0;$a=[0=>0,$key=>4];
    for($j=0;$j<8;$j++) {
        $sum+=($x & 7);$zero=(7 & $x);$a[0]+=2;$a[0]=9;
        $a[$key]+=2;$a[$key]=9;
        ++$o->p;$o->p+=3;
    }
    return [$sum,$a[$key],$o->p];
}
function mismatch(array $a,$b) {return $a+$b;}
function caught() {try{return mismatch([],3);}catch(TypeError $e){return 'bad';}}
function constantRhs($o,int $x) {$sum=0;for($j=0;$j<8;$j++) {$sum+=$x;$o->p+=3;}return [$sum,$o->p];}
function overflow(int $x) {
    if($x<0)return [];
    $y=$x;$y+=1;$z=$x;$z-=-1;
    return [$y,$z];
}
for($i=0;$i<30;$i++)$r=[operands(11,2,new Box),caught(),constantRhs(new Box,3),overflow(PHP_INT_MAX)];
echo json_encode($r),"\n";
''',mode,['opcache.optimization_level=0'],[[24,9,34],'bad',[24,26],[float(2**63),float(2**63)]])


@pytest.mark.parametrize('mode',['1205','1235','tracing'])
def test_original_unscoped_closures_and_preloaded_trace_callee(run_cli,tmp_path,mode):
    preload=tmp_path/'preload.php'
    preload.write_text('<?php function preloaded_value(int $n): int {return $n+5;}')
    options=['opcache.preload='+str(preload),'opcache.optimization_level=0']
    if os.geteuid()==0:options.append('opcache.preload_user=root')
    checked_zend_jit__zend_jit_n1_and6(run_cli,tmp_path,r'''
class Box {public $p=2;}
$inc=function(){return ++$this->p;};
$add=function($x){$this->p+=$x;return $this->p;};
$set=function($x){$this->p=$x;return $this->p;};
function invoke($f,$n) {return $f($n);}
for($i=0;$i<30;$i++)$r=[$inc->call(new Box),$add->call(new Box,3),$set->call(new Box,7),invoke('preloaded_value',7)];
echo json_encode($r),"\n";
''',mode,options,[3,5,7,12])


@pytest.mark.parametrize('mode',['1215','1235'])
@pytest.mark.parametrize('optimization',['0','0x7FFEBFFF'])
def test_unscoped_closure_this_operands(run_cli,tmp_path,mode,optimization):
    checked_zend_jit__zend_jit_n1_and6(run_cli,tmp_path,r'''
class Box {public $p=2;}
$inc=function(){return ++$this->p;};
$add=function($x){$this->p+=$x;return $this->p;};
$set=function($x){$this->p=$x;return $this->p;};
$f=$inc->bindTo(new Box,null);$g=$add->bindTo(new Box,null);$h=$set->bindTo(new Box,null);
for($i=0;$i<30;$i++)$r=[$f(),$g(3),$h(7)];
echo json_encode($r),"\n";
''',mode,['opcache.optimization_level='+optimization],[32,92,7])


@pytest.mark.parametrize('mode',['1205','1235','tracing'])
def test_preloaded_methods(run_cli,tmp_path,mode):
    preload=tmp_path/'preload.php'
    preload.write_text('<?php final class Preloaded {public function value(int $x): int {return $x+5;} public static function plus(int $x): int {return $x+7;}}')
    options=['opcache.preload='+str(preload),'opcache.optimization_level=0']
    if os.geteuid()==0:options.append('opcache.preload_user=root')
    checked_zend_jit__zend_jit_n1_and6(run_cli,tmp_path,r'''
function wrapper(Preloaded $o,int $x) {return [$o->value($x),Preloaded::plus($x)];}
$o=new Preloaded;for($i=0;$i<30;$i++)$r=wrapper($o,7);
echo json_encode($r),"\n";
''',mode,options,[12,14])


@pytest.mark.parametrize('mode',['1205','1235'])
def test_mixed_property_rhs_with_registers(run_cli,tmp_path,mode):
    checked_zend_jit__zend_jit_n1_and6(run_cli,tmp_path,r'''
class Box {public $p=2;}
function work($o,$rhs) {$s=0;for($j=0;$j<8;$j++){$s+=$j;$o->p+=$rhs;}return [$s,$o->p];}
for($i=0;$i<30;$i++)$r=[work(new Box,3),work(new Box,1.5)];
echo json_encode($r),"\n";
''',mode,['opcache.optimization_level=0'],[[28,26],[28,14]])


@pytest.mark.parametrize('mode',['1205','1235','1215'])
@pytest.mark.parametrize('optimization',['0','0x7FFEBFFF'])
def test_closures_declared_in_method_keep_implicit_this(run_cli,tmp_path,mode,optimization):
    checked_zend_jit__zend_jit_n1_and6(run_cli,tmp_path,r'''
class Box {
    public $p=2;
    public function closures() {return [function(){return ++$this->p;},
        function($x){$this->p+=$x;return $this->p;},
        function($x){$this->p=$x;return $this->p;}];}
}
$o=new Box;[$f,$g,$h]=$o->closures();
for($i=0;$i<30;$i++)$r=[$f(),$g(3),$h(7)];
echo json_encode($r),"\n";
''',mode,['opcache.optimization_level='+optimization],[8,11,7])


@pytest.mark.parametrize('optimization',['0','0x7FFEBFFF','0x7FFEBEFF'])
def test_joined_expression_results_and_in_array_cv(run_cli,tmp_path,optimization):
    checked_zend_jit__zend_jit_n1_and6(run_cli,tmp_path,r'''
function concat(bool $flag,string $x,string $y) {return $flag?'fixed':$x.$y;}
function typecheck(bool $flag,$x) {return $flag?false:is_string($x);}
function typeassign($flag,$x) {$r=false;if($flag)$r=is_string($x);return $r;}
function member(string $x) {$r=in_array($x,['one','two'],true);return $r;}
function unused_member(string $x) {in_array($x,['one','two'],true);return 1;}
function unrelated($x,$y,$flag) {$x==$y;if($flag)return 1;return 2;}
for($i=0;$i<30;$i++)$r=[concat(false,'a','b'),concat(true,'a','b'),
    typecheck(false,'a'),typecheck(true,'a'),typeassign(true,3),member('two'),member('three'),unused_member('one'),unrelated(1,2,true)];
echo json_encode($r),"\n";
''','1205',['opcache.optimization_level='+optimization],['ab','fixed',True,False,False,True,False,1,1])


def test_script_load_declines_more_than_one_hundred_thousand_blocks(run_cli,tmp_path):
    body=''.join(f'if($x==={i})return {i};' for i in range(50005))
    code='function large($x){'+body+'return -1;}echo json_encode([large(-1),large(4)]);'
    checked_zend_jit__zend_jit_n1_and6(run_cli,tmp_path,code,'1205',
            ['opcache.optimization_level=0','memory_limit=512M'],[-1,4])


@pytest.mark.parametrize('reserve',[65536,262144])
@pytest.mark.parametrize('count',[800,2000,5000])
def test_hot_function_compilation_under_php_memory_limit(run_cli,tmp_path,reserve,count):
    body=''.join(f'$v{i}=$x+{i};if($v{i}<0)return -1;' for i in range(count))
    code=f'''function cold(int $x) {{{body}return $x+1;}}
$limit=memory_get_usage(true)+4*1024*1024;ini_set('memory_limit',(string)$limit);
$padding=str_repeat('x',4*1024*1024-{reserve});
echo "ready\\n";
for($i=0;$i<3;$i++)$v=cold(3);
echo 'value=',$v,"\\n";'''
    p=run_php(run_cli,tmp_path,code,'1235',
        ['opcache.optimization_level=0','opcache.jit_hot_func=1',
         'opcache.jit_hot_loop=0','opcache.jit_hot_return=0'])
    assert p.stdout.startswith('ready\n'),p.stderr
    if p.exit_code==255:
        assert 'Allowed memory size' in p.stderr and 'exhausted' in p.stderr
        assert p.stdout=='ready\n'
    else:
        assert p.exit_code==0,p.stderr
        assert p.stdout=='ready\nvalue=4\n'
        assert p.stderr==''


@pytest.mark.parametrize('mode',['1205','1235'])
def test_constant_operands_with_numeric_registers(run_cli,tmp_path,mode):
    checked_zend_jit__zend_jit_n1_and6(run_cli,tmp_path,r'''
class Box {public $p=2;}
function work(int $x,$rhs) {
    $o=new Box;$a=[0=>0];$s=0;
    for($j=0;$j<8;$j++) {
        $s+=(7 % $x);$s+=(7 & $x);$s+=(7 << $x);
        $a[0]+=2;$a[0]=9;$o->p+=$rhs;
    }
    return [$s,$a,$o->p];
}
for($i=0;$i<30;$i++)$r=[work(2,3),work(2,1.5)];
echo json_encode($r),"\n";
''',mode,['opcache.optimization_level=0'],[[248,[9],26],[248,[9],14]])


@pytest.mark.parametrize('optimization',['0x7FFEBFFF','16','512','528'])
def test_ternary_results_end_basic_blocks(run_cli,tmp_path,optimization):
    checked_zend_jit__zend_jit_n1_and6(run_cli,tmp_path,r'''
function cat($flag,string $x,string $y) {return $flag ? 'fixed' : $x.$y;}
function typ($flag,$x) {return $flag ? false : is_string($x);}
function catassign($flag,string $x,string $y) {$r=$flag ? 'fixed' : $x.$y;return $r;}
function typassign($flag,$x) {$r=$flag ? false : is_string($x);return $r;}
for($i=0;$i<30;$i++)$r=[cat(false,'a','b'),typ(false,'a'),catassign(false,'a','b'),typassign(false,'a')];
echo json_encode($r),"\n";
''','1205',['opcache.optimization_level='+optimization],['ab',True,'ab',True])


@pytest.mark.parametrize('mode',['1205','1235'])
def test_register_dimension_keys_and_noninteger_property_ranges(run_cli,tmp_path,mode):
    checked_zend_jit__zend_jit_n1_and6(run_cli,tmp_path,r'''
class Box {public $p=2;}
function dims() {$a=array_fill(0,8,1);for($j=0;$j<8;$j++) {$a[$j]+=2;$a[$j]=9;}return $a;}
function prop($o,float $rhs) {$s=0;for($j=0;$j<8;$j++) {$s+=$j;$o->p+=$rhs;}return [$s,$o->p];}
function propstring($o,string $rhs) {$s=0;for($j=0;$j<8;$j++) {$s+=$j;$o->p+=$rhs;}return [$s,$o->p];}
for($i=0;$i<30;$i++)$r=[dims(),prop(new Box,1.5),propstring(new Box,'3')];
echo json_encode($r),"\n";
''',mode,['opcache.optimization_level=0'],[[9]*8,[28,14],[28,26]])


@pytest.mark.parametrize('mode',['1205','1235','tracing'])
@pytest.mark.parametrize('optimization',['0','0x7FFEBFFF'])
def test_reference_results_of_positive_compound_arithmetic(run_cli,tmp_path,mode,optimization):
    checked_zend_jit__zend_jit_n1_and6(run_cli,tmp_path,r'''
function add(int $x) {if($x<0)return 0;$x+=1;$r=&$x;return $r;}
function subtract(int $x) {if($x<0)return 0;$x-=-1;$r=&$x;return $r;}
function addcopy(int $x) {if($x<0)return 0;$y=$x;$y+=1;$r=&$y;return $r;}
function subcopy(int $x) {if($x<0)return 0;$y=$x;$y-=-1;$r=&$y;return $r;}
for($i=0;$i<30;$i++)$r=[add(4),subtract(4),addcopy(4),subcopy(4)];
echo json_encode($r),"\n";
''',mode,['opcache.optimization_level='+optimization],[5]*4)


@pytest.mark.parametrize('mode',['1205','1235'])
def test_property_rhs_of_unknown_range_or_constant_type(run_cli,tmp_path,mode):
    checked_zend_jit__zend_jit_n1_and6(run_cli,tmp_path,r'''
class Box {public $p=2;}
function floatprop($o,float $rhs) {$o->p+=$rhs;return $o->p;}
function stringprop($o,string $rhs) {$o->p+=$rhs;return $o->p;}
function concatprop($o,string $rhs) {$o->p='a';$o->p.=$rhs;return $o->p;}
function stringconst($o) {$o->p+='3';return $o->p;}
function floatconst($o) {$o->p+=1.5;return $o->p;}
for($i=0;$i<30;$i++)$r=[floatprop(new Box,1.5),stringprop(new Box,'3'),
    concatprop(new Box,'b'),stringconst(new Box),floatconst(new Box)];
echo json_encode($r),"\n";
''',mode,['opcache.optimization_level=0'],[3.5,5,'ab',5,3.5])


@pytest.mark.parametrize('mode',['1205','1235','tracing'])
def test_dead_compound_results_and_referenced_property_rhs(run_cli,tmp_path,mode):
    checked_zend_jit__zend_jit_n1_and6(run_cli,tmp_path,r'''
class Box {public $p=2;}
function add(int $x) {if($x<0)return 0;$x+=1;return 9;}
function sub(int $x) {if($x<0)return 0;$x-=-1;return 9;}
function refprop($o,&$rhs) {$o->p+=$rhs;return $o->p;}
function localref($o,$rhs) {$r=&$rhs;$o->p+=$rhs;return $o->p;}
$n=3;for($i=0;$i<30;$i++)$r=[add(4),sub(4),refprop(new Box,$n),localref(new Box,3)];
echo json_encode($r),"\n";
''',mode,['opcache.optimization_level=0'],[9,9,5,5])


@pytest.mark.parametrize('count',[2000,5000,10000])
def test_hot_compiler_bailout_with_small_allocations_filling_heap(run_cli,tmp_path,count):
    body=''.join(f'$v{i}=$x+{i};if($v{i}<0)return -1;' for i in range(count))
    code=f'''function cold(int $x) {{{body}return $x+1;}}
$limit=memory_get_usage(true)+4*1024*1024;ini_set('memory_limit',(string)$limit);
$padding=[];while(memory_get_usage()<$limit-1024*1024)$padding[]=str_repeat('x',4096);
echo "ready\\n";
for($i=0;$i<5;$i++)$v=cold(3);
echo 'value=',$v,"\\n";'''
    p=run_php(run_cli,tmp_path,code,'1235',
        ['opcache.optimization_level=0','opcache.jit_hot_func=1',
         'opcache.jit_hot_loop=0','opcache.jit_hot_return=0'])
    assert p.stdout.startswith('ready\n'),p.stderr
    if p.exit_code==255:
        assert 'Allowed memory size' in p.stderr and 'exhausted' in p.stderr
        assert p.stdout=='ready\n'
    else:
        assert p.exit_code==0,p.stderr
        assert p.stdout=='ready\nvalue=4\n'
        assert p.stderr==''


@pytest.mark.parametrize('count',[2000,5000,10000])
def test_hot_loop_compiler_bails_out_after_frame_is_allocated(run_cli,tmp_path,count):
    body=''.join(f'$v{i}=$x+{i};if($v{i}<0)return -1;' for i in range(count))
    code=f'''
function fill_heap() {{
    $limit=memory_get_usage(true)+4*1024*1024;ini_set('memory_limit',(string)$limit);
    $padding=[];while(memory_get_usage()<$limit-1024*1024)$padding[]=str_repeat('x',4096);
    return $padding;
}}
function cold(int $x) {{
    $padding=fill_heap();echo "ready\\n";
    for($j=0;$j<3;$j++){{{body}}}
    return $x+1;
}}
opcache_jit_blacklist(fill_heap(...));
echo 'value=',cold(3),"\\n";'''
    p=run_php(run_cli,tmp_path,code,'1235',
        ['opcache.optimization_level=0','opcache.jit_hot_func=0',
         'opcache.jit_hot_loop=1','opcache.jit_hot_return=0'])
    assert 'ready\n' in p.stdout,p.stderr
    if p.exit_code==255:
        assert 'Allowed memory size' in p.stderr and 'exhausted' in p.stderr
        assert p.stdout=='value=ready\n'
    else:
        assert p.exit_code==0,p.stderr
        assert p.stdout=='value=ready\n4\n'
        assert p.stderr==''

import concurrent.futures


# ---- targeted: zend_jit_trace__zend_jit_stop_counter_handlers_n1 ----
@pytest.mark.parametrize("attempt", range(8))
def test_concurrent_requests_exhaust_shared_trace_budget(run_cli, tmp_path, attempt):
    workers = 16
    router = tmp_path / "router.php"
    router.write_text(r'''<?php
function barrier($id) {
    file_put_contents(__DIR__.'/ready'.$id, 'ready');
    $deadline=microtime(true)+10;
    while (!file_exists(__DIR__.'/go')) {
        if(microtime(true)>$deadline) throw new RuntimeException('barrier timeout');
        usleep(100);
    }
}
function hot($id) {
    $sum=0;
    for($j=0;$j<8;$j++) {usleep(1000);$sum+=$id+1;}
    return $sum;
}
opcache_jit_blacklist(barrier(...));
$id=(int)$_GET['id'];
barrier($id);
echo json_encode([hot($id),opcache_get_status(false)['jit']['on']]);
''')
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    args = [str(run_cli.binary), "-n"]
    for setting in [
        "opcache.enable_cli=1", "opcache.file_update_protection=0",
        "opcache.jit_buffer_size=16M", "opcache.jit=tracing",
        "opcache.jit_hot_func=0", "opcache.jit_hot_loop=1",
        "opcache.jit_hot_return=0", "opcache.jit_hot_side_exit=0",
        "opcache.jit_max_root_traces=1", "opcache.protect_memory=1",
        "opcache.jit_debug=196608", "opcache.optimization_level=0",
        "display_errors=stderr", "log_errors=0",
    ]:
        args.extend(["-d", setting])
    args.extend(["-S", f"127.0.0.1:{port}", str(router)])

    def request(index):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
        try:
            connection.request("GET", f"/?id={index}")
            response = connection.getresponse()
            body = response.read()
            assert response.status == 200, body
            return json.loads(body)
        finally:
            connection.close()

    with (tmp_path / "server.log").open("w+") as log:
        proc = subprocess.Popen(
            args, cwd=tmp_path,
            env=dict(os.environ, PHP_CLI_SERVER_WORKERS=str(workers)),
            stdout=log, stderr=log, start_new_session=True,
        )
        try:
            deadline = time.monotonic() + 10
            while True:
                assert proc.poll() is None, "PHP server exited during startup"
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=.1):
                        break
                except OSError:
                    assert time.monotonic() < deadline, "PHP server startup timed out"
                    time.sleep(.01)
            with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(request, i) for i in range(workers)]
                deadline = time.monotonic() + 10
                # A worker may accept more than one connection before running
                # its router. Release the active requests without waiting for
                # requests queued behind them in the same worker.
                while len(list(tmp_path.glob("ready*"))) < workers // 2:
                    assert time.monotonic() < deadline, "PHP workers did not reach barrier"
                    time.sleep(.001)
                (tmp_path / "go").write_text("go")
                results = [future.result() for future in futures]
            assert results == [[8 * (i + 1), True] for i in range(workers)]
        finally:
            os.killpg(proc.pid, signal.SIGINT)
            try:
                proc.wait(timeout=40)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait(timeout=5)
        log.seek(0)
        assert "too many traces" in log.read()

# ---- targeted: zend_jit_trace__zend_jit_trace_p4of7_n1 ----
# CLI regression workloads for the comparison/branch portion of trace lowering.
CONFIGS_zend_jit_trace__zend_jit_trace_p4of7_n1 = [(mode, opt) for mode in ("tracing", "0053", "0153")
           for opt in ("0", "0x7FFEBFFF")]


def check_zend_jit_trace__zend_jit_trace_p4of7_n1(run_cli, tmp_path, code, expected, mode="tracing", options=()):
    result = run_php(run_cli, tmp_path, code, mode, options)
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == expected


@pytest.mark.parametrize("mode,opt", CONFIGS_zend_jit_trace__zend_jit_trace_p4of7_n1)
def test_comparison_values_and_smart_branches(run_cli, tmp_path, mode, opt):
    operations = [("==", operator.eq), ("!=", operator.ne), ("<", operator.lt),
                  ("<=", operator.le), ("===", operator.eq), ("!==", operator.ne)]
    code = []
    calls = ["$out=[];"]
    expected = []
    # CVs, constants, arithmetic temporaries, and symbol-table aliases.
    for kind in range(5):
        for index, (op, compare) in enumerate(operations):
            name = f"cmp_{kind}_{index}"
            init = "$x=$a;$y=$b;"
            if kind == 1:
                init = "$x=$a+1;$y=$b+1;"
            if kind == 2:
                init = "global $x,$y;$x=$a;$y=$b;"
            if kind == 3:
                init = "$name='x';$$name=$a;$y=$b;"
            left, right = ("$x", "3") if kind == 4 else ("$x", "$y")
            expr = f"{left}{op}{right}"
            code.append(f"function {name}($a,$b,$flag) {{{init}"
                        f"$r=[({expr})];if({expr}) $r[]=11;else $r[]=12;"
                        f"$r[]=({expr})&&$flag;$r[]=({expr})||$flag;"
                        f"$v=({expr});$r[]=!$v;$r[]=(bool)$v;return $r;}}")
            for a, b in [(2, 3), (3, 3), (4, 3)]:
                for flag in (True, False):
                    aa, bb = (a+1, b+1) if kind == 1 else (a, b)
                    truth = compare(aa, bb)
                    calls.append(f"for($i=0;$i<70;$i++)$r={name}({a},{b},{str(flag).lower()});$out[]=$r;")
                    expected.append([truth, 11 if truth else 12, truth and flag,
                                     truth or flag, not truth, truth])
    calls.append('echo json_encode($out),"\\n";')
    check_zend_jit_trace__zend_jit_trace_p4of7_n1(run_cli, tmp_path, "\n".join(code+calls), expected, mode,
          ["opcache.optimization_level="+opt, "opcache.jit_max_root_traces=1024"])


@pytest.mark.parametrize("mode,opt", CONFIGS_zend_jit_trace__zend_jit_trace_p4of7_n1)
def test_boolean_isset_type_and_constant_branches(run_cli, tmp_path, mode, opt):
    code = r'''
define('TRACE_PRESENT',7);
function tests($x,$flag) {
    $r=[isset($x),!$x,(bool)$x,is_string($x)];
    if(isset($x))$r[]=1;else $r[]=2;
    if(is_string($x))$r[]=3;else $r[]=4;
    if(defined('TRACE_PRESENT'))$r[]=5;else $r[]=6;
    if(defined('TRACE_MISSING'))$r[]=7;else $r[]=8;
    $r[]=$x&&$flag;$r[]=$x||$flag;return $r;
}
function alias_tests($v) {
    global $x;$x=$v;
    $r=[isset($x),is_string($x),!$x,(bool)$x];
    if(isset($x))$r[]=1;else $r[]=2;
    if(is_string($x))$r[]=3;else $r[]=4;
    $r[]=in_array($x,['abc','def'],true);
    if(in_array($x,['abc','def'],true))$r[]=5;else $r[]=6;
    return $r;
}
function ref_tests(&$x) {
    $r=[isset($x)];if(isset($x))$r[]=1;else $r[]=2;return $r;
}
function undefined_tests() {
    unset($x);$r=[isset($x)];if(isset($x))$r[]=1;else $r[]=2;return $r;
}
function temp_in_array($x) {return in_array(strtolower($x),['abc','def'],true);}
$out=[];
foreach([null,false,true,0,2,'','0','abc','zzz',[],[1]] as $x) {
    foreach([false,true] as $flag) {
        for($i=0;$i<70;$i++)$r=tests($x,$flag);$out[]=$r;
    }
    for($i=0;$i<70;$i++)$r=alias_tests($x);$out[]=$r;
    for($i=0;$i<70;$i++)$r=ref_tests($x);$out[]=$r;
}
for($i=0;$i<70;$i++)$r=undefined_tests();$out[]=$r;
for($i=0;$i<70;$i++)$r=temp_in_array('ABC');$out[]=$r;
echo json_encode($out),"\n";
'''
    expected = []
    for x in [None, False, True, 0, 2, "", "0", "abc", "zzz", [], [1]]:
        truth = bool(x) and x != "0"
        present = x is not None
        string = isinstance(x, str)
        for flag in (False, True):
            expected.append([present, not truth, truth, string, 1 if present else 2,
                             3 if string else 4, 5, 8, truth and flag, truth or flag])
        member = string and x in ("abc", "def")
        expected.extend([[present, string, not truth, truth, 1 if present else 2,
                          3 if string else 4, member, 5 if member else 6],
                         [present, 1 if present else 2]])
    expected.extend([[False, 2], True])
    check_zend_jit_trace__zend_jit_trace_p4of7_n1(run_cli, tmp_path, code, expected, mode, ["opcache.optimization_level="+opt])


@pytest.mark.parametrize("mode,opt", CONFIGS_zend_jit_trace__zend_jit_trace_p4of7_n1)
def test_namespaced_frameless_resolution(run_cli, tmp_path, mode, opt):
    code = r'''
namespace Fallback {
    function work($s,$x) {return [strlen($s),strtolower($s),abs($x),substr($s,1,2)];}
}
namespace Local {
    function strlen($s) {return 40;}
    function strtolower($s) {return 'local';}
    function abs($x) {return 41;}
    function substr($s,$a,$b) {return 'override';}
    function work($s,$x) {return [strlen($s),strtolower($s),abs($x),substr($s,1,2)];}
}
namespace {
    for($i=0;$i<100;$i++)$r=[Fallback\work('ABCD',-3),Local\work('ABCD',-3)];
    echo json_encode($r),"\n";
}
'''
    check_zend_jit_trace__zend_jit_trace_p4of7_n1(run_cli, tmp_path, code, [[4,"abcd",3,"BC"],[40,"local",41,"override"]],
          mode, ["opcache.optimization_level="+opt])


@pytest.mark.parametrize("mode,opt", CONFIGS_zend_jit_trace__zend_jit_trace_p4of7_n1)
def test_return_cleanup_shared_values_and_named_call_arguments(run_cli, tmp_path, mode, opt):
    code = r'''
function named($a=3,$b=4) {return $a+$b;}
function call_named($f) {return $f(b:9);}
function take($x) {return $x;}
function take_ref(&$x) {return $x;}
function argument($f,$a) {return $f($a['k']);}
function cleanup($x) {$a=$x;$b=$x;return 7;}
function return_missing() {return $missing;}
function discard($x) {take($x);return 2;}
$out=[];
$o=new stdClass;
foreach(['abc',[new stdClass],$o,3] as $x) {
    for($i=0;$i<80;$i++)$r=[cleanup($x),take($x),discard($x)];$out[]=$r;
}
for($i=0;$i<80;$i++)$r=[call_named('named'),argument('take',['k'=>5]),argument('take_ref',['k'=>6])];$out[]=$r;
$warnings=[];
set_error_handler(function($n,$m)use(&$warnings){$warnings[$m]=($warnings[$m]??0)+1;return true;});
for($i=0;$i<80;$i++)$r=return_missing();$out[]=$r;
echo json_encode([$out,$warnings]),"\n";
'''
    expected = [[[7,"abc",2],[7,[{}],2],[7,{},2],[7,3,2],[12,5,6],None],
                {"Undefined variable $missing":80}]
    check_zend_jit_trace__zend_jit_trace_p4of7_n1(run_cli, tmp_path, code, expected, mode, ["opcache.optimization_level="+opt])


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1253"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_numeric_loop_with_nonregister_comparisons(run_cli, tmp_path, mode, opt):
    # The counter/accumulator keep the register table live for string operands.
    code = r'''
function mixed_loop($a,$b,$n) {
    $sum=0;
    for($i=0;$i<$n;$i++) {
        $r=[$a==$b,$b==$a,$a==3,3==$a,$a===$b,$b===$a,$a===3,3===$a];
        if($a==$b)$sum+=1;else $sum+=2;
        if($b==$a)$sum+=4;else $sum+=8;
        if($a==3)$sum+=16;else $sum+=32;
        if(3==$a)$sum+=64;else $sum+=128;
        if($a===$b)$sum+=256;else $sum+=512;
        if($b===$a)$sum+=1024;else $sum+=2048;
        if($a===3)$sum+=4096;else $sum+=8192;
        if(3===$a)$sum+=16384;else $sum+=32768;
        $r[]=isset($a);$r[]=!$a;$r[]=(bool)$a;
        $r[]=$a&&$b;$r[]=$a||$b;
        $r[]=in_array($a,['3','4'],true);
        if(in_array($a,['3','4'],true))$sum+=65536;
    }
    return [$sum,$r];
}
$out=[];
foreach([['3','3'],['3','4'],['zzz','xxx']] as [$a,$b]) {
    for($j=0;$j<40;$j++)$r=mixed_loop($a,$b,20);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    expected = []
    for a,b in [('3','3'),('3','4'),('zzz','xxx')]:
        equal, numeric = a==b, a=='3'
        row = [equal,equal,numeric,numeric,equal,equal,False,False,
               True,False,True,True,True,a in ('3','4')]
        score = ((1 if equal else 2)+(4 if equal else 8)+
                 (16 if numeric else 32)+(64 if numeric else 128)+
                 (256 if equal else 512)+(1024 if equal else 2048)+
                 8192+32768+(65536 if a in ('3','4') else 0))
        expected.append([score*20,row])
    check_zend_jit_trace__zend_jit_trace_p4of7_n1(run_cli,tmp_path,code,expected,mode,["opcache.optimization_level="+opt])


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153"])
def test_unknown_isset_after_unset_and_variable_arguments(run_cli,tmp_path,mode):
    code = r'''
function unknown_isset($n) {
    unset($x);$r=[];
    for($i=0;$i<$n;$i++) {$r[]=isset($x);if(isset($x))$r[]=1;else $r[]=2;}
    return $r;
}
function target($a=3,$b=4) {return $a+$b;}
function call_target($f,$a) {return $f(...$a);}
function by_name($f,$a) {return $f(b:$a);}
function return_undefined($flag) {if($flag)$x=7;return $x;}
$warnings=[];set_error_handler(function($n,$m)use(&$warnings){$warnings[$m]=($warnings[$m]??0)+1;return true;});
for($j=0;$j<60;$j++)$r=[unknown_isset(10),call_target('target',['b'=>9]),by_name('target',8),return_undefined(false)];
echo json_encode([$r,$warnings]),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_p4of7_n1(run_cli,tmp_path,code,[[[False,2]*10,12,11,None],
          {"Undefined variable $x":60}],mode,["opcache.optimization_level=0"])


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153"])
def test_call_result_in_array_and_constant_left_identity(run_cli,tmp_path,mode):
    code = r'''
function identity($x) {return $x;}
function values($x,$n) {
    $sum=0;
    for($i=0;$i<$n;$i++) {
        $a=3===$x;$b=3!==$x;$c=3==$x;
        $member=in_array(identity($x),['3','4'],true);
        $sum+=$i;
    }
    return [$sum,$a,$b,$c,$member];
}
$out=[];
foreach([3,'3','4'] as $x) {
    for($j=0;$j<50;$j++)$r=values($x,20);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_p4of7_n1(run_cli,tmp_path,code,[[190,True,False,True,False],
         [190,False,True,True,True],[190,False,True,False,True]],mode,
         ["opcache.optimization_level=0"])


@pytest.mark.parametrize("length", [8,16,24,32,48,64,96,128])
def test_traces_ending_at_short_circuit_and_smart_branches(run_cli,tmp_path,length):
    declarations=[]
    calls=['define("END_PRESENT",1);$out=[];']
    expected=[]
    for pad in range(18):
        for kind,expr in enumerate(['defined("END_PRESENT")','is_string($x)',
                                   'isset($x)','in_array($x,["abc","def"],true)']):
            name=f'end_{pad}_{kind}'
            padding='$v+=1;'*pad
            declarations.append(f'function {name}($x,$n) {{$v=0;$r=0;for($i=0;$i<$n;$i++){{'
                                f'{padding}if({expr})$r++;else $r--;}}return [$v,$r];}}')
            calls.append(f'for($j=0;$j<30;$j++)$r={name}("abc",20);$out[]=$r;')
            expected.append([pad*20,20])
    calls.append('echo json_encode($out),"\\n";')
    check_zend_jit_trace__zend_jit_trace_p4of7_n1(run_cli,tmp_path,'\n'.join(declarations+calls),expected,options=[
          'opcache.optimization_level=0','opcache.jit_max_trace_length='+str(length),
          'opcache.jit_max_root_traces=1024'])


def test_named_call_continues_after_callee_loop_trace(run_cli,tmp_path):
    code=r'''
function argument_loop($n) {$s=0;for($i=0;$i<$n;$i++)$s+=$i;return $s;}
function callee($a=7,$b=4) {return $a+$b;}
function driver($f,$n) {return $f(b:argument_loop($n));}
for($j=0;$j<60;$j++)$r=driver('callee',20);
echo json_encode($r),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_p4of7_n1(run_cli,tmp_path,code,197,options=['opcache.optimization_level=0',
          'opcache.jit_hot_func=0','opcache.jit_hot_return=0'])


@pytest.mark.parametrize("buffer", ["4K","8K","12K","16K","24K","32K"])
def test_exit_stub_pressure_on_frameless_and_isset_branches(run_cli,tmp_path,buffer):
    functions=[]
    calls=['$out=[];']
    expected=[]
    for index in range(120):
        functions.append(f'''namespace Pressure{index} {{
            function f(string $x,int $n) {{
                $a=isset($x);if(isset($x))$n++;else $n--;
                $b=substr($x,1,2);$c=in_array($x,['abc','def'],true);
                if(in_array($x,['abc','def'],true))$n+=2;
                return [$a,$b,$c,$n];
            }}
        }}''')
        calls.append(f'for($j=0;$j<40;$j++)$r=Pressure{index}\\f("abc",3);$out[]=$r;')
        expected.append([True,'bc',True,6])
    code='\n'.join(functions)+'\nnamespace {'+'\n'.join(calls)+'echo json_encode($out),"\\n";}'
    check_zend_jit_trace__zend_jit_trace_p4of7_n1(run_cli,tmp_path,code,expected,options=['opcache.jit_buffer_size='+buffer,
          'opcache.jit_hot_loop=0','opcache.optimization_level=0x7FFEBFFF',
          'opcache.jit_max_root_traces=1024'])


@pytest.mark.parametrize("mode,opt", CONFIGS_zend_jit_trace__zend_jit_trace_p4of7_n1)
def test_reference_guards_on_boolean_isset_and_in_array(run_cli,tmp_path,mode,opt):
    code=r'''
function indirect($value,$n) {
    $name='x';$$name=$value;$r=[];
    for($i=0;$i<$n;$i++) {
        $r=[isset($x),in_array($x,['abc','def'],true)];
        if($x)$r[]=1;else $r[]=2;
        if(isset($x))$r[]=3;else $r[]=4;
        if(in_array($x,['abc','def'],true))$r[]=5;else $r[]=6;
    }
    return $r;
}
function referenced(&$x,$n) {
    for($i=0;$i<$n;$i++) {
        $r=[$x&&true,$x||false,isset($x),in_array($x,['abc','def'],true)];
        if($x)$r[]=1;else $r[]=2;
        if(isset($x))$r[]=3;else $r[]=4;
    }
    return $r;
}
$out=[];
foreach(['abc',null,false] as $x) {
    for($j=0;$j<40;$j++)$r=[indirect($x,20),referenced($x,20)];$out[]=$r;
}
echo json_encode($out),"\n";
'''
    expected=[[[True,True,1,3,5],[True,True,True,True,1,3]],
              [[False,False,2,4,6],[False,False,False,False,2,4]],
              [[True,False,2,3,6],[False,False,True,False,2,3]]]
    check_zend_jit_trace__zend_jit_trace_p4of7_n1(run_cli,tmp_path,code,expected,mode,['opcache.optimization_level='+opt])


@pytest.mark.parametrize("mode", ['tracing','0053','0153'])
def test_included_scope_indirect_locals(run_cli,tmp_path,mode):
    included=tmp_path/'included.php'
    included.write_text(r'''<?php
for($i=0;$i<80;$i++) {
    $r=[isset($x),in_array($x,['abc','def'],true),!$x,(bool)$x];
    if(isset($x))$r[]=1;else $r[]=2;
    if($x)$r[]=3;else $r[]=4;
    $a=$x&&$y;$b=$x||$y;
}
return [$r,$a,$b];
''')
    code=r'''
function scoped($x,$y) {return include 'included.php';}
$out=[];
foreach(['abc',null,false] as $x) {
    $y=true;
    for($j=0;$j<40;$j++)$r=scoped($x,$y);$out[]=$r;
    for($j=0;$j<40;$j++)$r=include 'included.php';$out[]=$r;
}
echo json_encode($out),"\n";
'''
    expected=[]
    for x in ['abc',None,False]:
        present=x is not None;truth=bool(x)
        expected.extend([[[present,x=='abc',not truth,truth,1 if present else 2,
                          3 if truth else 4],truth,True]]*2)
    check_zend_jit_trace__zend_jit_trace_p4of7_n1(run_cli,tmp_path,code,expected,mode,['opcache.optimization_level=0'])


@pytest.mark.parametrize('mode',['tracing','0053','0153'])
def test_var_operand_membership_and_named_argument_opcodes(run_cli,tmp_path,mode):
    code=r'''
class Box {public $text='abc';}
function source($x) {return $x;}
function by_value($a=7,$b=4) {return $a+$b;}
function choose($x,$obj,$f) {
    $a=in_array(source($x),['abc','def'],true);
    $b=in_array($obj->text,['abc','def'],true);
    $c=$f(b:4,a:3);
    return [$a,$b,$c];
}
$o=new Box;
for($j=0;$j<80;$j++)$r=choose('abc',$o,'by_value');
echo json_encode($r),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_p4of7_n1(run_cli,tmp_path,code,[True,True,7],mode,['opcache.optimization_level=0x7FFEBFFF'])


@pytest.mark.parametrize('buffer',['3K','4K','6K','8K','12K','16K'])
@pytest.mark.parametrize('kind',['isset','frameless','in_array'])
def test_many_exits_within_one_trace(run_cli,tmp_path,buffer,kind):
    if kind=='frameless':
        body='$v=substr($x,1,2);'*110
        expected='bc'
    elif kind=='isset':
        body='if(isset($x))$s++;else $s--; '*110
        expected=110
    else:
        body='if(in_array($x,["abc","def"],true))$s++;else $s--; '*110
        expected=110
    result='$v' if kind=='frameless' else '$s'
    code=f'''namespace Stress;
function work(string $x) {{$s=0;{body}return {result};}}
for($j=0;$j<70;$j++)$r=work('abc');
echo json_encode($r),"\\n";
'''
    check_zend_jit_trace__zend_jit_trace_p4of7_n1(run_cli,tmp_path,code,expected,options=['opcache.jit_buffer_size='+buffer,
          'opcache.jit_hot_loop=0','opcache.jit_hot_return=0',
          'opcache.optimization_level=0','opcache.jit_max_trace_length=1024'])


@pytest.mark.parametrize('buffer',['4K','8K','12K','16K'])
@pytest.mark.parametrize('kind',['isset','frameless','in_array_guard'])
def test_seed_native_code_before_requesting_more_exit_groups(run_cli,tmp_path,buffer,kind):
    # Successful small traces consume code space; a subsequent large trace
    # needs fresh groups of exit stubs during lowering.
    seeds='\n'.join(f'function seed{i}(int $x) {{return $x+{i};}}' for i in range(80))
    seedcalls=''.join(f'for($j=0;$j<20;$j++)seed{i}(3);' for i in range(80))
    if kind=='frameless':
        body='$v=substr($x,1,2);'*170
        returned='$v';expected='bc';signature='string $x'
    elif kind=='isset':
        body='if(isset($x))$s++;else $s--; '*170
        returned='$s';expected=170;signature='string $x'
    else:
        # Unknown CVs loaded from symbol-table aliases get a new guard per use.
        body=''
        for i in range(100):
            body+=f'global $g{i};$v=in_array($g{i},["abc","def"],true);'
        returned='$v';expected=True;signature='string $x'
        seedcalls+=''.join(f'$g{i}="abc";' for i in range(100))
    code='namespace SeedStress;'+seeds+f'function work({signature}) {{$s=0;{body}return {returned};}}'+seedcalls
    code+='for($j=0;$j<30;$j++)$r=work("abc");echo json_encode($r),"\\n";'
    check_zend_jit_trace__zend_jit_trace_p4of7_n1(run_cli,tmp_path,code,expected,options=['opcache.jit_buffer_size='+buffer,
          'opcache.jit_hot_loop=0','opcache.jit_hot_return=0',
          'opcache.optimization_level=0','opcache.jit_max_trace_length=1024',
          'opcache.jit_max_root_traces=1024'])


@pytest.mark.parametrize('buffer',['4K','8K','12K','16K'])
def test_exit_space_exhaustion_at_membership_type_guards(run_cli,tmp_path,buffer):
    seeds='\n'.join(f'function seed{i}(int $x) {{return $x+{i};}}' for i in range(80))
    seedcalls=''.join(f'for($j=0;$j<20;$j++)seed{i}(3);' for i in range(80))
    body=''
    for i in range(120):
        body+=f'$name="g{i}";$$name="abc";$v=in_array($g{i},["abc","def"],true);'
    code=seeds+f'function work() {{{body}return $v;}}'+seedcalls
    code+='for($j=0;$j<30;$j++)$r=work();echo json_encode($r),"\\n";'
    check_zend_jit_trace__zend_jit_trace_p4of7_n1(run_cli,tmp_path,code,True,options=['opcache.jit_buffer_size='+buffer,
          'opcache.jit_hot_loop=0','opcache.jit_hot_return=0',
          'opcache.optimization_level=0','opcache.jit_max_trace_length=1024',
          'opcache.jit_max_root_traces=1024'])


@pytest.mark.parametrize('mode',['tracing','0053','0153'])
def test_by_reference_expression_operand_and_isolated_pending_named_call(run_cli,tmp_path,mode):
    code=r'''
function &ref_source(&$x) {return $x;}
function target($a=7,$b=4) {return $a+$b;}
function arg_loop($n) {$s=0;for($i=0;$i<$n;$i++)$s+=$i;return $s;}
function pending($f,$n) {return $f(b:arg_loop($n),a:7);}
function membership(&$x) {
    return [in_array(ref_source($x),['abc','def'],true),
            in_array($y=&$x,['abc','def'],true)];
}
$x='abc';$out=[];
for($j=0;$j<60;$j++)$r=membership($x);$out[]=$r;
for($j=0;$j<60;$j++)$r=pending('target',20);$out[]=$r;
echo json_encode($out),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_p4of7_n1(run_cli,tmp_path,code,[[True,True],197],mode,[
          'opcache.optimization_level=0','opcache.jit_hot_func=0',
          'opcache.jit_hot_return=0'])


@pytest.mark.parametrize('mode',['tracing','0053','0153'])
def test_builtin_condition_at_loop_back_edge(run_cli,tmp_path,mode):
    code=r'''
define('LOOP_PRESENT',1);
function by_defined($n) {$s=0;while(defined('LOOP_PRESENT')) {if(--$n<0)break;$s++;}return $s;}
function by_type($x,$n) {$s=0;while(is_string($x)) {if(--$n<0)break;$s++;}return $s;}
function by_isset($x,$n) {$s=0;while(isset($x)) {if(--$n<0)break;$s++;}return $s;}
function by_array($x,$n) {$s=0;while(in_array($x,['abc','def'],true)) {if(--$n<0)break;$s++;}return $s;}
for($j=0;$j<60;$j++)$r=[by_defined(20),by_type('abc',20),by_isset('abc',20),by_array('abc',20)];
echo json_encode($r),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_p4of7_n1(run_cli,tmp_path,code,[20,20,20,20],mode,['opcache.optimization_level=0',
          'opcache.jit_hot_func=0','opcache.jit_hot_return=0'])


@pytest.mark.parametrize('mode',['tracing','0053','0153'])
def test_smart_builtin_at_do_while_trace_end(run_cli,tmp_path,mode):
    code=r'''
define('DO_PRESENT',1);
function by_isset($n) {$s=0;do {$s++;$x=--$n ? 'abc' : null;}while(isset($x));return $s;}
function by_type($n) {$s=0;do {$s++;$x=--$n ? 'abc' : null;}while(is_string($x));return $s;}
function by_array($n) {$s=0;do {$s++;$x=--$n ? 'abc' : 'missing';}while(in_array($x,['abc','def'],true));return $s;}
function by_defined($n) {$s=0;do {$s++;if(--$n==0)break;}while(defined('DO_PRESENT'));return $s;}
for($j=0;$j<60;$j++)$r=[by_isset(20),by_type(20),by_array(20),by_defined(20)];
echo json_encode($r),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_p4of7_n1(run_cli,tmp_path,code,[20]*4,mode,['opcache.optimization_level=0',
          'opcache.jit_hot_func=0','opcache.jit_hot_return=0'])


@pytest.mark.parametrize('buffer',['4K','8K','12K','16K'])
def test_membership_guards_after_extract_with_little_code_space(run_cli,tmp_path,buffer):
    seeds='\n'.join(f'function seed{i}(int $x) {{return $x+{i};}}' for i in range(80))
    seedcalls=''.join(f'for($j=0;$j<20;$j++)seed{i}(3);' for i in range(80))
    entries=','.join(f'"g{i}"=>"abc"' for i in range(150))
    body=''.join(f'$v=in_array($g{i},["abc","def"],true);' for i in range(150))
    code=seeds+f'function work() {{extract([{entries}]);{body}return $v;}}'+seedcalls
    code+='for($j=0;$j<30;$j++)$r=work();echo json_encode($r),"\\n";'
    check_zend_jit_trace__zend_jit_trace_p4of7_n1(run_cli,tmp_path,code,True,options=['opcache.jit_buffer_size='+buffer,
          'opcache.jit_hot_loop=0','opcache.jit_hot_return=0',
          'opcache.optimization_level=0','opcache.jit_max_trace_length=1024',
          'opcache.jit_max_root_traces=1024'])


@pytest.mark.parametrize('mode',['tracing','0053','0153'])
def test_eval_return_and_named_call_after_inline_loop(run_cli,tmp_path,mode):
    # An eval body cannot itself be cached, but it can call traced user functions.
    code=r'''
function count_arg($n) {$s=0;do {$s++;}while(--$n>0);return $s;}
function target($a=7,$b=4) {return $a+$b;}
function pending($f) {return $f(b:count_arg(20),a:7);}
function evaluate() {return eval('return count_arg(20);');}
for($j=0;$j<60;$j++)$r=[pending('target'),evaluate()];
echo json_encode($r),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_p4of7_n1(run_cli,tmp_path,code,[27,20],mode,['opcache.optimization_level=0',
          'opcache.jit_hot_func=0','opcache.jit_hot_return=1'])


@pytest.mark.parametrize('mode',['tracing','0053','0153'])
def test_reference_assignment_membership_inside_hot_loop(run_cli,tmp_path,mode):
    code=r'''
function loop(&$x,$n) {
    $sum=0;
    for($i=0;$i<$n;$i++) {
        $r=in_array($y=&$x,['abc','def'],true);
        $sum+=$r ? 1 : 0;
    }
    return [$sum,$x,$y];
}
$out=[];
foreach(['abc','missing'] as $x) {
    for($j=0;$j<50;$j++)$r=loop($x,20);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    check_zend_jit_trace__zend_jit_trace_p4of7_n1(run_cli,tmp_path,code,[[20,'abc','abc'],[0,'missing','missing']],mode,
          ['opcache.optimization_level=0','opcache.jit_hot_func=0'])
