import json

import pytest

from test_r1_workloads import php_script


CONFIGS = [("function", []), ("tracing", []), ("0053", []), ("0153", []),
           ("1253", []), ("1053", []), ("1153", []), ("1254", []),
           ("tracing", ["opcache.jit_hot_func=0", "opcache.jit_hot_return=0"]),
           ("1253", ["opcache.jit_hot_loop=0", "opcache.jit_hot_return=1"]),
           ("tracing", ["opcache.optimization_level=0"])]


@pytest.mark.parametrize("mode,options", CONFIGS)
def test_traces_build_types_and_ranges_without_function_ssa(tmp_path, mode, options):
    code = r'''
class Box {public $p=3;public array $a=[4];}
function id($v) {return $v;}
function bump(&$v) {$v+=2;return $v;}
function defaults($x=3,$y=2,$s='hi') {return [$x+$y,$s];}
function work($x,$y,$n,$fail) {
    try {
        $a=[2,3];$o=new Box;$s='hi';$t=0;$http_response_header=3;
        for($i=0;$i<$n;$i++) {
            $t+=$x+$y;$t-=$y;$t*=$y;$t%=97;
            $z=$x*$y;$z+=$i;$u=$x-$y;
            $a[0]=$z;$a[1]+=1;$a[]=$i;
            $o->p=$x;$o->p+=2;$o->p++;--$o->p;
            $o->a[0]+=$y;
            $http_response_header+=1;
            $bits=($i<<1)^($i>>1);$mod=$i%3;
            $text=$s.':'.id('ok');$copy=$a;$copy[0]=$x;
            $bool=($x>$y)&&id(true);$not=!$x;
            $picked=($x>$y)?$x:$y;$fallback=$a[0]??9;
            $assigned=id($u=$z);$pre=id(++$u);$post=id($u++);
            $r=defaults();$rr=defaults($x);$br=bump($o->p);
        }
        if($fail) throw new RuntimeException('sentinel');
        return [$t,$z,$u,$a[0],$a[1],count($a),$o->p,$o->a[0],
                $http_response_header,$bits,$mod,$text,$bool,$not,$picked,$fallback,
                $assigned,$pre,$post,$r,$rr,$br];
    } catch(RuntimeException $e) {return $e->getMessage();}
}
$out=[];
foreach([[3,2],[4,3]] as [$x,$y]) {
    for($k=0;$k<30;$k++) $r=work($x,$y,20,false);$out[]=$r;
}
$out[]=work(3,2,20,true);
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode, options)
    assert p.returncode == 0, p.stderr
    rows=[]
    for x,y in [(3,2),(4,3)]:
        total=0
        for _ in range(20):
            total=(total+x)*y%97
        z=x*y+19
        rows.append([total,z,z+2,z,23,22,x+4,4+20*y,23,
                     (19<<1)^(19>>1),1,'hi:ok',True,False,x,z,
                     z,z+1,z+1,[5,'hi'],[x+2,'hi'],x+4])
    assert json.loads(p.stdout) == rows+['sentinel']
    assert p.stderr == ""


@pytest.mark.parametrize("mode,options", CONFIGS)
def test_reference_loop_variables_aliased_by_symbol_table_without_static_ssa(tmp_path, mode, options):
    code = r'''
function work($n,$v) {
    $name='aliased';$$name=$v;
    $x=$v;$ref=&$x;$a=['k'=>&$x];$sum=0;$s='abc';$sr=&$s;
    $http_response_header=2;
    for($i=0;$i<$n;$i++) {
        $sum+=$x+2;$sum-=$x-1;$sum+=$x*2;
        $x+=1;$x-=1;$a['k']+=1;
        $http_response_header+=$i;
        $r=isset($x);$l=strlen($sr);$c=count($a);
        $aliased=$x+1;
    }
    return [$sum,$x,$ref,$a['k'],$aliased,$http_response_header,$r,$l,$c];
}
$out=[];foreach([3,4] as $v) {
    for($j=0;$j<40;$j++) $r=work(20,$v);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode, options)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[560,23,23,23,24,192,True,3,1],
                                  [600,24,24,24,25,192,True,3,1]]
    assert p.stderr == ""


@pytest.mark.parametrize("mode,options", CONFIGS)
def test_nested_temporary_boolean_and_numeric_values_on_unrolled_loop_exits(tmp_path, mode, options):
    # Call and ternary operands keep temporary values live across branch exits.
    code = r'''
function id($x) {return $x;}
function pair($x,$y) {return [$x,$y];}
function worker($a,$flag) {
    $sum=0;
    foreach($a as $k=>$v) {
        $r=pair($v+id($k),($flag ? $v*2 : $v+3));
        $sum+=($v+1)+(($flag&&id($v)) ? $r[0] : $r[1]);
    }
    return $sum;
}
$out=[];
foreach([[1],[1,2],[1,2,3],[1,2,3,4],[1,2,3,4,5]] as $a) {
    foreach([true,false] as $flag) {
        for($i=0;$i<40;$i++) $r=worker($a,$flag);$out[]=$r;
    }
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode, options)
    assert p.returncode == 0, p.stderr
    expected=[]
    for n in range(1,6):
        expected += [sum(3*v for v in range(1,n+1)),
                     sum(2*v+4 for v in range(1,n+1))]
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""
