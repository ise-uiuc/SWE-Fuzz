import json

import pytest

from test_r1_workloads import php_script, ARITHMETIC, ARRAYS, OBJECTS


@pytest.mark.parametrize("mode", ["1202","1203","1204","1003","1103","0003",
    "0103","1212","1223","1232","1233","1252","1253","0053","0153"])
def test_ir_levels_and_register_allocation_across_workloads(tmp_path,mode):
    # Namespace each workload so the independent functions can coexist.
    code="\n".join(f"namespace W{i} {{\n{src}\n}}" for i,src in enumerate([ARITHMETIC,ARRAYS,OBJECTS]))
    p=php_script(tmp_path,code,mode)
    assert p.returncode==0,p.stderr
    lines=p.stdout.splitlines()
    assert len(lines)==3
    assert json.loads(lines[0])==[[14,8,33,11/3,2,121,45,8,15,-3,
        False,True,False,False,True,True,False,True,1,False,True],
        [3.75,1.25,3.125,2,2.5,2.5,False,False,False,True,True],[7,8,10,9,9,8]]
    assert json.loads(lines[1])==[[41,[6,9,4,5,18],[1,2,3],True,True,99,[1,2,3,4],5],
        ["b:aZcd!?",5,True,True,98,"A",1,"Zc"],[3,9,3,200,200]]
    assert json.loads(lines[2])==[1175,[6,7,True,False,5],12,[3,"xy",True],6,36,
        [7,True,6],12,18,8,True,True]
    assert p.stderr==""


@pytest.mark.parametrize("mode", ["function","tracing"])
def test_jit_debug_gdb_registration(tmp_path,mode):
    p=php_script(tmp_path,ARITHMETIC,mode,options=["opcache.jit_debug=256"])
    assert p.returncode==0,p.stderr
    assert json.loads(p.stdout)[0]==[14,8,33,11/3,2,121,45,8,15,-3,
        False,True,False,False,True,True,False,True,1,False,True]
    assert p.stderr==""


@pytest.mark.parametrize("mode", ["function","tracing","1215","1235"])
def test_many_arguments_defaults_references_and_named_sends(tmp_path,mode):
    params=",".join(f"&$a{i}" for i in range(36))
    arguments=",".join(f"$v[{i}]" for i in range(36))
    names=",".join(f"a{i}:$v[{i}]" for i in reversed(range(36)))
    body="\n".join(f"$a{i} += {i};" for i in range(36))
    code=f'''function many({params}) {{{body} return $a0+$a35;}}
        function values($a,$b,$c) {{return [$a,$b,$c];}}
        function &r(&$a) {{return $a;}}
        for($i=0;$i<80;$i++) {{
            $v=array_fill(0,36,1);$a=many({arguments});
            $v=array_fill(0,36,1);$b=many({names});
            $x=3;$c=values(r($x),$x+2,7);
        }}
        echo json_encode([$a,$b,$v,$c]),"\\n";
    '''
    p=php_script(tmp_path,code,mode)
    assert p.returncode==0,p.stderr
    assert json.loads(p.stdout)==[37,37,list(range(1,37)),[3,5,7]]
    assert p.stderr==""


@pytest.mark.parametrize("mode", ["function","tracing","1235"])
def test_deep_and_wide_call_graphs(tmp_path,mode):
    code=[]
    for i in range(32):
        code.append(f"function f{i}($x) {{return $x+{i};}}")
    for i in range(20):
        expr=f"deep{i+1}($x)+1" if i<19 else "$x"
        code.append(f"function deep{i}($x) {{return {expr};}}")
    code.append("function wide($x) {")
    for i in range(32):
        code.append(f"$x=f{i}($x);")
    code.append("return $x;}")
    code.append('for($i=0;$i<100;$i++) {$a=wide(1);$b=deep0(1);} echo json_encode([$a,$b]),"\\n";')
    p=php_script(tmp_path,"\n".join(code),mode,options=["opcache.jit_debug=196608"])
    assert p.returncode==0,p.stderr
    assert p.stdout=="[497,20]\n"
