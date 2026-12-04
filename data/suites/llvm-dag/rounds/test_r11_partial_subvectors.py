"""Extract/reinsert paths with different source and destination vector sizes."""
import ctypes

import pytest

from test_r1_scalar import compile_library


def module():
    defs,decls,cases = [],set(),[]
    for bits,n,k in ((8,32,16),(16,16,8),(32,8,4),(64,4,2)):
        source = f'<{n} x i{bits}>'
        sub = f'<{k} x i{bits}>'
        ext = f'llvm.vector.extract.v{k}i{bits}.v{n}i{bits}'
        decls.add(f'declare {sub} @{ext}({source},i64 immarg)')
        for m in (n//2,n,2*n):
            for scalable in (False,):
                dest = f'<vscale x {m} x i{bits}>' if scalable else f'<{m} x i{bits}>'
                ds = f'nxv{m}i{bits}' if scalable else f'v{m}i{bits}'
                output = f'<{m} x i{bits}>'
                ins = f'llvm.vector.insert.{ds}.v{k}i{bits}'
                take = f'llvm.vector.extract.v{m}i{bits}.{ds}'
                decls.add(f'declare {dest} @{ins}({dest},{sub},i64 immarg)')
                decls.add(f'declare {output} @{take}({dest},i64 immarg)')
                for base in ('undef','poison'):
                    for frozen in (False,True):
                        name = f'r11_partial_{len(cases)}'
                        body = [f'%a = load {source}, ptr %p, align 1']
                        a = '%a'
                        if frozen:
                            body.append(f'%f = freeze {source} %a')
                            a = '%f'
                        body += [f'%e = call {sub} @{ext}({source} {a},i64 0)',f'%i = call {dest} @{ins}({dest} {base},{sub} %e,i64 0)',
                                 f'%o = call {output} @{take}({dest} %i,i64 0)',f'%r = freeze {output} %o',f'store {output} %r,ptr %out,align 1']
                        defs.append(f'define void @{name}(ptr %p,ptr %out) {{\n'+'\n'.join(body)+'\nret void\n}')
                        cases.append((name,bits*k//8,bits*m//8))
    return '\n'.join(sorted(decls)+defs),cases


@pytest.mark.parametrize('sorting',['false','true'])
def test_partial_extract_insert_size_relationships(run_cli,tmp_path,sorting):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-mcpu=haswell','-combiner-topological-sorting='+sorting)
    buf = ctypes.c_ubyte*128
    for name,defined,size in cases:
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*2,None
        for seed in (0,173):
            data = bytes((j*37+seed)&255 for j in range(128))
            out = buf(*([0xcd]*128))
            fn(buf(*data),out)
            # Freeze preserves the inserted lanes; the remaining lanes are
            # arbitrary, but a vector store cannot touch bytes beyond its size.
            assert bytes(out)[:defined] == data[:defined],name
            assert bytes(out)[size:] == bytes([0xcd])*(128-size),name


@pytest.mark.parametrize('n,k',[(8,4),(16,8)])
@pytest.mark.parametrize('sorting',['false','true'])
def test_scalable_partial_extract_diagnostic(run_cli,tmp_path,n,k,sorting):
    # X86's subvector cost query converts a scalable TypeSize to a fixed size.
    # A wider extraction keeps the insert alive until that query is reached.
    ir = f"""
declare <{k} x i32> @llvm.vector.extract.v{k}i32.v{n}i32(<{n} x i32>,i64 immarg)
declare <vscale x {n} x i32> @llvm.vector.insert.nxv{n}i32.v{k}i32(<vscale x {n} x i32>,<{k} x i32>,i64 immarg)
declare <{n} x i32> @llvm.vector.extract.v{n}i32.nxv{n}i32(<vscale x {n} x i32>,i64 immarg)
define void @scalable_partial(ptr %p,ptr %out) {{
%a = load <{n} x i32>,ptr %p,align 1
%e = call <{k} x i32> @llvm.vector.extract.v{k}i32.v{n}i32(<{n} x i32> %a,i64 0)
%i = call <vscale x {n} x i32> @llvm.vector.insert.nxv{n}i32.v{k}i32(<vscale x {n} x i32> undef,<{k} x i32> %e,i64 0)
%o = call <{n} x i32> @llvm.vector.extract.v{n}i32.nxv{n}i32(<vscale x {n} x i32> %i,i64 0)
%r = freeze <{n} x i32> %o
store <{n} x i32> %r,ptr %out,align 1
ret void
}}
"""
    source = tmp_path/'scalable.ll'
    source.write_text(ir)
    result = run_cli('-mtriple=x86_64','-mcpu=haswell','-O2','-disable-cgp',
                     '-fast-isel=false','-combiner-topological-sorting='+sorting,
                     str(source),'-o',str(tmp_path/'out.s'),cwd=tmp_path)
    assert result.exit_code == -6,result.stderr
    assert 'LLVM ERROR: Cannot implicitly convert a scalable size to a fixed-width size in `TypeSize::operator ScalarTy()`' in result.stderr
