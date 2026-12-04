import os

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["tracing", "function", "1235"])
def test_local_classes_with_preloaded_parent_interface_and_trait(tmp_path, mode):
    preload = tmp_path / "preload.php"
    preload.write_text('''<?php
interface PreContract {public function value(int $n): int;}
trait PreTrait {public function plus(int $n): int {return $n+3;}}
class PreParent {public int $base=4;}
''')
    options = [f"opcache.preload={preload}"]
    if os.geteuid() == 0:
        options.append("opcache.preload_user=root")
    p = php_script(tmp_path, r'''
class LocalChild extends PreParent implements PreContract {
    use PreTrait;
    public function value(int $n): int {return $this->base+$this->plus($n);}
    public static function twice(int $n): int {return $n*2;}
}
function invoke(int $n): int {
    $o=new LocalChild;
    return $o->value($n)+LocalChild::twice($n);
}
for($i=0;$i<100;$i++) $r=invoke(10);
echo json_encode([$r,opcache_get_status(false)['jit']['on']]),"\n";
''', mode, options)
    assert p.returncode == 0, p.stderr
    assert p.stdout == "[37,true]\n"
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1253", "tracing"])
def test_debug_names_for_scoped_methods_and_scoped_closures(tmp_path, mode):
    p = php_script(tmp_path, r'''
class DebugScope {
    public function sum(int $n): int {
        $s=0;for($i=0;$i<$n;$i++) $s+=$i;return $s;
    }
    public function factory(): Closure {
        return function(int $n): int {$s=0;for($i=0;$i<$n;$i++) $s+=$i+1;return $s;};
    }
}
$o=new DebugScope;$f=$o->factory();
for($j=0;$j<100;$j++) $r=[$o->sum(10),$f(10)];
echo json_encode($r),"\n";
''', mode, ["opcache.jit_debug=3"])
    assert p.returncode == 0, p.stderr[-1000:]
    assert p.stdout == "[45,55]\n"
    assert "DebugScope::sum" in p.stderr
    assert "{closure:DebugScope::factory():8}" in p.stderr
