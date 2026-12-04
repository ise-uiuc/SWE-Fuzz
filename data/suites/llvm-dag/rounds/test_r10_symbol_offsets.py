"""Static symbol-address arithmetic, checked by a linked executable."""
import subprocess

import pytest


@pytest.mark.parametrize("model,relocation", [("small", "static"), ("large", "static"), ("small", "pic")])
def test_static_global_offset_subtraction(run_cli, tmp_path, model, relocation):
    defs, checks, decls = [], [], []
    offsets = ((37, 5), (5, 37), (-11, 13), (0, 0), (511, -512))
    globals_ir = "@local = internal global [2048 x i8] zeroinitializer\n@public = dso_local global [2048 x i8] zeroinitializer\n@other = dso_local global [2048 x i8] zeroinitializer\n"
    for global_name in ("local", "public"):
        for a, b in offsets:
            name = f"r10_symbol_{len(checks)}"
            defs.append(f"""define i64 @{name}(i64 %x) {{
%pa = getelementptr i8, ptr @{global_name}, i64 {a}
%pb = getelementptr i8, ptr @{global_name}, i64 {b}
%ia = ptrtoint ptr %pa to i64
%ib = ptrtoint ptr %pb to i64
%delta = sub i64 %ia, %ib
%r = add i64 %delta, %x
ret i64 %r
}}""")
            decls.append(f"extern long {name}(long);")
            checks.append(f"if ({name}(19) != {a-b+19}L) return {len(checks)+1};")
    decls += ["extern char public[2048], other[2048];"]
    for a, b in offsets:
        name = f"r10_symbol_{len(checks)}"
        defs.append(f"""define i64 @{name}(i64 %x) {{
%pa = getelementptr i8, ptr @public, i64 {a}
%pb = getelementptr i8, ptr @other, i64 {b}
%ia = ptrtoint ptr %pa to i64
%ib = ptrtoint ptr %pb to i64
%delta = sub i64 %ia, %ib
%r = sub i64 %delta, %x
ret i64 %r
}}""")
        decls.append(f"extern unsigned long {name}(long);")
        checks.append(f"if ({name}(19) != (unsigned long)public - (unsigned long)other + ({a-b}L) - 19UL) return {len(checks)+1};")
    name = f"r10_symbol_{len(checks)}"
    defs.append(f"""define i64 @{name}(i64 %x) {{
%pa = getelementptr i8, ptr @public, i64 37
%ia = ptrtoint ptr %pa to i64
%r = sub i64 %ia, %x
ret i64 %r
}}""")
    decls.append(f"extern unsigned long {name}(long);")
    checks.append(f"if ({name}(19) != (unsigned long)public + 18UL) return {len(checks)+1};")
    source, obj = tmp_path / "offsets.ll", tmp_path / "offsets.o"
    source.write_text(globals_ir + "\n".join(defs))
    result = run_cli("-mtriple=x86_64-unknown-linux-gnu", "-relocation-model=" + relocation,
                     "-code-model=" + model, "-O2", "-disable-cgp", "-fast-isel=false",
                     "-verify-machineinstrs", "-filetype=obj", str(source), "-o", str(obj))
    assert result.exit_code == 0, result.stderr
    assert obj.read_bytes()[:5] == b"\x7fELF\x02"
    driver, exe = tmp_path / "driver.c", tmp_path / "offsets"
    driver.write_text("#include <stdio.h>\n" + "\n".join(decls) + "\nint main(void) {\n" +
                      "\n".join(checks) + '\nputs("offset arithmetic: 16 passed"); return 0;\n}\n')
    link = subprocess.run(["cc", "-no-pie", str(driver), str(obj), "-o", str(exe)],
                          capture_output=True, text=True, timeout=30)
    assert link.returncode == 0, link.stderr
    execution = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
    assert (execution.returncode, execution.stdout, execution.stderr) == (0, "offset arithmetic: 16 passed\n", "")
