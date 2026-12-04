import json

import pytest


def run_php(run_cli, tmp_path, code, mode="tracing", options=()):
    script = tmp_path / "case.php"
    script.write_text("<?php\n" + code)
    args = ["-n"]
    for setting in ["opcache.enable_cli=1", "opcache.file_update_protection=0",
                    "opcache.jit_buffer_size=32M", "opcache.jit=" + mode,
                    "opcache.jit_hot_func=1", "opcache.jit_hot_loop=1",
                    "opcache.jit_hot_return=1", "opcache.jit_hot_side_exit=1",
                    "display_errors=stderr", "log_errors=0", *options]:
        args += ["-d", setting]
    return run_cli(*args, str(script), cwd=tmp_path)


@pytest.mark.parametrize("mode", ["function", "1105", "1203", "1204", "tracing", "0053", "0153"])
@pytest.mark.parametrize("opt", ["0", "0x7FFEBFFF"])
def test_untyped_property_compounds_and_missing_receivers(run_cli, tmp_path, mode, opt):
    code = r'''
class Box {public $p=12;}
function add($o,$n) {$o->p+=$n;return $o->p;}
function multiply($o,$n) {$o->p*=$n;return $o->p;}
function missing($n) {$o->p+=$n;}
function indirect($a,$n) {$a['box']->p+=$n;return $a['box']->p;}
function referenced(&$o,$n) {$o->p+=$n;return $o->p;}
$warnings=[];set_error_handler(function($n,$m)use(&$warnings){
    $warnings[$m]=($warnings[$m]??0)+1;return true;
});
$out=[];
foreach(['add','multiply','referenced'] as $f) {
    foreach([new Box,3,null,false,'text',[]] as $o) {
        for($i=0;$i<50;$i++) {
            if(is_object($o))$o->p=12;
            try {$r=$f($o,2);}catch(Throwable $e){$r=[get_class($e),$e->getMessage()];}
        }
        $out[]=$r;
    }
}
foreach([new Box,3] as $o) {
    for($i=0;$i<50;$i++) {
        if(is_object($o))$o->p=12;
        try {$r=indirect(['box'=>&$o],2);}catch(Throwable $e){$r=[get_class($e),$e->getMessage()];}
    }
    $out[]=$r;
}
for($i=0;$i<50;$i++)try{missing(2);}catch(Throwable $e){$r=[get_class($e),$e->getMessage()];}
$out[]=$r;
echo json_encode([$out,$warnings]),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode, ["opcache.optimization_level=" + opt])
    assert result.exit_code == 0, result.stderr
    errors = [["Error", f'Attempt to assign property "p" on {kind}']
              for kind in ["int", "null", "false", "string", "array"]]
    assert json.loads(result.stdout) == [
        [14, *errors, 24, *errors, 14, *errors, 14, errors[0], errors[1]],
        {"Undefined variable $o": 50},
    ]
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["tracing", "0053", "0153", "1251", "1252", "0051", "0052", "function", "1203"])
def test_final_hooked_this_and_uninitialized_property_side_exits(run_cli, tmp_path, mode):
    code = r'''
final class Plain {
    public int $p=7;
    public function read(){return $this->p;}
    public function fallback(){return $this->p??23;}
}
final class Hooked {
    public int $back=7;
    public int $p {get {return $this->back+2;}}
    public function read(){return $this->p;}
    public function fallback(){return $this->p??23;}
}
function outside($o){return $o->p??23;}
$out=[];
foreach([new Plain,new Hooked] as $o) {
    for($i=0;$i<80;$i++)$r=[$o->read(),$o->fallback(),outside($o)];$out[]=$r;
}
$o=new Plain;
for($i=0;$i<80;$i++)$r=outside($o);$out[]=$r;
unset($o->p);
for($i=0;$i<80;$i++)$r=[$o->fallback(),outside($o)];$out[]=$r;
$o->p=11;
for($i=0;$i<80;$i++)$r=[$o->read(),$o->fallback(),outside($o)];$out[]=$r;
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode)
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [[7, 7, 7], [9, 9, 9], 7, [23, 23], [11, 11, 11]]
    assert result.stderr == ""
