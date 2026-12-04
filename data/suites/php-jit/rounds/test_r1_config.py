import json

import pytest

from test_r1_workloads import php_script, ARITHMETIC, OBJECTS


@pytest.mark.parametrize("mode,enabled,on,kind,level", [
    ("disable",False,False,0,0), ("",True,False,0,0),
    ("0",True,False,0,0), ("off",True,False,0,0),
    ("no",True,False,0,0), ("false",True,False,0,0),
    ("1",True,True,5,4), ("on",True,True,5,4),
    ("yes",True,True,5,4), ("true",True,True,5,4),
    ("TrAcInG",True,True,5,4), ("FuNcTiOn",True,True,0,5),
    ("0005",True,True,0,5), ("0113",True,True,1,3),
    ("1234",True,True,3,4), ("1253",True,True,5,3),
])
def test_jit_configuration_status(tmp_path, mode, enabled, on, kind, level):
    p=php_script(tmp_path, '''$s=opcache_get_status(false)["jit"];
        echo json_encode([$s["enabled"],$s["on"],$s["kind"],$s["opt_level"]]),"\\n";''', mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [enabled,on,kind,level]
    assert p.stderr == ""


@pytest.mark.parametrize("mode", ["bad", "tracingx", "-1", "1200", "1206", "1245",
                                  "1265", "1305", "2205", "11205", "1205x"])
def test_invalid_jit_modes(tmp_path, mode):
    p=php_script(tmp_path, 'echo "still running\\n";', mode)
    assert p.returncode == 0
    assert p.stdout == "still running\n"
    assert p.stderr == ('Warning: Invalid "opcache.jit" setting. Should be "disable", '
                        '"on", "off", "tracing", "function" or 4-digit number in Unknown on line 0\n')


def test_runtime_jit_and_debug_changes(tmp_path):
    p=php_script(tmp_path, '''
        $a=ini_set("opcache.jit","function");
        $s=opcache_get_status(false)["jit"];
        $b=ini_set("opcache.jit_debug","2");
        $c=ini_set("opcache.jit_debug","16");
        $d=ini_set("opcache.jit","off");
        echo json_encode([$a,$s["kind"],$s["opt_level"],$b,$c,$d,
                          opcache_get_status(false)["jit"]["on"]]),"\\n";
    ''')
    assert p.returncode == 0
    assert json.loads(p.stdout) == ["tracing",0,5,"0",False,"function",False]
    assert p.stderr == (f"Warning: Some opcache.jit_debug bits cannot be changed after startup in {tmp_path / 'work.php'} on line 6\n")


def test_disabled_jit_cannot_be_enabled_at_runtime(tmp_path):
    p=php_script(tmp_path, '''
        $r=ini_set("opcache.jit","tracing");
        echo json_encode([$r,opcache_get_status(false)["jit"]["enabled"]]),"\\n";
    ''', "disable")
    assert p.returncode == 0
    assert json.loads(p.stdout) == [False,False]
    assert p.stderr == (f"Warning: Cannot change opcache.jit setting at run-time (JIT is disabled) in {tmp_path / 'work.php'} on line 3\n")


@pytest.mark.parametrize("option", ["opcache.jit_max_root_traces=1",
    "opcache.jit_max_side_traces=0", "opcache.jit_max_exit_counters=1",
    "opcache.jit_max_trace_length=4", "opcache.jit_max_loop_unrolls=0",
    "opcache.jit_max_recursive_calls=0", "opcache.jit_max_recursive_returns=0",
    "opcache.jit_max_polymorphic_calls=0", "opcache.jit_hot_func=0",
    "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0",
    "opcache.jit_buffer_size=4K"])
def test_tracing_limits_keep_php_semantics(tmp_path, option):
    p=php_script(tmp_path, OBJECTS, options=[option,
        "opcache.jit_blacklist_root_trace=2", "opcache.jit_blacklist_side_trace=2",
        "opcache.jit_debug=258048"])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [1175,[6,7,True,False,5],12,[3,"xy",True],6,36,
                                  [7,True,6],12,18,8,True,True]


@pytest.mark.parametrize("mode", ["function","tracing"])
def test_jit_debug_dumps(tmp_path, mode):
    p=php_script(tmp_path, ARITHMETIC, mode, options=["opcache.jit_debug=4294966799"])
    assert p.returncode == 0, p.stderr[-2000:]
    assert json.loads(p.stdout)[0] == [14,8,33,11/3,2,121,45,8,15,-3,
        False,True,False,False,True,True,False,True,1,False,True]
    assert "JIT memory usage: " in p.stderr
    assert "calc" in p.stderr
    if mode == "tracing":
        assert "---- TRACE 1 start" in p.stderr
        assert "compiled" in p.stderr


def test_jit_bisect_limit(tmp_path):
    p=php_script(tmp_path, ARITHMETIC, "function", ["opcache.jit_bisect_limit=1"])
    assert p.returncode == 0
    assert json.loads(p.stdout)[2] == [7,8,10,9,9,8]
    assert "and after due to jit_bisect_limit\n" in p.stderr
