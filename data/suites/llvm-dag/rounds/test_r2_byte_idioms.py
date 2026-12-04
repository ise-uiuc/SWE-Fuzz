"""Packed halfword swaps, bit tests and selected bit-count zero handling."""
import ctypes
import itertools
import pytest
from test_r1_scalar import compile_library, signed


def byte_idiom_module():
    defs,cases=[],[]
    def add(body,oracle):
        name=f'bytecase{len(cases)}'
        defs.append(f'define i32 @{name}(i32 %a, i32 %b) {{\n{body}\nret i32 %r\n}}')
        cases.append((name,oracle))
    # Exercise both placements of the mask, all OR-tree shapes, and identical
    # versus differing byte sources. Every expression remains fully defined.
    for mask_first in (False,True):
        for different in (False,True):
            lines=[]
            for j in range(4):
                src='%b' if different and j==3 else '%a'
                shift='shl' if j%2==0 else 'lshr'
                if mask_first:
                    lines += [f'%m{j} = and i32 {src}, {255<<(j*8)}',f'%v{j} = {shift} i32 %m{j}, 8']
                else:
                    lines += [f'%s{j} = {shift} i32 {src}, 8',f'%v{j} = and i32 %s{j}, {255<<((j^1)*8)}']
            for order in itertools.permutations(range(4)):
                for tree in ('balanced','left'):
                    x,y,z,w=(f'%v{j}' for j in order)
                    body='\n'.join(lines)+'\n'
                    if tree=='balanced':body+=f'%x = or i32 {x}, {y}\n%y = or i32 {z}, {w}\n%r = or i32 %x, %y'
                    else:body+=f'%x = or i32 {x}, {y}\n%y = or i32 %x, {z}\n%r = or i32 %y, {w}'
                    add(body,lambda a,b,different=different:((a&255)<<8)|((a&0xff00)>>8)|((a&0xff0000)<<8)|(((b if different else a)&0xff000000)>>8))
    for signed_test in (False,True):
        for k in (1,8,1<<31):
            body=f'%m = and i32 %a, {k}\n%cmp = icmp eq i32 %m, 0\n%r = select i1 %cmp, i32 0, i32 %b'
            add(body,lambda a,b,k=k:b if a&k else 0)
    for op in ('ctlz','cttz'):
        for poison in ('true','false'):
            for pred in ('eq','ne'):
                body=f'%count = call i32 @llvm.{op}.i32(i32 %a, i1 {poison})\n%cmp = icmp {pred} i32 %a, 0\n'
                body+=f'%r = select i1 %cmp, i32 32, i32 %count' if pred=='eq' else f'%r = select i1 %cmp, i32 %count, i32 32'
                add(body,lambda a,b,op=op:32-a.bit_length() if op=='ctlz' else (a&-a).bit_length()-1 if a else 32)
        for k in (0,1,8,0x80000000,15):
            body=f'%x = and i32 %a, {k}\n%c = call i32 @llvm.{op}.i32(i32 %x, i1 false)\n%r = lshr i32 %c, 5'
            add(body,lambda a,b,k=k:int(a&k==0))
    for shift in (1,3,7):
        body=f'%x = and i32 %a, 1023\n%sum = add nuw i32 %x, 256\n%r = lshr i32 %sum, {shift}'
        add(body,lambda a,b,shift=shift:((a&1023)+256)>>shift)
    for k in (1,7,31):
        for pred in ('slt','sgt'):
            boundary=0 if pred=='slt' else -1
            body=f'%c = icmp {pred} i32 %a, {boundary}\n%r = select i1 %c, i32 {k}, i32 {-k-1}'
            add(body,lambda a,b,k=k,pred=pred:k if (signed(a,32)<0 if pred=='slt' else signed(a,32)>-1) else -k-1)
    decl='declare i32 @llvm.ctlz.i32(i32, i1)\ndeclare i32 @llvm.cttz.i32(i32, i1)\n'
    return decl+'\n'.join(defs),cases


@pytest.mark.parametrize('options',[("-O2","-disable-cgp"),("-O3","-combiner-topological-sorting=true","-mcpu=haswell")])
def test_packed_byte_swap_trees_and_bit_count_selects(run_cli,tmp_path,options):
    ir,cases=byte_idiom_module()
    lib=compile_library(run_cli,tmp_path,ir,*options)
    for name,oracle in cases:
        fn=getattr(lib,name); fn.argtypes=[ctypes.c_uint32]*2; fn.restype=ctypes.c_uint32
        for a,b in ((0,0),(1,7),(0xffffffff,0x01020304),(0x12345678,0x98765432),(0x80000000,37)):
            assert fn(a,b)==oracle(a,b)&0xffffffff,(name,a,b)
