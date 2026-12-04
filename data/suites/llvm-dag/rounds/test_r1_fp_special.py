import ctypes
import math
import struct

import pytest

from test_r1_scalar import compile_library


def special_module():
    defs,decl,cases=[],set(),[]
    for mask in (0,1,2,3,4,8,16,32,64,128,256,512,96,240,504,516,1023):
        decl.add("declare i1 @llvm.is.fpclass.f64(double, i32)")
        decl.add("declare double @llvm.fabs.f64(double)")
        for form in ("identity","neg","abs"):
            name=f"class{len(cases)}"
            body="%v = fadd double %a, -0.0" if form=="identity" else "%v = fneg double %a" if form=="neg" else "%v = call double @llvm.fabs.f64(double %a)"
            defs.append(f"define i32 @{name}(double %a) {{\n{body}\n%b = call i1 @llvm.is.fpclass.f64(double %v, i32 {mask})\n%r = zext i1 %b to i32\nret i32 %r\n}}")
            cases.append((name,form,mask))
    for bits in (8,16,32,64):
        for signed in (True,False):
            intrinsic="fptosi.sat" if signed else "fptoui.sat"
            decl.add(f"declare i{bits} @llvm.{intrinsic}.i{bits}.f64(double)")
            cast="sext" if signed else "zext"
            body=f"%v = call i{bits} @llvm.{intrinsic}.i{bits}.f64(double %a)\n"
            body+=f"%r = {cast} i{bits} %v to i64" if bits<64 else "%r = add i64 %v, 0"
            defs.append(f"define i64 @sat{bits}{'s' if signed else 'u'}(double %a) {{\n{body}\nret i64 %r\n}}")
    decl.update([
        "declare double @llvm.canonicalize.f64(double)",
        "declare double @llvm.ldexp.f64.i32(double, i32)",
        "declare {double, i32} @llvm.frexp.f64.i32(double)",
        "declare double @llvm.copysign.f64(double, double)",
        "declare float @llvm.copysign.f32(float, float)",
    ])
    defs.extend([
        "define double @canonical(double %a) { %r = call double @llvm.canonicalize.f64(double %a)\nret double %r }",
        "define double @scale(double %a, i32 %e) { %r = call double @llvm.ldexp.f64.i32(double %a, i32 %e)\nret double %r }",
        "define double @fraction(double %a) { %p = call {double, i32} @llvm.frexp.f64.i32(double %a)\n%r = extractvalue {double, i32} %p, 0\nret double %r }",
        "define i32 @exponent(double %a) { %p = call {double, i32} @llvm.frexp.f64.i32(double %a)\n%r = extractvalue {double, i32} %p, 1\nret i32 %r }",
        "define float @half_roundtrip(float %a) { %h = fptrunc float %a to half\n%r = fpext half %h to float\nret float %r }",
        "define double @copysign_round(double %a, double %b) { %x = fptrunc double %b to float\n%y = fpext float %x to double\n%r = call double @llvm.copysign.f64(double %a, double %y)\nret double %r }",
        "define float @copysign_extend(float %a, float %b) { %x = fpext float %b to double\n%y = call double @llvm.copysign.f64(double 1.0, double %x)\n%z = fptrunc double %y to float\n%r = call float @llvm.copysign.f32(float %a, float %z)\nret float %r }",
    ])
    return "\n".join(sorted(decl)+defs),cases


def fpclass(x):
    if math.isnan(x):return 2
    if math.isinf(x):return 4 if x<0 else 512
    negative=math.copysign(1,x)<0
    if x==0:return 32 if negative else 64
    if abs(x)<2**-1022:return 16 if negative else 128
    return 8 if negative else 256


def test_fp_classes_saturation_and_conversions(run_cli,tmp_path):
    ir,cases=special_module()
    lib=compile_library(run_cli,tmp_path,ir,"-O2")
    samples=[0.0,-0.0,1.0,-1.0,2**-1074,-2**-1074,float('inf'),float('-inf'),float('nan')]
    for name,form,mask in cases:
        fn=getattr(lib,name)
        fn.argtypes=[ctypes.c_double]
        fn.restype=ctypes.c_uint32
        for a in samples:
            v=-a if form=="neg" else abs(a) if form=="abs" else a
            assert fn(a)==int(bool(fpclass(v)&mask)),(name,a)
    for bits in (8,16,32,64):
        for signed in (True,False):
            fn=getattr(lib,f"sat{bits}{'s' if signed else 'u'}")
            fn.argtypes=[ctypes.c_double]
            fn.restype=ctypes.c_int64 if signed else ctypes.c_uint64
            lo,hi=(-(1<<(bits-1)),(1<<(bits-1))-1) if signed else (0,(1<<bits)-1)
            for a in samples+[-129.75,127.75,256.0,2.0**80,-2.0**80]:
                expected=0 if math.isnan(a) else hi if a>=hi else lo if a<=lo else int(a)
                assert fn(a)==expected,(bits,signed,a)
    lib.canonical.argtypes=[ctypes.c_double]
    lib.canonical.restype=ctypes.c_double
    for a in samples:
        r=lib.canonical(a)
        if math.isnan(a):assert math.isnan(r)
        else:assert struct.pack('d',r)==struct.pack('d',a)
    for name,restype in [("fraction",ctypes.c_double),("exponent",ctypes.c_int32)]:
        fn=getattr(lib,name)
        fn.argtypes=[ctypes.c_double]
        fn.restype=restype
        for a in (0.0,1.0,-1.0,16.0,-256.0,2**-1022,2**-1074):
            assert fn(a)==math.frexp(a)[0 if name=="fraction" else 1],(name,a)
    lib.scale.argtypes=[ctypes.c_double,ctypes.c_int32]
    lib.scale.restype=ctypes.c_double
    for a in (-16.0,0.0,1.0,32.0):
        for e in (-3,0,4):assert lib.scale(a,e)==math.ldexp(a,e)
    lib.half_roundtrip.argtypes=[ctypes.c_float]
    lib.half_roundtrip.restype=ctypes.c_float
    for a in (0.0,-0.0,1.0,-16.0,0.125,1.0004,65504.0):
        expected=struct.unpack('e',struct.pack('e',a))[0]
        assert struct.pack('f',lib.half_roundtrip(a))==struct.pack('f',expected)
    for name,ty in [("copysign_round",ctypes.c_double),("copysign_extend",ctypes.c_float)]:
        fn=getattr(lib,name)
        fn.argtypes=[ty]*2
        fn.restype=ty
        for a,b in [(1.0,-0.0),(-16.0,1.0),(0.0,-1.0)]:
            assert struct.pack('d',fn(a,b))==struct.pack('d',math.copysign(a,b))


@pytest.mark.parametrize("cpu",["haswell","skylake-avx512"])
def test_fpclass_and_half_target_features(run_cli,tmp_path,cpu):
    ir,_=special_module()
    src=tmp_path/"special.ll"
    src.write_text(ir)
    r=run_cli("-mtriple=x86_64",f"-mcpu={cpu}","-O2",str(src),"-o","-",timeout=90)
    assert r.exit_code==0,r.stderr
    body=r.stdout.split("half_roundtrip:",1)[1].split(".Lfunc_end",1)[0]
    assert "\tvcvtps2ph\t" in body
    assert "\tvcvtph2ps\t" in body
