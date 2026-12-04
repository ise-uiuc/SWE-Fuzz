"""Byte-exact store forwarding between unequal scalar/vector memory types."""
import ctypes

import pytest

from test_r1_scalar import compile_library, signed


def module():
    definitions, cases = [], []
    types = [(f"i{bits}",bits//8) for bits in (8,16,32,64,128,256)]
    types += [(f"<{n} x i{bits}>",n*bits//8) for n,bits in
              ((16,8),(8,16),(4,32),(2,64),(32,8),(16,16),(8,32),(4,64))]
    types += [("float",4),("double",8),("<4 x float>",16),("<2 x double>",16)]
    for st,ss in types:
        for ld,ls in types:
            for off in (0,1,ss-ls,ss):
                if off < 0:
                    continue
                for freeze in (False, True):
                    name = f"r5_forward_{len(cases)}"
                    body = f"%v = load volatile {st}, ptr %p, align 1\n"
                    value = "%v"
                    if freeze:
                        body += f"%frozen = freeze {st} %v\n"
                        value = "%frozen"
                    body += f"store {st} {value}, ptr %q, align 1\n%lp = getelementptr i8, ptr %q, i64 {off}\n%x = load {ld}, ptr %lp, align 1\nstore {ld} %x, ptr %out, align 1\nret void"
                    definitions.append(f"define void @{name}(ptr %p, ptr %q, ptr %out) {{\n{body}\n}}")
                    cases.append((name,ss,ls,off,None))
        # Truncating stores feeding extending loads can either be forwarded
        # with a mask/sign extension or retained as real loads.
        if st.startswith("i") and ss >= 4:
            for narrow in (8,16,24):
                for ext in ("zext","sext"):
                    for mem in ("truncating", "full"):
                        name = f"r5_forward_{len(cases)}"
                        body = f"%v = load volatile {st}, ptr %p, align 1\n"
                        if mem == "truncating":
                            body += f"%tr = trunc {st} %v to i{narrow}\nstore i{narrow} %tr, ptr %q, align 1\n"
                        else:
                            body += f"store {st} %v, ptr %q, align 1\n"
                        body += f"%x = load i{narrow}, ptr %q, align 1\n%r = {ext} i{narrow} %x to i64\nstore i64 %r, ptr %out, align 1\nret void"
                        definitions.append(f"define void @{name}(ptr %p, ptr %q, ptr %out) {{\n{body}\n}}")
                        cases.append((name,narrow//8 if mem == "truncating" else ss,8,0,(narrow,ext)))
    return "\n".join(definitions),cases


@pytest.mark.parametrize("options", [("-O2","-disable-cgp"), ("-O3","-disable-cgp","-mcpu=haswell","-combiner-global-alias-analysis")])
def test_scalar_vector_forwarding_and_memory_extents(run_cli,tmp_path,options):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,*options)
    array = ctypes.c_ubyte*128
    for name,ss,ls,off,extension in cases:
        fn = getattr(lib,name)
        fn.argtypes = [ctypes.c_void_p]*3
        fn.restype = None
        for seed in (0,173):
            p = bytes((j*29+seed+7)&255 for j in range(128))
            q = bytearray((j*43+seed+11)&255 for j in range(128))
            pp,qq,out = array(*p),array(*q),array(*([0xcc]*128))
            q[:ss] = p[:ss]
            if extension:
                narrow,ext = extension
                value = int.from_bytes(q[:narrow//8],"little")
                if ext == "sext":
                    value = signed(value,narrow)
                expected = (value&((1<<64)-1)).to_bytes(8,"little")
            else:
                expected = q[off:off+ls]
            fn(pp,qq,out)
            assert bytes(out) == bytes(expected)+bytes([0xcc])*(128-ls),(name,seed)
            assert bytes(qq) == q,(name,seed)
            assert bytes(pp) == p,name
