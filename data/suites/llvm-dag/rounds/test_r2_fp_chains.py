"""FP cast pairs, nested contractions, divisor chains and exact select bits."""
import ctypes
import math
import struct
import pytest
from test_r1_scalar import compile_library
from test_r1_floating import fcompare


def fp_chain_module():
    decl,defs,cases=set(),[],[]
    def add(t,n,body,oracle,fast=False):
        name=f'fpchain{len(cases)}'
        v=t if n==1 else f'<{n} x {t}>'
        prefix='\n'.join(f'%{x} = load {v}, ptr %p{x}, align 1' for x in 'abc')
        defs.append(f'define void @{name}(ptr %pa, ptr %pb, ptr %pc, ptr %out) "reciprocal-estimates"="none" {{\n{prefix}\n{body}\nstore {v} %r, ptr %out, align 1\nret void\n}}')
        cases.append((name,t,n,oracle,fast))
    for t in ('float','double'):
        for n in (1,2,4,8):
            v=t if n==1 else f'<{n} x {t}>'
            bt='i1' if n==1 else f'<{n} x i1>'
            suffix=('f32' if t=='float' else 'f64') if n==1 else f'v{n}'+('f32' if t=='float' else 'f64')
            for intrinsic,arity in (('fma',3),('copysign',2),('sqrt',1),('fabs',1)):
                decl.add(f'declare {v} @llvm.{intrinsic}.{suffix}('+', '.join([v]*arity)+')')
            for flags in ('','contract ','fast '):
                # Unlike simple mul+add, these patterns enter the nested FMA
                # reassociation loop and its multi-use/negation guards.
                bodies=[
                    (f'%mul = fmul {flags}{v} %a, %b\n%fm = call {flags}{v} @llvm.fma.{suffix}({v} %b, {v} %c, {v} %mul)\n%r = fadd {flags}{v} %fm, %c',lambda a,b,c:b*c+a*b+c),
                    (f'%mul = fmul {flags}{v} %a, %b\n%fm = call {flags}{v} @llvm.fma.{suffix}({v} %b, {v} %c, {v} %mul)\n%fm2 = call {flags}{v} @llvm.fma.{suffix}({v} %a, {v} %c, {v} %fm)\n%r = fadd {flags}{v} %c, %fm2',lambda a,b,c:a*c+b*c+a*b+c),
                    (f'%x = fmul {flags}{v} %a, %b\n%y = fmul {flags}{v} %b, %c\n%sub = fsub {flags}{v} %x, %y\n%r = fadd {flags}{v} %sub, %x',lambda a,b,c:2*a*b-b*c),
                    (f'%x = fmul {flags}{v} %a, %b\n%y = fmul {flags}{v} %b, %c\n%sub = fsub {flags}{v} %x, %y\n%r = fadd {flags}{v} %sub, %y',lambda a,b,c:a*b),
                    (f'%mul = fmul {flags}{v} %a, %b\n%neg = fneg {v} %mul\n%r = fsub {flags}{v} %neg, %c',lambda a,b,c:-a*b-c),
                    (f'%x = fdiv {flags}{v} %a, %b\n%y = fdiv {flags}{v} %c, %b\n%r = fmul {flags}{v} %x, %y',lambda a,b,c:(a/b)*(c/b)),
                    (f'%x = fdiv {flags}{v} %a, %b\n%y = fdiv {flags}{v} %c, %b\n%r = fsub {flags}{v} %x, %y',lambda a,b,c:a/b-c/b),
                    (f'%x = fneg {v} %a\n%y = fneg {v} %b\n%r = fdiv {flags}{v} %x, %y',lambda a,b,c:a/b),
                    (f'%sq = call {flags}{v} @llvm.sqrt.{suffix}({v} %a)\n%r = fdiv {flags}{v} %a, %sq',lambda a,b,c:math.sqrt(a)),
                    (f'%sq = call {flags}{v} @llvm.sqrt.{suffix}({v} %a)\n%abs = call {flags}{v} @llvm.fabs.{suffix}({v} %b)\n%divisor = fmul {flags}{v} %abs, %sq\n%r = fdiv {flags}{v} %c, %divisor',lambda a,b,c:c/(abs(b)*math.sqrt(a))),
                    (f'%sq = call {flags}{v} @llvm.sqrt.{suffix}({v} %a)\n%divisor = fmul {flags}{v} %sq, %a\n%r = fdiv {flags}{v} %c, %divisor',lambda a,b,c:c/(a*math.sqrt(a))),
                ]
                for body,fn in bodies:add(t,n,body,fn,True)
            # Copysign widening/narrowing commutes through both casts.
            other='double' if t=='float' else 'float'
            ov=other if n==1 else f'<{n} x {other}>'
            cast='fpext' if t=='float' else 'fptrunc'
            back='fptrunc' if t=='float' else 'fpext'
            osuffix=('f64' if t=='float' else 'f32') if n==1 else f'v{n}'+('f64' if t=='float' else 'f32')
            decl.add(f'declare {ov} @llvm.copysign.{osuffix}({ov}, {ov})')
            add(t,n,f'%x = {cast} {v} %a to {ov}\n%y = {cast} {v} %b to {ov}\n%sign = call {ov} @llvm.copysign.{osuffix}({ov} %x, {ov} %y)\n%r = {back} {ov} %sign to {v}',lambda a,b,c:math.copysign(a,b),True)
            for flags in ('','contract ','nnan ninf contract '):
                add(t,n,f'%narrow = {cast} {flags}{v} %a to {ov}\n%r = {back} {flags}{ov} %narrow to {v}',lambda a,b,c:a,True)
            # Ordered/unordered selections check the full IEEE bit pattern,
            # including which operand supplies a signed zero or quiet NaN.
            for pred in ('oeq','one','olt','ole','ogt','oge','ueq','une','ult','ule','ugt','uge','ord','uno'):
                for swap in (False,True):
                    x,y=('%b','%a') if swap else ('%a','%b')
                    body=f'%cmp = fcmp {pred} {v} %a, %b\n%r = select {bt} %cmp, {v} {x}, {v} {y}'
                    add(t,n,body,lambda a,b,c,pred=pred,swap=swap:(b if swap else a) if fcompare(a,b,pred) else (a if swap else b))
            if n==1:
                for signaling in (False,True):
                    intrinsic='fcmps' if signaling else 'fcmp'
                    decl.add(f'declare i1 @llvm.experimental.constrained.{intrinsic}.{suffix}({v}, {v}, metadata, metadata)')
                    for pred in ('olt','ole','ogt','oge','uno','ord'):
                        for inverse in (False,True):
                            body=f'%cmp = call i1 @llvm.experimental.constrained.{intrinsic}.{suffix}({v} %a, {v} %b, metadata !"{pred}", metadata !"fpexcept.strict")\n'
                            cond='%cmp'
                            if inverse: body+='%inv = xor i1 %cmp, true\n'; cond='%inv'
                            body+=f'%r = select i1 {cond}, {v} %a, {v} %b'
                            add(t,n,body,lambda a,b,c,pred=pred,inverse=inverse:a if fcompare(a,b,pred)!=inverse else b)
    return '\n'.join(sorted(decl)+defs),cases


@pytest.mark.parametrize('options',[("-O2","-disable-cgp"),("-O3","-mcpu=haswell")])
def test_fp_nested_contractions_casts_and_exact_selects(run_cli,tmp_path,options):
    ir,cases=fp_chain_module()
    lib=compile_library(run_cli,tmp_path,ir,*options)
    for name,t,n,oracle,fast in cases:
        ty=ctypes.c_float if t=='float' else ctypes.c_double
        fmt='<f' if t=='float' else '<d'
        array=ty*n
        fn=getattr(lib,name); fn.argtypes=[ctypes.c_void_p]*4; fn.restype=None
        triples=[(16.0,4.0,2.0),(4.0,2.0,8.0),(64.0,8.0,16.0)]
        if not fast: triples+=[(0.0,-0.0,1.0),(-0.0,0.0,1.0),(math.nan,1.0,0.0),(1.0,math.nan,0.0),(math.inf,-math.inf,0.0)]
        for triple in triples:
            a,b,c=(array(*([x]*n)) for x in triple); out=array()
            fn(a,b,c,out)
            expected=struct.pack(fmt,oracle(*triple))*n
            assert bytes(out)==expected,(name,triple,bytes(out),expected)
