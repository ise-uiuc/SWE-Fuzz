import pytest

from test_r10_property_guards import run_php


@pytest.mark.parametrize("mode", ["function", "tracing", "0053", "0153", "1202", "1251", "1252"])
@pytest.mark.parametrize("dynamic", [False, True])
def test_internal_execution_hook_runs_on_jitted_and_dynamic_calls(run_cli, tmp_path, mode, dynamic):
    body = "$f='strrev';return $f($s);" if dynamic else "return strrev($s);"
    code = f'function work($s){{{body}}}\nfor($i=0;$i<60;$i++)$r=work("abc");echo $r,"\\n";'
    result = run_php(run_cli, tmp_path, code, mode,
                     ["zend_test.observer.execute_internal=1", "zend_test.observer.show_output=0",
                      "opcache.optimization_level=0"])
    assert result.exit_code == 0, result.stderr
    assert result.stdout == ("<!-- internal enter strrev() -->\n<!-- internal leave strrev() -->\n" * 60 + "cba\n")
    assert result.stderr == ""
