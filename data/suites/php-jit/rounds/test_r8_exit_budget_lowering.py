import json

import pytest

from test_r1_workloads import php_script


@pytest.mark.parametrize("fanout", [500, 504, 506, 507, 508, 509, 510, 511])
@pytest.mark.parametrize("warm_operands", [False, True])
@pytest.mark.parametrize("reference", ["", "a", "b", "arr", "o", "str",
                                      "known_class", "this", "untyped", "alias",
                                      "typed_property", "property_ref", "typed_property_ref", "array_element_ref"])
def test_opcode_lowering_when_a_switch_uses_nearly_all_side_exits(tmp_path, fanout, warm_operands, reference):
    # Each case has its own destination. After the switch, different lowering
    # helpers need guards, so small budget differences exercise their failures.
    cases = "".join(f"case {i}:$label={i+1};break;" for i in range(fanout))
    switch = f"switch($key) {{{cases}default:$label=-1;}}"
    operations = [
        ("return ++$a;", 4),
        ("return --$a;", 2),
        ("return $a+$b;", 8),
        ("return $a-$b;", -2),
        ("return $a*$b;", 15),
        ("$a+=$b;return $a;", 8),
        ("$a-=$b;return $a;", -2),
        ("return $a%$b;", 3),
        ("return $a<<$b;", 96),
        ("return $arr[$a];", 7),
        ("return $arr[$a]+1;", 8),
        ("return $arr[$a]??9;", 7),
        ("return isset($arr[$a]);", True),
        ("return empty($arr[$a]);", False),
        ("$arr[$a]=$b;return $arr[$a];", 5),
        ("$arr[$a]+=$b;return $arr[$a];", 12),
        ("return $o->p;", 7),
        ("$o->p=$a;return $o->p;", 3),
        ("$o->p+=$a;return $o->p;", 10),
        ("return ++$o->p;", 8),
        ("return $o->p??9;", 7),
        ("if($a<$b)return 11;return 12;", 11),
        ("if($a===$b)return 11;return 12;", 12),
        ("if(array_key_exists($a,$arr))return 11;return 12;", 11),
        ("return $o->call($a);", 10),
        ("return $f($a);", 4),
        ("if($a)return 11;return 12;", 11),
        ("return $a&&$b;", True),
        ("return !$a;", False),
        ("return isset($o->p);", True),
        ("return empty($o->p);", False),
        ("return $o instanceof Box;", True),
        ("return defined('UNIT');", True),
        ("if(defined('UNIT'))return 11;return 12;", 11),
        ("return UNIT;", 3),
        ("return Box::$s;", 4),
        ("return abs($a);", 3),
        ("return strlen($str);", 4),
        ("return $str.$str;", "abcdabcd"),
        ("foreach($arr as $v) {$a+=$v;}return $a;", 10),
        ("return is_int($a);", True),
        ("return isset($a);", True),
        ("return $a===3;", True),
        ("return $a<$b;", True),
        ("return (new Box)->p;", 7),
        ("$a=$b;return $a;", 5),
        ("return (float)$a;", 3.0),
        ("return (string)$a;", "3"),
        ("return (bool)$a;", True),
        ("return ~$a;", -4),
        ("return $a/$b;", 0.6),
        ("return $a|$b;", 7),
        ("return $a&$b;", 1),
        ("return $a^$b;", 6),
        ("return $a>>$b;", 0),
        ("$a*=$b;return $a;", 15),
        ("$a%=$b;return $a;", 3),
        ("$a<<=$b;return $a;", 96),
        ("$a|=$b;return $a;", 7),
        ("$a.=$str;return $a;", "3abcd"),
        ("return $str[$a];", "d"),
        ("return isset($str[$a]);", True),
        ("return empty($str[$a]);", False),
        ("$str[$a]='X';return $str;", "abcX"),
        ("return $arr['key']??9;", 9),
        ("$arr[]=$b;return $arr;", {"3": 7, "4": 5}),
        ("$arr[$a]*=$b;return $arr[$a];", 35),
        ("$arr[$a]%=$b;return $arr[$a];", 2),
        ("$arr[$a]<<=$b;return $arr[$a];", 224),
        ("$arr[$a]|=$b;return $arr[$a];", 7),
        ("return ++$arr[$a];", 8),
        ("$o->p*=$a;return $o->p;", 21),
        ("$o->p%=$a;return $o->p;", 1),
        ("$o->p<<=$a;return $o->p;", 56),
        ("$o->p|=$a;return $o->p;", 7),
        ("$o->p.=$str;return $o->p;", "7abcd"),
        ("return $a<=>$b;", -1),
        ("return $a??$b;", 3),
        ("return $a?:$b;", 3),
        ("return count($arr);", 1),
        ("return in_array($a,$arr,true);", False),
        ("return str_contains($str,'bc');", True),
        ("return str_starts_with($str,'ab');", True),
        ("return str_ends_with($str,'cd');", True),
        ("return strcmp($str,$str);", 0),
        ("return ord($str[0]);", 97),
        ("return chr($a+64);", "C"),
        ("if(isset($arr[$a]))return 11;return 12;", 11),
        ("if(isset($o->p))return 11;return 12;", 11),
        ("if(is_int($a))return 11;return 12;", 11),
        ("if($o instanceof Box)return 11;return 12;", 11),
    ]
    # Keep each process below the JIT buffer and root-trace budgets.
    for operations in (operations[:45], operations[45:]):
        property_type = "int|string " if reference in ("typed_property", "typed_property_ref") else ""
        code = ["class Box {public " + property_type + "$p=7;public static $s=4;public function call($a) {return $this->p+$a;}}",
                "function plus($a) {return $a+1;}", "define('UNIT',3);"]
        calls = ["$out=[];"]
        signature = ",".join(("" if reference == "untyped" else
                              "Box " if reference in ("known_class", "typed_property", "typed_property_ref") and n == "o" else t + " ")
                             + ("&" if n == reference else "") + "$" + n
                             for t, n in [("int", "key"), ("int", "a"), ("int", "b"),
                                          ("array", "arr"), ("object", "o"),
                                          ("callable", "f"), ("string", "str")])
        methods = []
        for j, (body, _) in enumerate(operations):
            prelude = "$pre=$a+$b;$n=count($arr);$len=strlen($str);if(!$o)return 0;" if warm_operands else ""
            if reference == "alias":
                prelude = "extract([]);" + prelude
            if reference == "this":
                methods.append(f"public function work{j}({signature}) {{"
                               + (prelude + switch + body).replace("$o", "$this") + "}")
                target = f"(new Worker)->work{j}"
            else:
                code.append(f"function work{j}({signature}) {{{prelude}{switch}{body}}}")
                target = f"work{j}"
            aliases = ""
            if reference in ("property_ref", "typed_property_ref"):
                aliases = "$prop=&$o->p;"
            elif reference == "array_element_ref":
                aliases = "$element=&$arr[3];"
            calls.append(f"for($i=0;$i<12;$i++) {{$a=3;$b=5;$arr=[3=>7];$o=new Box;$str='abcd';{aliases}"
                         f"$r={target}(0,$a,$b,$arr,$o,'plus',$str);}}$out[]=$r;")
        if methods:
            code.append("class Worker extends Box {" + "\n".join(methods) + "}")
        calls.append('echo json_encode($out),"\\n";')
        p = php_script(tmp_path, "\n".join(code + calls), "tracing",
                       ["opcache.jit_hot_func=1", "opcache.jit_hot_loop=0",
                        "opcache.jit_hot_return=0", "opcache.optimization_level=0"])
        assert p.returncode == 0, p.stderr
        assert json.loads(p.stdout) == [value for _, value in operations]
        assert p.stderr == ""
