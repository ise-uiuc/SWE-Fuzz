import json
import shutil
import subprocess

import pytest


def php_script(tmp_path, code, mode="tracing", options=(), args=()):
    script = tmp_path / "work.php"
    script.write_text("<?php\n" + code)
    cmd = [shutil.which("php"), "-n"]
    settings = ["opcache.enable_cli=1", "opcache.file_update_protection=0",
                "opcache.jit_buffer_size=32M", "opcache.jit=" + mode,
                "opcache.jit_hot_func=2", "opcache.jit_hot_loop=2",
                "opcache.jit_hot_return=2", "opcache.jit_hot_side_exit=2",
                "display_errors=stderr", "log_errors=0"]
    for setting in settings + list(options):
        cmd += ["-d", setting]
    return subprocess.run(cmd + [str(script)] + list(args), cwd=tmp_path,
                          capture_output=True, text=True, timeout=30)


MODES = ["function", "tracing", "1201", "1202", "1203", "1204", "1215",
         "1225", "1235", "1005", "1105", "0205", "1054", "1154",
         "1251", "1252", "0054", "0154"]

ARITHMETIC = r'''
function calc($x, $y) {
    $a = $x + $y; $b = $x - $y; $c = $x * $y;
    $d = $x / $y; $e = $x % $y; $f = $x ** 2;
    $g = ($x << 2) | ($y >> 1); $h = ($x & $y) ^ $x;
    $x += 3; $x -= 1; $x *= 2; $x /= 2;
    $x %= 17; $x <<= 1; $x >>= 1; $x |= 1; $x &= 31; $x ^= 2;
    $z = -$y; ++$z; $z++; --$z; $z--;
    return [$a,$b,$c,$d,$e,$f,$g,$h,$x,$z,
            $a == $b,$a != $b,$a < $b,$a <= $b,$a > $b,$a >= $b,
            $a === $b,$a !== $b,$a <=> $b, !$x, (bool)$x];
}
function floats(float $x, float $y): array {
    return [$x+$y,$x-$y,$x*$y,$x/$y, abs(-$x),sqrt($x*$x),
            $x==$y,$x<$y,$x<=$y,$x>$y,$x>=$y];
}
function branch($x) {
    if ($x === null) return 7;
    if (!$x) return 8;
    return $x > 5 ? 9 : 10;
}
for ($i=0; $i<120; $i++) {
    $a=calc(11,3); $b=floats(2.5,1.25);
    foreach ([null,0,2,8,"8",false] as $v) $c[]=branch($v);
    $c=array_slice($c,-6);
}
echo json_encode([$a,$b,$c]),"\n";
'''


@pytest.mark.parametrize("mode", MODES)
def test_arithmetic_and_comparisons(tmp_path, mode):
    p = php_script(tmp_path, ARITHMETIC, mode)
    assert p.returncode == 0, p.stderr
    expected = [[14,8,33,11/3,2,121,45,8,15,-3,
                 False,True,False,False,True,True,False,True,1,False,True],
                [3.75,1.25,3.125,2,2.5,2.5,False,False,False,True,True],
                [7,8,10,9,9,8]]
    assert json.loads(p.stdout) == expected
    assert p.stderr == ""


ARRAYS = r'''
function arrays($key, $value) {
    $a=[1,2,3]; $b=$a; $a[0] += $value; $a[]=$value;
    $a[$key]=$value; $a[$key]++; --$a[$key];
    $exists=isset($a[$key]); $missing=empty($a["missing"]);
    $fallback=$a["missing"] ?? 99;
    $a["nil"] ??= 17;
    $ref=&$a[1]; $ref=8;
    $s=0; foreach($a as $k=>$v) $s += $v;
    foreach($a as &$v) $v+=1; unset($v);
    unset($a[$key]);
    $union=$b + [1=>100,3=>4];
    return [$s,array_values($a),$b,$exists,$missing,$fallback,$union,count($a)];
}
function strings(string $s, int $i) {
    $old=$s[$i]; $s[$i]="Z"; $s.="!";
    $t=$old . ":" . $s; $t .= "?";
    return [$t,strlen($s),isset($s[$i]),empty($s[99]),ord($old),chr(65),
            strpos($s,"Z"),substr($s,1,2)];
}
function references(&$a, &$b) { $a+=2; $b=$a*3; return $a; }
function globals_and_static($n) {
    global $g; static $total=0; $g += $n; $total += $n; return $total;
}
$g=0;
for($i=0;$i<100;$i++) {
    $a=arrays("key",4); $b=strings("abcd",1);
    $x=1; $y=0; $r=references($x,$y); $t=globals_and_static(2);
}
echo json_encode([$a,$b,[$x,$y,$r,$g,$t]]),"\n";
'''


@pytest.mark.parametrize("mode", ["function", "tracing", "1215", "1235", "1201"])
def test_array_string_reference_operations(tmp_path, mode):
    p = php_script(tmp_path, ARRAYS, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [[41,[6,9,4,5,18],[1,2,3],True,True,99,[1,2,3,4],5],
                                  ["b:aZcd!?",5,True,True,98,"A",1,"Zc"],
                                  [3,9,3,200,200]]
    assert p.stderr == ""


OBJECTS = r'''
interface Value { public function value(int $n): int; }
class A implements Value {
    public int $x=1; public ?int $nil=null; public static int $s=0;
    public function value(int $n): int { return $this->x+$n; }
    public function change($n) {
        $this->x=$n; $this->x+=2; ++$this->x; $this->x--;
        self::$s=$n; self::$s+=3; self::$s++; --self::$s;
        $this->nil ??= 5;
        return [$this->x,self::$s,isset($this->x),empty($this->nil),$this->nil];
    }
    public static function twice($n) { return $n*2; }
}
class B extends A { public function value(int $n): int { return $this->x-$n; } }
class C extends A { public function value(int $n): int { return $this->x*$n; } }
class Magic {
    private array $data=[];
    public function __get($k) { return $this->data[$k] ?? 10; }
    public function __set($k,$v) { $this->data[$k]=$v; }
    public function __isset($k) { return isset($this->data[$k]); }
    public function __call($name,$args) { return $args[0]+4; }
}
function dispatch(Value $o,$n) { return $o->value($n); }
function invoke($f,$n) { return $f($n); }
function defaults(int $a=3, string $b="xy", ?A $c=null): array { return [$a,$b,$c===null]; }
function variadic($n,...$args) { return $n+array_sum($args); }
function recurse(int $n): int { return $n ? recurse($n-1)+$n : 0; }
$objects=[new A,new B,new C]; $f=fn($n)=>$n+7;
$sum=0;
for($i=0;$i<120;$i++) {
    $o=$objects[intdiv($i,40)]; $sum+=dispatch($o,3);
    $a=$o->change(4); $r=invoke($f,5); $d=defaults();
    $v=variadic(...[1,2,3]); $z=recurse(8);
    $m=new Magic; $m->p=7; $magic=[$m->p,isset($m->p),$m->unknown(2)];
    $method=[$o,"value"]; $last=$method(2);
    $static=A::twice(9); $name="twice"; $dynamic=A::$name(4);
}
echo json_encode([$sum,$a,$r,$d,$v,$z,$magic,$last,$static,$dynamic,
                  $o instanceof A,$o instanceof Value]),"\n";
'''


@pytest.mark.parametrize("mode", ["function", "tracing", "1215", "1225", "1235", "1201"])
def test_objects_polymorphism_calls_and_recursion(tmp_path, mode):
    p=php_script(tmp_path, OBJECTS, mode)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [1175,[6,7,True,False,5],12,[3,"xy",True],6,36,
                                  [7,True,6],12,18,8,True,True]
    assert p.stderr == ""
