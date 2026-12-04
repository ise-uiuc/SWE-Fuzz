"""Call-result range assertions around non-native integer truncations."""
import ctypes

import pytest

from test_r1_scalar import compile_library, signed


def module():
    defs,md,cases = [],[],[]
    for bits in (1,3,7,9,17,24,31,33,48,63):
        for attr in ('signext','zeroext'):
            callee = f'r11_odd_source_{bits}_{attr}'
            defs.append(f'define {attr} i{bits} @{callee}(i64 %a) noinline {{\n%r = trunc i64 %a to i{bits}\nret i{bits} %r\n}}')
            for rb in sorted({1,max(1,bits-2),bits}):
                mask = (1 << rb)-(2 if rb==bits else 1)
                hi = mask+1
                tag = len(md)
                md.append(f'!{tag} = !{{i{bits} 0, i{bits} {hi}}}')
                for extension in ('zext','sext'):
                    for keep in (False,True):
                        name = f'r11_odd_assert_{len(cases)}'
                        body = [f'%v = call {attr} i{bits} @{callee}(i64 %a), !range !{tag}',f'%wide = {extension} i{bits} %v to i64']
                        if keep:
                            body += [f'%k = and i{bits} %v, {mask>>1}',f'%more = zext i{bits} %k to i64','%r = xor i64 %wide, %more']
                        else:body.append('%r = add i64 %wide, 0')
                        defs.append(f'define i64 @{name}(i64 %a) {{\n'+'\n'.join(body)+'\nret i64 %r\n}')
                        cases.append((name,bits,mask,extension,keep))
    return '\n'.join(defs+md),cases


@pytest.mark.parametrize('options',[
    ('-mcpu=x86-64','-combiner-topological-sorting=true'),
    ('-mcpu=haswell','-combiner-topological-sorting=false'),
])
def test_non_native_abi_result_assertions(run_cli,tmp_path,options):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp',*options)
    for name,bits,mask,extension,keep in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_uint64],ctypes.c_uint64
        for x in sorted({0,min(1,mask),mask,mask//3}):
            value = signed(x,bits) if extension=='sext' else x
            if keep:value ^= x&(mask>>1)
            assert fn(x) == value&((1 << 64)-1),(name,x)
