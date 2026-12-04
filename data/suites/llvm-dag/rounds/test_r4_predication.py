"""Explicit VP pass controls and fixed-vector dependence masks."""
import ctypes

import pytest

from test_r1_scalar import compile_library


def dependence_module():
    declarations, definitions, cases = set(), [], []
    for n in (1, 2):
        for bits in (32, 64):
            if n > 1 and bits == 32:
                continue
            for kind in ("raw", "war"):
                maskt, vt = f"<{n} x i1>", f"<{n} x i8>"
                intr = f"llvm.loop.dependence.{kind}.mask.v{n}i1.i{bits}"
                declarations.add(f"declare {maskt} @{intr}(i{bits}, i{bits}, i{bits} immarg)")
                for size in (1, 2, 8):
                    name = f"r4_dependence_{len(cases)}"
                    body = f"%mask = call {maskt} @{intr}(i{bits} %source, i{bits} %sink, i{bits} {size})\n%r = zext {maskt} %mask to {vt}\nstore {vt} %r, ptr %out, align 1"
                    definitions.append(f"define void @{name}(i{bits} %source, i{bits} %sink, ptr %out) {{\n{body}\nret void\n}}")
                    cases.append((name, n, bits, kind, size))
    return "\n".join(sorted(declarations)+definitions), cases


@pytest.mark.parametrize("options", [("-O2", "-disable-cgp"), ("-O3", "-disable-cgp", "-mcpu=haswell")])
def test_loop_dependence_vector_masks(run_cli, tmp_path, options):
    ir, cases = dependence_module()
    lib = compile_library(run_cli, tmp_path, ir, *options)
    for name, n, bits, kind, size in cases:
        fn = getattr(lib, name)
        ty = ctypes.c_uint32 if bits == 32 else ctypes.c_uint64
        fn.argtypes = [ty, ty, ctypes.c_void_p]
        fn.restype = None
        for source, sink in ((128, 128), (128, 128+size), (128, 128+3*size), (128+size, 128), (128+3*size, 128)):
            distance = abs(sink-source)//size if kind == "raw" else (sink-source)//size
            unrestricted = source == sink if kind == "raw" else source >= sink
            expected = [int(unrestricted or j<distance) for j in range(n)]
            # The specified first lane is always active in a one-lane mask.
            if n == 1:
                expected = [1]
            out = (ctypes.c_ubyte*32)(*([0xcc]*32))
            fn(source, sink, out)
            assert list(out) == expected+[0xcc]*(32-n), (name, source, sink)


def test_late_pipeline_zero_mask_histogram(run_cli, tmp_path):
    # Starting at CGP preserves the intrinsic past IR scalarization. All lanes
    # are disabled, so the DAG combine removes the unsupported memory node.
    ir = '''
declare void @llvm.experimental.vector.histogram.add.v4p0.i32(<4 x ptr>, i32, <4 x i1>)
define i32 @disabled_histogram(ptr %p, i32 %increment) {
 %v0 = insertelement <4 x ptr> poison, ptr %p, i32 0
 %ptrs = shufflevector <4 x ptr> %v0, <4 x ptr> poison, <4 x i32> zeroinitializer
 call void @llvm.experimental.vector.histogram.add.v4p0.i32(<4 x ptr> %ptrs, i32 %increment, <4 x i1> zeroinitializer)
 ret i32 73
}
'''
    lib = compile_library(run_cli, tmp_path, ir, '-O2', '-start-before=codegenprepare')
    lib.disabled_histogram.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    lib.disabled_histogram.restype = ctypes.c_uint32
    data = (ctypes.c_uint32*4)(1, 2, 3, 4)
    assert lib.disabled_histogram(data, 17) == 73
    assert list(data) == [1, 2, 3, 4]


@pytest.mark.parametrize("disabled", ["mask", "evl"])
def test_vp_disabled_reductions_and_memory(run_cli, tmp_path, disabled):
    mask = "zeroinitializer" if disabled == "mask" else "<i1 true, i1 true, i1 true, i1 true>"
    evl = 4 if disabled == "mask" else 0
    ir = f'''
declare void @llvm.vp.store.v4i32.p0(<4 x i32>, ptr, <4 x i1>, i32)
declare i32 @llvm.vp.reduce.add.v4i32(i32, <4 x i32>, <4 x i1>, i32)
declare i32 @llvm.vp.reduce.mul.v4i32(i32, <4 x i32>, <4 x i1>, i32)
declare i32 @llvm.vp.reduce.smin.v4i32(i32, <4 x i32>, <4 x i1>, i32)
define i32 @disabled_vp(ptr %p, i32 %start) {{
 call void @llvm.vp.store.v4i32.p0(<4 x i32> <i32 91, i32 92, i32 93, i32 94>, ptr %p, <4 x i1> {mask}, i32 {evl})
 %x = call i32 @llvm.vp.reduce.add.v4i32(i32 %start, <4 x i32> <i32 1, i32 2, i32 3, i32 4>, <4 x i1> {mask}, i32 {evl})
 %y = call i32 @llvm.vp.reduce.mul.v4i32(i32 %x, <4 x i32> <i32 2, i32 3, i32 4, i32 5>, <4 x i1> {mask}, i32 {evl})
 %r = call i32 @llvm.vp.reduce.smin.v4i32(i32 %y, <4 x i32> <i32 -4, i32 -3, i32 -2, i32 -1>, <4 x i1> {mask}, i32 {evl})
 ret i32 %r
}}
'''
    lib = compile_library(run_cli, tmp_path, ir, '-O2', '-disable-cgp', '-expandvp-override-evl-transform=Legal', '-expandvp-override-mask-transform=Legal')
    fn = lib.disabled_vp
    fn.argtypes = [ctypes.c_void_p, ctypes.c_int32]
    fn.restype = ctypes.c_int32
    for start in (-123, 0, 73):
        data = (ctypes.c_uint32*4)(1, 2, 3, 4)
        assert fn(data, start) == start
        assert list(data) == [1, 2, 3, 4]
