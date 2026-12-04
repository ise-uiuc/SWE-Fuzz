import json

import pytest

from test_r10_property_guards import run_php


@pytest.mark.parametrize("mode", ["function", "1201", "1202", "1203", "1204", "1235", "tracing", "0053"])
@pytest.mark.parametrize("unpack", [False, True])
@pytest.mark.parametrize("observer", [False, True])
def test_eval_parent_runtime_cache_and_inherited_reference_arguments(run_cli, tmp_path, mode, unpack, observer):
    args = "...[$s]" if unpack else "$s"
    refargs = "...[$v]" if unpack else "$v"
    code = r'''
eval('class RuntimeParent {
    public static int $bias=2;
    final public static function reverse(string $s="abc") {return strrev($s).self::$bias;}
    final public function adjust(int &$v,int $step=3) {$v+=self::$bias+$step;return $v;}
}');
class ChildWithCalls extends RuntimeParent {
    public function work($s,&$v) {return [self::reverse(ARGS),$this->adjust(REFARGS)];}
    public function defaults() {return self::reverse();}
}
$o=new ChildWithCalls;$out=[];
foreach([2,7] as $bias) {
    RuntimeParent::$bias=$bias;
    for($i=0;$i<80;$i++) {$v=4;$r=$o->work('abc',$v);$d=$o->defaults();}
    $out[]=[$r,$v,$d];
}
echo json_encode($out),"\n";
'''.replace("REFARGS", refargs).replace("ARGS", args)
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.jit_hot_loop=0", "opcache.jit_hot_return=0",
                      "zend_test.observer.enabled=" + str(int(observer)),
                      "zend_test.observer.observe_all=1", "zend_test.observer.show_output=0"])
    assert result.exit_code == 0, result.stderr
    # Unpacking creates a value copy; a direct call passes the original reference.
    assert json.loads(result.stdout) == [[["cba2", 9], 4 if unpack else 9, "cba2"],
                                        [["cba7", 14], 4 if unpack else 14, "cba7"]]
    assert result.stderr == ""
