import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode", ["function", "tracing", "1215", "1235", "1105", "0053", "1253"])
def test_mutable_inherited_property_information_across_cached_scripts(tmp_path, mode):
    (tmp_path / "base.php").write_text('''<?php
function register_parent() {
    class ExternalParent {
        public $p=3;
        protected $q=4;
        public static $s=5;
        protected static $t=6;
    }
}
register_parent();
''')
    code = r'''
require __DIR__.'/base.php';
function register_local() {
    class Local extends ExternalParent {
        private static $hidden=7;
        public function work() {
            $this->p+=2;++$this->p;$this->p--;
            $this->q+=3;
            self::$s=8;self::$t=9;
            return [$this->p,$this->q,self::$s,self::$t,self::$hidden];
        }
    }
}
register_local();
function outside(Local $o) {
    $o->p=10;$o->p+=2;$old=$o->p++;
    return [$old,$o->p,Local::$s];
}
function nonstatic() {return Local::$p;}
function protected_static() {return Local::$t;}
function private_static() {return Local::$hidden;}
for($i=0;$i<80;$i++) {$o=new Local;$a=$o->work();$b=outside($o);}
$errors=[];
foreach(['nonstatic','protected_static','private_static'] as $f) {
    for($i=0;$i<40;$i++) {
        try {$f();}catch(Error $e) {$r=$e->getMessage();}
    }
    $errors[]=$r;
}
echo json_encode([$a,$b,$errors]),"\n";
'''
    p = php_script(tmp_path, code, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[5,7,8,9,7],[12,13,8],
        ['Access to undeclared static property Local::$p',
         'Cannot access protected property Local::$t',
         'Cannot access private property Local::$hidden']]
    assert p.stderr == ""
