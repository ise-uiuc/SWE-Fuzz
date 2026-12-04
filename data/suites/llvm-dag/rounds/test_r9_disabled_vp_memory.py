"""Disabled VP loads, gathers, scatters, and strided memory operations."""
import ctypes

import pytest

from test_r1_scalar import compile_library


def module():
    defs,decls,cases = [],set(),[]
    for bits,n in ((8,16),(16,8),(32,4),(64,2)):
        t,bt,pt = f'<{n} x i{bits}>',f'<{n} x i1>',f'<{n} x ptr>'
        for kind in ('load','gather','strided'):
            for disabled in ('mask','evl'):
                for stride in ('unit','double','variable') if kind=='strided' else ('unit',):
                    name = f'r9_disabledvp_{len(cases)}'
                    mask = 'zeroinitializer' if disabled=='mask' else '<'+', '.join('i1 true' for _ in range(n))+'>'
                    evl = n if disabled=='mask' else 0
                    body = []
                    if kind=='strided':
                        ld = f'llvm.experimental.vp.strided.load.v{n}i{bits}.p0.i64'
                        st = f'llvm.experimental.vp.strided.store.v{n}i{bits}.p0.i64'
                        decls.add(f'declare {t} @{ld}(ptr,i64,{bt},i32)')
                        decls.add(f'declare void @{st}({t},ptr,i64,{bt},i32)')
                        s = '%stride' if stride=='variable' else str(bits//8*(2 if stride=='double' else 1))
                        args = f'ptr %p,i64 {s},{bt} {mask},i32 {evl}'
                    elif kind=='gather':
                        ld = f'llvm.vp.gather.v{n}i{bits}.v{n}p0'
                        st = f'llvm.vp.scatter.v{n}i{bits}.v{n}p0'
                        decls.add(f'declare {t} @{ld}({pt},{bt},i32)')
                        decls.add(f'declare void @{st}({t},{pt},{bt},i32)')
                        body += [f'%pv = insertelement {pt} poison, ptr %p, i32 0',f'%ps = shufflevector {pt} %pv, {pt} poison, <{n} x i32> zeroinitializer']
                        args = f'{pt} %ps,{bt} {mask},i32 {evl}'
                    else:
                        ld,st = f'llvm.vp.load.v{n}i{bits}.p0',f'llvm.vp.store.v{n}i{bits}.p0'
                        decls.add(f'declare {t} @{ld}(ptr,{bt},i32)')
                        decls.add(f'declare void @{st}({t},ptr,{bt},i32)')
                        args = f'ptr %p,{bt} {mask},i32 {evl}'
                    body += [f'%v = call {t} @{ld}({args})',f'%f = freeze {t} %v',f'call void @{st}({t} %f,{args})',
                             f'store {t} %f, ptr %out, align 1','ret i32 73']
                    defs.append(f'define i32 @{name}(ptr %p,i64 %stride,ptr %out) {{\n'+'\n'.join(body)+'\n}')
                    cases.append((name,n*bits//8))
    return '\n'.join(sorted(decls)+defs),cases


@pytest.mark.parametrize('cpu',['x86-64','haswell'])
def test_disabled_predicated_memory_has_no_accesses(run_cli,tmp_path,cpu):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-start-before=codegenprepare','-mcpu='+cpu,
                          '-expandvp-override-evl-transform=Legal','-expandvp-override-mask-transform=Legal')
    for name,size in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p,ctypes.c_int64,ctypes.c_void_p],ctypes.c_int32
        # Neither null nor a valid pointer may be accessed when no lane is active.
        out = (ctypes.c_ubyte*128)(*([0xcc]*128))
        assert fn(None,37,out) == 73,name
        # The frozen inactive values may have any bit pattern. Only the
        # bytes beyond the specified ordinary store have prescribed values.
        assert bytes(out)[size:] == bytes([0xcc])*(128-size),name
        data = (ctypes.c_uint8*128)(*range(128))
        assert fn(data,-7,out) == 73,name
        assert bytes(data) == bytes(range(128)),name
