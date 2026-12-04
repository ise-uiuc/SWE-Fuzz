"""ABI extension assertions combined with call-result range assertions."""
import ctypes

import pytest

from test_r1_scalar import compile_library


def module():
    definitions, cases, metadata = [], [], []
    for bits in (8, 16):
        for attr in ("signext", "zeroext"):
            for rangebits in (1, 3, bits-1, bits):
                maximum = (1 << rangebits)-(2 if rangebits == bits else 1)
                callee = f"r6_range_callee_{bits}_{attr}_{rangebits}"
                definitions.append(f"define {attr} i{bits} @{callee}(i64 %arg) noinline {{\n%mask = and i64 %arg, {maximum}\n%r = trunc i64 %mask to i{bits}\nret i{bits} %r\n}}")
                tag = len(metadata)
                metadata.append(f"!{tag} = !{{i{bits} 0, i{bits} {maximum+1}}}")
                for uses in (1, 2):
                    for op in ("extend", "xor", "mask"):
                        name = f"r6_abi_range_{len(cases)}"
                        body = f"%v = call {attr} i{bits} @{callee}(i64 %arg), !range !{tag}\n"
                        if op == "xor":
                            body += f"%value = xor i{bits} %v, {maximum}\n"
                        elif op == "mask":
                            body += f"%value = and i{bits} %v, {maximum >> 1}\n"
                        else:
                            body += f"%value = add i{bits} %v, 0\n"
                        body += f"%ext = zext i{bits} %value to i64\n"
                        if uses == 2:
                            body += f"%extra = zext i{bits} %v to i64\n%r = add i64 %ext, %extra\n"
                        else:
                            body += "%r = add i64 %ext, 0\n"
                        definitions.append(f"define i64 @{name}(i64 %arg) {{\n{body}\nret i64 %r\n}}")
                        def oracle(a, maximum=maximum, uses=uses, op=op):
                            v = a & maximum
                            x = v ^ maximum if op == "xor" else v & (maximum >> 1) if op == "mask" else v
                            return x + (v if uses == 2 else 0)
                        cases.append((name, oracle))
    return "\n".join(definitions+metadata), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp"),
                                     ("-O3", "-disable-cgp", "-mcpu=haswell")])
def test_asserted_call_result_extensions(run_cli, tmp_path, options):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    for name, oracle in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_uint64]
        fn.restype = ctypes.c_uint64
        for a in (0, 1, 3, 7, 127, 128, 32767, 65535, 0xaaaaaaaaaaaaaaaa):
            assert fn(a) == oracle(a), (name, a)
