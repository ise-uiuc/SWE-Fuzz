import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("mode,options", [
    ("function", []), ("tracing", []), ("1054", []), ("0054", []),
    ("tracing", ["opcache.jit_hot_func=1", "opcache.jit_hot_loop=0", "opcache.jit_hot_return=0"]),
    ("tracing", ["opcache.jit_hot_side_exit=0"]),
    ("tracing", ["opcache.jit_debug=4190214"]),
])
def test_float_temporaries_survive_side_exit_in_deep_subtractions(tmp_path, mode, options):
    count = 80
    expr="($flag ? 0.5 : 1.5)"
    for i in reversed(range(count)):
        expr=f"(($a[{i}]+{i+1}.0)-({expr}))"
    code=f'''function work(array $a,$flag) {{return {expr};}}
    $a=[];for($i=0;$i<{count};$i++) $a[]=$i+0.5;
    $out=[];foreach([true,false,true,false] as $f) {{
        for($i=0;$i<60;$i++) $r=work($a,$f);$out[]=$r;
    }}echo json_encode($out),"\\n";'''
    p=php_script(tmp_path,code,mode,options)
    assert p.returncode == 0,p.stderr[-1000:]
    expected=[]
    for flag in [True,False,True,False]:
        value=.5 if flag else 1.5
        for i in reversed(range(count)):
            value=(2*i+1.5)-value
        expected.append(value)
    assert json.loads(p.stdout) == expected
    if "opcache.jit_debug=4190214" not in options:
        assert p.stderr == ""


@pytest.mark.parametrize("options", [[], ["opcache.jit_hot_side_exit=0"],
    ["opcache.jit_debug=4190214"], ["opcache.jit_hot_func=0", "opcache.jit_hot_return=0"]])
def test_polymorphic_method_exit_with_many_live_float_and_integer_temporaries(tmp_path, options):
    count=64
    code=["class A {public function value() {return 1;}}",
          "class B {public function value() {return 2;}}",
          "class C {public function value() {return 3;}}"]
    expr="$o->value()"
    for i in reversed(range(count)):
        expr=f"(($a[{i}]+{i+1})-({expr}))"
    code.append(f"function work(array $a,$o) {{return {expr};}}")
    code.append("$out=[];foreach([range(0,63),array_map(fn($x)=>$x+0.5,range(0,63))] as $a) {"
                "foreach([new A,new B,new C,new A] as $o) {"
                "for($i=0;$i<80;$i++) $r=work($a,$o);$out[]=$r;}}"
                'echo json_encode($out),"\\n";')
    p=php_script(tmp_path,"\n".join(code),"tracing",options)
    assert p.returncode == 0,p.stderr[-1000:]
    assert json.loads(p.stdout) == [-63,-62,-61,-63]*2
    if "opcache.jit_debug=4190214" not in options:
        assert p.stderr == ""
