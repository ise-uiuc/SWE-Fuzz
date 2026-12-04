import json

import pytest

from test_r10_property_guards import run_php


@pytest.mark.parametrize("mode", ["function", "1202", "tracing", "0053", "0153", "1251", "1252"])
@pytest.mark.parametrize("interrupt", [False, True])
def test_observer_handlers_added_and_removed_after_jit_compilation(run_cli, tmp_path, mode, interrupt):
    code = r'''
function alpha($s) {return $s.'a';}
function beta($s) {return $s.'b';}
function invoke($f,$s) {return $f($s);}
function discard($f,$s) {$f($s);strrev($s);}
function direct($s) {return [alpha($s),beta($s),strrev($s)];}
$out=[];
foreach(['','alpha','beta','alpha,beta',''] as $names) {
    $previous=ini_set('zend_test.observer.observe_function_names',$names);
    foreach(['alpha','beta','strrev'] as $fn) {
        for($i=0;$i<60;$i++) {$r=invoke($fn,'abc');discard($fn,'abc');$d=direct('abc');}
        $out[]=[$previous,$r,$d];
    }
}
echo json_encode($out),"\n";
'''
    result = run_php(run_cli, tmp_path, code, mode,
                     ["zend_test.observer.enabled=1", "zend_test.observer.show_output=0",
                      "zend_test.observer.set_vm_interrupt_on_begin=" + str(int(interrupt)),
                      "opcache.optimization_level=0"])
    assert result.exit_code == 0, result.stderr
    expected = [[previous, value, ["abca", "abcb", "cba"]]
                for previous in ["", "", "alpha", "beta", "alpha,beta"]
                for value in ["abca", "abcb", "cba"]]
    assert json.loads(result.stdout) == expected
    assert result.stderr == ""


@pytest.mark.parametrize("mode", ["function", "1202", "tracing", "0053", "0153", "1251", "1252"])
@pytest.mark.parametrize("dynamic", [False, True])
def test_internal_execution_override_with_discarded_refcounted_return(run_cli, tmp_path, mode, dynamic):
    body = "$f='strrev';$f($s);" if dynamic else "strrev($s);"
    code = f'function work($s){{{body}return $s;}}\nfor($i=0;$i<60;$i++)$r=work("abc");echo $r,"\\n";'
    result = run_php(run_cli, tmp_path, code, mode,
                     ["zend_test.observer.execute_internal=1", "zend_test.observer.show_output=0",
                      "opcache.optimization_level=0"])
    assert result.exit_code == 0, result.stderr
    assert result.stdout == ("<!-- internal enter strrev() -->\n<!-- internal leave strrev() -->\n" * 60 + "abc\n")
    assert result.stderr == ""
