"""Merged bit tests, constant masked merges, and bit/byte reversal chains."""
import ctypes
import itertools
import pytest
from test_r1_scalar import compile_library


def module():
    definitions, declarations, cases = [],set(),[]
    def add(bits,body,oracle):
        name = f'r7_bits_{len(cases)}'
        t = f'i{bits}'
        definitions.append(f'define {t} @{name}({t} %a, {t} %b, {t} %m) {{\n{body}\nret {t} %r\n}}')
        cases.append((name,bits,oracle))
    for bits in (16,32,64):
        t,mask = f'i{bits}',(1<<bits)-1
        def swap(x,bits=bits):
            return int.from_bytes((x&((1<<bits)-1)).to_bytes(bits//8,'little'),'big')
        def rev(x,bits=bits):
            return int(f'{x&((1<<bits)-1):0{bits}b}'[::-1],2)
        declarations |= {f'declare {t} @llvm.bswap.i{bits}({t})',f'declare {t} @llvm.bitreverse.i{bits}({t})'}
        for op in ('shl','lshr'):
            for shift in sorted({1,7,8,bits//2,bits//2+1,bits-8,bits-1}):
                add(bits,f'%s = {op} {t} %a, {shift}\n%r = call {t} @llvm.bswap.i{bits}({t} %s)',lambda a,b,m,op=op,k=shift,sw=swap:sw(a<<k if op=='shl' else a>>k))
            add(bits,f'%amt = and {t} %m, {bits-1}\n%x = call {t} @llvm.bitreverse.i{bits}({t} %a)\n%y = {op} {t} %x, %amt\n%r = call {t} @llvm.bitreverse.i{bits}({t} %y)',lambda a,b,m,op=op,bits=bits:a>>(m&(bits-1)) if op=='shl' else a<<(m&(bits-1)))
        add(bits,f'%x = call {t} @llvm.bitreverse.i{bits}({t} %a)\n%r = call {t} @llvm.bswap.i{bits}({t} %x)',lambda a,b,m,sw=swap,rv=rev:sw(rv(a)))
        for byte in range(bits//8):
            cm = 255 << (byte*8)
            add(bits,f'%x = and {t} %a, {cm}\n%r = call {t} @llvm.bswap.i{bits}({t} %x)',lambda a,b,m,cm=cm,sw=swap:sw(a&cm))
        for style in ('same','bare','different','variable','multiuse','add'):
            for pred in ('eq','ne'):
                for cm in (1,3,15,257):
                    k1,k2 = bits//4,bits//2
                    body = [f'%s1 = lshr {t} %a, {k1}']
                    shift2 = '%amt' if style == 'variable' else str(k2)
                    if style == 'variable':
                        body += [f'%amt = and {t} %m, {bits-1}']
                    body += [f'%s2 = lshr {t} '+('%b' if style == 'different' else '%a')+f', {shift2}',f'%u = '+('add' if style == 'add' else 'or')+f' {t} %s1, %s2']
                    value = '%u'
                    if style == 'bare':
                        body += [f'%v = or {t} %u, %a']
                        value = '%v'
                    body += [f'%masked = and {t} {value}, {cm}',f'%cmp = icmp {pred} {t} %masked, 0',f'%flag = zext i1 %cmp to {t}']
                    body += [f'%r = xor {t} %flag, %s1' if style == 'multiuse' else f'%r = or {t} %flag, 0']
                    def oracle(a,b,m,style=style,pred=pred,cm=cm,k1=k1,k2=k2,bits=bits):
                        s1 = a>>k1
                        s2 = (b if style=='different' else a)>>(m&(bits-1) if style=='variable' else k2)
                        v = s1+s2 if style=='add' else s1|s2
                        if style=='bare':
                            v |= a
                        flag = int((v&cm)!=0) if pred=='ne' else int((v&cm)==0)
                        return flag^s1 if style=='multiuse' else flag
                    add(bits,'\n'.join(body),oracle)
        for constside in ('none','x','y','ones'):
            for negate in (False,True):
                for commutes in itertools.product((False,True),repeat=3):
                    constant = mask if constside=='ones' else (0xC39A55E1&mask)
                    x = str(constant) if constside=='x' else '%a'
                    y = str(constant) if constside in ('y','ones') else '%b'
                    body = [f'%notm = xor {t} %m, -1'] if negate else []
                    m = '%notm' if negate else '%m'
                    pair = (y,x) if commutes[0] else (x,y)
                    body += [f'%d = xor {t} {pair[0]}, {pair[1]}']
                    pair = (m,'%d') if commutes[1] else ('%d',m)
                    body += [f'%masked = and {t} {pair[0]}, {pair[1]}']
                    pair = (y,'%masked') if commutes[2] else ('%masked',y)
                    body += [f'%r = xor {t} {pair[0]}, {pair[1]}']
                    def oracle(a,b,m,s=constside,negate=negate,c=constant):
                        x,y = (c if s=='x' else a),(c if s in ('y','ones') else b)
                        return ((x^y)&(~m if negate else m))^y
                    add(bits,'\n'.join(body),oracle)
    return '\n'.join(sorted(declarations)+definitions),cases


@pytest.mark.parametrize('options',[('-O2','-disable-cgp'),('-O3','-disable-cgp','-mcpu=haswell')])
def test_bitfield_merging_and_reversal(run_cli,tmp_path,options):
    ir,cases = module()
    lib = compile_library(run_cli,tmp_path,ir,*options)
    values = [0,1,0xFFFFFFFFFFFFFFFF,0x8000000000000000,0x193A052E7CAB8159,0xCCCC5555AA0033FF]
    for name,bits,oracle in cases:
        mask = (1<<bits)-1
        ty = {16:ctypes.c_uint16,32:ctypes.c_uint32,64:ctypes.c_uint64}[bits]
        fn = getattr(lib,name)
        fn.argtypes,fn.restype = [ty]*3,ty
        for i,a in enumerate(values):
            a,b,m = a&mask,values[(i+2)%len(values)]&mask,values[(i+4)%len(values)]&mask
            assert fn(a,b,m) == oracle(a,b,m)&mask, (name,a,b,m)
