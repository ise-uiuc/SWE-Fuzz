import json

import pytest

from test_r10_property_guards import run_php


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1254", "function"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_scalar_array_object_and_resource_truth_guards(run_cli, tmp_path, mode, opt):
    code = r'''
function truth($v) {
    return [!$v,(bool)$v,$v&&1,$v||0,$v===null,$v===false,$v===true,
            $v==null,isset($v),empty($v),gettype($v)];
}
function aliased(&$v) {
    return [!$v,(bool)$v,$v&&1,$v||0,$v===null,$v===false,$v===true,
            $v==null,isset($v),empty($v),gettype($v)];
}
function indirect($v) {
    $key='v';$$key=$v;
    return [!$v,(bool)$v,$v&&1,$v||0,$v===null,$v===false,$v===true,
            $v==null,isset($v),empty($v),gettype($v)];
}
$warnings=[];set_error_handler(function($n,$m)use(&$warnings){$warnings[$m]=($warnings[$m]??0)+1;return true;});
$live=fopen(__DIR__.'/stream','w+');$closed=fopen(__DIR__.'/closed','w+');fclose($closed);
$values=[null,false,true,0,2,0.0,2.5,'','0','abc',[],[1],(object)['p'=>3],$live,$closed,NAN,INF];
$out=[];
foreach(['truth','aliased','indirect'] as $f) {
    foreach($values as $v){for($i=0;$i<50;$i++)$r=$f($v);$out[]=$r;}
}
fclose($live);echo json_encode([$out,$warnings]),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert result.exit_code == 0, result.stderr
    kinds = ["NULL", "boolean", "boolean", "integer", "integer", "double", "double",
             "string", "string", "string", "array", "array", "object", "resource",
             "resource (closed)", "double", "double"]
    truths = [False, False, True, False, True, False, True, False, False,
              True, False, True, True, True, True, True, True]
    # String "0" is false in a boolean context but is unequal to null.
    null_equal = [True, True, False, True, False, True, False, True, False,
                  False, True, False, False, False, False, False, False]
    rows = [[not truth, truth, truth, truth, j == 0, j == 1, j == 2,
             null_equal[j], j != 0, not truth, kind]
            for j, (truth, kind) in enumerate(zip(truths, kinds))]
    assert json.loads(result.stdout) == [rows * 3, {"unexpected NAN value was coerced to bool": 750}]
    assert result.stderr == ""
    assert (tmp_path / "stream").read_bytes() == b""
    assert (tmp_path / "closed").read_bytes() == b""


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1254", "function"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_comparison_guards_with_reference_and_indirect_operands(run_cli, tmp_path, mode, opt):
    code = r'''
function compare($a,$b){return [$a==$b,$a!=$b,$a===$b,$a!==$b,$a<$b,$a<=$b,$a>$b,$a>=$b,$a<=>$b];}
function refs(&$a,&$b){return [$a==$b,$a!=$b,$a===$b,$a!==$b,$a<$b,$a<=$b,$a>$b,$a>=$b,$a<=>$b];}
function symbols($a,$b){extract([]);return [$a==$b,$a!=$b,$a===$b,$a!==$b,$a<$b,$a<=$b,$a>$b,$a>=$b,$a<=>$b];}
$one=fopen(__DIR__.'/one','w+');$two=fopen(__DIR__.'/two','w+');
$o=(object)['p'=>1];$p=(object)['p'=>2];
$pairs=[[null,null],[false,true],[2,3],[2.5,3.5],['a','b'],[[],[1]],[$o,$p],[$one,$two],
        [$o,$o],[$one,$one],[[1],[1]],['3',3],[NAN,NAN],[INF,INF]];
$out=[];
foreach(['compare','refs','symbols'] as $f){
    foreach($pairs as [$a,$b]){
        for($i=0;$i<50;$i++)$r=$f($a,$b);$out[]=$r;
        for($i=0;$i<50;$i++)$r=$f($b,$a);$out[]=$r;
    }
}
fclose($one);fclose($two);echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert result.exit_code == 0, result.stderr
    equal = [True, False, True, False, False, True, False, True, 0]
    less = [False, True, False, True, True, True, False, False, -1]
    greater = [False, True, False, True, False, False, True, True, 1]
    loosely_equal = [True, False, False, True, False, True, False, True, 0]
    unordered = [False, True, False, True, False, False, False, False, 1]
    rows = [equal, equal] + [row for _ in range(7) for row in [less, greater]]
    rows += [equal, equal] * 3 + [loosely_equal, loosely_equal, unordered, unordered, equal, equal]
    assert json.loads(result.stdout) == rows * 3
    assert result.stderr == ""
