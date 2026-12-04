import json

import pytest

from test_r10_property_guards import run_php


@pytest.mark.parametrize("mode", ["function", "1201", "1202", "1203", "1204", "1235", "tracing", "0053"])
@pytest.mark.parametrize("extra", [False, True])
@pytest.mark.parametrize("unpack", [False, True])
def test_cached_child_calls_inherited_eval_methods(run_cli, tmp_path, mode, extra, unpack):
    args = "$v,3,5" if extra else "$v"
    if unpack:
        args = "...[" + args + "]"
    code = r'''
eval('class EvaluatedParent {
    final public static function plain($v=11) {return $v+7;}
    final public static function typed(int $v=11) {return $v+7;}
    final public function instance($v=11) {return $v+7;}
}');
class CachedChild extends EvaluatedParent {
    public function work($v) {return [self::plain(ARGS),self::typed(ARGS),$this->instance(ARGS)];}
    public function defaults() {return [self::plain(),self::typed(),$this->instance()];}
}
$o=new CachedChild;
for($i=0;$i<80;$i++) {$r=$o->work(4);$d=$o->defaults();}
echo json_encode([$r,$d]),"\n";
'''.replace("ARGS", args)
    result = run_php(run_cli, tmp_path, code, mode,
                     ["opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [[11, 11, 11], [18, 18, 18]]
    assert result.stderr == ""
