import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["function", "tracing", "1253", "0053", "1251", "1202", "1215", "1105"])
def test_parent_property_hooks_enter_and_return_through_nested_frames(tmp_path, mode):
    code = r'''
class Base {
    public int $p=3 {
        get {return $this->p+1;}
        set { $this->p=$value+2; }
    }
}
class Child extends Base {
    public int $p {
        get {return parent::$p::get()+4;}
        set {parent::$p::set($value+5);}
    }
}
final class Last extends Child {
    public int $p {
        get {return parent::$p::get()+8;}
        set {parent::$p::set($value+9);}
    }
}
function value($o) {$o->p=2;return [$o->p,isset($o->p),$o->p+3];}
$out=[];foreach([Base::class,Child::class,Last::class] as $c) {
    for($i=0;$i<80;$i++) $r=value(new $c);$out[]=$r;
}
echo json_encode($out),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[5, True, 8], [14, True, 17], [31, True, 34]]
    assert p.stderr == ""


def test_function_bisect_diagnostic_includes_method_scope(tmp_path):
    # Main is the first candidate; the method is the second.
    code = r'''
class Box {public function work($n) {return $n+1;}}
echo (new Box)->work(3),"\n";
'''
    p = php_script(tmp_path, code, "1215", ["opcache.jit_bisect_limit=2"])
    assert p.returncode == 0, p.stderr
    assert p.stdout == "4\n"
    assert p.stderr == (f"Not JITing Box::work in {tmp_path / 'work.php'}:3 "
                        "and after due to jit_bisect_limit\n")
