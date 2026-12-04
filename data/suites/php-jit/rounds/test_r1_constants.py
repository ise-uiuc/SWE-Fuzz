import json

import pytest

from test_r1_workloads import php_script


CONSTANTS = r'''
function value_checks() {return [defined("LATE_VALUE"),defined("NOT_PRESENT")];}
function smart_checks() {
    $n=0;
    if(defined("LATE_VALUE")) $n+=1;
    if(!defined("LATE_VALUE")) $n+=2;
    if(defined("NOT_PRESENT")) $n+=4;
    if(!defined("NOT_PRESENT")) $n+=8;
    return $n;
}
function defaults(int $n=LATE_VALUE): int {return $n+1;}
function missing_default($x=NOT_PRESENT) {return $x;}
$before=[];
for($i=0;$i<80;$i++) {
    $before=[value_checks(),smart_checks(),defaults(3)];
}
$name="LATE_VALUE";define($name,7);
for($i=0;$i<80;$i++) {
    $after=[value_checks(),smart_checks(),defaults()];
}
try {missing_default();} catch(Error $e) {$error=[get_class($e),$e->getMessage()];}
echo json_encode([$before,$after,$error]),"\n";
'''


@pytest.mark.parametrize("mode", ["function","tracing","1215","1235","1202","0054"])
def test_defined_opcode_cache_invalidation_and_constant_ast_defaults(tmp_path,mode):
    p=php_script(tmp_path,CONSTANTS,mode)
    assert p.returncode==0,p.stderr
    assert json.loads(p.stdout)==[[[False,False],10,4],[[True,False],9,8],
                                 ["Error",'Undefined constant "NOT_PRESENT"']]
    assert p.stderr==""
