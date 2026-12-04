"""FP environment save/restore loads and stores, including failed combine guards."""
import re

import pytest


def environment_module():
    declarations = "declare i256 @llvm.get.fpenv.i256()\ndeclare void @llvm.set.fpenv.i256(i256)\n"
    definitions = []
    bodies = {
        "save": "%env = call i256 @llvm.get.fpenv.i256()\nstore i256 %env, ptr %p, align 1",
        "restore": "%env = load i256, ptr %p, align 1\ncall void @llvm.set.fpenv.i256(i256 %env)",
        "save_twice": "%env = call i256 @llvm.get.fpenv.i256()\nstore i256 %env, ptr %p, align 1\nstore i256 %env, ptr %q, align 1",
        "save_volatile": "%env = call i256 @llvm.get.fpenv.i256()\nstore volatile i256 %env, ptr %p, align 1",
        "restore_volatile": "%env = load volatile i256, ptr %p, align 1\ncall void @llvm.set.fpenv.i256(i256 %env)",
        "restore_used": "%env = load i256, ptr %p, align 1\ncall void @llvm.set.fpenv.i256(i256 %env)\nstore i256 %env, ptr %q, align 1",
        "restore_modified": "%env = load i256, ptr %p, align 1\n%x = xor i256 %env, 1\ncall void @llvm.set.fpenv.i256(i256 %x)",
        "save_partial": "%env = call i256 @llvm.get.fpenv.i256()\n%x = trunc i256 %env to i64\nstore i64 %x, ptr %p, align 1",
        "save_interrupted": "%env = call i256 @llvm.get.fpenv.i256()\nstore volatile i8 37, ptr %q, align 1\nstore i256 %env, ptr %p, align 1",
        "restore_interrupted": "%env = load i256, ptr %p, align 1\nstore volatile i8 37, ptr %q, align 1\ncall void @llvm.set.fpenv.i256(i256 %env)",
        "save_restore": "%env = call i256 @llvm.get.fpenv.i256()\ncall void @llvm.set.fpenv.i256(i256 %env)",
    }
    for name, body in bodies.items():
        definitions.append(f"define i32 @{name}(ptr %p, ptr %q) strictfp {{\n{body}\nret i32 42\n}}")
    return declarations+"\n".join(definitions), bodies


@pytest.mark.parametrize("options,x87", [(('-O2', '-disable-cgp'), True),
                                         (('-O3', '-disable-cgp', '-mcpu=haswell'), True),
                                         (('-O2', '-disable-cgp', '-mattr=-x87'), False)])
def test_fp_environment_memory_combines(run_cli, tmp_path, options, x87):
    ir, names = environment_module()
    src = tmp_path/'environment.ll'
    src.write_text(ir)
    result = run_cli('-mtriple=x86_64-unknown-linux-gnu', '-fast-isel=false', *options, str(src), '-o', '-', timeout=90)
    assert result.exit_code == 0, result.stderr
    for name in names:
        body = result.stdout.split(name+':', 1)[1].split('.Lfunc_end', 1)[0]
        assert '\tretq' in body, name
        assert re.search(r'\bmovl\s+\$42, %eax', body), (name, body)
        saves = 1 if name.startswith('save') else 0
        restores = 1 if name.startswith('restore') or name == 'save_restore' else 0
        assert len(re.findall(r'\bv?stmxcsr\b', body)) == saves*int(x87), (name, body)
        assert len(re.findall(r'\bv?ldmxcsr\b', body)) == restores*int(x87), (name, body)
        assert len(re.findall(r'\bfnstenv\b', body)) == saves*int(x87), (name, body)
        assert len(re.findall(r'\bfldenv\b', body)) == (saves+restores)*int(x87), (name, body)
        assert len(re.findall(r'\bfegetenv\b', body)) == saves*int(not x87), (name, body)
        assert len(re.findall(r'\bfesetenv\b', body)) == restores*int(not x87), (name, body)
