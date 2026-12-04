import ctypes
import math

import pytest

from test_r1_scalar import compile_library


def floating_module():
    definitions,cases,declarations = [],[],set()
    def add(t, body, oracle, fast=False):
        name=f"fp{len(cases)}"
        definitions.append(f"define {t} @{name}({t} %a, {t} %b, {t} %c) {{\n{body}\nret {t} %r\n}}")
        cases.append((name,t,oracle,fast))
    for t,suffix in (("float","f32"),("double","f64")):
        for flags in ("", "nsz nnan ", "fast "):
            for op,fn in [("fadd",lambda a,b:a+b),("fsub",lambda a,b:a-b),
                          ("fmul",lambda a,b:a*b),("fdiv",lambda a,b:a/b),
                          ("frem",math.fmod)]:
                add(t,f"%r = {op} {flags}{t} %a, %b",lambda a,b,c,fn=fn:fn(a,b),bool(flags))
                for k in (1.0,2.0,-1.0,-2.0,4.0):
                    add(t,f"%r = {op} {flags}{t} %a, {k}",lambda a,b,c,fn=fn,k=k:fn(a,k),bool(flags))
            f=flags
            patterns=[
                (f"%x = fneg {t} %b\n%r = fadd {f}{t} %a, %x",lambda a,b,c:a-b),
                (f"%x = fneg {t} %a\n%r = fsub {f}{t} %x, %b",lambda a,b,c:-a-b),
                (f"%x = fmul {f}{t} %b, -2.0\n%r = fadd {f}{t} %a, %x",lambda a,b,c:a-2*b),
                (f"%x = fadd {f}{t} %a, 2.0\n%r = fadd {f}{t} %x, 4.0",lambda a,b,c:a+6),
                (f"%x = fmul {f}{t} %a, 2.0\n%r = fadd {f}{t} %x, %a",lambda a,b,c:a*3),
                (f"%x = fmul {f}{t} %a, %b\n%r = fadd {f}{t} %x, %c",lambda a,b,c:a*b+c),
                (f"%x = fmul {f}{t} %a, %b\n%r = fsub {f}{t} %c, %x",lambda a,b,c:c-a*b),
                (f"%x = fneg {t} %a\n%y = fneg {t} %b\n%r = fmul {f}{t} %x, %y",lambda a,b,c:a*b),
                (f"%x = fdiv {f}{t} %a, %b\n%y = fdiv {f}{t} %c, %b\n%r = fadd {f}{t} %x, %y",lambda a,b,c:(a+c)/b),
                (f"%x = fneg {t} %a\n%r = fadd {f}{t} %x, %a",lambda a,b,c:0.0),
                (f"%x = fmul {f}{t} %a, 2.0\n%y = fmul {f}{t} %a, 4.0\n%r = fadd {f}{t} %x, %y",lambda a,b,c:6*a),
            ]
            for body,fn in patterns:add(t,body,fn,bool(flags))
            for intrinsic,fn in [("fabs",abs),("sqrt",lambda a:math.sqrt(abs(a))),
                                 ("ceil",math.ceil),("floor",math.floor),("trunc",math.trunc),
                                 ("round",lambda a:math.copysign(math.floor(abs(a)+0.5),a)),
                                 ("nearbyint",round),("rint",round)]:
                declarations.add(f"declare {t} @llvm.{intrinsic}.{suffix}({t})")
                body=""
                operand="%a"
                if intrinsic=="sqrt":
                    declarations.add(f"declare {t} @llvm.fabs.{suffix}({t})")
                    body=f"%x = call {t} @llvm.fabs.{suffix}({t} %a)\n"
                    operand="%x"
                add(t,body+f"%r = call {flags}{t} @llvm.{intrinsic}.{suffix}({t} {operand})",lambda a,b,c,fn=fn:fn(a),bool(flags))
            for intrinsic,fn in [("copysign",math.copysign),("minnum",min),("maxnum",max),
                                 ("minimum",min),("maximum",max),("pow",lambda a,b:a**b)]:
                declarations.add(f"declare {t} @llvm.{intrinsic}.{suffix}({t}, {t})")
                add(t,f"%r = call {flags}{t} @llvm.{intrinsic}.{suffix}({t} %a, {t} %b)",lambda a,b,c,fn=fn:fn(a,b),bool(flags))
            declarations.add(f"declare {t} @llvm.fma.{suffix}({t}, {t}, {t})")
            for multiplier in ("%b","0.0","1.0","-1.0","2.0"):
                add(t,f"%r = call {flags}{t} @llvm.fma.{suffix}({t} %a, {t} {multiplier}, {t} %c)",
                    lambda a,b,c,m=multiplier:a*(b if m=="%b" else float(m))+c,bool(flags))
            declarations.add(f"declare {t} @llvm.powi.{suffix}.i32({t}, i32)")
            for power in (-2,-1,0,1,2,3,4):
                add(t,f"%r = call {flags}{t} @llvm.powi.{suffix}.i32({t} %a, i32 {power})",lambda a,b,c,p=power:a**p,bool(flags))
        for pred in ("oeq","one","olt","ole","ogt","oge","ueq","une","ult","ule","ugt","uge","ord","uno"):
            add(t,f"%x = fcmp {pred} {t} %a, %b\n%r = select i1 %x, {t} %a, {t} %c",
                lambda a,b,c,pred=pred:a if fcompare(a,b,pred) else c)
        for op,fn in (("fadd",lambda a,b:a+b),("fsub",lambda a,b:a-b),("fmul",lambda a,b:a*b),("fdiv",lambda a,b:a/b)):
            declarations.add(f"declare {t} @llvm.experimental.constrained.{op}.{suffix}({t}, {t}, metadata, metadata)")
            add(t,f'%r = call {t} @llvm.experimental.constrained.{op}.{suffix}({t} %a, {t} %b, metadata !"round.dynamic", metadata !"fpexcept.strict")',
                lambda a,b,c,fn=fn:fn(a,b))
        other="float" if t=="double" else "double"
        cast="fptrunc" if t=="double" else "fpext"
        back="fpext" if t=="double" else "fptrunc"
        add(t,f"%x = {cast} {t} %a to {other}\n%r = {back} {other} %x to {t}",lambda a,b,c:a)
        for bits in (8,32,64):
            for signed in (True,False):
                to="fptosi" if signed else "fptoui"
                fr="sitofp" if signed else "uitofp"
                operand="%a" if signed else "%x"
                declarations.add(f"declare {t} @llvm.fabs.{suffix}({t})")
                body=f"%x = call {t} @llvm.fabs.{suffix}({t} %a)\n" if not signed else ""
                add(t,body+f"%y = {to} {t} {operand} to i{bits}\n%r = {fr} i{bits} %y to {t}",lambda a,b,c,signed=signed:float(int(a if signed else abs(a))))
    return "\n".join(sorted(declarations)+definitions),cases


def fcompare(a,b,pred):
    unordered=math.isnan(a) or math.isnan(b)
    if pred=="uno":return unordered
    if pred=="ord":return not unordered
    op=pred[1:]
    value={"eq":a==b,"ne":a!=b,"lt":a<b,"le":a<=b,"gt":a>b,"ge":a>=b}[op]
    return unordered or value if pred[0]=="u" else not unordered and value


@pytest.mark.parametrize("options", [("-O2",), ("-O3", "-mcpu=core2")])
def test_floating_arithmetic_intrinsics_and_strict_ops(run_cli,tmp_path,options):
    ir,cases=floating_module()
    lib=compile_library(run_cli,tmp_path,ir,*options)
    for name,t,oracle,fast in cases:
        ty=ctypes.c_float if t=="float" else ctypes.c_double
        fn=getattr(lib,name)
        fn.argtypes=[ty]*3
        fn.restype=ty
        for args in [(16.0,4.0,2.0),(4.0,2.0,8.0),(-16.0,4.0,-2.0)]:
            expected=oracle(*args)
            if t=="float":expected=ctypes.c_float(expected).value
            actual=fn(*args)
            assert actual==expected,(name,args,actual,expected)


@pytest.mark.parametrize("options", [
    ("-O2","-mcpu=haswell"),
    ("-O3","-mcpu=skylake-avx512"),
])
def test_floating_fma_and_estimate_legalization(run_cli,tmp_path,options):
    ir,_=floating_module()
    ir+='\ndefine double @contract(double %a, double %b, double %c) { %x = fmul fast double %a, %b\n%r = fadd fast double %x, %c\nret double %r }\n'
    ir=ir.replace(") {", ') "reciprocal-estimates"="all" {')
    src=tmp_path/"fp.ll"
    src.write_text(ir)
    r=run_cli("-mtriple=x86_64",*options,str(src),"-o","-",timeout=90)
    assert r.exit_code==0,r.stderr
    body=r.stdout.split("contract:",1)[1].split(".Lfunc_end",1)[0]
    assert "\tvfmadd213sd\t" in body
    assert "\tretq" in body
