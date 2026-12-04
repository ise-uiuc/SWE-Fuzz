import ctypes
import math

import pytest

from test_r1_scalar import compile_library


def fp_vector_module(estimates=False):
    declarations,defs,cases=set(),[],[]
    def add(n,t,body,oracle):
        name=f"fv{len(cases)}"
        v=f"<{n} x {t}>"
        attr=' "reciprocal-estimates"="all"' if estimates else ' "reciprocal-estimates"="none"'
        defs.append(f"define void @{name}(ptr %p, ptr %q, ptr %out){attr} {{\n%a = load {v}, ptr %p, align 1\n%b = load {v}, ptr %q, align 1\n{body}\nstore {v} %r, ptr %out, align 1\nret void\n}}")
        cases.append((name,n,t,oracle))
    for t,n in (("float",4),("float",8),("float",16),("double",2),("double",4),("double",8)):
        v=f"<{n} x {t}>"
        bits=32 if t=="float" else 64
        suffix=f"v{n}f{bits}"
        def constant(k):return "<"+", ".join(f"{t} {k}" for _ in range(n))+">"
        for flags in ("", "fast "):
            for op,fn in [("fadd",lambda a,b:a+b),("fsub",lambda a,b:a-b),
                          ("fmul",lambda a,b:a*b),("fdiv",lambda a,b:a/b)]:
                add(n,t,f"%r = {op} {flags}{v} %a, %b",lambda a,b,fn=fn:[fn(x,y) for x,y in zip(a,b)])
                for k in (1.0,2.0,-1.0,-2.0):
                    add(n,t,f"%r = {op} {flags}{v} %a, {constant(k)}",lambda a,b,fn=fn,k=k:[fn(x,k) for x in a])
            for intrinsic,fn in (("fabs",abs),("sqrt",math.sqrt),("ceil",math.ceil),("floor",math.floor),("trunc",math.trunc)):
                declarations.add(f"declare {v} @llvm.{intrinsic}.{suffix}({v})")
                add(n,t,f"%r = call {flags}{v} @llvm.{intrinsic}.{suffix}({v} %a)",lambda a,b,fn=fn:[fn(x) for x in a])
            for intrinsic,fn in (("minnum",min),("maxnum",max),("minimum",min),("maximum",max),("copysign",math.copysign)):
                declarations.add(f"declare {v} @llvm.{intrinsic}.{suffix}({v}, {v})")
                add(n,t,f"%r = call {flags}{v} @llvm.{intrinsic}.{suffix}({v} %a, {v} %b)",lambda a,b,fn=fn:[fn(x,y) for x,y in zip(a,b)])
            declarations.add(f"declare {v} @llvm.fma.{suffix}({v}, {v}, {v})")
            for k in (0.0,1.0,-1.0,2.0):
                add(n,t,f"%r = call {flags}{v} @llvm.fma.{suffix}({v} %a, {v} {constant(k)}, {v} %b)",lambda a,b,k=k:[x*k+y for x,y in zip(a,b)])
            add(n,t,f"%x = fmul {flags}{v} %a, %b\n%r = fadd {flags}{v} %x, %a",lambda a,b:[x*y+x for x,y in zip(a,b)])
            add(n,t,f"%x = fdiv {flags}{v} %a, %b\n%y = fdiv {flags}{v} {constant(2.0)}, %b\n%z = fdiv {flags}{v} {constant(4.0)}, %b\n%s = fadd {flags}{v} %x, %y\n%r = fadd {flags}{v} %s, %z",lambda a,b:[(x+6)/y for x,y in zip(a,b)])
            add(n,t,f"%sqrt = call {flags}{v} @llvm.sqrt.{suffix}({v} %a)\n%r = fdiv {flags}{v} {constant(1.0)}, %sqrt",lambda a,b:[1/math.sqrt(x) for x in a])
            for pred in ("olt","ogt","oeq","une"):
                m=f"<{n} x i1>"
                add(n,t,f"%cmp = fcmp {flags}{pred} {v} %a, %b\n%r = select {m} %cmp, {v} %a, {v} %b",
                    lambda a,b,pred=pred:[x if {"olt":x<y,"ogt":x>y,"oeq":x==y,"une":x!=y}[pred] else y for x,y in zip(a,b)])
        iv=f"<{n} x i{bits}>"
        mask=(1<<(bits-1))-1
        masks="<"+", ".join(f"i{bits} {mask}" for _ in range(n))+">"
        add(n,t,f"%i = bitcast {v} %a to {iv}\n%x = and {iv} %i, {masks}\n%r = bitcast {iv} %x to {v}",lambda a,b:[abs(x) for x in a])
        for signed in (True,False):
            to="fptosi" if signed else "fptoui"
            fr="sitofp" if signed else "uitofp"
            add(n,t,f"%i = {to} {v} %a to <{n} x i32>\n%r = {fr} <{n} x i32> %i to {v}",lambda a,b:[float(int(x)) for x in a])
        other="double" if t=="float" else "float"
        ov=f"<{n} x {other}>"
        ext="fpext" if t=="float" else "fptrunc"
        back="fptrunc" if t=="float" else "fpext"
        add(n,t,f"%x = {ext} {v} %a to {ov}\n%r = {back} {ov} %x to {v}",lambda a,b:a)
        # A guarded sqrt should eliminate the redundant negative-input check.
        nan="0x7FF8000000000000"
        nans="<"+", ".join(f"{t} {nan}" for _ in range(n))+">"
        add(n,t,f"%cmp = fcmp olt {v} %a, zeroinitializer\n%s = call {v} @llvm.sqrt.{suffix}({v} %a)\n%r = select <{n} x i1> %cmp, {v} {nans}, {v} %s",lambda a,b:[math.sqrt(x) for x in a])
    declarations.add("declare <8 x float> @llvm.sqrt.v8f32(<8 x float>)")
    defs.append('define <8 x float> @estimate(<8 x float> %a) "reciprocal-estimates"="all:0" { %r = fdiv fast <8 x float> <float 1.0, float 1.0, float 1.0, float 1.0, float 1.0, float 1.0, float 1.0, float 1.0>, %a\nret <8 x float> %r }')
    return "\n".join(sorted(declarations)+defs),cases


def test_floating_vector_combines(run_cli,tmp_path):
    ir,cases=fp_vector_module()
    lib=compile_library(run_cli,tmp_path,ir,"-O2")
    for name,n,t,oracle in cases:
        ty=ctypes.c_float if t=="float" else ctypes.c_double
        array=ty*n
        a=[float(4**(j%3+1)) for j in range(n)]
        b=[float(2**(j%3+1)) for j in range(n)]
        aa,bb,out=array(*a),array(*b),array()
        fn=getattr(lib,name)
        fn.argtypes=[ctypes.c_void_p]*3
        fn.restype=None
        fn(aa,bb,out)
        assert list(out)==[ty(x).value for x in oracle(a,b)],name


@pytest.mark.parametrize("cpu,opcode",[("haswell","vrcpps"),("skylake-avx512","vrcpps")])
def test_vector_reciprocal_estimates_and_fma(run_cli,tmp_path,cpu,opcode):
    ir,_=fp_vector_module(estimates=True)
    src=tmp_path/"floating_vectors.ll"
    src.write_text(ir)
    r=run_cli("-mtriple=x86_64",f"-mcpu={cpu}","-O3",str(src),"-o","-",timeout=90)
    assert r.exit_code==0,r.stderr
    body=r.stdout.split("estimate:",1)[1].split(".Lfunc_end",1)[0]
    assert f"\t{opcode}\t" in body
    assert "\tretq" in body
