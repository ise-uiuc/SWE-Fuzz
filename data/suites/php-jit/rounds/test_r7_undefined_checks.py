import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode,opt", [(m, o) for m in ["function", "tracing", "1253", "0053"]
                                     for o in ["0", "0x7FFEBFFF"]])
def test_type_checks_of_definitely_and_conditionally_undefined_locals(tmp_path, mode, opt):
    checks = ["is_null", "is_bool", "is_int", "is_float", "is_string", "is_array", "is_object"]
    declarations = []
    calls = ["$warnings=[];set_error_handler(function($n,$m) use (&$warnings) {"
             "$warnings[$m]=($warnings[$m]??0)+1;return true;});$out=[];"]
    expected = []
    for j, check in enumerate(checks):
        for conditional in [False, True]:
            name = f"check_{j}_{int(conditional)}"
            init = "if($set) $x=$value;" if conditional else "unset($x);"
            declarations.append(f"function {name}($set,$value) {{{init}"
                f"$a={check}($x);if({check}($x)) $b=1;else $b=2;"
                f"if(!{check}($x)) $c=3;else $c=4;"
                f"$d={check}($x)&&$set;$e={check}($x)||$set;return [$a,$b,$c,$d,$e];}}")
            calls.append(f"for($i=0;$i<60;$i++) $r={name}(false,3);$out[]=$r;")
            truth = check == "is_null"
            expected.append([truth, 1 if truth else 2, 4 if truth else 3, False, truth])
            if conditional:
                calls.append(f"for($i=0;$i<60;$i++) $r={name}(true,3);$out[]=$r;")
                truth = check == "is_int"
                expected.append([truth, 1 if truth else 2, 4 if truth else 3, truth, True])
    calls.append('echo json_encode([$out,$warnings]),"\\n";')
    p = php_script(tmp_path, "\n".join(declarations + calls), mode,
                   ["opcache.optimization_level=" + opt])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [expected, {"Undefined variable $x": 7 * 2 * 60 * 5}]
    assert p.stderr == ""
