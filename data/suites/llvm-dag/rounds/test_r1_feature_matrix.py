"""Vary legality independently of CPU tuning, using already verified IR cases."""
import pytest

from test_r1_vectors import vector_module
from test_r1_masked import masked_module
from test_r1_vector_structure import structural_module
from test_r1_native_narrow import native_narrow_module
from test_r1_fp_vectors import fp_vector_module
from test_r1_algebra import algebra_module


@pytest.mark.parametrize("cpu,attrs,opcode,adds",[
    ("btver2", "-avx2,-fma", "vpaddd", 2),
    ("haswell", "-avx2,-fma", "vpaddd", 2),
    ("haswell", "+avx2,-sse4.1", "paddd", 2),
    ("skylake-avx512", "-avx512vl,-avx512bw,-avx512dq", "vpaddd", 1),
    ("skylake-avx512", "-avx512vl,+avx512bw", "vpaddd", 1),
    ("sapphirerapids", "+avx512fp16,+avx512bf16", "vpaddd", 1),
])
def test_vector_combines_across_feature_legality(run_cli,tmp_path,cpu,attrs,opcode,adds):
    chunks=[builder()[0] for builder in (vector_module,masked_module,structural_module,
                                        native_narrow_module,fp_vector_module,algebra_module)]
    # Multiple independent modules share intrinsic declarations. IR permits one
    # declaration per name, so retain each declaration once when joining them.
    declarations=set()
    body=[]
    for chunk in chunks:
        for line in chunk.splitlines():
            if line.startswith("declare "):declarations.add(line)
            else:body.append(line)
    ir="\n".join(sorted(declarations)+body)
    ir+='\ndefine void @legal_add(ptr %p, ptr %q, ptr %out) { %a = load <8 x i32>, ptr %p, align 1\n%b = load <8 x i32>, ptr %q, align 1\n%r = add <8 x i32> %a, %b\nstore <8 x i32> %r, ptr %out, align 1\nret void }\n'
    src=tmp_path/"features.ll"
    asm=tmp_path/"features.s"
    src.write_text(ir)
    r=run_cli("-mtriple=x86_64",f"-mcpu={cpu}",f"-mattr={attrs}","-O2",
              str(src),"-o",str(asm),timeout=90)
    assert r.exit_code==0,r.stderr
    text=asm.read_text()
    function=text.split("legal_add:",1)[1].split(".Lfunc_end",1)[0]
    assert function.count(f"\t{opcode}\t")==adds,function
    assert "\tretq" in function
