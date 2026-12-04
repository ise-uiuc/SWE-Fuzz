"""Extending loads with single-location and variadic debug-value expressions."""
import ctypes
import pytest
from test_r1_scalar import compile_library, signed


def module():
    definitions, metadata, cases = [], [], []
    ident = 20
    for bits in (8, 16, 32):
        for wide in (32, 64):
            if bits >= wide:
                continue
            for ext in ('zext', 'sext'):
                for frozen in (False, True):
                    for kind in ('simple', 'fragment', 'variadic', 'bothargs'):
                        name = f'r7_dbgload_{len(cases)}'
                        sp, loc, var, ty = range(ident, ident+4)
                        ident += 4
                        metadata += [f'!{sp} = distinct !DISubprogram(name: "{name}", scope: !1, file: !1, line: 1, type: !3, scopeLine: 1, spFlags: DISPFlagDefinition | DISPFlagOptimized, unit: !0)',
                            f'!{loc} = !DILocation(line: 2, column: 1, scope: !{sp})',
                            f'!{var} = !DILocalVariable(name: "loaded", scope: !{sp}, file: !1, line: 2, type: !{ty})',
                            f'!{ty} = !DIBasicType(name: "word{bits}", size: {bits}, encoding: DW_ATE_unsigned)']
                        body = f'%x = load i{bits}, ptr %p, align 1, !dbg !{loc}\n'
                        value = '%x'
                        if frozen:
                            body += f'%f = freeze i{bits} %x, !dbg !{loc}\n'
                            value = '%f'
                        if kind in ('variadic', 'bothargs'):
                            other = value if kind == 'bothargs' else '7'
                            dbg = f'metadata !DIArgList(i{bits} {value}, i{bits} {other}), metadata !{var}, metadata !DIExpression(DW_OP_LLVM_arg, 0, DW_OP_LLVM_arg, 1, DW_OP_plus, DW_OP_stack_value)'
                        else:
                            expr = f'DW_OP_LLVM_fragment, 0, {bits//2}' if kind == 'fragment' else ''
                            dbg = f'metadata i{bits} {value}, metadata !{var}, metadata !DIExpression({expr})'
                        body += f'call void @llvm.dbg.value({dbg}), !dbg !{loc}\n%r = {ext} i{bits} {value} to i{wide}, !dbg !{loc}\nret i{wide} %r, !dbg !{loc}\n'
                        definitions.append(f'define i{wide} @{name}(ptr %p) !dbg !{sp} {{\n{body}}}')
                        cases.append((name, bits, wide, ext))
    header = '''
declare void @llvm.dbg.value(metadata, metadata, metadata)
!llvm.dbg.cu = !{!0}
!llvm.module.flags = !{!5, !6}
!0 = distinct !DICompileUnit(language: DW_LANG_C, file: !1, producer: "pytest", isOptimized: true, runtimeVersion: 0, emissionKind: FullDebug)
!1 = !DIFile(filename: "extloads.c", directory: ".")
!3 = !DISubroutineType(types: !4)
!4 = !{}
!5 = !{i32 2, !"Dwarf Version", i32 5}
!6 = !{i32 2, !"Debug Info Version", i32 3}
'''
    return header+'\n'.join(definitions+metadata), cases


@pytest.mark.parametrize('options', [('-O2', '-disable-cgp'), ('-O3', '-disable-cgp', '-mcpu=haswell')])
def test_debug_values_survive_extending_loads(run_cli, tmp_path, options):
    ir, cases = module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    # Full debug mode must emit both the compilation unit and the local's name.
    obj = (tmp_path/'output.o').read_bytes()
    assert b'.debug_info\0' in obj
    assert b'loaded\0' in obj
    for name, bits, wide, ext in cases:
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_void_p]
        fn.restype = ctypes.c_uint32 if wide == 32 else ctypes.c_uint64
        for x in (0, 1, 127, 1 << (bits-1), (1 << bits)-1):
            value = ctypes.c_uint64(x)
            expected = (signed(x, bits) if ext == 'sext' else x)&((1 << wide)-1)
            assert fn(ctypes.byref(value)) == expected, (name, x)
