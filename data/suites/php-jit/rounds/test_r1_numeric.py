import json
import operator

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["function","tracing","1215","1235","1203","1053","1153"])
def test_numeric_operand_types_constants_and_references(tmp_path, mode):
    signatures=[("",""),("int ","int "),("float ","float "),
                ("int ","float "),("float ","int "),("&","&")]
    ops=[("+",operator.add),("-",operator.sub),("*",operator.mul),
         ("/",operator.truediv),("<",operator.lt),("<=",operator.le),
         (">",operator.gt),(">=",operator.ge),("==",operator.eq),
         ("!=",operator.ne),("===",lambda x,y:type(x)==type(y) and x==y),
         ("!==",lambda x,y:type(x)!=type(y) or x!=y),
         ("<=>",lambda x,y:(x>y)-(x<y))]
    code=[]
    for i,(tx,ty) in enumerate(signatures):
        exprs=[e for op,_ in ops for e in [f"$x {op} $y",f"$x {op} 3",f"3 {op} $y"]]
        code.append(f"function f{i}({tx}$x,{ty}$y) {{ return ["+",".join(exprs)+"]; }")
    code.append("$out=[];")
    expected=[]
    for i,(tx,ty) in enumerate(signatures):
        for x,y in [(11,2),(2,11),(3,3),(-7,2)]:
            code.append(f"$x={x};$y={y};for($i=0;$i<60;$i++) $r=f{i}($x,$y);$out[]=$r;")
            xx=float(x) if tx=="float " else x
            yy=float(y) if ty=="float " else y
            expected.append([v for _,fn in ops for v in [fn(xx,yy),fn(xx,3),fn(3,yy)]])
    code.append('echo json_encode($out),"\\n";')
    p=php_script(tmp_path,"\n".join(code),mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout)==expected
    assert p.stderr==""


OVERFLOW = r'''
function overflow($x) { $a=$x; $b=$x; $c=$x;
    $d=$a++; $e=++$b; $f=$c+1; $g=$x*2;
    return [get_debug_type($d),get_debug_type($a),get_debug_type($e),
            get_debug_type($f),get_debug_type($g),$a==$e,$a==$f]; }
function underflow($x) { $a=$x; $b=$x; $d=$a--; $e=--$b;
    return [get_debug_type($d),get_debug_type($a),get_debug_type($e),
            get_debug_type($x-1),get_debug_type(-$x),$a==$e]; }
function numeric_string($x) { $a=$x+2; $b=$x*3; $c=$x-1;
    return [$a,$b,$c,get_debug_type($a)]; }
for($i=0;$i<80;$i++) {
    $a=overflow(PHP_INT_MAX); $b=underflow(PHP_INT_MIN);
    $c=numeric_string("12"); $d=numeric_string("2.5");
}
echo json_encode([$a,$b,$c,$d]),"\n";
'''


@pytest.mark.parametrize("mode", ["function","tracing","1215","1235"])
def test_integer_overflow_and_numeric_string_coercion(tmp_path, mode):
    p=php_script(tmp_path,OVERFLOW,mode)
    assert p.returncode==0,p.stderr
    assert json.loads(p.stdout)==[["int","float","float","float","float",True,True],
        ["int","float","float","float","float",True],
        [14,36,11,"int"],[4.5,7.5,1.5,"float"]]
    assert p.stderr==""


@pytest.mark.parametrize("mode", ["function","tracing","1215","1235"])
def test_compound_integer_operations_on_cv_dim_and_property(tmp_path, mode):
    ops=[("+=",lambda x:x+3),("-=",lambda x:x-3),("*=",lambda x:x*3),
         ("%=",lambda x:x%3),("<<=",lambda x:x<<3),(">>=",lambda x:x>>3),
         ("|=",lambda x:x|3),("&=",lambda x:x&3),("^=",lambda x:x^3)]
    code=["class Box {public $p; public int $q=0; public array $a=[];}"]
    expected=[]
    for i,(op,fn) in enumerate(ops):
        code.append(f'''function f{i}(&$x,&$a,$o,$key) {{
            $x {op} 3; $a[$key] {op} 3; $o->p {op} 3; $o->q {op} 3;
            $o->a[$key] {op} 3;
            return [$x,$a[$key],$o->p,$o->q,$o->a[$key]]; }}''')
    code.append("$out=[];")
    for i,(op,fn) in enumerate(ops):
        for key in ['0','"k"']:
            code.append(f'''for($i=0;$i<60;$i++) {{ $x=11;$a=[{key}=>11];
                $o=new Box;$o->p=11;$o->q=11;$o->a=[{key}=>11];
                $r=f{i}($x,$a,$o,{key}); }} $out[]=$r;''')
            expected.append([fn(11)]*5)
    code.append('echo json_encode($out),"\\n";')
    p=php_script(tmp_path,"\n".join(code),mode)
    assert p.returncode==0,p.stderr
    assert json.loads(p.stdout)==expected
    assert p.stderr==""
