"""APX CCMP changes the target's preference for select normalization."""
import re

from test_r6_select_subtract import module


def test_ccmp_select_normalization(run_cli, tmp_path):
    ir, cases = module()
    ir += "\ndefine i32 @r6_ccmp_probe(i32 %a, i32 %b, i32 %c) {\n%p = icmp slt i32 %a, %b\n%q = icmp sgt i32 %b, %c\n%both = and i1 %p, %q\n%r = select i1 %both, i32 %a, i32 %c\nret i32 %r\n}\n"
    src = tmp_path / "ccmp.ll"
    dst = tmp_path / "ccmp.s"
    src.write_text(ir)
    result = run_cli("-mtriple=x86_64-unknown-linux-gnu", "-O2", "-disable-cgp",
                     "-mcpu=x86-64", "-mattr=+ccmp,+egpr", str(src), "-o", str(dst), timeout=90)
    assert result.exit_code == 0, result.stderr
    asm = dst.read_text()
    for name, *_ in cases:
        assert f"\t.type\t{name},@function" in asm
        assert "\tretq" in asm.split(name + ":", 1)[1].split(".Lfunc_end", 1)[0]
    body = asm.split("r6_ccmp_probe:", 1)[1].split(".Lfunc_end", 1)[0]
    assert len(re.findall(r"\tccmp[a-z]*\t", body)) == 1, body
    assert len(re.findall(r"\tcmov[a-z]*\t", body)) == 1, body
