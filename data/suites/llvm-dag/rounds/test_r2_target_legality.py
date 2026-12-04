"""AVX-512 legality and split-vector fallback, checked in emitted assembly."""
import re
import pytest
from test_r2_logic_trees import logic_module
from test_r2_reductions import reduction_module
from test_r2_memory_vectors import memory_vector_module
from test_r2_vector_casts import vector_cast_module
from test_r2_vector_builds import builds_module


@pytest.mark.parametrize('builder',[logic_module,reduction_module,memory_vector_module,vector_cast_module,builds_module],ids=['logic','reductions','memory','casts','builds'])
@pytest.mark.parametrize('cpu,attrs,adds',[
    ('skylake-avx512','+avx512vl,+avx512bw,+avx512dq',1),
    ('skylake-avx512','-avx512vl,-avx512bw,-avx512dq',1),
    ('haswell','-avx2,-fma',4),
])
def test_combines_for_wide_and_split_legal_types(run_cli,tmp_path,builder,cpu,attrs,adds):
    ir,_=builder()
    ir+='''
define void @wide_add(ptr %p, ptr %q, ptr %out) {
 %a = load <16 x i32>, ptr %p, align 1
 %b = load <16 x i32>, ptr %q, align 1
 %c = add <16 x i32> %a, %b
 store <16 x i32> %c, ptr %out, align 1
 ret void
}
'''
    src=tmp_path/'legality.ll'; asm=tmp_path/'legality.s'
    src.write_text(ir)
    result=run_cli('-mtriple=x86_64-unknown-linux-gnu','-O2',f'-mcpu={cpu}',f'-mattr={attrs}',
                   '-disable-cgp','-disable-expand-reductions',str(src),'-o',str(asm),timeout=180)
    assert result.exit_code==0,result.stderr
    text=asm.read_text()
    # All definitions have external linkage and must produce an assembler
    # function symbol, a function type, and a returning machine-code body.
    names=re.findall(r'^define .*?@([A-Za-z0-9_]+)\(',ir,re.M)
    for name in names:
        assert f'\t.type\t{name},@function' in text,name
        body=text.split(name+':',1)[1].split('.Lfunc_end',1)[0]
        assert '\tretq' in body,name
    body=text.split('wide_add:',1)[1].split('.Lfunc_end',1)[0]
    assert body.count('\tvpaddd\t')==adds,body
