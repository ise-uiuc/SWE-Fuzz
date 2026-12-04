import ctypes

import pytest

from test_r1_scalar import compile_library


def masked_module():
    declarations,defs,cases=set(),[],[]
    for n in (4,8,16):
        v=f"<{n} x i32>"
        m=f"<{n} x i1>"
        pv=f"<{n} x ptr>"
        suffix=f"v{n}i32"
        for maskname in ("none","all","low","alternating","dynamic"):
            maskvals=[maskname=="all" or maskname=="low" and j<n//2 or maskname=="alternating" and j%2==0 for j in range(n)]
            literal="<"+", ".join(f"i1 {str(x).lower()}" for x in maskvals)+">"
            mask="%mask" if maskname=="dynamic" else literal
            prefix=f"%a = load {v}, ptr %p, align 1\n%b = load {v}, ptr %base, align 1\n%mask = icmp sgt {v} %a, zeroinitializer\n"
            idx="<"+", ".join(f"i64 {j*3}" for j in range(n))+">"
            ptrs=f"%p0 = insertelement {pv} poison, ptr %p, i32 0\n%ps = shufflevector {pv} %p0, {pv} poison, <{n} x i32> zeroinitializer\n%ptrs = getelementptr i32, {pv} %ps, <{n} x i64> {idx}\n"
            for kind in ("load","store","gather","scatter","expandload","compressstore","vpadd","vpload","vpstore"):
                name=f"masked{len(cases)}"
                if kind=="load":
                    decl=f"declare {v} @llvm.masked.load.{suffix}.p0(ptr, {m}, {v})"
                    body=f"%r = call {v} @llvm.masked.load.{suffix}.p0(ptr %p, {m} {mask}, {v} %b)\nstore {v} %r, ptr %out, align 1"
                elif kind=="store":
                    decl=f"declare void @llvm.masked.store.{suffix}.p0({v}, ptr, {m})"
                    body=f"call void @llvm.masked.store.{suffix}.p0({v} %a, ptr %out, {m} {mask})"
                elif kind=="gather":
                    decl=f"declare {v} @llvm.masked.gather.{suffix}.v{n}p0({pv}, {m}, {v})"
                    body=ptrs+f"%r = call {v} @llvm.masked.gather.{suffix}.v{n}p0({pv} %ptrs, {m} {mask}, {v} %b)\nstore {v} %r, ptr %out, align 1"
                elif kind=="scatter":
                    decl=f"declare void @llvm.masked.scatter.{suffix}.v{n}p0({v}, {pv}, {m})"
                    body=ptrs.replace("ptr %p,", "ptr %out,")+f"call void @llvm.masked.scatter.{suffix}.v{n}p0({v} %a, {pv} %ptrs, {m} {mask})"
                elif kind=="expandload":
                    decl=f"declare {v} @llvm.masked.expandload.{suffix}.p0(ptr, {m}, {v})"
                    body=f"%r = call {v} @llvm.masked.expandload.{suffix}.p0(ptr %p, {m} {mask}, {v} %b)\nstore {v} %r, ptr %out, align 1"
                elif kind=="compressstore":
                    decl=f"declare void @llvm.masked.compressstore.{suffix}.p0({v}, ptr, {m})"
                    body=f"call void @llvm.masked.compressstore.{suffix}.p0({v} %a, ptr %out, {m} {mask})"
                elif kind=="vpadd":
                    decl=f"declare {v} @llvm.vp.add.{suffix}({v}, {v}, {m}, i32)"
                    body=f"%sum = call {v} @llvm.vp.add.{suffix}({v} %a, {v} %b, {m} {mask}, i32 {n})\n%r = select {m} {mask}, {v} %sum, {v} %b\nstore {v} %r, ptr %out, align 1"
                elif kind=="vpload":
                    decl=f"declare {v} @llvm.vp.load.{suffix}.p0(ptr, {m}, i32)"
                    body=f"%ld = call {v} @llvm.vp.load.{suffix}.p0(ptr %p, {m} {mask}, i32 {n})\n%r = select {m} {mask}, {v} %ld, {v} %b\nstore {v} %r, ptr %out, align 1"
                else:
                    decl=f"declare void @llvm.vp.store.{suffix}.p0({v}, ptr, {m}, i32)"
                    body=f"call void @llvm.vp.store.{suffix}.p0({v} %a, ptr %out, {m} {mask}, i32 {n})"
                declarations.add(decl)
                defs.append(f"define void @{name}(ptr %p, ptr %base, ptr %out) {{\n{prefix}{body}\nret void\n}}")
                cases.append((name,n,maskname,maskvals,kind))
    # A variable masked load with an explicit zero passthrough must use x86 masking.
    declarations.add("declare <8 x i32> @llvm.masked.load.v8i32.p0(ptr, <8 x i1>, <8 x i32>)")
    defs.append("""define <8 x i32> @hardware_mask(ptr %p, <8 x i32> %c) {
%mask = icmp slt <8 x i32> %c, zeroinitializer
%r = call <8 x i32> @llvm.masked.load.v8i32.p0(ptr %p, <8 x i1> %mask, <8 x i32> zeroinitializer)
ret <8 x i32> %r
}""")
    return "\n".join(sorted(declarations)+defs),cases


def test_masked_memory_and_predicated_vectors(run_cli,tmp_path):
    ir,cases=masked_module()
    lib=compile_library(run_cli,tmp_path,ir,"-O2")
    for name,n,maskname,maskvals,kind in cases:
        values=[(j+1)*11*(-1 if j%3==0 else 1) for j in range(64)]
        base=[100+j for j in range(64)]
        initial=[1000+j for j in range(64)]
        active=[values[j]>0 for j in range(n)] if maskname=="dynamic" else maskvals
        expected=initial[:]
        if kind in ("load","vpload","gather","expandload","vpadd"):
            k=0
            for j in range(n):
                val=values[j*3] if kind=="gather" else values[k] if kind=="expandload" else values[j]
                if kind=="vpadd":val+=base[j]
                expected[j]=val if active[j] else base[j]
                if active[j]:k+=1
        elif kind=="compressstore":
            packed=[values[j] for j in range(n) if active[j]]
            expected[:len(packed)]=packed
        else:
            for j in range(n):
                if active[j]:expected[j*3 if kind=="scatter" else j]=values[j]
        array=ctypes.c_int32*64
        a,b,out=array(*values),array(*base),array(*initial)
        fn=getattr(lib,name)
        fn.argtypes=[ctypes.c_void_p]*3
        fn.restype=None
        fn(a,b,out)
        assert list(out)==expected,name


@pytest.mark.parametrize("cpu,opcode",[("haswell","vpmaskmovd"),("skylake-avx512","vmovdqu32")])
def test_masked_hardware_lowering(run_cli,tmp_path,cpu,opcode):
    ir,_=masked_module()
    src=tmp_path/"masked.ll"
    src.write_text(ir)
    r=run_cli("-mtriple=x86_64",f"-mcpu={cpu}","-O2",str(src),"-o","-",timeout=90)
    assert r.exit_code==0,r.stderr
    body=r.stdout.split("hardware_mask:",1)[1].split(".Lfunc_end",1)[0]
    assert f"\t{opcode}\t" in body
    assert "\tretq" in body
