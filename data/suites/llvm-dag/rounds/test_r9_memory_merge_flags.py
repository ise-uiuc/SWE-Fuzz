"""Byte-exact copy/store combining with memory flags and integer-only merging."""
import ctypes

import pytest

from test_r1_scalar import compile_library
from test_r2_memory_chains import aligned_bytes


def module():
    defs,cases = [],[]
    for t,size in (("i8",1),("i16",2),("i32",4),("i64",8),("<4 x i32>",16),("<8 x i32>",32)):
        for count in (2,3,4,5):
            for layout in ("forward","reverse","gap","separate"):
                offsets = list(range(count))
                if layout=='reverse':
                    offsets.reverse()
                if layout=='gap':
                    offsets = [2*i for i in offsets]
                for flags in ("plain","load_nt","store_nt","mixed","dereferenceable"):
                    for nofloat in (False,True):
                        name = f"r9_mergeflags_{len(cases)}"
                        body = []
                        for i,off in enumerate(offsets):
                            base = '%other' if layout=='separate' and i%2 else '%p'
                            body.append(f"%lp{i} = getelementptr i8, ptr {base}, i64 {off*size}")
                            md = ', !nontemporal !0' if flags=='load_nt' else ''
                            body.append(f"%v{i} = load {t}, ptr %lp{i}, align {size}{md}")
                        for i in range(count):
                            body.append(f"%sp{i} = getelementptr i8, ptr %out, i64 {i*size}")
                            md = ', !nontemporal !0' if flags=='store_nt' or flags=='mixed' and i%2 else ''
                            body.append(f"store {t} %v{i}, ptr %sp{i}, align {size}{md}")
                        # Make streaming writes visible to the subsequent
                        # ordinary reads used for byte-for-byte verification.
                        body.append('call void asm sideeffect "sfence", "~{memory}"()')
                        attr = ' noimplicitfloat' if nofloat else ''
                        deref = ' dereferenceable(512)' if flags=='dereferenceable' else ''
                        defs.append(f"define void @{name}(ptr noalias{deref} %p,ptr noalias{deref} %other,ptr noalias %out){attr} {{\n"+'\n'.join(body)+'\nret void\n}')
                        cases.append((name,size,count,layout,offsets))
    return '\n'.join(defs)+'\n!0 = !{i32 1}\n!1 = !{i64 32}\n',cases


@pytest.mark.parametrize("options",[("-mcpu=x86-64",),("-mcpu=haswell",),
                                  ("-mcpu=x86-64","-mattr=-sse,-sse2,-mmx")])
def test_memory_merge_flags_and_scalar_fallback(run_cli,tmp_path,options):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,'-O2','-disable-cgp','-verify-machineinstrs',
                          '-combiner-tokenfactor-inline-limit=2',*options)
    for name,size,count,layout,offsets in cases:
        p = bytes((j*29+7)&255 for j in range(512))
        q = bytes((j*37+181)&255 for j in range(512))
        bp,pp = aligned_bytes(p)
        bq,qq = aligned_bytes(q)
        bo,out = aligned_bytes(bytes([0xcc])*512)
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ctypes.c_void_p]*3,None
        fn(pp,qq,out)
        expected = b''.join((q if layout=='separate' and i%2 else p)[off*size:(off+1)*size]
                            for i,off in enumerate(offsets))
        assert bytes(out) == expected+bytes([0xcc])*(512-size*count),name
        assert bytes(pp) == p,name
        assert bytes(qq) == q,name
