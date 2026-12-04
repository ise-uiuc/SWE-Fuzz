import json

import pytest

from test_r1_workloads import php_script, ARITHMETIC, OBJECTS


@pytest.mark.parametrize("mode,option", [
    ("function","opcache.jit_buffer_size=4K"),
    ("function","opcache.jit_buffer_size=8K"),
    ("1215","opcache.jit_buffer_size=4K"),
    ("1235","opcache.jit_buffer_size=4K"),
    ("tracing","opcache.jit_buffer_size=8K"),
    ("1225","opcache.jit_prof_threshold=1"),
    ("1225","opcache.jit_prof_threshold=0"),
    ("1235","opcache.jit_hot_loop=0"),
    ("1235","opcache.jit_hot_func=0")])
def test_jit_buffer_exhaustion_and_profile_thresholds(tmp_path,mode,option):
    p=php_script(tmp_path,OBJECTS,mode,[option])
    assert p.returncode==0,p.stderr
    assert json.loads(p.stdout)==[1175,[6,7,True,False,5],12,[3,"xy",True],6,36,
                                  [7,True,6],12,18,8,True,True]
    assert p.stderr==""


@pytest.mark.parametrize("initial,target", [("off","tracing"),("off","function"),
    ("tracing","function"),("function","tracing"),("off","1235")])
def test_change_jit_mode_before_loading_another_script(tmp_path,initial,target):
    library=tmp_path/"library.php"
    library.write_text("<?php\n"+ARITHMETIC)
    code=f'''$old=ini_set("opcache.jit","{target}");
        echo json_encode($old),"\\n"; require __DIR__."/library.php";'''
    p=php_script(tmp_path,code,initial)
    assert p.returncode==0,p.stderr
    lines=p.stdout.splitlines()
    assert len(lines)==2
    assert json.loads(lines[0])==("" if initial=="off" else initial)
    assert json.loads(lines[1])==[[14,8,33,11/3,2,121,45,8,15,-3,
        False,True,False,False,True,True,False,True,1,False,True],
        [3.75,1.25,3.125,2,2.5,2.5,False,False,False,True,True],[7,8,10,9,9,8]]
    assert p.stderr==""


FALLBACK = r'''
function unary($x,$y) {return [~$x,($x xor $y),!$x,(int)$x,(float)$x,(string)$x];}
function bits($x,$y) {return [bin2hex(~$x),bin2hex($x|$y),bin2hex($x&$y),bin2hex($x^$y)];}
function nullsafe($o) {return $o?->p ?? "none";}
function print_text(string $s) {echo $s;return print($s);}
function yield_from() {yield from [1,2,3];}
function use_yield_from() {$s=0;foreach(yield_from() as $v) $s+=$v;return $s;}
function assertion($x) {assert($x>0);return $x;}
function dynamic_eval($x) {return eval('return $x+2;');}
function select_static($x) {static $value=3;return $value+$x;}
function closure_capture($x) {$y=2;$f=function() use (&$x,$y) {$x+=$y;return $x;};return [$f(),$x];}
for($i=0;$i<80;$i++) {
    $a=unary(3,0);$b=bits("ab","bc");$c=nullsafe((object)["p"=>4]);$d=nullsafe(null);
    $e=use_yield_from();$f=assertion(3);$g=dynamic_eval(5);$h=select_static(4);
    $j=closure_capture(3);
}
ob_start();for($i=0;$i<80;$i++) $printed=print_text("xy");$text=ob_get_clean();
echo json_encode([$a,$b,$c,$d,$e,$f,$g,$h,$j,$printed,$text]),"\n";
'''


@pytest.mark.parametrize("mode", ["function","tracing","1215","1235","1251"])
def test_unary_string_bitwise_nullsafe_echo_and_unsupported_operations(tmp_path,mode):
    p=php_script(tmp_path,FALLBACK,mode,["zend.assertions=1"])
    assert p.returncode==0,p.stderr
    assert json.loads(p.stdout)==[[-4,True,False,3,3,"3"],
        ["9e9d","6363","6062","0301"],4,"none",6,3,7,7,[5,5],1,"xyxy"*80]
    assert p.stderr==""
