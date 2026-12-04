
CABAC residual target audit: the CLI tests take 1766#53 and 1768#49 by
exhausting the 23-bit bypass prefix for the final 4:2:2 chroma DC block.
Six parameter cases cover depths 8/10 and prefix exponents 23/24/25, checking
all decoded pixels, exit status, and stderr. A preliminary 160-case CLI sweep
also exercised ordinary DC, chroma DC, 4x4, 8x8, dense/sparse significance,
4:4:4 plane categories, and oversized luma prefixes; it hit none of the other
targets. The remaining targets below are prevented by fixed caller arguments.

Branch numbers include separate copies of always-inlined helpers. Their
mapping was checked against the instrumented object's control-flow graph and
assembly, not inferred just from missing coverage. Line 1566's 11 pairs belong
to nondc coded-block-flag calls; DC copies' outer tests are attributed to their
call-site lines. Residual macro copies occur in order nondc, DC 4:2:2, ordinary
DC. Wrappers at lines 1806, 1795, and 1785 fix (is_dc, chroma422) to (0,0),
(1,1), and (1,0) respectively. No CLI option or bitstream field changes them.



CABAC non-DC residual targets (lines 1798-1914): 32 CLI decoding cases pass and execute 110/184 branches in this reported region. GCC gcno block locations and disassembly identify the following 69 targets as fixed-argument or short-circuited edges. Branch numbers below follow the measured instrumented build.

libavcodec/h264_cabac.c:1798#1 — The inlined check at line 1668 is !is_dc && max_coeff == 64. This wrapper passes is_dc=0 at line 1806, so the jump arm of !is_dc (is_dc != 0), attributed by GCC to the wrapper declaration, cannot occur.
libavcodec/h264_cabac.c:1859#0 — The plane 0 Intra16 AC at line 1889 instance fixes cat=1. cat != 5 is true, so || short-circuits before CHROMA444(h); neither arm of that skipped test can execute.
libavcodec/h264_cabac.c:1859#1 — The plane 0 Intra16 AC at line 1889 instance fixes cat=1. cat != 5 is true, so || short-circuits before CHROMA444(h); neither arm of that skipped test can execute.
libavcodec/h264_cabac.c:1859#8 — The plane 0 4x4 at line 1906 instance fixes cat=2. cat != 5 is true, so || short-circuits before CHROMA444(h); neither arm of that skipped test can execute.
libavcodec/h264_cabac.c:1859#9 — The plane 0 4x4 at line 1906 instance fixes cat=2. cat != 5 is true, so || short-circuits before CHROMA444(h); neither arm of that skipped test can execute.
libavcodec/h264_cabac.c:1859#12 — The plane 1 Intra16 AC at line 1889 instance fixes cat=7. cat != 5 is true, so || short-circuits before CHROMA444(h); neither arm of that skipped test can execute.
libavcodec/h264_cabac.c:1859#13 — The plane 1 Intra16 AC at line 1889 instance fixes cat=7. cat != 5 is true, so || short-circuits before CHROMA444(h); neither arm of that skipped test can execute.
libavcodec/h264_cabac.c:1859#16 — The plane 1 8x8 at lines 1900-1901 instance fixes cat=9. cat != 5 is true, so || short-circuits before CHROMA444(h); neither arm of that skipped test can execute.
libavcodec/h264_cabac.c:1859#17 — The plane 1 8x8 at lines 1900-1901 instance fixes cat=9. cat != 5 is true, so || short-circuits before CHROMA444(h); neither arm of that skipped test can execute.
libavcodec/h264_cabac.c:1859#20 — The plane 1 4x4 at line 1906 instance fixes cat=8. cat != 5 is true, so || short-circuits before CHROMA444(h); neither arm of that skipped test can execute.
libavcodec/h264_cabac.c:1859#21 — The plane 1 4x4 at line 1906 instance fixes cat=8. cat != 5 is true, so || short-circuits before CHROMA444(h); neither arm of that skipped test can execute.
libavcodec/h264_cabac.c:1859#24 — The plane 2 Intra16 AC at line 1889 instance fixes cat=11. cat != 5 is true, so || short-circuits before CHROMA444(h); neither arm of that skipped test can execute.
libavcodec/h264_cabac.c:1859#25 — The plane 2 Intra16 AC at line 1889 instance fixes cat=11. cat != 5 is true, so || short-circuits before CHROMA444(h); neither arm of that skipped test can execute.
libavcodec/h264_cabac.c:1859#28 — The plane 2 8x8 at lines 1900-1901 instance fixes cat=13. cat != 5 is true, so || short-circuits before CHROMA444(h); neither arm of that skipped test can execute.
libavcodec/h264_cabac.c:1859#29 — The plane 2 8x8 at lines 1900-1901 instance fixes cat=13. cat != 5 is true, so || short-circuits before CHROMA444(h); neither arm of that skipped test can execute.
libavcodec/h264_cabac.c:1859#32 — The plane 2 4x4 at line 1906 instance fixes cat=12. cat != 5 is true, so || short-circuits before CHROMA444(h); neither arm of that skipped test can execute.
libavcodec/h264_cabac.c:1859#33 — The plane 2 4x4 at line 1906 instance fixes cat=12. cat != 5 is true, so || short-circuits before CHROMA444(h); neither arm of that skipped test can execute.
libavcodec/h264_cabac.c:1859#36 — The 4:2:2 chroma AC at line 2455 instance fixes cat=4. cat != 5 is true, so || short-circuits before CHROMA444(h); neither arm of that skipped test can execute.
libavcodec/h264_cabac.c:1859#37 — The 4:2:2 chroma AC at line 2455 instance fixes cat=4. cat != 5 is true, so || short-circuits before CHROMA444(h); neither arm of that skipped test can execute.
libavcodec/h264_cabac.c:1859#40 — The 4:2:0 chroma AC at line 2478 instance fixes cat=4. cat != 5 is true, so || short-circuits before CHROMA444(h); neither arm of that skipped test can execute.
libavcodec/h264_cabac.c:1859#41 — The 4:2:0 chroma AC at line 2478 instance fixes cat=4. cat != 5 is true, so || short-circuits before CHROMA444(h); neither arm of that skipped test can execute.
libavcodec/h264_cabac.c:1860#0 — The plane 0 Intra16 AC at line 1889 instance passes max_coeff=15; the true arm of max_coeff == 64 is impossible.
libavcodec/h264_cabac.c:1860#3 — The plane 0 8x8 at lines 1900-1901 instance passes max_coeff=64; the false arm of max_coeff == 64 is impossible.
libavcodec/h264_cabac.c:1860#4 — The plane 0 4x4 at line 1906 instance passes max_coeff=16; the true arm of max_coeff == 64 is impossible.
libavcodec/h264_cabac.c:1860#6 — The plane 1 Intra16 AC at line 1889 instance passes max_coeff=15; the true arm of max_coeff == 64 is impossible.
libavcodec/h264_cabac.c:1860#9 — The plane 1 8x8 at lines 1900-1901 instance passes max_coeff=64; the false arm of max_coeff == 64 is impossible.
libavcodec/h264_cabac.c:1860#10 — The plane 1 4x4 at line 1906 instance passes max_coeff=16; the true arm of max_coeff == 64 is impossible.
libavcodec/h264_cabac.c:1860#12 — The plane 2 Intra16 AC at line 1889 instance passes max_coeff=15; the true arm of max_coeff == 64 is impossible.
libavcodec/h264_cabac.c:1860#15 — The plane 2 8x8 at lines 1900-1901 instance passes max_coeff=64; the false arm of max_coeff == 64 is impossible.
libavcodec/h264_cabac.c:1860#16 — The plane 2 4x4 at line 1906 instance passes max_coeff=16; the true arm of max_coeff == 64 is impossible.
libavcodec/h264_cabac.c:1860#18 — The 4:2:2 chroma AC at line 2455 instance passes max_coeff=15; the true arm of max_coeff == 64 is impossible.
libavcodec/h264_cabac.c:1860#20 — The 4:2:0 chroma AC at line 2478 instance passes max_coeff=15; the true arm of max_coeff == 64 is impossible.
libavcodec/h264_cabac.c:1861#0 — The plane 0 Intra16 AC at line 1889 instance passes max_coeff=15. Line 1860 skips the entire max_coeff == 64 body, including both arms of the inlined fill_rectangle width check.
libavcodec/h264_cabac.c:1861#1 — The plane 0 Intra16 AC at line 1889 instance passes max_coeff=15. Line 1860 skips the entire max_coeff == 64 body, including both arms of the inlined fill_rectangle width check.
libavcodec/h264_cabac.c:1861#3 — The plane 0 8x8 at lines 1900-1901 instance calls fill_rectangle with w=2 and size=1. rectangle.h:51 therefore always takes w == 2; the jump to the w == 4 check is impossible.
libavcodec/h264_cabac.c:1861#4 — The plane 0 4x4 at line 1906 instance passes max_coeff=16. Line 1860 skips the entire max_coeff == 64 body, including both arms of the inlined fill_rectangle width check.
libavcodec/h264_cabac.c:1861#5 — The plane 0 4x4 at line 1906 instance passes max_coeff=16. Line 1860 skips the entire max_coeff == 64 body, including both arms of the inlined fill_rectangle width check.
libavcodec/h264_cabac.c:1861#6 — The plane 1 Intra16 AC at line 1889 instance passes max_coeff=15. Line 1860 skips the entire max_coeff == 64 body, including both arms of the inlined fill_rectangle width check.
libavcodec/h264_cabac.c:1861#7 — The plane 1 Intra16 AC at line 1889 instance passes max_coeff=15. Line 1860 skips the entire max_coeff == 64 body, including both arms of the inlined fill_rectangle width check.
libavcodec/h264_cabac.c:1861#9 — The plane 1 8x8 at lines 1900-1901 instance calls fill_rectangle with w=2 and size=1. rectangle.h:51 therefore always takes w == 2; the jump to the w == 4 check is impossible.
libavcodec/h264_cabac.c:1861#10 — The plane 1 4x4 at line 1906 instance passes max_coeff=16. Line 1860 skips the entire max_coeff == 64 body, including both arms of the inlined fill_rectangle width check.
libavcodec/h264_cabac.c:1861#11 — The plane 1 4x4 at line 1906 instance passes max_coeff=16. Line 1860 skips the entire max_coeff == 64 body, including both arms of the inlined fill_rectangle width check.
libavcodec/h264_cabac.c:1861#12 — The plane 2 Intra16 AC at line 1889 instance passes max_coeff=15. Line 1860 skips the entire max_coeff == 64 body, including both arms of the inlined fill_rectangle width check.
libavcodec/h264_cabac.c:1861#13 — The plane 2 Intra16 AC at line 1889 instance passes max_coeff=15. Line 1860 skips the entire max_coeff == 64 body, including both arms of the inlined fill_rectangle width check.
libavcodec/h264_cabac.c:1861#15 — The plane 2 8x8 at lines 1900-1901 instance calls fill_rectangle with w=2 and size=1. rectangle.h:51 therefore always takes w == 2; the jump to the w == 4 check is impossible.
libavcodec/h264_cabac.c:1861#16 — The plane 2 4x4 at line 1906 instance passes max_coeff=16. Line 1860 skips the entire max_coeff == 64 body, including both arms of the inlined fill_rectangle width check.
libavcodec/h264_cabac.c:1861#17 — The plane 2 4x4 at line 1906 instance passes max_coeff=16. Line 1860 skips the entire max_coeff == 64 body, including both arms of the inlined fill_rectangle width check.
libavcodec/h264_cabac.c:1861#18 — The 4:2:2 chroma AC at line 2455 instance passes max_coeff=15. Line 1860 skips the entire max_coeff == 64 body, including both arms of the inlined fill_rectangle width check.
libavcodec/h264_cabac.c:1861#19 — The 4:2:2 chroma AC at line 2455 instance passes max_coeff=15. Line 1860 skips the entire max_coeff == 64 body, including both arms of the inlined fill_rectangle width check.
libavcodec/h264_cabac.c:1861#20 — The 4:2:0 chroma AC at line 2478 instance passes max_coeff=15. Line 1860 skips the entire max_coeff == 64 body, including both arms of the inlined fill_rectangle width check.
libavcodec/h264_cabac.c:1861#21 — The 4:2:0 chroma AC at line 2478 instance passes max_coeff=15. Line 1860 skips the entire max_coeff == 64 body, including both arms of the inlined fill_rectangle width check.
libavcodec/h264_cabac.c:1883#1 — The plane 0 DC wrapper passes is_dc=1 to get_cabac_cbf_ctx at line 1829. The inlined false arm of if (is_dc) at line 1566, attributed to this call, is impossible.
libavcodec/h264_cabac.c:1883#3 — The plane 1 DC wrapper passes is_dc=1 to get_cabac_cbf_ctx at line 1829. The inlined false arm of if (is_dc) at line 1566, attributed to this call, is impossible.
libavcodec/h264_cabac.c:1883#5 — The plane 2 DC wrapper passes is_dc=1 to get_cabac_cbf_ctx at line 1829. The inlined false arm of if (is_dc) at line 1566, attributed to this call, is impossible.
libavcodec/h264_cabac.c:1889#0 — ctx_cat[1][0] at line 1874 fixes cat=1. The fallthrough of cat != 5 in the inlined || expression requires cat == 5, which this call cannot supply.
libavcodec/h264_cabac.c:1889#2 — ctx_cat[1][1] at line 1874 fixes cat=7. The fallthrough of cat != 5 in the inlined || expression requires cat == 5, which this call cannot supply.
libavcodec/h264_cabac.c:1889#4 — ctx_cat[1][2] at line 1874 fixes cat=11. The fallthrough of cat != 5 in the inlined || expression requires cat == 5, which this call cannot supply.
libavcodec/h264_cabac.c:1892#0 — The plane 0 call fixes fill_rectangle w=4 and size=1. The true arm of rectangle.h:51 if (w == 2), attributed to this call, is impossible.
libavcodec/h264_cabac.c:1892#2 — The plane 1 call fixes fill_rectangle w=4 and size=1. The true arm of rectangle.h:51 if (w == 2), attributed to this call, is impossible.
libavcodec/h264_cabac.c:1892#4 — The plane 2 call fixes fill_rectangle w=4 and size=1. The true arm of rectangle.h:51 if (w == 2), attributed to this call, is impossible.
libavcodec/h264_cabac.c:1901#1 — ctx_cat[3][0] at line 1874 fixes cat=5 for plane 0. The jump arm of the inlined cat != 5 operand requires cat != 5 and cannot occur.
libavcodec/h264_cabac.c:1901#2 — ctx_cat[3][1] at line 1874 fixes cat=9 for plane 1. The fallthrough of the inlined cat != 5 operand requires cat == 5 and cannot occur.
libavcodec/h264_cabac.c:1901#4 — ctx_cat[3][2] at line 1874 fixes cat=13 for plane 2. The fallthrough of the inlined cat != 5 operand requires cat == 5 and cannot occur.
libavcodec/h264_cabac.c:1906#0 — ctx_cat[2][0] at line 1874 fixes cat=2. The fallthrough of cat != 5 in the inlined || expression requires cat == 5, which this call cannot supply.
libavcodec/h264_cabac.c:1906#2 — ctx_cat[2][1] at line 1874 fixes cat=8. The fallthrough of cat != 5 in the inlined || expression requires cat == 5, which this call cannot supply.
libavcodec/h264_cabac.c:1906#4 — ctx_cat[2][2] at line 1874 fixes cat=12. The fallthrough of cat != 5 in the inlined || expression requires cat == 5, which this call cannot supply.
libavcodec/h264_cabac.c:1910#1 — The plane 0 call fixes fill_rectangle w=2 and size=1. The false arm of rectangle.h:51 if (w == 2), attributed to this call, is impossible.
libavcodec/h264_cabac.c:1910#3 — The plane 1 call fixes fill_rectangle w=2 and size=1. The false arm of rectangle.h:51 if (w == 2), attributed to this call, is impossible.
libavcodec/h264_cabac.c:1910#5 — The plane 2 call fixes fill_rectangle w=2 and size=1. The false arm of rectangle.h:51 if (w == 2), attributed to this call, is impossible.


CABAC macroblock CLI target audit (test_r0_temp.py)

The 72 CLI cases pass with exact decoded pixel assertions. They cover every
P/B macroblock and submacroblock partition, intra 8x8 prediction, unused
reference lists, luma DC, 4x4/8x8 plane residuals, and sparse/dense 4:2:0 and
4:2:2 chroma DC/AC at 8/10 bits. agent-target-check reports 0/39 exact target
edges. agent-gcov confirms that every one of the 39 target source lines was
executed (including both DC wrappers); the missing edges are not missed
call sites. All 39 are prevented by the checks below.

Mapping was verified in the instrumented h264_cabac.gcno control-flow graph
and the object's disassembly, in addition to source inspection. GCC attaches
the first branch in an always-inlined helper to its caller's source line.
For rectangle calls this is rectangle.h:51, if (w == 2), AFTER w *= size.
For the luma helper it is h264_cabac.c:1877, p == 0. For chroma DC calls it
is get_cabac_cbf_ctx's if (is_dc) at line 1566. For chroma AC calls it is
the first operand, cat != 5, of the condition at line 1859. At the two DC
wrapper declarations, gcno block 2 includes the declaration and line 1668;
the scored pair tests !is_dc. These declaration edges are not function-entry
coverage or stack-canary checks. The fixed arguments cannot be changed by a
bitstream or decoder option.

libavcodec/h264_cabac.c:1778#0 — decode_cabac_residual_dc_internal() passes literal is_dc=1 at 1785. Its first gcno block tests !is_dc in the inlined condition at 1668; fallthrough requires is_dc=0.
libavcodec/h264_cabac.c:1788#0 — decode_cabac_residual_dc_internal_422() passes literal is_dc=1 at 1795. Its first gcno block tests !is_dc in the inlined condition at 1668; fallthrough requires is_dc=0.
libavcodec/h264_cabac.c:2080#1 — fill_rectangle() fixes w=2, size=1; after w *= size, w==2 is true, so the jump arm (w!=2) at rectangle.h:51 cannot occur.
libavcodec/h264_cabac.c:2128#1 — fill_rectangle() fixes w=2, size=1; after w *= size, w==2 is true, so the jump arm (w!=2) at rectangle.h:51 cannot occur.
libavcodec/h264_cabac.c:2166#0 — fill_rectangle() fixes w=2, size=2; after w *= size, w=4, so the fallthrough arm (w==2) at rectangle.h:51 cannot occur.
libavcodec/h264_cabac.c:2170#3 — The jump arm of !IS_DIRECT requires a direct subblock, but the immediately preceding if (IS_DIRECT(sl->sub_mb_type[i])) at 2165 executes continue at 2167. No sub_mb_type write occurs between that guard and 2170.
libavcodec/h264_cabac.c:2213#0 — fill_rectangle() fixes w=2, size=4; after w *= size, w=8, so the fallthrough arm (w==2) at rectangle.h:51 cannot occur.
libavcodec/h264_cabac.c:2214#0 — fill_rectangle() fixes w=2, size=2; after w *= size, w=4, so the fallthrough arm (w==2) at rectangle.h:51 cannot occur.
libavcodec/h264_cabac.c:2220#0 — fill_rectangle() fixes w=4, size=2; after w *= size, w=8, so the fallthrough arm (w==2) at rectangle.h:51 cannot occur.
libavcodec/h264_cabac.c:2221#0 — fill_rectangle() fixes w=4, size=2; after w *= size, w=8, so the fallthrough arm (w==2) at rectangle.h:51 cannot occur.
libavcodec/h264_cabac.c:2238#0 — fill_rectangle() fixes w=4, size=1; after w *= size, w=4, so the fallthrough arm (w==2) at rectangle.h:51 cannot occur.
libavcodec/h264_cabac.c:2248#0 — fill_rectangle() fixes w=4, size=2; after w *= size, w=8, so the fallthrough arm (w==2) at rectangle.h:51 cannot occur.
libavcodec/h264_cabac.c:2249#0 — fill_rectangle() fixes w=4, size=4; after w *= size, w=16, so the fallthrough arm (w==2) at rectangle.h:51 cannot occur.
libavcodec/h264_cabac.c:2267#0 — fill_rectangle() fixes w=4, size=1; after w *= size, w=4, so the fallthrough arm (w==2) at rectangle.h:51 cannot occur.
libavcodec/h264_cabac.c:2269#0 — fill_rectangle() fixes w=4, size=1; after w *= size, w=4, so the fallthrough arm (w==2) at rectangle.h:51 cannot occur.
libavcodec/h264_cabac.c:2280#0 — fill_rectangle() fixes w=4, size=2; after w *= size, w=8, so the fallthrough arm (w==2) at rectangle.h:51 cannot occur.
libavcodec/h264_cabac.c:2281#0 — fill_rectangle() fixes w=4, size=4; after w *= size, w=16, so the fallthrough arm (w==2) at rectangle.h:51 cannot occur.
libavcodec/h264_cabac.c:2283#0 — fill_rectangle() fixes w=4, size=2; after w *= size, w=8, so the fallthrough arm (w==2) at rectangle.h:51 cannot occur.
libavcodec/h264_cabac.c:2284#0 — fill_rectangle() fixes w=4, size=4; after w *= size, w=16, so the fallthrough arm (w==2) at rectangle.h:51 cannot occur.
libavcodec/h264_cabac.c:2303#1 — fill_rectangle() fixes w=2, size=1; after w *= size, w==2 is true, so the jump arm (w!=2) at rectangle.h:51 cannot occur.
libavcodec/h264_cabac.c:2305#1 — fill_rectangle() fixes w=2, size=1; after w *= size, w==2 is true, so the jump arm (w!=2) at rectangle.h:51 cannot occur.
libavcodec/h264_cabac.c:2316#0 — fill_rectangle() fixes w=2, size=2; after w *= size, w=4, so the fallthrough arm (w==2) at rectangle.h:51 cannot occur.
libavcodec/h264_cabac.c:2317#0 — fill_rectangle() fixes w=2, size=4; after w *= size, w=8, so the fallthrough arm (w==2) at rectangle.h:51 cannot occur.
libavcodec/h264_cabac.c:2319#0 — fill_rectangle() fixes w=2, size=2; after w *= size, w=4, so the fallthrough arm (w==2) at rectangle.h:51 cannot occur.
libavcodec/h264_cabac.c:2320#0 — fill_rectangle() fixes w=2, size=4; after w *= size, w=8, so the fallthrough arm (w==2) at rectangle.h:51 cannot occur.
libavcodec/h264_cabac.c:2434#1 — decode_cabac_luma_residual() is called with p=0; the jump arm of p==0 in the qscale selection at 1877 requires p!=0.
libavcodec/h264_cabac.c:2436#0 — decode_cabac_luma_residual() is called with p=1; the fallthrough arm of p==0 in the qscale selection at 1877 requires p=0.
libavcodec/h264_cabac.c:2437#0 — decode_cabac_luma_residual() is called with p=2; the fallthrough arm of p==0 in the qscale selection at 1877 requires p=0.
libavcodec/h264_cabac.c:2442#1 — decode_cabac_residual_dc_422() passes literal is_dc=1 to get_cabac_cbf_ctx(); the jump arm of if (is_dc) at 1566 requires is_dc=0.
libavcodec/h264_cabac.c:2455#0 — decode_cabac_residual_nondc() is called with literal cat=4. The first operand cat!=5 at 1859 is true; its fallthrough arm in the OR expression requires cat=5.
libavcodec/h264_cabac.c:2461#0 — fill_rectangle() fixes w=4, size=1; after w *= size, w=4, so the fallthrough arm (w==2) at rectangle.h:51 cannot occur.
libavcodec/h264_cabac.c:2462#0 — fill_rectangle() fixes w=4, size=1; after w *= size, w=4, so the fallthrough arm (w==2) at rectangle.h:51 cannot occur.
libavcodec/h264_cabac.c:2468#1 — decode_cabac_residual_dc() passes literal is_dc=1 to get_cabac_cbf_ctx(); the jump arm of if (is_dc) at 1566 requires is_dc=0.
libavcodec/h264_cabac.c:2478#0 — decode_cabac_residual_nondc() is called with literal cat=4. The first operand cat!=5 at 1859 is true; its fallthrough arm in the OR expression requires cat=5.
libavcodec/h264_cabac.c:2482#0 — fill_rectangle() fixes w=4, size=1; after w *= size, w=4, so the fallthrough arm (w==2) at rectangle.h:51 cannot occur.
libavcodec/h264_cabac.c:2483#0 — fill_rectangle() fixes w=4, size=1; after w *= size, w=4, so the fallthrough arm (w==2) at rectangle.h:51 cannot occur.
libavcodec/h264_cabac.c:2487#0 — fill_rectangle() fixes w=4, size=1; after w *= size, w=4, so the fallthrough arm (w==2) at rectangle.h:51 cannot occur.
libavcodec/h264_cabac.c:2488#0 — fill_rectangle() fixes w=4, size=1; after w *= size, w=4, so the fallthrough arm (w==2) at rectangle.h:51 cannot occur.
libavcodec/h264_cabac.c:2489#0 — fill_rectangle() fixes w=4, size=1; after w *= size, w=4, so the fallthrough arm (w==2) at rectangle.h:51 cannot occur.


H.264 direct prediction CLI target audit (test_r0_temp.py)

29 CLI tests pass. agent-target-check reports 4/44 exact target arms taken:
422#1, 476#1, 483#1, and 158#3. agent-gcov confirms that all 44 target
source lines execute. The remaining 40 arms are prevented as explained below.

The instrumented h264_direct.gcno maps each rectangle target to the first
inlined condition at rectangle.h:51, if (w == 2), after w *= size.
Its fallthrough arm (#0) requires w*size == 2; its jump arm (#1) requires
w*size != 2. Every call here supplies literal width and size arguments.
Both successor blocks were checked in gcno: rectangle.h:52 is the true
body and rectangle.h:59 starts the next width check. The untaken arms
are therefore fixed-argument branches, not missing call-site coverage.

libavcodec/h264_direct.c:285#0 — fill_rectangle() fixes w=4, size=1; after w *= size, w=4. The scored arm of rectangle.h:51 requires w == 2, which these literal arguments prevent.
libavcodec/h264_direct.c:286#0 — fill_rectangle() fixes w=4, size=1; after w *= size, w=4. The scored arm of rectangle.h:51 requires w == 2, which these literal arguments prevent.
libavcodec/h264_direct.c:287#0 — fill_rectangle() fixes w=4, size=4; after w *= size, w=16. The scored arm of rectangle.h:51 requires w == 2, which these literal arguments prevent.
libavcodec/h264_direct.c:288#0 — fill_rectangle() fixes w=4, size=4; after w *= size, w=16. The scored arm of rectangle.h:51 requires w == 2, which these literal arguments prevent.
libavcodec/h264_direct.c:381#1 — fill_rectangle() fixes w=2, size=1; after w *= size, w=2. The scored arm of rectangle.h:51 requires w != 2, which these literal arguments prevent.
libavcodec/h264_direct.c:383#1 — fill_rectangle() fixes w=2, size=1; after w *= size, w=2. The scored arm of rectangle.h:51 requires w != 2, which these literal arguments prevent.
libavcodec/h264_direct.c:403#0 — fill_rectangle() fixes w=2, size=4; after w *= size, w=8. The scored arm of rectangle.h:51 requires w == 2, which these literal arguments prevent.
libavcodec/h264_direct.c:404#0 — fill_rectangle() fixes w=2, size=4; after w *= size, w=8. The scored arm of rectangle.h:51 requires w == 2, which these literal arguments prevent.
libavcodec/h264_direct.c:413#0 — fill_rectangle() fixes w=4, size=1; after w *= size, w=4. The scored arm of rectangle.h:51 requires w == 2, which these literal arguments prevent.
libavcodec/h264_direct.c:414#0 — fill_rectangle() fixes w=4, size=1; after w *= size, w=4. The scored arm of rectangle.h:51 requires w == 2, which these literal arguments prevent.
libavcodec/h264_direct.c:432#0 — fill_rectangle() fixes w=4, size=4; after w *= size, w=16. The scored arm of rectangle.h:51 requires w == 2, which these literal arguments prevent.
libavcodec/h264_direct.c:433#0 — fill_rectangle() fixes w=4, size=4; after w *= size, w=16. The scored arm of rectangle.h:51 requires w == 2, which these literal arguments prevent.
libavcodec/h264_direct.c:444#0 — fill_rectangle() fixes w=2, size=4; after w *= size, w=8. The scored arm of rectangle.h:51 requires w == 2, which these literal arguments prevent.
libavcodec/h264_direct.c:445#0 — fill_rectangle() fixes w=2, size=4; after w *= size, w=8. The scored arm of rectangle.h:51 requires w == 2, which these literal arguments prevent.
libavcodec/h264_direct.c:447#1 — fill_rectangle() fixes w=2, size=1; after w *= size, w=2. The scored arm of rectangle.h:51 requires w != 2, which these literal arguments prevent.
libavcodec/h264_direct.c:449#1 — fill_rectangle() fixes w=2, size=1; after w *= size, w=2. The scored arm of rectangle.h:51 requires w != 2, which these literal arguments prevent.
libavcodec/h264_direct.c:463#0 — fill_rectangle() fixes w=2, size=4; after w *= size, w=8. The scored arm of rectangle.h:51 requires w == 2, which these literal arguments prevent.
libavcodec/h264_direct.c:466#0 — fill_rectangle() fixes w=2, size=4; after w *= size, w=8. The scored arm of rectangle.h:51 requires w == 2, which these literal arguments prevent.
libavcodec/h264_direct.c:619#1 — fill_rectangle() fixes w=2, size=1; after w *= size, w=2. The scored arm of rectangle.h:51 requires w != 2, which these literal arguments prevent.
libavcodec/h264_direct.c:621#1 — fill_rectangle() fixes w=2, size=1; after w *= size, w=2. The scored arm of rectangle.h:51 requires w != 2, which these literal arguments prevent.
libavcodec/h264_direct.c:622#0 — fill_rectangle() fixes w=2, size=4; after w *= size, w=8. The scored arm of rectangle.h:51 requires w == 2, which these literal arguments prevent.
libavcodec/h264_direct.c:623#0 — fill_rectangle() fixes w=2, size=4; after w *= size, w=8. The scored arm of rectangle.h:51 requires w == 2, which these literal arguments prevent.
libavcodec/h264_direct.c:636#1 — fill_rectangle() fixes w=2, size=1; after w *= size, w=2. The scored arm of rectangle.h:51 requires w != 2, which these literal arguments prevent.
libavcodec/h264_direct.c:644#0 — fill_rectangle() fixes w=2, size=4; after w *= size, w=8. The scored arm of rectangle.h:51 requires w == 2, which these literal arguments prevent.
libavcodec/h264_direct.c:646#0 — fill_rectangle() fixes w=2, size=4; after w *= size, w=8. The scored arm of rectangle.h:51 requires w == 2, which these literal arguments prevent.
libavcodec/h264_direct.c:658#0 — fill_rectangle() fixes w=4, size=1; after w *= size, w=4. The scored arm of rectangle.h:51 requires w == 2, which these literal arguments prevent.
libavcodec/h264_direct.c:673#0 — fill_rectangle() fixes w=4, size=1; after w *= size, w=4. The scored arm of rectangle.h:51 requires w == 2, which these literal arguments prevent.
libavcodec/h264_direct.c:674#0 — fill_rectangle() fixes w=4, size=4; after w *= size, w=16. The scored arm of rectangle.h:51 requires w == 2, which these literal arguments prevent.
libavcodec/h264_direct.c:675#0 — fill_rectangle() fixes w=4, size=4; after w *= size, w=16. The scored arm of rectangle.h:51 requires w == 2, which these literal arguments prevent.
libavcodec/h264_direct.c:686#1 — fill_rectangle() fixes w=2, size=1; after w *= size, w=2. The scored arm of rectangle.h:51 requires w != 2, which these literal arguments prevent.
libavcodec/h264_direct.c:688#1 — fill_rectangle() fixes w=2, size=1; after w *= size, w=2. The scored arm of rectangle.h:51 requires w != 2, which these literal arguments prevent.
libavcodec/h264_direct.c:689#0 — fill_rectangle() fixes w=2, size=4; after w *= size, w=8. The scored arm of rectangle.h:51 requires w == 2, which these literal arguments prevent.
libavcodec/h264_direct.c:690#0 — fill_rectangle() fixes w=2, size=4; after w *= size, w=8. The scored arm of rectangle.h:51 requires w == 2, which these literal arguments prevent.
libavcodec/h264_direct.c:704#1 — fill_rectangle() fixes w=2, size=1; after w *= size, w=2. The scored arm of rectangle.h:51 requires w != 2, which these literal arguments prevent.
libavcodec/h264_direct.c:710#0 — fill_rectangle() fixes w=2, size=4; after w *= size, w=8. The scored arm of rectangle.h:51 requires w == 2, which these literal arguments prevent.
libavcodec/h264_direct.c:712#0 — fill_rectangle() fixes w=2, size=4; after w *= size, w=8. The scored arm of rectangle.h:51 requires w == 2, which these literal arguments prevent.
libavcodec/h264_direct.c:146#0 — av_assert0 expands to if (!(cur->mbaff == FRAME_MBAFF(h))); this arm requires an MBAFF mismatch and enters abort(). The first slice sets cur->mbaff at line 144; FRAME_MBAFF(h) is h->mb_aff_frame, assigned at picture start in h264_slice.c:579. Later slices cannot change SPS or picture structure: ff_h264_queue_decode_slice rejects them at h264_slice.c:2264-2273 and 2282-2287 before h264_slice_init reaches direct initialization. The CLI tests execute the passing assertion in progressive and MBAFF pictures and assert rejection of an SPS MBAFF change between slices.
libavcodec/h264_direct.c:152#2 — This arm requires list_count == 2 and ref_count[1] == 0. ff_h264_parse_ref_count in h264_parse.c:222-282 sets list_count=2 only for B slices and validates ref_count[1]-1 against the allowed unsigned maximum. A zero or excessive count returns AVERROR_INVALIDDATA; h264_slice_header_parse returns immediately at h264_slice.c:1853-1854. Successful B headers therefore have ref_count[1] >= 1. Reordering errors that zero the counts also return before direct initialization.
libavcodec/h264_direct.c:172#1 — This arm requires slice_type_nos != AV_PICTURE_TYPE_B. The earlier return at line 152 permits only list_count == 2 to reach it; ff_h264_parse_ref_count sets list_count=2 exclusively for B slices, 1 for P/SP, and 0 for I/SI. Thus the first OR operand is always false here.
libavcodec/h264_direct.c:102#1 — This arm requires interl == 0 in the first && operand. The immediately preceding if (!interl) at line 99 handles that case and skips the else-if. Nothing changes interl between the two checks; reaching line 102 therefore guarantees interl != 0.

libavcodec/h264dec.c:717#0 — All CONFIG_H264_*_HWACCEL entries in config_components.h are 0; ff_h264_decoder.hw_configs in h264dec.c therefore contains only NULL and ffmpeg -hwaccels lists no methods. Decoder get_format cannot install avctx->hwaccel through this CLI.
libavcodec/h264dec.c:750#0 — All CONFIG_H264_*_HWACCEL entries in config_components.h are 0; ff_h264_decoder.hw_configs in h264dec.c therefore contains only NULL and ffmpeg -hwaccels lists no methods. Decoder get_format cannot install avctx->hwaccel through this CLI.
libavcodec/h264dec.c:750#2 — All CONFIG_H264_*_HWACCEL entries in config_components.h are 0; ff_h264_decoder.hw_configs in h264dec.c therefore contains only NULL and ffmpeg -hwaccels lists no methods. Decoder get_format cannot install avctx->hwaccel through this CLI.
libavcodec/h264dec.c:750#3 — All CONFIG_H264_*_HWACCEL entries in config_components.h are 0; ff_h264_decoder.hw_configs in h264dec.c therefore contains only NULL and ffmpeg -hwaccels lists no methods. Decoder get_format cannot install avctx->hwaccel through this CLI.
libavcodec/h264dec.c:756#1 — All CONFIG_H264_*_HWACCEL entries in config_components.h are 0; ff_h264_decoder.hw_configs in h264dec.c therefore contains only NULL and ffmpeg -hwaccels lists no methods. Decoder get_format cannot install avctx->hwaccel through this CLI.
libavcodec/h264dec.c:758#0 — All CONFIG_H264_*_HWACCEL entries in config_components.h are 0; ff_h264_decoder.hw_configs in h264dec.c therefore contains only NULL and ffmpeg -hwaccels lists no methods. Decoder get_format cannot install avctx->hwaccel through this CLI.
libavcodec/h264dec.c:785#0 — All CONFIG_H264_*_HWACCEL entries in config_components.h are 0; ff_h264_decoder.hw_configs in h264dec.c therefore contains only NULL and ffmpeg -hwaccels lists no methods. Decoder get_format cannot install avctx->hwaccel through this CLI. FF_HW_HAS_CB short-circuits at its first operand when hwaccel is NULL, so the callback operand cannot be evaluated.
libavcodec/h264dec.c:785#2 — All CONFIG_H264_*_HWACCEL entries in config_components.h are 0; ff_h264_decoder.hw_configs in h264dec.c therefore contains only NULL and ffmpeg -hwaccels lists no methods. Decoder get_format cannot install avctx->hwaccel through this CLI. FF_HW_HAS_CB short-circuits at its first operand when hwaccel is NULL, so the callback operand cannot be evaluated.
libavcodec/h264dec.c:785#3 — All CONFIG_H264_*_HWACCEL entries in config_components.h are 0; ff_h264_decoder.hw_configs in h264dec.c therefore contains only NULL and ffmpeg -hwaccels lists no methods. Decoder get_format cannot install avctx->hwaccel through this CLI. FF_HW_HAS_CB short-circuits at its first operand when hwaccel is NULL, so the callback operand cannot be evaluated.
libavcodec/h264dec.c:788#0 — All CONFIG_H264_*_HWACCEL entries in config_components.h are 0; ff_h264_decoder.hw_configs in h264dec.c therefore contains only NULL and ffmpeg -hwaccels lists no methods. Decoder get_format cannot install avctx->hwaccel through this CLI. The enclosing FF_HW_HAS_CB(decode_params) is false, preventing any call or return-value test.
libavcodec/h264dec.c:788#1 — All CONFIG_H264_*_HWACCEL entries in config_components.h are 0; ff_h264_decoder.hw_configs in h264dec.c therefore contains only NULL and ffmpeg -hwaccels lists no methods. Decoder get_format cannot install avctx->hwaccel through this CLI. The enclosing FF_HW_HAS_CB(decode_params) is false, preventing any call or return-value test.
libavcodec/h264dec.c:802#0 — All CONFIG_H264_*_HWACCEL entries in config_components.h are 0; ff_h264_decoder.hw_configs in h264dec.c therefore contains only NULL and ffmpeg -hwaccels lists no methods. Decoder get_format cannot install avctx->hwaccel through this CLI. FF_HW_HAS_CB short-circuits at its first operand when hwaccel is NULL, so the callback operand cannot be evaluated.
libavcodec/h264dec.c:802#2 — All CONFIG_H264_*_HWACCEL entries in config_components.h are 0; ff_h264_decoder.hw_configs in h264dec.c therefore contains only NULL and ffmpeg -hwaccels lists no methods. Decoder get_format cannot install avctx->hwaccel through this CLI. FF_HW_HAS_CB short-circuits at its first operand when hwaccel is NULL, so the callback operand cannot be evaluated.
libavcodec/h264dec.c:802#3 — All CONFIG_H264_*_HWACCEL entries in config_components.h are 0; ff_h264_decoder.hw_configs in h264dec.c therefore contains only NULL and ffmpeg -hwaccels lists no methods. Decoder get_format cannot install avctx->hwaccel through this CLI. FF_HW_HAS_CB short-circuits at its first operand when hwaccel is NULL, so the callback operand cannot be evaluated.
libavcodec/h264dec.c:805#0 — All CONFIG_H264_*_HWACCEL entries in config_components.h are 0; ff_h264_decoder.hw_configs in h264dec.c therefore contains only NULL and ffmpeg -hwaccels lists no methods. Decoder get_format cannot install avctx->hwaccel through this CLI. The enclosing FF_HW_HAS_CB(decode_params) is false, preventing any call or return-value test.
libavcodec/h264dec.c:805#1 — All CONFIG_H264_*_HWACCEL entries in config_components.h are 0; ff_h264_decoder.hw_configs in h264dec.c therefore contains only NULL and ffmpeg -hwaccels lists no methods. Decoder get_format cannot install avctx->hwaccel through this CLI. The enclosing FF_HW_HAS_CB(decode_params) is false, preventing any call or return-value test.
libavcodec/h264dec.c:498#0 — All CONFIG_H264_*_HWACCEL entries in config_components.h are 0; ff_h264_decoder.hw_configs in h264dec.c therefore contains only NULL and ffmpeg -hwaccels lists no methods. Decoder get_format cannot install avctx->hwaccel through this CLI. FF_HW_HAS_CB short-circuits at its first operand when hwaccel is NULL, so the callback operand cannot be evaluated.
libavcodec/h264dec.c:498#2 — All CONFIG_H264_*_HWACCEL entries in config_components.h are 0; ff_h264_decoder.hw_configs in h264dec.c therefore contains only NULL and ffmpeg -hwaccels lists no methods. Decoder get_format cannot install avctx->hwaccel through this CLI. FF_HW_HAS_CB short-circuits at its first operand when hwaccel is NULL, so the callback operand cannot be evaluated.
libavcodec/h264dec.c:498#3 — All CONFIG_H264_*_HWACCEL entries in config_components.h are 0; ff_h264_decoder.hw_configs in h264dec.c therefore contains only NULL and ffmpeg -hwaccels lists no methods. Decoder get_format cannot install avctx->hwaccel through this CLI. FF_HW_HAS_CB short-circuits at its first operand when hwaccel is NULL, so the callback operand cannot be evaluated.
libavcodec/h264dec.c:742#3 — This arm requires cur_pic_ptr == NULL with current_slice == 1 and frame threading enabled. Normal ff_h264_queue_decode_slice success creates a picture in h264_field_start, and later slices explicitly reject unset cur_pic_ptr at h264_slice.c:2288. Redundant slices return early without changing current_slice or cur_pic_ptr, so they can preserve a previously set picture but cannot produce this state. h264_decode_frame resets setup_finished and non-chunked decode_nal_units resets current_slice at each packet; validate_thread_parameters in pthread.c:51-53 disables frame threading for CHUNKS. ff_h264_field_end resets current_slice to 0 before a picture is cleared, ruling out the remaining clearing path.
libavcodec/h264dec.c:395#0 — ff_thread_once is pthread_once in this pthread build (libavutil/thread.h:180), with a static AV_ONCE_INIT control and valid ff_h264_decode_init_vlc callback. POSIX pthread_once returns 0 and defines no error returns; there is no CLI input that changes the control or callback. Resource allocation failures inside VLC initialization do not produce a nonzero pthread_once return.
libavcodec/h264dec.c:401#3 — Requires extradata_size > 0 with extradata == NULL. avcodec_parameters_to_context in codec_par.c:257-265 resets size to 0, allocates the pointer, returns ENOMEM on allocation failure, and assigns a positive size only after successful allocation. Frame-thread context copies preserve that pointer/size pair. CLI decoder creation therefore cannot reach initialization with the required inconsistent pair.
libavcodec/h264dec.c:417#0 — h->ps.sps is NULL throughout h264_decode_init. Decoder private data is zero-allocated; ff_h264_decode_extradata populates sps_list/pps_list without selecting ps.sps. The active SPS is first selected by h264_init_ps in h264_slice.c:1083 while decoding a slice, after initialization returns. Frame-thread copies also allocate fresh zeroed private data before invoking init; ff_h264_update_thread_context copies ps.sps only later. The first operand at line 417 short-circuits, even for valid VUI bitstream restrictions and nonzero num_reorder_frames.
libavcodec/h264dec.c:417#2 — h->ps.sps is NULL throughout h264_decode_init. Decoder private data is zero-allocated; ff_h264_decode_extradata populates sps_list/pps_list without selecting ps.sps. The active SPS is first selected by h264_init_ps in h264_slice.c:1083 while decoding a slice, after initialization returns. Frame-thread copies also allocate fresh zeroed private data before invoking init; ff_h264_update_thread_context copies ps.sps only later. The first operand at line 417 short-circuits, even for valid VUI bitstream restrictions and nonzero num_reorder_frames.
libavcodec/h264dec.c:417#3 — h->ps.sps is NULL throughout h264_decode_init. Decoder private data is zero-allocated; ff_h264_decode_extradata populates sps_list/pps_list without selecting ps.sps. The active SPS is first selected by h264_init_ps in h264_slice.c:1083 while decoding a slice, after initialization returns. Frame-thread copies also allocate fresh zeroed private data before invoking init; ff_h264_update_thread_context copies ps.sps only later. The first operand at line 417 short-circuits, even for valid VUI bitstream restrictions and nonzero num_reorder_frames.
libavcodec/h264dec.c:418#0 — h->ps.sps is NULL throughout h264_decode_init. Decoder private data is zero-allocated; ff_h264_decode_extradata populates sps_list/pps_list without selecting ps.sps. The active SPS is first selected by h264_init_ps in h264_slice.c:1083 while decoding a slice, after initialization returns. Frame-thread copies also allocate fresh zeroed private data before invoking init; ff_h264_update_thread_context copies ps.sps only later. The first operand at line 417 short-circuits, even for valid VUI bitstream restrictions and nonzero num_reorder_frames.
libavcodec/h264dec.c:418#1 — h->ps.sps is NULL throughout h264_decode_init. Decoder private data is zero-allocated; ff_h264_decode_extradata populates sps_list/pps_list without selecting ps.sps. The active SPS is first selected by h264_init_ps in h264_slice.c:1083 while decoding a slice, after initialization returns. Frame-thread copies also allocate fresh zeroed private data before invoking init; ff_h264_update_thread_context copies ps.sps only later. The first operand at line 417 short-circuits, even for valid VUI bitstream restrictions and nonzero num_reorder_frames.
libavcodec/h264dec.c:918#0 — unable: decoded with -export_side_data +venc_params and verified the normal export path, then tried a 4096x2048 SPS with -max_alloc 1048576. It fails earlier in ff_h264_alloc_tables (non_zero_count needs 48 bytes per padded macroblock), reporting Could not allocate memory and h264_slice_header_init() failed before any frame reaches h264_export_enc_params. The export array needs only 20 bytes per macroblock plus its header, so a per-allocation cap does not isolate this failure. Total-memory exhaustion might reach it, but I did not obtain a reproducible user-level case.
libavcodec/h264dec.c:931#0 — This is the inlined av_assert0(idx < par->nb_blocks) from av_video_enc_params_block, attributed by GCC to line 931. nb_blocks is initialized to mb_height * mb_width, and block_idx is y * mb_width + x inside loops requiring y < mb_height and x < mb_width. Validated picture dimensions prevent unsigned-product overflow, so the index is always strictly below the allocated block count; taking the assertion-failure edge would require internal state corruption.

libavcodec/h264_cavlc.c:809#1 — This is the inlined rectangle.h:51 check after w *= size. fill_rectangle fixes w=2, size=1, hence byte width w=2. The selected arm requires w != 2, prevented by those literal arguments. CLI tests execute this call with its opposite edge; input samples, motion vectors, and prediction modes cannot change its width or size.
libavcodec/h264_cavlc.c:958#0 — This is the inlined rectangle.h:51 check after w *= size. fill_rectangle fixes w=4, size=1, hence byte width w=4. The selected arm requires w == 2, prevented by those literal arguments. CLI tests execute this call with its opposite edge; input samples, motion vectors, and prediction modes cannot change its width or size.
libavcodec/h264_cavlc.c:968#0 — This is the inlined rectangle.h:51 check after w *= size. fill_rectangle fixes w=4, size=4, hence byte width w=16. The selected arm requires w == 2, prevented by those literal arguments. CLI tests execute this call with its opposite edge; input samples, motion vectors, and prediction modes cannot change its width or size.
libavcodec/h264_cavlc.c:991#0 — This is the inlined rectangle.h:51 check after w *= size. fill_rectangle fixes w=4, size=1, hence byte width w=4. The selected arm requires w == 2, prevented by those literal arguments. CLI tests execute this call with its opposite edge; input samples, motion vectors, and prediction modes cannot change its width or size.
libavcodec/h264_cavlc.c:1006#0 — This is the inlined rectangle.h:51 check after w *= size. fill_rectangle fixes w=4, size=4, hence byte width w=16. The selected arm requires w == 2, prevented by those literal arguments. CLI tests execute this call with its opposite edge; input samples, motion vectors, and prediction modes cannot change its width or size.
libavcodec/h264_cavlc.c:1029#1 — This is the inlined rectangle.h:51 check after w *= size. fill_rectangle fixes w=2, size=1, hence byte width w=2. The selected arm requires w != 2, prevented by those literal arguments. CLI tests execute this call with its opposite edge; input samples, motion vectors, and prediction modes cannot change its width or size.
libavcodec/h264_cavlc.c:1044#0 — This is the inlined rectangle.h:51 check after w *= size. fill_rectangle fixes w=2, size=4, hence byte width w=8. The selected arm requires w == 2, prevented by those literal arguments. CLI tests execute this call with its opposite edge; input samples, motion vectors, and prediction modes cannot change its width or size.
libavcodec/h264_cavlc.c:1161#0 — This is the inlined rectangle.h:51 check after w *= size. fill_rectangle fixes w=4, size=1, hence byte width w=4. The selected arm requires w == 2, prevented by those literal arguments. CLI tests execute this call with its opposite edge; input samples, motion vectors, and prediction modes cannot change its width or size.
libavcodec/h264_cavlc.c:1162#0 — This is the inlined rectangle.h:51 check after w *= size. fill_rectangle fixes w=4, size=1, hence byte width w=4. The selected arm requires w == 2, prevented by those literal arguments. CLI tests execute this call with its opposite edge; input samples, motion vectors, and prediction modes cannot change its width or size.
libavcodec/h264_cavlc.c:1166#0 — This is the inlined rectangle.h:51 check after w *= size. fill_rectangle fixes w=4, size=1, hence byte width w=4. The selected arm requires w == 2, prevented by those literal arguments. CLI tests execute this call with its opposite edge; input samples, motion vectors, and prediction modes cannot change its width or size.
libavcodec/h264_cavlc.c:1167#0 — This is the inlined rectangle.h:51 check after w *= size. fill_rectangle fixes w=4, size=1, hence byte width w=4. The selected arm requires w == 2, prevented by those literal arguments. CLI tests execute this call with its opposite edge; input samples, motion vectors, and prediction modes cannot change its width or size.
libavcodec/h264_cavlc.c:1168#0 — This is the inlined rectangle.h:51 check after w *= size. fill_rectangle fixes w=4, size=1, hence byte width w=4. The selected arm requires w == 2, prevented by those literal arguments. CLI tests execute this call with its opposite edge; input samples, motion vectors, and prediction modes cannot change its width or size.
libavcodec/h264_cavlc.c:625#0 — This is rectangle.h:51 in the decode_luma_residual inline instance for plane p=0. fill_rectangle fixes w=4 and size=1, so w *= size leaves w=4. The selected arm requires w == 2. Successful I16x16 4:4:4 decodes execute the call for every plane with the opposite edges 1, 3, and 5.
libavcodec/h264_cavlc.c:625#2 — This is rectangle.h:51 in the decode_luma_residual inline instance for plane p=1. fill_rectangle fixes w=4 and size=1, so w *= size leaves w=4. The selected arm requires w == 2. Successful I16x16 4:4:4 decodes execute the call for every plane with the opposite edges 1, 3, and 5.
libavcodec/h264_cavlc.c:625#4 — This is rectangle.h:51 in the decode_luma_residual inline instance for plane p=2. fill_rectangle fixes w=4 and size=1, so w *= size leaves w=4. The selected arm requires w == 2. Successful I16x16 4:4:4 decodes execute the call for every plane with the opposite edges 1, 3, and 5.
libavcodec/h264_cavlc.c:1123#1 — The first edge pair at this call is the inlined decode_luma_residual qscale ternary at line 601, p == 0 ? sl->qscale : sl->chroma_qp[p - 1], rather than the residual return-value check (the final pair). This selected edge requires p != 0, but the call passes literal p=0. Instrumented disassembly stores 0 immediately before testing p. Valid and deliberately corrupted luma residuals exercise the actual return-value check without changing that constant.
libavcodec/h264_cavlc.c:1128#0 — The first edge pair at this call is the inlined decode_luma_residual qscale ternary at line 601, p == 0 ? sl->qscale : sl->chroma_qp[p - 1]. This selected edge requires p == 0, but the call passes literal p=1. Instrumented disassembly stores 1 immediately before testing p. Successful 4:4:4 residuals and an invalid prefix in the Cb plane exercise both residual return outcomes; neither can change the plane argument.
libavcodec/h264_cavlc.c:1131#0 — The first edge pair at this call is the inlined decode_luma_residual qscale ternary at line 601, p == 0 ? sl->qscale : sl->chroma_qp[p - 1]. This selected edge requires p == 0, but the call passes literal p=2. Instrumented disassembly stores 2 immediately before testing p. Successful 4:4:4 residuals and an invalid prefix in the Cr plane exercise both residual return outcomes; neither can change the plane argument.
libavcodec/h264_cavlc.c:295#0 — This is the first test in the inlined ff_log2_c, libavutil/intmath.h:55: if (v & 0xffff0000). The selected arm requires nonzero upper 16 bits. LEVEL_TAB_BITS is 8, and the loop at line 294 restricts i to 0..255, so the argument v=2*i is 0..510 and its upper 16 bits are always zero. The later v & 0xff00 test can be true but belongs to the inline header, not this scored edge. Initializing the H.264 decoder executes the entire fixed table loop.
libavcodec/h264_cavlc.c:298#0 — This is the first test in the inlined ff_log2_c, libavutil/intmath.h:55: if (v & 0xffff0000). The selected arm requires nonzero upper 16 bits. The argument here is i, restricted to 0..255 by i < (1 << LEVEL_TAB_BITS) with LEVEL_TAB_BITS=8. Therefore the mask is always zero. No command-line option or bitstream changes the fixed initialization loop bounds.


H.264 slice CLI target audit (2026-10-19):

libavcodec/h264_slice.c:2308#0 — The only callers are the DXVA2 and VAAPI hardware decoders. CONFIG_H264_DXVA2_HWACCEL and CONFIG_H264_VAAPI_HWACCEL are both 0 in this build, so the CLI cannot call ff_h264_get_slice_type.

libavcodec/h264_slice.c:2308#1 — The only callers are the DXVA2 and VAAPI hardware decoders. CONFIG_H264_DXVA2_HWACCEL and CONFIG_H264_VAAPI_HWACCEL are both 0 in this build, so the CLI cannot call ff_h264_get_slice_type.

libavcodec/h264_slice.c:2308#2 — The only callers are the DXVA2 and VAAPI hardware decoders. CONFIG_H264_DXVA2_HWACCEL and CONFIG_H264_VAAPI_HWACCEL are both 0 in this build, so the CLI cannot call ff_h264_get_slice_type.

libavcodec/h264_slice.c:2308#3 — The only callers are the DXVA2 and VAAPI hardware decoders. CONFIG_H264_DXVA2_HWACCEL and CONFIG_H264_VAAPI_HWACCEL are both 0 in this build, so the CLI cannot call ff_h264_get_slice_type.

libavcodec/h264_slice.c:2308#4 — The only callers are the DXVA2 and VAAPI hardware decoders. CONFIG_H264_DXVA2_HWACCEL and CONFIG_H264_VAAPI_HWACCEL are both 0 in this build, so the CLI cannot call ff_h264_get_slice_type.

libavcodec/h264_slice.c:2308#5 — The only callers are the DXVA2 and VAAPI hardware decoders. CONFIG_H264_DXVA2_HWACCEL and CONFIG_H264_VAAPI_HWACCEL are both 0 in this build, so the CLI cannot call ff_h264_get_slice_type.

libavcodec/h264_slice.c:2335#0 — fill_filter_caches returns at IS_INTRA(mb_type) before this helper. The remaining successfully decoded macroblock types have a 16x16, 16x8, 8x16, or 8x8 partition bit, including direct and skip types. IS_INTER therefore holds and short-circuits IS_DIRECT in both inlined list calls. Alternating intra/direct B pictures and explicit single-list B pictures took only arms #1 and #5.

libavcodec/h264_slice.c:2335#2 — fill_filter_caches returns at IS_INTRA(mb_type) before this helper. The remaining successfully decoded macroblock types have a 16x16, 16x8, 8x16, or 8x8 partition bit, including direct and skip types. IS_INTER therefore holds and short-circuits IS_DIRECT in both inlined list calls. Alternating intra/direct B pictures and explicit single-list B pictures took only arms #1 and #5.

libavcodec/h264_slice.c:2335#3 — fill_filter_caches returns at IS_INTRA(mb_type) before this helper. The remaining successfully decoded macroblock types have a 16x16, 16x8, 8x16, or 8x8 partition bit, including direct and skip types. IS_INTER therefore holds and short-circuits IS_DIRECT in both inlined list calls. Alternating intra/direct B pictures and explicit single-list B pictures took only arms #1 and #5.

libavcodec/h264_slice.c:2335#4 — fill_filter_caches returns at IS_INTRA(mb_type) before this helper. The remaining successfully decoded macroblock types have a 16x16, 16x8, 8x16, or 8x8 partition bit, including direct and skip types. IS_INTER therefore holds and short-circuits IS_DIRECT in both inlined list calls. Alternating intra/direct B pictures and explicit single-list B pictures took only arms #1 and #5.

libavcodec/h264_slice.c:2335#6 — fill_filter_caches returns at IS_INTRA(mb_type) before this helper. The remaining successfully decoded macroblock types have a 16x16, 16x8, 8x16, or 8x8 partition bit, including direct and skip types. IS_INTER therefore holds and short-circuits IS_DIRECT in both inlined list calls. Alternating intra/direct B pictures and explicit single-list B pictures took only arms #1 and #5.

libavcodec/h264_slice.c:2335#7 — fill_filter_caches returns at IS_INTRA(mb_type) before this helper. The remaining successfully decoded macroblock types have a 16x16, 16x8, 8x16, or 8x8 partition bit, including direct and skip types. IS_INTER therefore holds and short-circuits IS_DIRECT in both inlined list calls. Alternating intra/direct B pictures and explicit single-list B pictures took only arms #1 and #5.

libavcodec/h264_slice.c:2377#0 — unable: decoded explicit list-0-only and list-1-only B pictures with filtering enabled. Both zero-fill call instances execute, but gcov takes only #1 and #3. The rectangle arguments are fixed at 4, 4, 8, 0, 4; I did not find an input that changes the remaining inline edges.

libavcodec/h264_slice.c:2377#2 — unable: decoded explicit list-0-only and list-1-only B pictures with filtering enabled. Both zero-fill call instances execute, but gcov takes only #1 and #3. The rectangle arguments are fixed at 4, 4, 8, 0, 4; I did not find an input that changes the remaining inline edges.

libavcodec/h264_slice.c:2199#0 — unable: tried duplicate IDRs, paired field slices, and a third field in a frame-threaded packet. The third field is rejected at the field-boundary condition instead. get_last_needed_nal includes every first_mb=0 VCL NAL in nals_needed, delaying setup_finished until the last such NAL; CHUNKS disables frame threading. I did not obtain setup_finished before this check.

libavcodec/h264_slice.c:2222#1 — This edge requires cur_pic_ptr == NULL while current_slice is nonzero. h264_field_start creates the picture before h264_slice_init increments current_slice. Clearing a completed picture uses ff_h264_field_end, which first resets current_slice to 0; a failed new picture start never increments it.

libavcodec/h264_slice.c:2226#1 — This edge also requires cur_pic_ptr == NULL with current_slice nonzero. Picture creation precedes the slice counter increment, and ff_h264_field_end resets current_slice before its picture is cleared. The condition is inside if (h->current_slice).

libavcodec/h264_slice.c:2226#5 — Reaching this operand requires a frame picture with first_field true. h264_field_start sets first_field from FIELD_PICTURE for a new picture, clears it for a completed complementary pair, and clears unmatched-picture pointers before starting a new picture. A retained frame picture has first_field false.

libavcodec/h264_slice.c:2248#0 — The failing assertion requires a nonzero queue offset while current_slice is 0. Successful queueing increments current_slice first. At a field boundary pending slices are executed, the contexts are swapped, and sl is explicitly set to h->slice_ctx before ff_h264_field_end resets current_slice.

libavcodec/h264_slice.c:2252#3 — decode_nal_units at h264dec.c:688 skips every ref_idc=0 non-SEI NAL when skip_frame >= AVDISCARD_NONREF. Such a slice cannot reach this duplicate skip condition. Reference B pictures with noref and bidir exercise the neighboring edges.

libavcodec/h264_slice.c:2288#0 — The enclosing current_slice != 0 requires a previously initialized picture: h264_field_start succeeds before the slice counter increments. ff_h264_field_end resets current_slice to 0 before the picture pointer is cleared, so later slices cannot have this combination.

libavcodec/h264_slice.c:2135#0 — The sole caller h264_attach_partitions is reached only for a successfully queued partition A. h264_parse_slice_id sets data_partitioning=1 before queueing can succeed; a failed parse has queued=NULL and never calls the attachment helper.

libavcodec/h264_slice.c:2139#0 — ff_h264_decode_seq_parameter_set rejects residual_color_transform_flag=1 with separate color planes are not supported, before installing the SPS. An accepted PPS/SPS therefore cannot enable this branch.

libavcodec/h264_slice.c:2624#0 — predict_field_decoding_flag is called only immediately after a completed MBAFF row, with mb_x reset to 0. mb_xy-1 is the padding cell of the preceding row. Macroblock decoding never assigns a slice number to padding, whose slice_table value stays 0xFFFF; slice_num is capped below that sentinel.

libavcodec/h264_slice.c:2646#1 — Both decode_slice loops validate the initial row through h264_slice_init and stop at mb_height. decode_finish_row is called before incrementing the completed row. Thus 16*(mb_y >> FIELD_PICTURE) is below pic_height, and optional deblock-border subtraction can only decrease top.

libavcodec/h264_slice.c:2022#1 — slice_num is assigned ++current_slice. current_slice starts at 0 and h264_slice_init rejects current_slice >= 0xFFFE before incrementing. The result is always in 1..0xFFFE and cannot be 0.

libavcodec/h264_slice.c:2037#1 — ff_h264_build_ref_list runs earlier and validates every active reference, including av_assert0(av_buffer_get_ref_count(parent->f->buf[0]) > 0). Missing references are replaced with a valid default or return an error before this loop; an active parent buffer cannot be NULL.

libavcodec/h264_slice.c:2693#0 — h264_frame_start computes block_offset[15] from pixel_shift and the current picture linesize. decode_slice reloads linesize from that same picture before asserting the same formula. SPS/dimension changes reinitialize the picture before slice decoding.

libavcodec/h264_slice.c:2701#5 — CONFIG_ERROR_RESILIENCE=1 and ff_h264_alloc_tables always calls ff_er_init, regardless of enable_er. ff_er_init requires a non-NULL error_status_table or returns ENOMEM; failed initialization stops before decode_slice. enable_er=0 only disables use of the table, not its allocation.

libavcodec/h264_slice.c:2702#0 — The inline av_clip negative-input edge requires resync_mb_x + resync_mb_y*mb_width < 0. h264_slice_init rejects out-of-range first_mb_addr before deriving these nonnegative coordinates. SPS dimensions pass av_image_check_size, preventing integer overflow of the macroblock index.

libavcodec/h264_slice.c:2755#1 — lf_x_start starts equal to mb_x. Within the CABAC row mb_x advances; at a row boundary both mb_x and lf_x_start reset to 0 together. Neither macroblock decoding nor the truncated-stream workaround moves mb_x behind the row start. Shortened CABAC inputs reach this condition but only its true arm.

libavcodec/h264_slice.c:2898#1 — This first short-circuit edge requires avctx->hwaccel != NULL. Every CONFIG_H264_*_HWACCEL is 0 in the instrumented and CLI builds, so hardware selection cannot install an H.264 hwaccel.

libavcodec/h264_slice.c:2906#1 — context_count is the same local value already checked at 2898. context_count < 1 returns before the assertion, so its context_count==0 edge cannot execute.

libavcodec/h264_slice.c:2906#2 — This assertion-failure edge requires the final queued slice to start at or beyond mb_height. h264_slice_init bounds first_mb_addr, derives mb_y, and returns success before queueing. Queued slices have not decoded yet; ff_h264_execute_decode_slices clears the queue after executing them.

libavcodec/h264_slice.c:2918#0 — context_count < 1 returns at 2898 and context_count==1 uses the preceding single-slice branch. This else block therefore has context_count > 1, so context_count > 0 cannot fail.

libavcodec/h264_slice.c:803#5 — SPS parsing accepts only depths 8..14 and PPS parsing rejects 11 and 13 before installing the PPS. All remaining depths (8, 9, 10, 12, 14) have switch cases. CLI tests for depths 11 and 13 stop at the PPS Unimplemented luma bit depth diagnostic and recover with a valid IDR.

libavcodec/h264_slice.c:490#0 — Without frame threading ff_thread_can_start_frame always returns 1. With frame threading, first-slice parsing asserts setup_finished is false and lookahead defers ff_thread_finish_setup until the last first_mb=0 VCL NAL. The queue rejects a new picture after setup; CHUNKS, which could preserve packet state, disables frame threading.

libavcodec/h264_slice.c:499#0 — SPS parsing caps references at H264_MAX_DPB_FRAMES=16, output selection bounds the delayed-picture queue at 16 (17 transiently), and release_unused_pictures runs before find_unused_picture. These retained pictures fit in the 36-entry DPB. Tests decode 40 pictures with 16 references and reorder depth 15 using one and three threads; allocation-limit errors occur earlier inside alloc_picture.

libavcodec/h264_slice.c:530#3 — This operand requires hwaccel != NULL after the film-grain predicates. All CONFIG_H264_*_HWACCEL values are 0, so the CLI can only use software H.264 decoding.

libavcodec/h264_slice.c:542#0 — unable: tried film-grain buffers, metadata-only decoding, maximum supported reference/reorder buffering, and -max_alloc 1048576 with a larger picture. The allocation limit fails at alloc_picture/get_buffer before ff_h264_ref_picture. The remaining ref-frame failure is allocator-dependent; I did not reproduce ENOMEM at this exact copy operation.

libavcodec/h264_slice.c:605#1 — backup_mb_border has exactly one caller, loop_filter at 2597, which passes the literal simple=0. Therefore !simple always holds and its first-operand short-circuit edge cannot execute.


H.264 thread-context and picture-allocation target audit (CLI only):

libavcodec/h264_slice.c:347#0 — Frame threading is disabled for thread_count <= 1 in ff_frame_thread_init. Packet submission rotates to a distinct worker before copying the previous worker; ff_thread_flush explicitly skips the update when its source is worker zero. The user-context update calls the separate ff_h264_update_thread_context_for_user callback, so no caller supplies dst == src here.

libavcodec/h264_slice.c:350#2 — This edge requires an initialized destination and a source with no active SPS. h264_slice_header_init requires a non-NULL SPS before setting context_initialized. Active SPS pointers propagate between workers and are never cleared during decoding or flushing; a source without an SPS can occur only before initialization has propagated to any destination.

libavcodec/h264_slice.c:356#1 — h264_init_ps sets width = 16 * mb_width, and thread updates copy both fields together. The earlier width inequality already short-circuits whenever mb_width differs; equal widths cannot reach a differing macroblock width.

libavcodec/h264_slice.c:357#1 — h264_init_ps sets height = 16 * mb_height, and thread updates copy both fields together. The earlier height inequality already short-circuits whenever mb_height differs; equal heights cannot reach a differing macroblock height.

libavcodec/h264_slice.c:358#1 — h264_slice_header_init requires a non-NULL active SPS before setting context_initialized. Decoding and flushing never clear that SPS; failed reinitialization clears context_initialized. The enclosing inited condition therefore rules out a NULL destination SPS.

libavcodec/h264_slice.c:411#3 — cur_pic_ptr is either NULL or assigned to an element returned from this context's DPB by h264_frame_start. Thread updates rebase into the destination DPB. No CLI input can make a non-NULL current-picture pointer fall below the source DPB.

libavcodec/h264_slice.c:411#5 — h264_frame_start bounds the picture index through find_unused_picture, and thread updates rebase within the destination DPB. A non-NULL current picture cannot point at or beyond DPB + H264_MAX_PICTURE_COUNT.

libavcodec/h264_slice.c:303#3 — short_ref and long_ref receive current-picture/short-reference DPB elements; delayed_pic receives the current DPB picture. Removing entries produces NULL, and thread updates rebase into the new DPB. There is no assignment of a non-NULL pointer below the source DPB to these arrays.

libavcodec/h264_slice.c:303#5 — The short, long, and delayed reference arrays contain only NULL or bounded DPB elements, inherited from h264_frame_start and other reference entries. They cannot contain a pointer at or beyond the source DPB end.

libavcodec/h264_slice.c:279#1 — h264_frame_start first releases unused pictures. SPS parsing caps references at 16, and output buffering retains at most 17 delayed pictures transiently; even their combined retention plus the current picture fits in the 36-element DPB, so find_unused_picture returns before exhausting the loop.

libavcodec/h264_slice.c:192#0 — h264_frame_start selects a DPB entry with f->buf[0] == NULL after release_unused_pictures. Software decoder picture data are buffer-owned, and failed get_buffer calls unref the frame. The selected frame cannot already have data[0] for this assertion to fail.

libavcodec/h264_slice.c:311#0 — color_frame is called only for software H.264 pictures. get_pixel_format selects planar YUV or planar GBR formats for all accepted SPS depths/chroma modes; hardware and metadata-only decoding explicitly skip color_frame. None of the available formats fails this planar assertion.

libavcodec/h264_slice.c:319#1 — SPS macroblock width is positive, and ff_get_buffer sets the picture width to at least the coded width (16 * mb_width). Cropping is retained as frame crop fields until output, after color_frame. Every luma/chroma plane therefore has positive bytes; this zero-width arm cannot execute.

libavcodec/h264_slice.c:321#1 — color_frame runs on the uncropped coded picture, whose width is at least 16; chroma subsampling reduces it at most to 8 samples. Display cropping cannot reduce the picture width before this function, so bytes cannot be less than 2.

libavcodec/h264_slice.c:216#0 — All CONFIG_H264_*_HWACCEL values are zero in this build. Without an H.264 hwaccel, ff_hwaccel_frame_priv_alloc returns 0 immediately, so its negative-return arm is unavailable through the CLI.

H.264 decoder CLI target audit (test_r0_temp.py): five of the 25 requested
branches were measured taken: 91#0, 971#0, 1014#1, 1146#4, and 1155#3.
The remaining targets are recorded below. The export failure is exercised
with real RLIMIT_DATA limits and a successful 128 MiB control invocation.

libavcodec/h264dec.c:115#1 — ffmpeg does not install AVCodecContext.draw_horiz_band. Codec-context allocation initializes it to NULL, there is no AVOption for installing a C callback, and fftools contains no assignment to it; the line 115 guard always returns.
libavcodec/h264dec.c:118#0 — The preceding if (!avctx->draw_horiz_band) returns at line 116: ffmpeg never installs this callback and no CLI option supplies it, so the field/slice_flags condition is never reached.
libavcodec/h264dec.c:118#1 — The preceding if (!avctx->draw_horiz_band) returns at line 116: ffmpeg never installs this callback and no CLI option supplies it, so the field/slice_flags condition is never reached.
libavcodec/h264dec.c:118#2 — The preceding if (!avctx->draw_horiz_band) returns at line 116: ffmpeg never installs this callback and no CLI option supplies it, so the field/slice_flags condition is never reached.
libavcodec/h264dec.c:118#3 — The preceding if (!avctx->draw_horiz_band) returns at line 116: ffmpeg never installs this callback and no CLI option supplies it, so the field/slice_flags condition is never reached.
libavcodec/h264dec.c:118#4 — The preceding if (!avctx->draw_horiz_band) returns at line 116: ffmpeg never installs this callback and no CLI option supplies it, so the field/slice_flags condition is never reached.
libavcodec/h264dec.c:118#5 — The preceding if (!avctx->draw_horiz_band) returns at line 116: ffmpeg never installs this callback and no CLI option supplies it, so the field/slice_flags condition is never reached.
libavcodec/h264dec.c:121#0 — The null draw_horiz_band callback makes line 115 return before this field-picture condition; ffmpeg has no callback installation path.
libavcodec/h264dec.c:121#1 — The null draw_horiz_band callback makes line 115 return before this field-picture condition; ffmpeg has no callback installation path.
libavcodec/h264dec.c:134#0 — The null draw_horiz_band callback makes line 115 return before the offset-initialization loop; ffmpeg has no callback installation path.
libavcodec/h264dec.c:134#1 — The null draw_horiz_band callback makes line 115 return before the offset-initialization loop; ffmpeg has no callback installation path.
libavcodec/h264dec.c:87#0 — unable: tried a damaged initial IDR, a damaged P picture with a decoded reference, and a damaged IDR following an unpaired reference field. Those reach concealment with non-NULL reference data (the last case takes 91#0). Also tried chunked B slices with a missing long-reference modification followed by abs_diff_pic_num overflow, which clears list-0 before default substitution. Both reorder diagnostics execute, but error_resilience.c:is_intra_more_likely selects spatial concealment when er.last_pic is absent, avoiding this callback on the newly damaged blocks. No CLI input in this session took the null-data arm.
libavcodec/h264dec.c:95#1 — The always-inlined fill_rectangle call fixes (w,h,stride,size)=(2,2,2,1). Its first width check in rectangle.h compares w*size==2, which always holds; branch #1 requires that check to fail. The instrumented object's disassembly confirms these constants and this comparison.
libavcodec/h264dec.c:97#0 — The always-inlined fill_rectangle call fixes (w,h,stride,size)=(4,4,8,1). Branch #0 is the first w*size==2 check's true arm; w*size is always 4. Decoder input changes val, not these caller arguments.
libavcodec/h264dec.c:98#0 — The always-inlined fill_rectangle call fixes (w,h,stride,size)=(4,4,8,4). Branch #0 is the first w*size==2 check's true arm; w*size is always 16. Decoder input changes the packed motion-vector value, not these caller arguments.
libavcodec/h264dec.c:66#1 — This edge requires avctx->priv_data == NULL. The only caller, libavformat/demux.c:has_decode_delay_been_guessed, first checks avcodec_is_open(sti->avctx). Opening the H.264 decoder allocates its nonzero priv_data_size in avcodec_open2 before successful initialization; allocation failure exits the open path. An unopened/null-private-data context short-circuits before calling this function.
libavcodec/h264dec.c:1022#1 — This edge requires h->avctx->hwaccel != NULL. Every CONFIG_H264_*_HWACCEL in this build's config_components.h is 0, and ffmpeg -hwaccels lists none. The available separate h264_v4l2m2m decoder does not execute h264dec.c:finalize_frame.
libavcodec/h264dec.c:1088#1 — The enclosing while (h->delayed_pic[0]) requires a non-NULL queue head and assigns it to out. The selection loop can replace out only with h->delayed_pic[i] after checking that pointer is non-NULL. Shifting the queue does not change the local out pointer, so if (out) cannot be false.
libavcodec/h264dec.c:1142#0 — This is the assertion-failure edge for buf_index > buf_size. decode_nal_units returns either a negative error or exactly buf_size at line 908, and line 1138 returns on the negative result. An end-sequence packet therefore reaches the assertion with buf_index == buf_size.
libavcodec/h264dec.c:1167#2 — This is the assertion-failure edge requiring pict->buf[0] == NULL and *got_frame != 0. The decode wrapper initializes got_frame to zero; finalize_frame sets it to 1 only after output_frame successfully av_frame_ref's the decoded picture into pict. Allocation failure returns before setting got_frame and before this assertion.


H.264 reference-list target audit (test_r0_temp.py): CLI streams exercise
maximum DPB capacity (16 frames / 32 fields), partial long references,
repeated conversions, overflow disposal at all long indices, malformed
reordering/MMCO codes, 67 MMCOs without END, non-IDR SPS dimension/depth/chroma
changes with one and three decoder threads, cropping, and gray B references.
The remaining edges below require states excluded by the decoder's callers
or maintained reference-list invariants. Assertion branch #0 is the failure
arm of av_assert0's if (!(cond)), not the ordinary successful check.

libavcodec/h264_refs.c:309#2 — ff_h264_decode_ref_pic_list_reordering() stops at op==3 and rejects op>2 at lines 444-455 before storing a modification; only op 0, 1, or 2 reaches this switch, so its default edge cannot execute.
libavcodec/h264_refs.c:366#2 — This edge requires a found reference with mismatching frame dimensions/format. h264_init_ps() in h264_slice.c checks coded dimensions, bit depth, chroma format and pixel format, then calls ff_h264_flush_change() before allocating a picture after an incompatible SPS change. That clears both reference lists. Mid-picture SPS changes are rejected by ff_h264_queue_decode_slice(). ff_get_buffer() allocates H.264 frames at coded dimensions, so changing output cropping does not create a mismatch either.
libavcodec/h264_refs.c:367#1 — The alternate log string requires i>=0 and mismatches_ref()==true. The h264_init_ps()/ff_h264_flush_change() checks described for 366#2 clear incompatible reference pictures before list construction; a missing reference instead selects the other string.
libavcodec/h264_refs.c:413#1 — A NULL default parent cannot reach this gray-replacement loop: a P slice uses only its own nonempty default; B lists contain the same reference-picture set in different orders, so if one has a gray reference both defaults are nonempty. Incompatible parents cannot be cleared at line 202 because SPS reinitialization flushes old references first. If a requested list entry and its default are absent, lines 394-408 return before the loop.
libavcodec/h264_refs.c:421#0 — This assertion fails only if a reference picture's owned AVBuffer has no references. List entries are copied from allocated DPB pictures whose AVFrame retains buf[0]; replacing a list entry copies another retained parent. No unreference operation occurs during this final list-validation loop. Allocation/ref-copy failures return before a parent with an unowned buffer can enter it.
libavcodec/h264_refs.c:150#0 — Assertion failure requires more than 32 sorted short pictures. h264_ps.c rejects ref_frame_count>H264_MAX_DPB_FRAMES (16); reference marking discards overflow before subsequent list construction. The two add_sorted() calls partition the POC range and cannot add more pictures than short_ref_count, which is at most 16.
libavcodec/h264_refs.c:157#0 — Assertion failure requires more than 32 entries. The SPS limit and marking overflow removal retain at most 16 total short/long pictures; build_def_list() emits at most two fields per picture. Short-to-long conversions remove the short entry before adding the long one, so they do not duplicate the picture in both lists.
libavcodec/h264_refs.c:163#1 — The unequal-length edge cannot occur: each B list uses both add_sorted() POC partitions over the same short references, merely reversing their order, then the same long references and picture_structure. build_def_list() emits the same matching fields for each list; lens[0] and lens[1] are equal, including empty and one-entry cases.
libavcodec/h264_refs.c:178#0 — Assertion failure requires more than 32 P-list entries. SPS parsing limits the DPB to 16 pictures and marking removes overflow; each picture contributes at most two fields, with short and long lists disjoint.
libavcodec/h264_refs.c:202#0 — A mismatching default reference requires incompatible decoded frame dimensions/format to coexist in the DPB. h264_init_ps() detects coded-size/depth/chroma/pixel-format changes and flushes both reference lists before allocating the new picture. Mid-picture SPS changes are rejected, and output cropping does not change the coded AVFrame dimensions used here.
libavcodec/h264_refs.c:129#1 — The dimension-mismatch edge is excluded by h264_init_ps()'s coded-size checks and ff_h264_flush_change() before new-picture allocation. ff_get_buffer() uses the coded H.264 dimensions; output cropping changes crop properties rather than DPB frame dimensions. Frame-thread context updates copy the source's picture state and corresponding references together.
libavcodec/h264_refs.c:129#3 — The other dimension-mismatch edge is excluded by the same coded-size checks in h264_init_ps(): incompatible references are flushed before allocation, and mid-picture SPS changes return an error before list construction. Cropping leaves the DPB's coded dimensions intact.
libavcodec/h264_refs.c:130#0 — The format-mismatch edge is prevented by h264_init_ps()'s pixel-format, bit-depth and chroma-format reinitialization checks, which flush incompatible references before allocating the new picture. ffmpeg's output pixel-format conversion happens after decoding and does not alter retained H.264 DPB AVFrames.
libavcodec/h264_refs.c:89#0 — Assertion failure would require index>=def_len. These callers supply 48-entry ref_list storage (or its remaining tail), while the SPS/marking bounds allow at most 16 retained pictures and 32 emitted fields across the short and long calls. This first-parity write cannot exhaust that storage.
libavcodec/h264_refs.c:94#0 — Assertion failure would require index>=def_len. The 48-entry ref_list storage and remaining-tail argument exceed the maximum 32 emitted fields from 16 retained pictures. The second-parity write obeys the same bound.
libavcodec/h264_refs.c:65#1 — Both callers are in build_def_list(). Their preceding while loops at lines 84 and 86 skip every NULL/nonmatching reference; the subsequent i<len check calls split_field_copy() with precisely the parity mask that already matched. No reference marking runs between that check and this copy, so match cannot be zero.
libavcodec/h264_refs.c:617#0 — All CLI marking callers require an allocated cur_pic_ptr, whose creation follows successful PPS/SPS selection and h264_init_ps(). Gap marking likewise follows that setup. Frame-thread updates reject a missing source SPS for an initialized context at h264_slice.c:350 and otherwise copy the SPS with the picture state. Parameter-set teardown runs after reference removal and does not call picture marking.
libavcodec/h264_refs.c:635#5 — The default opcode edge is blocked by ff_h264_decode_ref_pic_marking(): opcode>MMCO_LONG is rejected and nb_mmco excludes that entry, while MMCO_END breaks without being included. Even when parse errors are tolerated, only the valid prefix is executed. IDR marking synthesizes MMCO_LONG; sliding-window marking synthesizes MMCO_SHORT2UNUSED.
libavcodec/h264_refs.c:657#1 — Equality would require the picture returned by find_short() to already occupy long_ref[long_arg]. Every short-to-long conversion removes its short entry at line 660, and assigning the current picture long-term removes its short entry at lines 686-688. The fallback insertion at lines 746-749 rejects a current long_ref picture. Thus short and long reference lists cannot hold that same picture simultaneously; a repeated conversion reaches !pic instead.
libavcodec/h264_refs.c:662#1 — The NULL arm is blocked by line 642's !pic check, which continues the MMCO loop on NULL. Line 661 then assigns that known non-NULL pic directly to the long_ref slot immediately before this check, with no intervening call.
libavcodec/h264_refs.c:702#1 — An already-long current picture is removed from every matching long_ref slot by lines 692-699, using remove_long(...,0), before this comparison. If it was not long-term, no slot can contain it. The tested slot therefore cannot still equal cur_pic_ptr, even for repeated MMCO_LONG operations or complementary fields.
libavcodec/h264_refs.c:703#0 — The assertion-failure arm requires cur_pic_ptr->long_ref to remain set after lines 692-699 remove all slots containing that picture with ref_mask=0. remove_long() clears both the slot and long_ref flag when the whole picture is unreferenced. Every assignment of long_ref=1 also installs the corresponding slot, so the flag cannot survive that scan.
libavcodec/h264_refs.c:783#1 — Loop exhaustion requires all 16 long slots to be NULL despite long_ref_count>0 at line 781. MMCO_LONG/SHORT2LONG update the count when installing a slot; remove_long() decrements it when clearing a slot. The argument checks at lines 862-865 restrict installed indices to 0..15 (field LONG2UNUSED indices are halved). The count therefore guarantees an occupied slot and line 785 breaks before the loop exit; the overflow CLI test scans successively through slot 14 before finding one.


H.264 SPS/PPS target audit (test_r0_temp.py): all 11 CLI cases pass.
agent-target-check measures 568#1, 732#1, and 830#0 taken. GCC attributes
568's pair to direct_8x8_inference_flag and 830's pair to cabac; tests decode
complete pictures with those flags varied and assert the debug output and
all raw pixels. The remaining six targets are prevented as follows.

libavcodec/h264_ps.c:366#1 — get_ue_golomb_31() returns an entry from the uint8_t ff_ue_golomb_vlc_code table, whose values are 0..32 even for malformed/truncated codes. Adding 8 at line 359 gives 8..40, so the first operand bit_depth_luma < 8 cannot hold; no integer overflow is possible.
libavcodec/h264_ps.c:367#1 — Line 361 rejects unequal chroma/luma depths. Reaching this operand also requires both preceding luma operands at line 366 to be false, hence 8 <= bit_depth_luma <= 14 and bit_depth_chroma is equal to it. The chroma < 8 jump arm cannot hold.
libavcodec/h264_ps.c:367#2 — Line 361 enforces matching depths, and the preceding luma > 14 operand at line 366 short-circuits to failure before this operand whenever both depths exceed 14. Reaching the last operand therefore guarantees bit_depth_chroma <= 14, preventing its true fallthrough arm. CLI cases verify equal depths 15 are rejected at the luma check and unequal depths are rejected by line 361.
libavcodec/h264_ps.c:386#1 — MIN_LOG2_MAX_FRAME_NUM is 4, so this first operand tests log2_max_frame_num_minus4 < 0. get_ue_golomb_31() reads a uint8_t table entry in 0..32, including malformed-code sentinel 32, and cannot return a negative value. The CLI case with value 13 instead takes the upper-bound failure.
libavcodec/h264_ps.c:465#1 — get_ue_golomb() returns 0..8190 or AVERROR_INVALIDDATA. Valid height codes give at most 8191 map units, doubled at most to 16382 at line 457, below INT_MAX/16 (134217727). The negative error plus 1 is converted to unsigned by line 453's comparison with INT_MAX/2U and triggers height overflow before line 465; the oversized-height CLI case verifies this earlier rejection.
libavcodec/h264_ps.c:741#0 — The PPS obtains its SPS from ps->sps_list after line 732. H.264 assigns new entries only at line 586, after the SPS decoder's line 366 rejects luma depths above 14; profiles without explicit depth set it to 8 at line 381. ignore_truncation bypasses only the later overread failure, never the depth guard. No CLI option assigns a different SPS depth, so the PPS > 14 true arm cannot execute.


H.264 macroblock template target audit (test_r0_temp.py): 13 CLI cases pass,
checking exit status, empty error output, and every decoded raw pixel.
agent-target-check reports 0/11 requested arms taken. agent-gcov confirms
execution of every requested source line. The blockers below were established
from source, gcov JSON function ownership, the instrumented h264_mb.gcno
control-flow graph (gcov-dump -l), and h264_mb.o disassembly (objdump -dl).
These are the first tests inside always-inlined helpers, attributed by GCC
to their callers, rather than the surrounding macroblock conditions.
In particular, the pairs at 327 and 336 belong to hl_decode_mb_444_simple_8;
hl_decode_mb_444_complex has no branch pair on those two lines. The complex
copy's corresponding first tests are attributed to 328 and 337 instead.
Neither CLI options nor bitstream syntax change the literal helper arguments.

libavcodec/h264_mb_template.c:291#0 — The inlined fill_rectangle() first tests w == 2 (rectangle.h:51), after w *= size. This call fixes w=4 and size=1, so the fallthrough true arm is impossible; the instrumented complex function's block 20 always takes its jump edge to block 29.
libavcodec/h264_mb_template.c:297#1 — The inlined fill_rectangle() first tests w == 2 (rectangle.h:51). This call fixes w=2 and size=1, so the jump false arm is impossible; the instrumented complex function's block 57 always falls through to block 58. Negative reference indices skip the entire call at line 295, not this width test.
libavcodec/h264_mb_template.c:327#0 — This pair belongs to hl_decode_mb_444_simple_8, not hl_decode_mb_444_complex, in gcov JSON and the object's graph. Its inlined xchg_mb_border() first tests !simple in !simple && FRAME_MBAFF(h) (h264_mb.c:522). SIMPLE=1 is passed literally, so !simple is false and the fallthrough true arm cannot execute (block 10 -> 11); complex calls have their pair at line 328.
libavcodec/h264_mb_template.c:328#1 — hl_decode_mb_444_complex passes SIMPLE=0 literally to xchg_mb_border(). Its first test !simple (h264_mb.c:522) is always true, preventing the jump false arm (block 119 -> 125). FRAME_MBAFF(h) is a separate subsequent test, attributed to h264_mb.c:522.
libavcodec/h264_mb_template.c:336#0 — This pair belongs to hl_decode_mb_444_simple_8 in gcov JSON and the object's graph. xchg_mb_border() receives SIMPLE=1 literally, so its first !simple test at h264_mb.c:522 is false and cannot fall through (block 162 -> 163). The complex copy's pair is at line 337.
libavcodec/h264_mb_template.c:337#1 — hl_decode_mb_444_complex passes SIMPLE=0 literally to xchg_mb_border(). The first !simple test at h264_mb.c:522 is always true, so its jump false arm (block 271 -> 277) is impossible, irrespective of deblocking or MBAFF state.
libavcodec/h264_mb_template.c:81#0 — fill_rectangle() receives literal w=4 and size=1. Its first inlined check w == 2 at rectangle.h:51 is always false after w *= size, preventing the fallthrough true arm (hl_decode_mb_complex block 16 -> 17).
libavcodec/h264_mb_template.c:87#1 — fill_rectangle() receives literal w=2 and size=1. Its first inlined check w == 2 at rectangle.h:51 is always true, preventing the jump false arm (hl_decode_mb_complex block 53 -> 62). The ref >= 0 guard at line 85 only determines whether this call is entered.
libavcodec/h264_mb_template.c:156#1 — hl_decode_mb_complex passes literal SIMPLE=0 to xchg_mb_border(). Its first inlined !simple test at h264_mb.c:522 is always true, preventing the jump false arm (block 137 -> 143). The next FRAME_MBAFF(h) test has a different source attribution.
libavcodec/h264_mb_template.c:164#1 — hl_decode_mb_predict_luma() receives literal p=0 at line 165. Its first inlined conditional p == 0 ? sl->qscale : sl->chroma_qp[p - 1] at h264_mb.c:626 must select sl->qscale, preventing the jump p != 0 arm (hl_decode_mb_complex block 216 -> 218). The 4:4:4 helper uses variable planes but its call is at lines 331-333, not this pair.
libavcodec/h264_mb_template.c:169#1 — hl_decode_mb_complex passes literal SIMPLE=0 to xchg_mb_border(). Its first inlined !simple test at h264_mb.c:522 is always true, preventing the jump false arm (block 288 -> 294), independently of all stream-controlled fields.


H.264 picture ownership target audit: test_r0_temp.py has four complete CLI
pixel comparisons (one/three decoder threads, with/without film grain), plus
an assertion that this binary reports no hardware acceleration methods.
The stream decodes I/P/B/P pictures, drains reordered pictures at a new IDR,
and checks a different pixel value after reference reset. All five tests
pass. agent-gcov confirms that both grain-reference calls execute, all three
non-null/empty DPB replacement arms execute, and all three scored functions
are entered, but none of the ten requested arms is taken.

libavcodec/h264_picture.c:112#0 — This is the assertion-failure edge, requiring dst->f->buf[0] to be occupied. Both callers clear the destination with ff_h264_unref_picture() immediately before ff_h264_ref_picture(): h264_frame_start() for cur_pic and ff_h264_remove_all_refs() for last_pic_for_ec. The unref releases the AVFrame buffer before the assertion.
libavcodec/h264_picture.c:113#0 — This is the assertion-failure edge, requiring a source without a frame buffer. h264_frame_start() returns on alloc_picture() failure before calling ff_h264_ref_picture(); the other caller takes its source from the populated short-reference list. A failed picture allocation cannot pass this caller gate.
libavcodec/h264_picture.c:114#0 — This is the assertion-failure edge, requiring src->tf.f != src->f. alloc_picture() sets pic->tf.f = pic->f before obtaining its buffer; picture ref/replace operations likewise set dst->tf.f = dst->f. The CLI exposes no way to change these internal pointer identities.
libavcodec/h264_picture.c:123#0 — unable: exercised av_frame_ref(dst->f_grain, src->f_grain) with valid film-grain SEI, I/P/B pictures, IDR reset, and one/three frame threads. Also tried -max_alloc 32768, 65536, 131072, 262144, 524288, and 1048576 on an eight-picture grain stream with both thread counts. The four smaller limits fail earlier during stream/decoder setup (PPS/NAL splitting or output allocation); the two larger limits decode successfully. Could not selectively fail the small AVBufferRef allocation in this grain-reference call; genuine allocation failure remains possible.
libavcodec/h264_picture.c:139#1 — This is the first operand's short-circuit src->f == NULL arm, not the empty-buffer arm. h264_init_context() calls h264_init_pic() for every DPB entry and cur_pic, returning an error if either AVFrame allocation fails. Only initialized contexts reach ff_h264_update_thread_context(), the sole caller of ff_h264_replace_picture(); unref preserves the allocated AVFrame. Coverage takes arms 0, 2, and 3, but this NULL-frame arm is prevented by initialization.
libavcodec/h264_picture.c:144#0 — This is the assertion-failure edge, requiring src->tf.f != src->f after the populated-buffer guard. alloc_picture() assigns the matching ThreadFrame pointer before buffer allocation; ref/replace also assign matching destination pointers. Thread-context copying receives these initialized pictures, and the CLI cannot replace their internal pointers.
libavcodec/h264_picture.c:154#0 — unable: three-thread film-grain decoding executes av_frame_ref(dst->f_grain, src->f_grain) in ff_h264_replace_picture() successfully, including across IDR reset. The same eight-picture -max_alloc sweep at 32768 through 1048576 either fails before picture copying or succeeds; no grain-reference ENOMEM was induced. This is an allocation-failure path, not established as impossible.
libavcodec/h264_picture.c:206#0 — All CONFIG_H264_*_HWACCEL entries in config_components.h are zero, and ffmpeg -hwaccels reports no methods. No available decoder hardware configuration can set avctx->hwaccel, so this build cannot enter the hardware end_frame block through the CLI.
libavcodec/h264_picture.c:208#0 — The enclosing if (avctx->hwaccel) at line 206 cannot hold: this binary has no compiled H.264 hardware acceleration backend. The hardware callback and its negative-error test are never reached.
libavcodec/h264_picture.c:208#1 — The enclosing if (avctx->hwaccel) at line 206 cannot hold: this binary has no compiled H.264 hardware acceleration backend. The hardware callback and its nonnegative-error test are never reached.

### mc_dir_part chroma specialization, lines 257–259

The instrumented h264_mb.gcno associates branch pairs with these callers in order:
0–9 mc_part_444_complex; 10–19 mc_part_422_complex; 20–29 mc_part_420_complex;
30–39 mc_part_422_simple_16; 40–49 mc_part_420_simple_16; 50–59 mc_part_444_simple_8;
60–69 mc_part_422_simple_8; 70–79 mc_part_420_simple_8.
Each caller contains five inlined mc_dir_part calls. h264_mb_template.c defines CHROMA_IDC
as 1, 2 or 3 before including h264_mc_template.c, whose mc_part passes that constant
through mc_part_weighted/mc_part_std into mc_dir_part; input headers cannot change it.
The 32 CLI cases in test_r0_temp.py cover all eight specializations, standard and
explicit weighted L0/L1/bidirectional prediction, and interior/edge motion. They
verify every output byte. agent-gcov confirms all 40 feasible arms at line 257
and both emu outcomes in all ten yuv444 copies at line 259. All 100 requested
arms are excluded by the constant chroma guard, as detailed below.

libavcodec/h264_mb.c:257#1 — CHROMA_IDC is fixed at 3 in mc_part_444_complex (h264_mc_template.c:57,61); chroma_idc == 3 is always true, preventing this false/jump arm.
libavcodec/h264_mb.c:257#3 — CHROMA_IDC is fixed at 3 in mc_part_444_complex (h264_mc_template.c:57,61); chroma_idc == 3 is always true, preventing this false/jump arm.
libavcodec/h264_mb.c:257#5 — CHROMA_IDC is fixed at 3 in mc_part_444_complex (h264_mc_template.c:57,61); chroma_idc == 3 is always true, preventing this false/jump arm.
libavcodec/h264_mb.c:257#7 — CHROMA_IDC is fixed at 3 in mc_part_444_complex (h264_mc_template.c:57,61); chroma_idc == 3 is always true, preventing this false/jump arm.
libavcodec/h264_mb.c:257#9 — CHROMA_IDC is fixed at 3 in mc_part_444_complex (h264_mc_template.c:57,61); chroma_idc == 3 is always true, preventing this false/jump arm.
libavcodec/h264_mb.c:257#10 — CHROMA_IDC is fixed at 2 in mc_part_422_complex (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#12 — CHROMA_IDC is fixed at 2 in mc_part_422_complex (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#14 — CHROMA_IDC is fixed at 2 in mc_part_422_complex (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#16 — CHROMA_IDC is fixed at 2 in mc_part_422_complex (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#18 — CHROMA_IDC is fixed at 2 in mc_part_422_complex (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#20 — CHROMA_IDC is fixed at 1 in mc_part_420_complex (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#22 — CHROMA_IDC is fixed at 1 in mc_part_420_complex (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#24 — CHROMA_IDC is fixed at 1 in mc_part_420_complex (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#26 — CHROMA_IDC is fixed at 1 in mc_part_420_complex (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#28 — CHROMA_IDC is fixed at 1 in mc_part_420_complex (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#30 — CHROMA_IDC is fixed at 2 in mc_part_422_simple_16 (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#32 — CHROMA_IDC is fixed at 2 in mc_part_422_simple_16 (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#34 — CHROMA_IDC is fixed at 2 in mc_part_422_simple_16 (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#36 — CHROMA_IDC is fixed at 2 in mc_part_422_simple_16 (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#38 — CHROMA_IDC is fixed at 2 in mc_part_422_simple_16 (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#40 — CHROMA_IDC is fixed at 1 in mc_part_420_simple_16 (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#42 — CHROMA_IDC is fixed at 1 in mc_part_420_simple_16 (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#44 — CHROMA_IDC is fixed at 1 in mc_part_420_simple_16 (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#46 — CHROMA_IDC is fixed at 1 in mc_part_420_simple_16 (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#48 — CHROMA_IDC is fixed at 1 in mc_part_420_simple_16 (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#51 — CHROMA_IDC is fixed at 3 in mc_part_444_simple_8 (h264_mc_template.c:57,61); chroma_idc == 3 is always true, preventing this false/jump arm.
libavcodec/h264_mb.c:257#53 — CHROMA_IDC is fixed at 3 in mc_part_444_simple_8 (h264_mc_template.c:57,61); chroma_idc == 3 is always true, preventing this false/jump arm.
libavcodec/h264_mb.c:257#55 — CHROMA_IDC is fixed at 3 in mc_part_444_simple_8 (h264_mc_template.c:57,61); chroma_idc == 3 is always true, preventing this false/jump arm.
libavcodec/h264_mb.c:257#57 — CHROMA_IDC is fixed at 3 in mc_part_444_simple_8 (h264_mc_template.c:57,61); chroma_idc == 3 is always true, preventing this false/jump arm.
libavcodec/h264_mb.c:257#59 — CHROMA_IDC is fixed at 3 in mc_part_444_simple_8 (h264_mc_template.c:57,61); chroma_idc == 3 is always true, preventing this false/jump arm.
libavcodec/h264_mb.c:257#60 — CHROMA_IDC is fixed at 2 in mc_part_422_simple_8 (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#62 — CHROMA_IDC is fixed at 2 in mc_part_422_simple_8 (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#64 — CHROMA_IDC is fixed at 2 in mc_part_422_simple_8 (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#66 — CHROMA_IDC is fixed at 2 in mc_part_422_simple_8 (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#68 — CHROMA_IDC is fixed at 2 in mc_part_422_simple_8 (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#70 — CHROMA_IDC is fixed at 1 in mc_part_420_simple_8 (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#72 — CHROMA_IDC is fixed at 1 in mc_part_420_simple_8 (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#74 — CHROMA_IDC is fixed at 1 in mc_part_420_simple_8 (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#76 — CHROMA_IDC is fixed at 1 in mc_part_420_simple_8 (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:257#78 — CHROMA_IDC is fixed at 1 in mc_part_420_simple_8 (h264_mc_template.c:57,61); chroma_idc == 3 is always false, preventing this true/fallthrough arm.
libavcodec/h264_mb.c:259#10 — mc_part_422_complex passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#11 — mc_part_422_complex passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#12 — mc_part_422_complex passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#13 — mc_part_422_complex passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#14 — mc_part_422_complex passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#15 — mc_part_422_complex passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#16 — mc_part_422_complex passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#17 — mc_part_422_complex passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#18 — mc_part_422_complex passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#19 — mc_part_422_complex passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#20 — mc_part_420_complex passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#21 — mc_part_420_complex passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#22 — mc_part_420_complex passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#23 — mc_part_420_complex passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#24 — mc_part_420_complex passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#25 — mc_part_420_complex passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#26 — mc_part_420_complex passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#27 — mc_part_420_complex passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#28 — mc_part_420_complex passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#29 — mc_part_420_complex passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#30 — mc_part_422_simple_16 passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#31 — mc_part_422_simple_16 passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#32 — mc_part_422_simple_16 passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#33 — mc_part_422_simple_16 passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#34 — mc_part_422_simple_16 passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#35 — mc_part_422_simple_16 passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#36 — mc_part_422_simple_16 passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#37 — mc_part_422_simple_16 passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#38 — mc_part_422_simple_16 passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#39 — mc_part_422_simple_16 passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#40 — mc_part_420_simple_16 passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#41 — mc_part_420_simple_16 passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#42 — mc_part_420_simple_16 passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#43 — mc_part_420_simple_16 passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#44 — mc_part_420_simple_16 passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#45 — mc_part_420_simple_16 passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#46 — mc_part_420_simple_16 passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#47 — mc_part_420_simple_16 passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#48 — mc_part_420_simple_16 passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#49 — mc_part_420_simple_16 passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#60 — mc_part_422_simple_8 passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#61 — mc_part_422_simple_8 passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#62 — mc_part_422_simple_8 passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#63 — mc_part_422_simple_8 passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#64 — mc_part_422_simple_8 passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#65 — mc_part_422_simple_8 passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#66 — mc_part_422_simple_8 passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#67 — mc_part_422_simple_8 passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#68 — mc_part_422_simple_8 passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#69 — mc_part_422_simple_8 passes constant CHROMA_IDC=2; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#70 — mc_part_420_simple_8 passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#71 — mc_part_420_simple_8 passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#72 — mc_part_420_simple_8 passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#73 — mc_part_420_simple_8 passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#74 — mc_part_420_simple_8 passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#75 — mc_part_420_simple_8 passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#76 — mc_part_420_simple_8 passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#77 — mc_part_420_simple_8 passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#78 — mc_part_420_simple_8 passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.
libavcodec/h264_mb.c:259#79 — mc_part_420_simple_8 passes constant CHROMA_IDC=1; the enclosing chroma_idc == 3 check at line 257 is always false, so this emu test is never reached.

### xchg_mb_border targets at lines 580-590

Verified with agent-target-check (36 passing CLI tests, 0/96 target arms) and agent-gcov run/show. The tests decode exact constant pixels at left, interior, and right macroblocks for 4:2:0, 4:2:2, and 4:4:4; 8/10-bit; progressive and both MBAFF coding modes; ordinary and lossless QP. All five reconstruction templates execute. Read-only gcov-dump confirms that branch pairs 0-3 belong to hl_decode_mb_444_complex, 4-7 to hl_decode_mb_complex, 8-11 to hl_decode_mb_simple_16, 12-15 to hl_decode_mb_444_simple_8, and 16-19 to hl_decode_mb_simple_8, with two border exchanges per template. The enclosing chroma444 test is h264_mb.c:571; fixed call arguments are in h264_mb_template.c:155-156,168-169 (chroma444=0) and :327-328,336-337 (chroma444=1). SIMPLE templates fix PIXEL_SHIFT=(BITS >> 4) at h264_mb_template.c:25-30; the macro tests pixel_shift at h264_mb.c:547.

libavcodec/h264_mb.c:580#4 — hl_decode_mb_complex passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:580#5 — hl_decode_mb_complex passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:580#6 — hl_decode_mb_complex passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:580#7 — hl_decode_mb_complex passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:580#8 — hl_decode_mb_simple_16 passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:580#9 — hl_decode_mb_simple_16 passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:580#10 — hl_decode_mb_simple_16 passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:580#11 — hl_decode_mb_simple_16 passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:580#16 — hl_decode_mb_simple_8 passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:580#17 — hl_decode_mb_simple_8 passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:580#18 — hl_decode_mb_simple_8 passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:580#19 — hl_decode_mb_simple_8 passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:581#4 — hl_decode_mb_complex passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:581#5 — hl_decode_mb_complex passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:581#6 — hl_decode_mb_complex passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:581#7 — hl_decode_mb_complex passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:581#8 — hl_decode_mb_simple_16 passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:581#9 — hl_decode_mb_simple_16 passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:581#10 — hl_decode_mb_simple_16 passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:581#11 — hl_decode_mb_simple_16 passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:581#12 — hl_decode_mb_444_simple_8 fixes pixel_shift=(8 >> 4)=0; the XCHG pixel_shift test at h264_mb.c:547 cannot take its true/fallthrough arm.
libavcodec/h264_mb.c:581#14 — hl_decode_mb_444_simple_8 fixes pixel_shift=(8 >> 4)=0; the XCHG pixel_shift test at h264_mb.c:547 cannot take its true/fallthrough arm.
libavcodec/h264_mb.c:581#16 — hl_decode_mb_simple_8 passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:581#17 — hl_decode_mb_simple_8 passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:581#18 — hl_decode_mb_simple_8 passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:581#19 — hl_decode_mb_simple_8 passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:582#4 — hl_decode_mb_complex passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:582#5 — hl_decode_mb_complex passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:582#6 — hl_decode_mb_complex passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:582#7 — hl_decode_mb_complex passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:582#8 — hl_decode_mb_simple_16 passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:582#9 — hl_decode_mb_simple_16 passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:582#10 — hl_decode_mb_simple_16 passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:582#11 — hl_decode_mb_simple_16 passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:582#12 — hl_decode_mb_444_simple_8 fixes pixel_shift=(8 >> 4)=0; the XCHG pixel_shift test at h264_mb.c:547 cannot take its true/fallthrough arm.
libavcodec/h264_mb.c:582#14 — hl_decode_mb_444_simple_8 fixes pixel_shift=(8 >> 4)=0; the XCHG pixel_shift test at h264_mb.c:547 cannot take its true/fallthrough arm.
libavcodec/h264_mb.c:582#16 — hl_decode_mb_simple_8 passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:582#17 — hl_decode_mb_simple_8 passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:582#18 — hl_decode_mb_simple_8 passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:582#19 — hl_decode_mb_simple_8 passes constant chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false, so this branch is never reached.
libavcodec/h264_mb.c:585#0 — hl_decode_mb_444_complex passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:585#1 — hl_decode_mb_444_complex passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:585#2 — hl_decode_mb_444_complex passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:585#3 — hl_decode_mb_444_complex passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:585#12 — hl_decode_mb_444_simple_8 passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:585#13 — hl_decode_mb_444_simple_8 passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:585#14 — hl_decode_mb_444_simple_8 passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:585#15 — hl_decode_mb_444_simple_8 passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:586#0 — hl_decode_mb_444_complex passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:586#1 — hl_decode_mb_444_complex passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:586#2 — hl_decode_mb_444_complex passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:586#3 — hl_decode_mb_444_complex passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:586#9 — hl_decode_mb_simple_16 fixes pixel_shift=(16 >> 4)=1; the XCHG pixel_shift test at h264_mb.c:547 cannot take its false/jump arm.
libavcodec/h264_mb.c:586#11 — hl_decode_mb_simple_16 fixes pixel_shift=(16 >> 4)=1; the XCHG pixel_shift test at h264_mb.c:547 cannot take its false/jump arm.
libavcodec/h264_mb.c:586#12 — hl_decode_mb_444_simple_8 passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:586#13 — hl_decode_mb_444_simple_8 passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:586#14 — hl_decode_mb_444_simple_8 passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:586#15 — hl_decode_mb_444_simple_8 passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:586#16 — hl_decode_mb_simple_8 fixes pixel_shift=(8 >> 4)=0; the XCHG pixel_shift test at h264_mb.c:547 cannot take its true/fallthrough arm.
libavcodec/h264_mb.c:586#18 — hl_decode_mb_simple_8 fixes pixel_shift=(8 >> 4)=0; the XCHG pixel_shift test at h264_mb.c:547 cannot take its true/fallthrough arm.
libavcodec/h264_mb.c:587#0 — hl_decode_mb_444_complex passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:587#1 — hl_decode_mb_444_complex passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:587#2 — hl_decode_mb_444_complex passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:587#3 — hl_decode_mb_444_complex passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:587#9 — hl_decode_mb_simple_16 fixes pixel_shift=(16 >> 4)=1; the XCHG pixel_shift test at h264_mb.c:547 cannot take its false/jump arm.
libavcodec/h264_mb.c:587#11 — hl_decode_mb_simple_16 fixes pixel_shift=(16 >> 4)=1; the XCHG pixel_shift test at h264_mb.c:547 cannot take its false/jump arm.
libavcodec/h264_mb.c:587#12 — hl_decode_mb_444_simple_8 passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:587#13 — hl_decode_mb_444_simple_8 passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:587#14 — hl_decode_mb_444_simple_8 passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:587#15 — hl_decode_mb_444_simple_8 passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:587#16 — hl_decode_mb_simple_8 fixes pixel_shift=(8 >> 4)=0; the XCHG pixel_shift test at h264_mb.c:547 cannot take its true/fallthrough arm.
libavcodec/h264_mb.c:587#18 — hl_decode_mb_simple_8 fixes pixel_shift=(8 >> 4)=0; the XCHG pixel_shift test at h264_mb.c:547 cannot take its true/fallthrough arm.
libavcodec/h264_mb.c:589#0 — hl_decode_mb_444_complex passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:589#1 — hl_decode_mb_444_complex passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:589#2 — hl_decode_mb_444_complex passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:589#3 — hl_decode_mb_444_complex passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:589#9 — hl_decode_mb_simple_16 fixes pixel_shift=(16 >> 4)=1; the XCHG pixel_shift test at h264_mb.c:547 cannot take its false/jump arm.
libavcodec/h264_mb.c:589#11 — hl_decode_mb_simple_16 fixes pixel_shift=(16 >> 4)=1; the XCHG pixel_shift test at h264_mb.c:547 cannot take its false/jump arm.
libavcodec/h264_mb.c:589#12 — hl_decode_mb_444_simple_8 passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:589#13 — hl_decode_mb_444_simple_8 passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:589#14 — hl_decode_mb_444_simple_8 passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:589#15 — hl_decode_mb_444_simple_8 passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:589#16 — hl_decode_mb_simple_8 fixes pixel_shift=(8 >> 4)=0; the XCHG pixel_shift test at h264_mb.c:547 cannot take its true/fallthrough arm.
libavcodec/h264_mb.c:589#18 — hl_decode_mb_simple_8 fixes pixel_shift=(8 >> 4)=0; the XCHG pixel_shift test at h264_mb.c:547 cannot take its true/fallthrough arm.
libavcodec/h264_mb.c:590#0 — hl_decode_mb_444_complex passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:590#1 — hl_decode_mb_444_complex passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:590#2 — hl_decode_mb_444_complex passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:590#3 — hl_decode_mb_444_complex passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:590#9 — hl_decode_mb_simple_16 fixes pixel_shift=(16 >> 4)=1; the XCHG pixel_shift test at h264_mb.c:547 cannot take its false/jump arm.
libavcodec/h264_mb.c:590#11 — hl_decode_mb_simple_16 fixes pixel_shift=(16 >> 4)=1; the XCHG pixel_shift test at h264_mb.c:547 cannot take its false/jump arm.
libavcodec/h264_mb.c:590#12 — hl_decode_mb_444_simple_8 passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:590#13 — hl_decode_mb_444_simple_8 passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:590#14 — hl_decode_mb_444_simple_8 passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:590#15 — hl_decode_mb_444_simple_8 passes constant chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) at h264_mb.c:571 is true, so its non-444 else block is never reached.
libavcodec/h264_mb.c:590#16 — hl_decode_mb_simple_8 fixes pixel_shift=(8 >> 4)=0; the XCHG pixel_shift test at h264_mb.c:547 cannot take its true/fallthrough arm.
libavcodec/h264_mb.c:590#18 — hl_decode_mb_simple_8 fixes pixel_shift=(8 >> 4)=0; the XCHG pixel_shift test at h264_mb.c:547 cannot take its true/fallthrough arm.


H.264 xchg_mb_border targets at lines 567-576 (test_r0_temp.py)

agent-target-check: 36 passed, 0 failed, 0/93 exact target arms taken.
The tests use the ffmpeg CLI and assert exit status, empty error output,
and every decoded pixel. They cover 4:2:0/4:2:2/4:4:4, 8/10 bits,
progressive/MBAFF frame/MBAFF field pictures, and ordinary/lossless QP.
agent-gcov run/show confirms every target source line executes, both arms
of the top-left and right-neighbor guards execute, and all five macroblock
reconstruction templates execute. The missing arms are fixed-argument edges.

Read-only gcov-dump inspection of the instrumented h264_mb.gcno confirms
function/source-block order: hl_decode_mb_444_complex, hl_decode_mb_complex,
hl_decode_mb_simple_16, hl_decode_mb_444_simple_8, hl_decode_mb_simple_8.
Each function contains two border exchanges. At 567/571/572/573/574 each
function contributes four branches; at 576 each contributes twelve:
for each exchange, if(pixel_shift), then the high-bit-depth if(xchg), then
the 8-bit else-if(xchg). Thus branch IDs include deliberately retained
constant-condition tests and tests inside blocks skipped by fixed arguments.
The exact source checks preventing each of the 93 target arms follow.

libavcodec/h264_mb.c:567#9 — hl_decode_mb_simple_16 fixes PIXEL_SHIFT=(BITS >> 4)=1 at h264_mb_template.c:25-30; the macro if (pixel_shift) at h264_mb.c:547 cannot take its jump (pixel_shift == 0) arm.
libavcodec/h264_mb.c:567#11 — hl_decode_mb_simple_16 fixes PIXEL_SHIFT=(BITS >> 4)=1 at h264_mb_template.c:25-30; the macro if (pixel_shift) at h264_mb.c:547 cannot take its jump (pixel_shift == 0) arm.
libavcodec/h264_mb.c:567#12 — hl_decode_mb_444_simple_8 fixes PIXEL_SHIFT=(BITS >> 4)=0 at h264_mb_template.c:25-30; the macro if (pixel_shift) at h264_mb.c:547 cannot take its fallthrough (pixel_shift != 0) arm.
libavcodec/h264_mb.c:567#14 — hl_decode_mb_444_simple_8 fixes PIXEL_SHIFT=(BITS >> 4)=0 at h264_mb_template.c:25-30; the macro if (pixel_shift) at h264_mb.c:547 cannot take its fallthrough (pixel_shift != 0) arm.
libavcodec/h264_mb.c:567#16 — hl_decode_mb_simple_8 fixes PIXEL_SHIFT=(BITS >> 4)=0 at h264_mb_template.c:25-30; the macro if (pixel_shift) at h264_mb.c:547 cannot take its fallthrough (pixel_shift != 0) arm.
libavcodec/h264_mb.c:567#18 — hl_decode_mb_simple_8 fixes PIXEL_SHIFT=(BITS >> 4)=0 at h264_mb_template.c:25-30; the macro if (pixel_shift) at h264_mb.c:547 cannot take its fallthrough (pixel_shift != 0) arm.
libavcodec/h264_mb.c:571#1 — hl_decode_mb_444_complex passes literal chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) cannot take the false/jump arm.
libavcodec/h264_mb.c:571#3 — hl_decode_mb_444_complex passes literal chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) cannot take the false/jump arm.
libavcodec/h264_mb.c:571#4 — hl_decode_mb_complex passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; if (chroma444) cannot take the true/fallthrough arm.
libavcodec/h264_mb.c:571#6 — hl_decode_mb_complex passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; if (chroma444) cannot take the true/fallthrough arm.
libavcodec/h264_mb.c:571#8 — hl_decode_mb_simple_16 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; if (chroma444) cannot take the true/fallthrough arm.
libavcodec/h264_mb.c:571#10 — hl_decode_mb_simple_16 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; if (chroma444) cannot take the true/fallthrough arm.
libavcodec/h264_mb.c:571#13 — hl_decode_mb_444_simple_8 passes literal chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) cannot take the false/jump arm.
libavcodec/h264_mb.c:571#15 — hl_decode_mb_444_simple_8 passes literal chroma444=1 at h264_mb_template.c:327-328,336-337; if (chroma444) cannot take the false/jump arm.
libavcodec/h264_mb.c:571#16 — hl_decode_mb_simple_8 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; if (chroma444) cannot take the true/fallthrough arm.
libavcodec/h264_mb.c:571#18 — hl_decode_mb_simple_8 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; if (chroma444) cannot take the true/fallthrough arm.
libavcodec/h264_mb.c:572#4 — hl_decode_mb_complex passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:572#5 — hl_decode_mb_complex passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:572#6 — hl_decode_mb_complex passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:572#7 — hl_decode_mb_complex passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:572#8 — hl_decode_mb_simple_16 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:572#9 — hl_decode_mb_simple_16 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:572#10 — hl_decode_mb_simple_16 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:572#11 — hl_decode_mb_simple_16 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:572#16 — hl_decode_mb_simple_8 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:572#17 — hl_decode_mb_simple_8 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:572#18 — hl_decode_mb_simple_8 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:572#19 — hl_decode_mb_simple_8 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:573#4 — hl_decode_mb_complex passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:573#5 — hl_decode_mb_complex passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:573#6 — hl_decode_mb_complex passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:573#7 — hl_decode_mb_complex passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:573#8 — hl_decode_mb_simple_16 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:573#9 — hl_decode_mb_simple_16 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:573#10 — hl_decode_mb_simple_16 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:573#11 — hl_decode_mb_simple_16 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:573#12 — hl_decode_mb_444_simple_8 fixes PIXEL_SHIFT=0 at h264_mb_template.c:25-30; the XCHG macro if (pixel_shift) at h264_mb.c:547 cannot enter its high-bit-depth fallthrough arm.
libavcodec/h264_mb.c:573#14 — hl_decode_mb_444_simple_8 fixes PIXEL_SHIFT=0 at h264_mb_template.c:25-30; the XCHG macro if (pixel_shift) at h264_mb.c:547 cannot enter its high-bit-depth fallthrough arm.
libavcodec/h264_mb.c:573#16 — hl_decode_mb_simple_8 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:573#17 — hl_decode_mb_simple_8 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:573#18 — hl_decode_mb_simple_8 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:573#19 — hl_decode_mb_simple_8 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:574#4 — hl_decode_mb_complex passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:574#5 — hl_decode_mb_complex passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:574#6 — hl_decode_mb_complex passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:574#7 — hl_decode_mb_complex passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:574#8 — hl_decode_mb_simple_16 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:574#9 — hl_decode_mb_simple_16 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:574#10 — hl_decode_mb_simple_16 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:574#11 — hl_decode_mb_simple_16 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:574#12 — hl_decode_mb_444_simple_8 fixes PIXEL_SHIFT=0 at h264_mb_template.c:25-30; the XCHG macro if (pixel_shift) at h264_mb.c:547 cannot enter its high-bit-depth fallthrough arm.
libavcodec/h264_mb.c:574#14 — hl_decode_mb_444_simple_8 fixes PIXEL_SHIFT=0 at h264_mb_template.c:25-30; the XCHG macro if (pixel_shift) at h264_mb.c:547 cannot enter its high-bit-depth fallthrough arm.
libavcodec/h264_mb.c:574#16 — hl_decode_mb_simple_8 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:574#17 — hl_decode_mb_simple_8 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:574#18 — hl_decode_mb_simple_8 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:574#19 — hl_decode_mb_simple_8 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:576#3 — hl_decode_mb_444_complex passes literal xchg=1 at h264_mb_template.c:327-328; this inner if (xchg) in XCHG requires xchg == 0 for the scored arm.
libavcodec/h264_mb.c:576#5 — hl_decode_mb_444_complex passes literal xchg=1 at h264_mb_template.c:327-328; this else if (xchg) in XCHG requires xchg == 0 for the scored arm.
libavcodec/h264_mb.c:576#8 — hl_decode_mb_444_complex passes literal xchg=0 at h264_mb_template.c:336-337; this inner if (xchg) in XCHG requires xchg != 0 for the scored arm.
libavcodec/h264_mb.c:576#10 — hl_decode_mb_444_complex passes literal xchg=0 at h264_mb_template.c:336-337; this else if (xchg) in XCHG requires xchg != 0 for the scored arm.
libavcodec/h264_mb.c:576#12 — hl_decode_mb_complex passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:576#13 — hl_decode_mb_complex passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:576#14 — hl_decode_mb_complex passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:576#15 — hl_decode_mb_complex passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:576#16 — hl_decode_mb_complex passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:576#17 — hl_decode_mb_complex passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:576#18 — hl_decode_mb_complex passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:576#19 — hl_decode_mb_complex passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:576#20 — hl_decode_mb_complex passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:576#21 — hl_decode_mb_complex passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:576#22 — hl_decode_mb_complex passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:576#23 — hl_decode_mb_complex passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:576#24 — hl_decode_mb_simple_16 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:576#25 — hl_decode_mb_simple_16 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:576#26 — hl_decode_mb_simple_16 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:576#27 — hl_decode_mb_simple_16 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:576#28 — hl_decode_mb_simple_16 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:576#29 — hl_decode_mb_simple_16 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:576#30 — hl_decode_mb_simple_16 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:576#31 — hl_decode_mb_simple_16 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:576#32 — hl_decode_mb_simple_16 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:576#33 — hl_decode_mb_simple_16 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:576#34 — hl_decode_mb_simple_16 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:576#35 — hl_decode_mb_simple_16 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.
libavcodec/h264_mb.c:576#36 — hl_decode_mb_444_simple_8 fixes PIXEL_SHIFT=0 at h264_mb_template.c:25-30; the XCHG macro if (pixel_shift) cannot enter its high-bit-depth fallthrough arm.
libavcodec/h264_mb.c:576#38 — hl_decode_mb_444_simple_8 fixes PIXEL_SHIFT=0; the outer if (pixel_shift) at h264_mb.c:547 skips the high-bit-depth inner if (xchg), so neither arm of that inner test can execute.
libavcodec/h264_mb.c:576#39 — hl_decode_mb_444_simple_8 fixes PIXEL_SHIFT=0; the outer if (pixel_shift) at h264_mb.c:547 skips the high-bit-depth inner if (xchg), so neither arm of that inner test can execute.
libavcodec/h264_mb.c:576#41 — hl_decode_mb_444_simple_8 passes literal xchg=1 at h264_mb_template.c:327-328; this else if (xchg) in XCHG requires xchg == 0 for the scored arm.
libavcodec/h264_mb.c:576#42 — hl_decode_mb_444_simple_8 fixes PIXEL_SHIFT=0 at h264_mb_template.c:25-30; the XCHG macro if (pixel_shift) cannot enter its high-bit-depth fallthrough arm.
libavcodec/h264_mb.c:576#44 — hl_decode_mb_444_simple_8 fixes PIXEL_SHIFT=0; the outer if (pixel_shift) at h264_mb.c:547 skips the high-bit-depth inner if (xchg), so neither arm of that inner test can execute.
libavcodec/h264_mb.c:576#45 — hl_decode_mb_444_simple_8 fixes PIXEL_SHIFT=0; the outer if (pixel_shift) at h264_mb.c:547 skips the high-bit-depth inner if (xchg), so neither arm of that inner test can execute.
libavcodec/h264_mb.c:576#46 — hl_decode_mb_444_simple_8 passes literal xchg=0 at h264_mb_template.c:336-337; this else if (xchg) in XCHG requires xchg != 0 for the scored arm.
libavcodec/h264_mb.c:576#48 — hl_decode_mb_simple_8 passes literal chroma444=0 at h264_mb_template.c:155-156,168-169; the enclosing if (chroma444) at h264_mb.c:571 is false and skips this entire block.


### mc_dir_part target audit, lines 283–289

The 20 CLI cases in test_r0_temp.py all pass with exact rawvideo byte comparisons
and empty error logs. They decode valid PCM/P/B streams through ffmpeg, covering
all eight chroma/depth/complexity specializations, all five inlined mc_dir_part
calls per specialization, square and rectangular partitions, plain and explicit
weighted L0/L1/bidirectional prediction, zero QP, and MBAFF field macroblocks.
agent-target-check reports 0/88 requested arms taken. These 88 arms are excluded
by constant chroma guards, rather than input-generation failures.

Confirmed from the instrumented h264_mb.gcno function order and agent-gcov:
line 283/288 pairs 0–9 belong to mc_part_444_complex; 10–19 to
mc_part_422_complex; 20–29 to mc_part_420_complex; 30–39 to
mc_part_422_simple_16; 40–49 to mc_part_420_simple_16; 50–59 to
mc_part_444_simple_8; 60–69 to mc_part_422_simple_8; 70–79 to
mc_part_420_simple_8. At line 289 each call has two operand pairs, so each
specialization occupies 20 branches. h264_mb_template.c fixes CHROMA_IDC to
1/2/3, and h264_mc_template.c:57,61 forwards it to mc_part_weighted/std;
none of these callers forwards a stream-controlled chroma_idc argument.

Verification: all 20 feasible arms at line 283 execute (0–9 and 50–59).
All 30 feasible arms at line 288 execute: 10,12,14,16,18;
21,23,25,27,29; 30,32,34,36,38; 41,43,45,47,49;
60,62,64,66,68; 71,73,75,77,79. At line 289, all five
422_complex first-operand false arms execute (21,25,29,33,37), and both
field outcomes execute in all five 420_complex copies (42/43,46/47,
50/51,54/55,58/59). Thus the relevant reachable alternatives are exercised.

libavcodec/h264_mb.c:283#66 — mc_part_422_simple_8 passes constant CHROMA_IDC=2 through h264_mc_template.c:57,61. The enclosing chroma_idc == 3 guard at h264_mb.c:257 is false, so the line 283 square test is never reached, for either partition shape.
libavcodec/h264_mb.c:283#67 — mc_part_422_simple_8 passes constant CHROMA_IDC=2 through h264_mc_template.c:57,61. The enclosing chroma_idc == 3 guard at h264_mb.c:257 is false, so the line 283 square test is never reached, for either partition shape.
libavcodec/h264_mb.c:283#68 — mc_part_422_simple_8 passes constant CHROMA_IDC=2 through h264_mc_template.c:57,61. The enclosing chroma_idc == 3 guard at h264_mb.c:257 is false, so the line 283 square test is never reached, for either partition shape.
libavcodec/h264_mb.c:283#69 — mc_part_422_simple_8 passes constant CHROMA_IDC=2 through h264_mc_template.c:57,61. The enclosing chroma_idc == 3 guard at h264_mb.c:257 is false, so the line 283 square test is never reached, for either partition shape.
libavcodec/h264_mb.c:283#70 — mc_part_420_simple_8 passes constant CHROMA_IDC=1 through h264_mc_template.c:57,61. The enclosing chroma_idc == 3 guard at h264_mb.c:257 is false, so the line 283 square test is never reached, for either partition shape.
libavcodec/h264_mb.c:283#71 — mc_part_420_simple_8 passes constant CHROMA_IDC=1 through h264_mc_template.c:57,61. The enclosing chroma_idc == 3 guard at h264_mb.c:257 is false, so the line 283 square test is never reached, for either partition shape.
libavcodec/h264_mb.c:283#72 — mc_part_420_simple_8 passes constant CHROMA_IDC=1 through h264_mc_template.c:57,61. The enclosing chroma_idc == 3 guard at h264_mb.c:257 is false, so the line 283 square test is never reached, for either partition shape.
libavcodec/h264_mb.c:283#73 — mc_part_420_simple_8 passes constant CHROMA_IDC=1 through h264_mc_template.c:57,61. The enclosing chroma_idc == 3 guard at h264_mb.c:257 is false, so the line 283 square test is never reached, for either partition shape.
libavcodec/h264_mb.c:283#74 — mc_part_420_simple_8 passes constant CHROMA_IDC=1 through h264_mc_template.c:57,61. The enclosing chroma_idc == 3 guard at h264_mb.c:257 is false, so the line 283 square test is never reached, for either partition shape.
libavcodec/h264_mb.c:283#75 — mc_part_420_simple_8 passes constant CHROMA_IDC=1 through h264_mc_template.c:57,61. The enclosing chroma_idc == 3 guard at h264_mb.c:257 is false, so the line 283 square test is never reached, for either partition shape.
libavcodec/h264_mb.c:283#76 — mc_part_420_simple_8 passes constant CHROMA_IDC=1 through h264_mc_template.c:57,61. The enclosing chroma_idc == 3 guard at h264_mb.c:257 is false, so the line 283 square test is never reached, for either partition shape.
libavcodec/h264_mb.c:283#77 — mc_part_420_simple_8 passes constant CHROMA_IDC=1 through h264_mc_template.c:57,61. The enclosing chroma_idc == 3 guard at h264_mb.c:257 is false, so the line 283 square test is never reached, for either partition shape.
libavcodec/h264_mb.c:283#78 — mc_part_420_simple_8 passes constant CHROMA_IDC=1 through h264_mc_template.c:57,61. The enclosing chroma_idc == 3 guard at h264_mb.c:257 is false, so the line 283 square test is never reached, for either partition shape.
libavcodec/h264_mb.c:283#79 — mc_part_420_simple_8 passes constant CHROMA_IDC=1 through h264_mc_template.c:57,61. The enclosing chroma_idc == 3 guard at h264_mb.c:257 is false, so the line 283 square test is never reached, for either partition shape.
libavcodec/h264_mb.c:288#0 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before the line 288 comparison.
libavcodec/h264_mb.c:288#1 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before the line 288 comparison.
libavcodec/h264_mb.c:288#2 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before the line 288 comparison.
libavcodec/h264_mb.c:288#3 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before the line 288 comparison.
libavcodec/h264_mb.c:288#4 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before the line 288 comparison.
libavcodec/h264_mb.c:288#5 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before the line 288 comparison.
libavcodec/h264_mb.c:288#6 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before the line 288 comparison.
libavcodec/h264_mb.c:288#7 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before the line 288 comparison.
libavcodec/h264_mb.c:288#8 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before the line 288 comparison.
libavcodec/h264_mb.c:288#9 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before the line 288 comparison.
libavcodec/h264_mb.c:288#11 — mc_part_422_complex passes constant CHROMA_IDC=2; chroma_idc == 2 at line 288 is always true, preventing this false/jump arm. The companion arm #10 executes.
libavcodec/h264_mb.c:288#13 — mc_part_422_complex passes constant CHROMA_IDC=2; chroma_idc == 2 at line 288 is always true, preventing this false/jump arm. The companion arm #12 executes.
libavcodec/h264_mb.c:288#15 — mc_part_422_complex passes constant CHROMA_IDC=2; chroma_idc == 2 at line 288 is always true, preventing this false/jump arm. The companion arm #14 executes.
libavcodec/h264_mb.c:288#17 — mc_part_422_complex passes constant CHROMA_IDC=2; chroma_idc == 2 at line 288 is always true, preventing this false/jump arm. The companion arm #16 executes.
libavcodec/h264_mb.c:288#19 — mc_part_422_complex passes constant CHROMA_IDC=2; chroma_idc == 2 at line 288 is always true, preventing this false/jump arm. The companion arm #18 executes.
libavcodec/h264_mb.c:288#20 — mc_part_420_complex passes constant CHROMA_IDC=1; chroma_idc == 2 at line 288 is always false, preventing this true/fallthrough arm. The companion arm #21 executes.
libavcodec/h264_mb.c:288#22 — mc_part_420_complex passes constant CHROMA_IDC=1; chroma_idc == 2 at line 288 is always false, preventing this true/fallthrough arm. The companion arm #23 executes.
libavcodec/h264_mb.c:288#24 — mc_part_420_complex passes constant CHROMA_IDC=1; chroma_idc == 2 at line 288 is always false, preventing this true/fallthrough arm. The companion arm #25 executes.
libavcodec/h264_mb.c:288#26 — mc_part_420_complex passes constant CHROMA_IDC=1; chroma_idc == 2 at line 288 is always false, preventing this true/fallthrough arm. The companion arm #27 executes.
libavcodec/h264_mb.c:288#28 — mc_part_420_complex passes constant CHROMA_IDC=1; chroma_idc == 2 at line 288 is always false, preventing this true/fallthrough arm. The companion arm #29 executes.
libavcodec/h264_mb.c:288#31 — mc_part_422_simple_16 passes constant CHROMA_IDC=2; chroma_idc == 2 at line 288 is always true, preventing this false/jump arm. The companion arm #30 executes.
libavcodec/h264_mb.c:288#33 — mc_part_422_simple_16 passes constant CHROMA_IDC=2; chroma_idc == 2 at line 288 is always true, preventing this false/jump arm. The companion arm #32 executes.
libavcodec/h264_mb.c:288#35 — mc_part_422_simple_16 passes constant CHROMA_IDC=2; chroma_idc == 2 at line 288 is always true, preventing this false/jump arm. The companion arm #34 executes.
libavcodec/h264_mb.c:288#37 — mc_part_422_simple_16 passes constant CHROMA_IDC=2; chroma_idc == 2 at line 288 is always true, preventing this false/jump arm. The companion arm #36 executes.
libavcodec/h264_mb.c:288#39 — mc_part_422_simple_16 passes constant CHROMA_IDC=2; chroma_idc == 2 at line 288 is always true, preventing this false/jump arm. The companion arm #38 executes.
libavcodec/h264_mb.c:288#40 — mc_part_420_simple_16 passes constant CHROMA_IDC=1; chroma_idc == 2 at line 288 is always false, preventing this true/fallthrough arm. The companion arm #41 executes.
libavcodec/h264_mb.c:288#42 — mc_part_420_simple_16 passes constant CHROMA_IDC=1; chroma_idc == 2 at line 288 is always false, preventing this true/fallthrough arm. The companion arm #43 executes.
libavcodec/h264_mb.c:288#44 — mc_part_420_simple_16 passes constant CHROMA_IDC=1; chroma_idc == 2 at line 288 is always false, preventing this true/fallthrough arm. The companion arm #45 executes.
libavcodec/h264_mb.c:288#46 — mc_part_420_simple_16 passes constant CHROMA_IDC=1; chroma_idc == 2 at line 288 is always false, preventing this true/fallthrough arm. The companion arm #47 executes.
libavcodec/h264_mb.c:288#48 — mc_part_420_simple_16 passes constant CHROMA_IDC=1; chroma_idc == 2 at line 288 is always false, preventing this true/fallthrough arm. The companion arm #49 executes.
libavcodec/h264_mb.c:288#50 — mc_part_444_simple_8 passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before the line 288 comparison.
libavcodec/h264_mb.c:288#51 — mc_part_444_simple_8 passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before the line 288 comparison.
libavcodec/h264_mb.c:288#52 — mc_part_444_simple_8 passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before the line 288 comparison.
libavcodec/h264_mb.c:288#53 — mc_part_444_simple_8 passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before the line 288 comparison.
libavcodec/h264_mb.c:288#54 — mc_part_444_simple_8 passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before the line 288 comparison.
libavcodec/h264_mb.c:288#55 — mc_part_444_simple_8 passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before the line 288 comparison.
libavcodec/h264_mb.c:288#56 — mc_part_444_simple_8 passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before the line 288 comparison.
libavcodec/h264_mb.c:288#57 — mc_part_444_simple_8 passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before the line 288 comparison.
libavcodec/h264_mb.c:288#58 — mc_part_444_simple_8 passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before the line 288 comparison.
libavcodec/h264_mb.c:288#59 — mc_part_444_simple_8 passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before the line 288 comparison.
libavcodec/h264_mb.c:288#61 — mc_part_422_simple_8 passes constant CHROMA_IDC=2; chroma_idc == 2 at line 288 is always true, preventing this false/jump arm. The companion arm #60 executes.
libavcodec/h264_mb.c:288#63 — mc_part_422_simple_8 passes constant CHROMA_IDC=2; chroma_idc == 2 at line 288 is always true, preventing this false/jump arm. The companion arm #62 executes.
libavcodec/h264_mb.c:288#65 — mc_part_422_simple_8 passes constant CHROMA_IDC=2; chroma_idc == 2 at line 288 is always true, preventing this false/jump arm. The companion arm #64 executes.
libavcodec/h264_mb.c:288#67 — mc_part_422_simple_8 passes constant CHROMA_IDC=2; chroma_idc == 2 at line 288 is always true, preventing this false/jump arm. The companion arm #66 executes.
libavcodec/h264_mb.c:288#69 — mc_part_422_simple_8 passes constant CHROMA_IDC=2; chroma_idc == 2 at line 288 is always true, preventing this false/jump arm. The companion arm #68 executes.
libavcodec/h264_mb.c:288#70 — mc_part_420_simple_8 passes constant CHROMA_IDC=1; chroma_idc == 2 at line 288 is always false, preventing this true/fallthrough arm. The companion arm #71 executes.
libavcodec/h264_mb.c:288#72 — mc_part_420_simple_8 passes constant CHROMA_IDC=1; chroma_idc == 2 at line 288 is always false, preventing this true/fallthrough arm. The companion arm #73 executes.
libavcodec/h264_mb.c:288#74 — mc_part_420_simple_8 passes constant CHROMA_IDC=1; chroma_idc == 2 at line 288 is always false, preventing this true/fallthrough arm. The companion arm #75 executes.
libavcodec/h264_mb.c:288#76 — mc_part_420_simple_8 passes constant CHROMA_IDC=1; chroma_idc == 2 at line 288 is always false, preventing this true/fallthrough arm. The companion arm #77 executes.
libavcodec/h264_mb.c:288#78 — mc_part_420_simple_8 passes constant CHROMA_IDC=1; chroma_idc == 2 at line 288 is always false, preventing this true/fallthrough arm. The companion arm #79 executes.
libavcodec/h264_mb.c:289#0 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before either operand of the line 289 condition.
libavcodec/h264_mb.c:289#1 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before either operand of the line 289 condition.
libavcodec/h264_mb.c:289#2 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before either operand of the line 289 condition.
libavcodec/h264_mb.c:289#3 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before either operand of the line 289 condition.
libavcodec/h264_mb.c:289#4 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before either operand of the line 289 condition.
libavcodec/h264_mb.c:289#5 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before either operand of the line 289 condition.
libavcodec/h264_mb.c:289#6 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before either operand of the line 289 condition.
libavcodec/h264_mb.c:289#7 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before either operand of the line 289 condition.
libavcodec/h264_mb.c:289#8 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before either operand of the line 289 condition.
libavcodec/h264_mb.c:289#9 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before either operand of the line 289 condition.
libavcodec/h264_mb.c:289#10 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before either operand of the line 289 condition.
libavcodec/h264_mb.c:289#11 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before either operand of the line 289 condition.
libavcodec/h264_mb.c:289#12 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before either operand of the line 289 condition.
libavcodec/h264_mb.c:289#13 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before either operand of the line 289 condition.
libavcodec/h264_mb.c:289#14 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before either operand of the line 289 condition.
libavcodec/h264_mb.c:289#15 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before either operand of the line 289 condition.
libavcodec/h264_mb.c:289#16 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before either operand of the line 289 condition.
libavcodec/h264_mb.c:289#17 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before either operand of the line 289 condition.
libavcodec/h264_mb.c:289#18 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before either operand of the line 289 condition.
libavcodec/h264_mb.c:289#19 — mc_part_444_complex passes constant CHROMA_IDC=3; the true guard at line 257 unconditionally returns at line 285 before either operand of the line 289 condition.
libavcodec/h264_mb.c:289#20 — mc_part_422_complex passes constant CHROMA_IDC=2; the first operand chroma_idc == 1 at line 289 is always false, preventing this true/fallthrough arm. The companion false/jump arm #21 executes.
libavcodec/h264_mb.c:289#22 — mc_part_422_complex passes constant CHROMA_IDC=2; the first operand chroma_idc == 1 at line 289 is always false and short-circuits before MB_FIELD(sl), preventing both outcomes of the second operand even with MBAFF field macroblocks.
libavcodec/h264_mb.c:289#23 — mc_part_422_complex passes constant CHROMA_IDC=2; the first operand chroma_idc == 1 at line 289 is always false and short-circuits before MB_FIELD(sl), preventing both outcomes of the second operand even with MBAFF field macroblocks.
libavcodec/h264_mb.c:289#24 — mc_part_422_complex passes constant CHROMA_IDC=2; the first operand chroma_idc == 1 at line 289 is always false, preventing this true/fallthrough arm. The companion false/jump arm #25 executes.


### CABAC residual significance audit, lines 1668-1708

The 48 cases in test_r0_temp.py decode valid Annex B streams through run_cli
and compare every rawvideo byte with an independently constructed expected frame.
They cover 8/10-bit samples, 4:2:0/4:2:2/4:4:4, luma DC and chroma DC,
4x4 and 8x8 non-DC blocks, early last-significant flags, implicit final
coefficients, dense maps, and positive/negative levels.

agent-target-check: 48 passed, 0/57 requested branches taken.
agent-gcov confirms all 45 feasible edges among the 102 recorded edges on
the seven requested lines execute; the remaining 57 are exactly the targets.

gcov-dump of h264_cabac.gcno confirms the inlined copy order:
decode_cabac_residual_nondc_internal, decode_cabac_residual_dc_internal_422,
decode_cabac_residual_dc_internal. Each contributes one pair at 1668,
eight branches per significance macro, four branches at 1698, and one pair
at 1707/1708. The three calls at 1806/1795/1785 respectively fix
(is_dc, chroma422) to (0,0)/(1,1)/(1,0). These are the only calls to
decode_cabac_residual_internal, so input syntax cannot vary these flags.

Observed feasible branch IDs:
- 1668: 0,1.
- 1696: 0-7.
- 1698: 1,4,6,8,11.
- 1699: 8-15.
- 1701: 0-7,16-23.
- 1707: 1,2,4.
- 1708: 2,4,5.

libavcodec/h264_cabac.c:1668#2 — In the decode_cabac_residual_dc_internal_422 copy, line 1795 passes literal is_dc=1; !is_dc is false and short-circuits before max_coeff == 64, so neither recorded comparison edge can execute.
libavcodec/h264_cabac.c:1668#3 — In the decode_cabac_residual_dc_internal_422 copy, line 1795 passes literal is_dc=1; !is_dc is false and short-circuits before max_coeff == 64, so neither recorded comparison edge can execute.
libavcodec/h264_cabac.c:1668#4 — In the decode_cabac_residual_dc_internal copy, line 1785 passes literal is_dc=1; !is_dc is false and short-circuits before max_coeff == 64, so neither recorded comparison edge can execute.
libavcodec/h264_cabac.c:1668#5 — In the decode_cabac_residual_dc_internal copy, line 1785 passes literal is_dc=1; !is_dc is false and short-circuits before max_coeff == 64, so neither recorded comparison edge can execute.
libavcodec/h264_cabac.c:1696#8 — These macro edges belong to decode_cabac_residual_dc_internal_422. Its call at line 1795 fixes is_dc=1, so the enclosing !is_dc && max_coeff == 64 condition at line 1668 is false; this entire 8x8 significance loop is skipped.
libavcodec/h264_cabac.c:1696#9 — These macro edges belong to decode_cabac_residual_dc_internal_422. Its call at line 1795 fixes is_dc=1, so the enclosing !is_dc && max_coeff == 64 condition at line 1668 is false; this entire 8x8 significance loop is skipped.
libavcodec/h264_cabac.c:1696#10 — These macro edges belong to decode_cabac_residual_dc_internal_422. Its call at line 1795 fixes is_dc=1, so the enclosing !is_dc && max_coeff == 64 condition at line 1668 is false; this entire 8x8 significance loop is skipped.
libavcodec/h264_cabac.c:1696#11 — These macro edges belong to decode_cabac_residual_dc_internal_422. Its call at line 1795 fixes is_dc=1, so the enclosing !is_dc && max_coeff == 64 condition at line 1668 is false; this entire 8x8 significance loop is skipped.
libavcodec/h264_cabac.c:1696#12 — These macro edges belong to decode_cabac_residual_dc_internal_422. Its call at line 1795 fixes is_dc=1, so the enclosing !is_dc && max_coeff == 64 condition at line 1668 is false; this entire 8x8 significance loop is skipped.
libavcodec/h264_cabac.c:1696#13 — These macro edges belong to decode_cabac_residual_dc_internal_422. Its call at line 1795 fixes is_dc=1, so the enclosing !is_dc && max_coeff == 64 condition at line 1668 is false; this entire 8x8 significance loop is skipped.
libavcodec/h264_cabac.c:1696#14 — These macro edges belong to decode_cabac_residual_dc_internal_422. Its call at line 1795 fixes is_dc=1, so the enclosing !is_dc && max_coeff == 64 condition at line 1668 is false; this entire 8x8 significance loop is skipped.
libavcodec/h264_cabac.c:1696#15 — These macro edges belong to decode_cabac_residual_dc_internal_422. Its call at line 1795 fixes is_dc=1, so the enclosing !is_dc && max_coeff == 64 condition at line 1668 is false; this entire 8x8 significance loop is skipped.
libavcodec/h264_cabac.c:1696#16 — These macro edges belong to decode_cabac_residual_dc_internal. Its call at line 1785 fixes is_dc=1, so the enclosing !is_dc && max_coeff == 64 condition at line 1668 is false; this entire 8x8 significance loop is skipped.
libavcodec/h264_cabac.c:1696#17 — These macro edges belong to decode_cabac_residual_dc_internal. Its call at line 1785 fixes is_dc=1, so the enclosing !is_dc && max_coeff == 64 condition at line 1668 is false; this entire 8x8 significance loop is skipped.
libavcodec/h264_cabac.c:1696#18 — These macro edges belong to decode_cabac_residual_dc_internal. Its call at line 1785 fixes is_dc=1, so the enclosing !is_dc && max_coeff == 64 condition at line 1668 is false; this entire 8x8 significance loop is skipped.
libavcodec/h264_cabac.c:1696#19 — These macro edges belong to decode_cabac_residual_dc_internal. Its call at line 1785 fixes is_dc=1, so the enclosing !is_dc && max_coeff == 64 condition at line 1668 is false; this entire 8x8 significance loop is skipped.
libavcodec/h264_cabac.c:1696#20 — These macro edges belong to decode_cabac_residual_dc_internal. Its call at line 1785 fixes is_dc=1, so the enclosing !is_dc && max_coeff == 64 condition at line 1668 is false; this entire 8x8 significance loop is skipped.
libavcodec/h264_cabac.c:1696#21 — These macro edges belong to decode_cabac_residual_dc_internal. Its call at line 1785 fixes is_dc=1, so the enclosing !is_dc && max_coeff == 64 condition at line 1668 is false; this entire 8x8 significance loop is skipped.
libavcodec/h264_cabac.c:1696#22 — These macro edges belong to decode_cabac_residual_dc_internal. Its call at line 1785 fixes is_dc=1, so the enclosing !is_dc && max_coeff == 64 condition at line 1668 is false; this entire 8x8 significance loop is skipped.
libavcodec/h264_cabac.c:1696#23 — These macro edges belong to decode_cabac_residual_dc_internal. Its call at line 1785 fixes is_dc=1, so the enclosing !is_dc && max_coeff == 64 condition at line 1668 is false; this entire 8x8 significance loop is skipped.
libavcodec/h264_cabac.c:1698#0 — The decode_cabac_residual_nondc_internal copy receives literal is_dc=0 at line 1806. The first operand is always false, preventing its true/fallthrough arm; the false/jump arm #1 executes.
libavcodec/h264_cabac.c:1698#2 — The decode_cabac_residual_nondc_internal copy receives literal is_dc=0 at line 1806. The first operand short-circuits before chroma422, preventing both edges of that second operand.
libavcodec/h264_cabac.c:1698#3 — The decode_cabac_residual_nondc_internal copy receives literal is_dc=0 at line 1806. The first operand short-circuits before chroma422, preventing both edges of that second operand.
libavcodec/h264_cabac.c:1698#5 — The decode_cabac_residual_dc_internal_422 copy receives literal is_dc=1 at line 1795. The first operand is always true, preventing its false/jump arm; arm #4 executes.
libavcodec/h264_cabac.c:1698#7 — The decode_cabac_residual_dc_internal_422 copy receives literal chroma422=1 at line 1795. The second operand is always true, preventing its false/jump arm; arm #6 executes.
libavcodec/h264_cabac.c:1698#9 — The decode_cabac_residual_dc_internal copy receives literal is_dc=1 at line 1785. The first operand is always true, preventing its false/jump arm; arm #8 executes.
libavcodec/h264_cabac.c:1698#10 — The decode_cabac_residual_dc_internal copy receives literal chroma422=0 at line 1785. The second operand is always false, preventing its true/fallthrough arm; arm #11 executes.
libavcodec/h264_cabac.c:1699#0 — These macro edges belong to decode_cabac_residual_nondc_internal. Line 1806 fixes is_dc=0, so is_dc && chroma422 at line 1698 is false and skips this entire 4:2:2 DC significance loop.
libavcodec/h264_cabac.c:1699#1 — These macro edges belong to decode_cabac_residual_nondc_internal. Line 1806 fixes is_dc=0, so is_dc && chroma422 at line 1698 is false and skips this entire 4:2:2 DC significance loop.
libavcodec/h264_cabac.c:1699#2 — These macro edges belong to decode_cabac_residual_nondc_internal. Line 1806 fixes is_dc=0, so is_dc && chroma422 at line 1698 is false and skips this entire 4:2:2 DC significance loop.
libavcodec/h264_cabac.c:1699#3 — These macro edges belong to decode_cabac_residual_nondc_internal. Line 1806 fixes is_dc=0, so is_dc && chroma422 at line 1698 is false and skips this entire 4:2:2 DC significance loop.
libavcodec/h264_cabac.c:1699#4 — These macro edges belong to decode_cabac_residual_nondc_internal. Line 1806 fixes is_dc=0, so is_dc && chroma422 at line 1698 is false and skips this entire 4:2:2 DC significance loop.
libavcodec/h264_cabac.c:1699#5 — These macro edges belong to decode_cabac_residual_nondc_internal. Line 1806 fixes is_dc=0, so is_dc && chroma422 at line 1698 is false and skips this entire 4:2:2 DC significance loop.
libavcodec/h264_cabac.c:1699#6 — These macro edges belong to decode_cabac_residual_nondc_internal. Line 1806 fixes is_dc=0, so is_dc && chroma422 at line 1698 is false and skips this entire 4:2:2 DC significance loop.
libavcodec/h264_cabac.c:1699#7 — These macro edges belong to decode_cabac_residual_nondc_internal. Line 1806 fixes is_dc=0, so is_dc && chroma422 at line 1698 is false and skips this entire 4:2:2 DC significance loop.
libavcodec/h264_cabac.c:1699#16 — These macro edges belong to decode_cabac_residual_dc_internal. Line 1785 fixes chroma422=0, so is_dc && chroma422 at line 1698 is false and skips this entire 4:2:2 DC significance loop.
libavcodec/h264_cabac.c:1699#17 — These macro edges belong to decode_cabac_residual_dc_internal. Line 1785 fixes chroma422=0, so is_dc && chroma422 at line 1698 is false and skips this entire 4:2:2 DC significance loop.
libavcodec/h264_cabac.c:1699#18 — These macro edges belong to decode_cabac_residual_dc_internal. Line 1785 fixes chroma422=0, so is_dc && chroma422 at line 1698 is false and skips this entire 4:2:2 DC significance loop.
libavcodec/h264_cabac.c:1699#19 — These macro edges belong to decode_cabac_residual_dc_internal. Line 1785 fixes chroma422=0, so is_dc && chroma422 at line 1698 is false and skips this entire 4:2:2 DC significance loop.
libavcodec/h264_cabac.c:1699#20 — These macro edges belong to decode_cabac_residual_dc_internal. Line 1785 fixes chroma422=0, so is_dc && chroma422 at line 1698 is false and skips this entire 4:2:2 DC significance loop.
libavcodec/h264_cabac.c:1699#21 — These macro edges belong to decode_cabac_residual_dc_internal. Line 1785 fixes chroma422=0, so is_dc && chroma422 at line 1698 is false and skips this entire 4:2:2 DC significance loop.
libavcodec/h264_cabac.c:1699#22 — These macro edges belong to decode_cabac_residual_dc_internal. Line 1785 fixes chroma422=0, so is_dc && chroma422 at line 1698 is false and skips this entire 4:2:2 DC significance loop.
libavcodec/h264_cabac.c:1699#23 — These macro edges belong to decode_cabac_residual_dc_internal. Line 1785 fixes chroma422=0, so is_dc && chroma422 at line 1698 is false and skips this entire 4:2:2 DC significance loop.
libavcodec/h264_cabac.c:1701#8 — These macro edges belong to decode_cabac_residual_dc_internal_422. Line 1795 fixes is_dc=1 and chroma422=1, so line 1698 always selects the special seven-position loop at line 1699 and skips this general-significance else branch.
libavcodec/h264_cabac.c:1701#9 — These macro edges belong to decode_cabac_residual_dc_internal_422. Line 1795 fixes is_dc=1 and chroma422=1, so line 1698 always selects the special seven-position loop at line 1699 and skips this general-significance else branch.
libavcodec/h264_cabac.c:1701#10 — These macro edges belong to decode_cabac_residual_dc_internal_422. Line 1795 fixes is_dc=1 and chroma422=1, so line 1698 always selects the special seven-position loop at line 1699 and skips this general-significance else branch.
libavcodec/h264_cabac.c:1701#11 — These macro edges belong to decode_cabac_residual_dc_internal_422. Line 1795 fixes is_dc=1 and chroma422=1, so line 1698 always selects the special seven-position loop at line 1699 and skips this general-significance else branch.
libavcodec/h264_cabac.c:1701#12 — These macro edges belong to decode_cabac_residual_dc_internal_422. Line 1795 fixes is_dc=1 and chroma422=1, so line 1698 always selects the special seven-position loop at line 1699 and skips this general-significance else branch.
libavcodec/h264_cabac.c:1701#13 — These macro edges belong to decode_cabac_residual_dc_internal_422. Line 1795 fixes is_dc=1 and chroma422=1, so line 1698 always selects the special seven-position loop at line 1699 and skips this general-significance else branch.
libavcodec/h264_cabac.c:1701#14 — These macro edges belong to decode_cabac_residual_dc_internal_422. Line 1795 fixes is_dc=1 and chroma422=1, so line 1698 always selects the special seven-position loop at line 1699 and skips this general-significance else branch.
libavcodec/h264_cabac.c:1701#15 — These macro edges belong to decode_cabac_residual_dc_internal_422. Line 1795 fixes is_dc=1 and chroma422=1, so line 1698 always selects the special seven-position loop at line 1699 and skips this general-significance else branch.
libavcodec/h264_cabac.c:1707#0 — The decode_cabac_residual_nondc_internal call at line 1806 fixes is_dc=0; this true/fallthrough arm is impossible. Its false/jump arm #1 executes.
libavcodec/h264_cabac.c:1707#3 — The decode_cabac_residual_dc_internal_422 call at line 1795 fixes is_dc=1; this false/jump arm is impossible. Its true/fallthrough arm #2 executes.
libavcodec/h264_cabac.c:1707#5 — The decode_cabac_residual_dc_internal call at line 1785 fixes is_dc=1; this false/jump arm is impossible. Its true/fallthrough arm #4 executes.
libavcodec/h264_cabac.c:1708#0 — The decode_cabac_residual_nondc_internal call at line 1806 fixes is_dc=0. The enclosing line 1707 condition skips the cat == 3 comparison entirely, preventing either edge.
libavcodec/h264_cabac.c:1708#1 — The decode_cabac_residual_nondc_internal call at line 1806 fixes is_dc=0. The enclosing line 1707 condition skips the cat == 3 comparison entirely, preventing either edge.
libavcodec/h264_cabac.c:1708#3 — This false/jump arm belongs to decode_cabac_residual_dc_internal_422. Its sole route is decode_cabac_residual_dc_422 at lines 1837-1847, whose only caller at lines 2442-2444 passes literal cat=3 for both chroma planes. Thus cat == 3 is always true; arm #2 executes.



H.264 chroma motion specialization targets (test_r0_temp.py):

The only callers pass CHROMA_IDC from h264_mb_template.c:34,38,253 (literal 1,2,3). h264_mb.c:790,794,798 instantiate simple_8, simple_16 and complex templates; h264_mb_template.c:250 omits 444_simple_16. gcov-dump of h264_mb.gcno confirms the per-line copy order: 444_complex, 422_complex, 420_complex, 422_simple_16, 420_simple_16, 444_simple_8, 422_simple_8, 420_simple_8. prefetch_motion has two copies per specialization (list 0, list 1). All 24 CLI tests pass, with exact three-frame rawvideo comparison and empty error logs. agent-gcov confirms every feasible edge at 339,342,388,394,499 executes; the 52 requested edges are precisely the remaining fixed-condition or skipped-else edges.

libavcodec/h264_mb.c:339#1 — The mc_part_444_complex specialization passes literal CHROMA_IDC=3 at h264_mc_template.c:59; chroma_idc == 3 is always true, preventing this false/jump arm. The opposite arm #0 executes.
libavcodec/h264_mb.c:339#2 — The mc_part_422_complex specialization passes literal CHROMA_IDC=2 at h264_mc_template.c:59; chroma_idc == 3 is always false, preventing this true/fallthrough arm. The opposite arm #3 executes.
libavcodec/h264_mb.c:339#4 — The mc_part_420_complex specialization passes literal CHROMA_IDC=1 at h264_mc_template.c:59; chroma_idc == 3 is always false, preventing this true/fallthrough arm. The opposite arm #5 executes.
libavcodec/h264_mb.c:339#6 — The mc_part_422_simple_16 specialization passes literal CHROMA_IDC=2 at h264_mc_template.c:59; chroma_idc == 3 is always false, preventing this true/fallthrough arm. The opposite arm #7 executes.
libavcodec/h264_mb.c:339#8 — The mc_part_420_simple_16 specialization passes literal CHROMA_IDC=1 at h264_mc_template.c:59; chroma_idc == 3 is always false, preventing this true/fallthrough arm. The opposite arm #9 executes.
libavcodec/h264_mb.c:339#11 — The mc_part_444_simple_8 specialization passes literal CHROMA_IDC=3 at h264_mc_template.c:59; chroma_idc == 3 is always true, preventing this false/jump arm. The opposite arm #10 executes.
libavcodec/h264_mb.c:339#12 — The mc_part_422_simple_8 specialization passes literal CHROMA_IDC=2 at h264_mc_template.c:59; chroma_idc == 3 is always false, preventing this true/fallthrough arm. The opposite arm #13 executes.
libavcodec/h264_mb.c:339#14 — The mc_part_420_simple_8 specialization passes literal CHROMA_IDC=1 at h264_mc_template.c:59; chroma_idc == 3 is always false, preventing this true/fallthrough arm. The opposite arm #15 executes.
libavcodec/h264_mb.c:342#0 — The mc_part_444_complex specialization passes literal CHROMA_IDC=3 at h264_mc_template.c:59; chroma_idc == 3 at line 339 is always true, so its else-if at line 342 is never evaluated and neither edge can execute.
libavcodec/h264_mb.c:342#1 — The mc_part_444_complex specialization passes literal CHROMA_IDC=3 at h264_mc_template.c:59; chroma_idc == 3 at line 339 is always true, so its else-if at line 342 is never evaluated and neither edge can execute.
libavcodec/h264_mb.c:342#3 — The mc_part_422_complex specialization passes literal CHROMA_IDC=2 at h264_mc_template.c:59; chroma_idc == 2 is always true, preventing this false/jump arm. The opposite arm #2 executes.
libavcodec/h264_mb.c:342#4 — The mc_part_420_complex specialization passes literal CHROMA_IDC=1 at h264_mc_template.c:59; chroma_idc == 2 is always false, preventing this true/fallthrough arm. The opposite arm #5 executes.
libavcodec/h264_mb.c:342#7 — The mc_part_422_simple_16 specialization passes literal CHROMA_IDC=2 at h264_mc_template.c:59; chroma_idc == 2 is always true, preventing this false/jump arm. The opposite arm #6 executes.
libavcodec/h264_mb.c:342#8 — The mc_part_420_simple_16 specialization passes literal CHROMA_IDC=1 at h264_mc_template.c:59; chroma_idc == 2 is always false, preventing this true/fallthrough arm. The opposite arm #9 executes.
libavcodec/h264_mb.c:342#10 — The mc_part_444_simple_8 specialization passes literal CHROMA_IDC=3 at h264_mc_template.c:59; chroma_idc == 3 at line 339 is always true, so its else-if at line 342 is never evaluated and neither edge can execute.
libavcodec/h264_mb.c:342#11 — The mc_part_444_simple_8 specialization passes literal CHROMA_IDC=3 at h264_mc_template.c:59; chroma_idc == 3 at line 339 is always true, so its else-if at line 342 is never evaluated and neither edge can execute.
libavcodec/h264_mb.c:342#13 — The mc_part_422_simple_8 specialization passes literal CHROMA_IDC=2 at h264_mc_template.c:59; chroma_idc == 2 is always true, preventing this false/jump arm. The opposite arm #12 executes.
libavcodec/h264_mb.c:342#14 — The mc_part_420_simple_8 specialization passes literal CHROMA_IDC=1 at h264_mc_template.c:59; chroma_idc == 2 is always false, preventing this true/fallthrough arm. The opposite arm #15 executes.
libavcodec/h264_mb.c:388#1 — The mc_part_444_complex specialization passes literal CHROMA_IDC=3 at h264_mc_template.c:54; chroma_idc == 3 is always true, preventing this false/jump arm. The opposite arm #0 executes.
libavcodec/h264_mb.c:388#2 — The mc_part_422_complex specialization passes literal CHROMA_IDC=2 at h264_mc_template.c:54; chroma_idc == 3 is always false, preventing this true/fallthrough arm. The opposite arm #3 executes.
libavcodec/h264_mb.c:388#4 — The mc_part_420_complex specialization passes literal CHROMA_IDC=1 at h264_mc_template.c:54; chroma_idc == 3 is always false, preventing this true/fallthrough arm. The opposite arm #5 executes.
libavcodec/h264_mb.c:388#6 — The mc_part_422_simple_16 specialization passes literal CHROMA_IDC=2 at h264_mc_template.c:54; chroma_idc == 3 is always false, preventing this true/fallthrough arm. The opposite arm #7 executes.
libavcodec/h264_mb.c:388#8 — The mc_part_420_simple_16 specialization passes literal CHROMA_IDC=1 at h264_mc_template.c:54; chroma_idc == 3 is always false, preventing this true/fallthrough arm. The opposite arm #9 executes.
libavcodec/h264_mb.c:388#11 — The mc_part_444_simple_8 specialization passes literal CHROMA_IDC=3 at h264_mc_template.c:54; chroma_idc == 3 is always true, preventing this false/jump arm. The opposite arm #10 executes.
libavcodec/h264_mb.c:388#12 — The mc_part_422_simple_8 specialization passes literal CHROMA_IDC=2 at h264_mc_template.c:54; chroma_idc == 3 is always false, preventing this true/fallthrough arm. The opposite arm #13 executes.
libavcodec/h264_mb.c:388#14 — The mc_part_420_simple_8 specialization passes literal CHROMA_IDC=1 at h264_mc_template.c:54; chroma_idc == 3 is always false, preventing this true/fallthrough arm. The opposite arm #15 executes.
libavcodec/h264_mb.c:394#0 — The mc_part_444_complex specialization passes literal CHROMA_IDC=3 at h264_mc_template.c:54; chroma_idc == 3 at line 388 is always true, so its else-if at line 394 is never evaluated and neither edge can execute.
libavcodec/h264_mb.c:394#1 — The mc_part_444_complex specialization passes literal CHROMA_IDC=3 at h264_mc_template.c:54; chroma_idc == 3 at line 388 is always true, so its else-if at line 394 is never evaluated and neither edge can execute.
libavcodec/h264_mb.c:394#3 — The mc_part_422_complex specialization passes literal CHROMA_IDC=2 at h264_mc_template.c:54; chroma_idc == 2 is always true, preventing this false/jump arm. The opposite arm #2 executes.
libavcodec/h264_mb.c:394#4 — The mc_part_420_complex specialization passes literal CHROMA_IDC=1 at h264_mc_template.c:54; chroma_idc == 2 is always false, preventing this true/fallthrough arm. The opposite arm #5 executes.
libavcodec/h264_mb.c:394#7 — The mc_part_422_simple_16 specialization passes literal CHROMA_IDC=2 at h264_mc_template.c:54; chroma_idc == 2 is always true, preventing this false/jump arm. The opposite arm #6 executes.
libavcodec/h264_mb.c:394#8 — The mc_part_420_simple_16 specialization passes literal CHROMA_IDC=1 at h264_mc_template.c:54; chroma_idc == 2 is always false, preventing this true/fallthrough arm. The opposite arm #9 executes.
libavcodec/h264_mb.c:394#10 — The mc_part_444_simple_8 specialization passes literal CHROMA_IDC=3 at h264_mc_template.c:54; chroma_idc == 3 at line 388 is always true, so its else-if at line 394 is never evaluated and neither edge can execute.
libavcodec/h264_mb.c:394#11 — The mc_part_444_simple_8 specialization passes literal CHROMA_IDC=3 at h264_mc_template.c:54; chroma_idc == 3 at line 388 is always true, so its else-if at line 394 is never evaluated and neither edge can execute.
libavcodec/h264_mb.c:394#13 — The mc_part_422_simple_8 specialization passes literal CHROMA_IDC=2 at h264_mc_template.c:54; chroma_idc == 2 is always true, preventing this false/jump arm. The opposite arm #12 executes.
libavcodec/h264_mb.c:394#14 — The mc_part_420_simple_8 specialization passes literal CHROMA_IDC=1 at h264_mc_template.c:54; chroma_idc == 2 is always false, preventing this true/fallthrough arm. The opposite arm #15 executes.
libavcodec/h264_mb.c:499#1 — The hl_motion_444_complex, list 0 specialization passes literal CHROMA_IDC=3 at h264_mc_template.c:82; chroma_idc == 3 is always true, preventing this false/jump arm. The opposite arm #0 executes.
libavcodec/h264_mb.c:499#3 — The hl_motion_444_complex, list 1 specialization passes literal CHROMA_IDC=3 at h264_mc_template.c:163; chroma_idc == 3 is always true, preventing this false/jump arm. The opposite arm #2 executes.
libavcodec/h264_mb.c:499#4 — The hl_motion_422_complex, list 0 specialization passes literal CHROMA_IDC=2 at h264_mc_template.c:82; chroma_idc == 3 is always false, preventing this true/fallthrough arm. The opposite arm #5 executes.
libavcodec/h264_mb.c:499#6 — The hl_motion_422_complex, list 1 specialization passes literal CHROMA_IDC=2 at h264_mc_template.c:163; chroma_idc == 3 is always false, preventing this true/fallthrough arm. The opposite arm #7 executes.
libavcodec/h264_mb.c:499#8 — The hl_motion_420_complex, list 0 specialization passes literal CHROMA_IDC=1 at h264_mc_template.c:82; chroma_idc == 3 is always false, preventing this true/fallthrough arm. The opposite arm #9 executes.
libavcodec/h264_mb.c:499#10 — The hl_motion_420_complex, list 1 specialization passes literal CHROMA_IDC=1 at h264_mc_template.c:163; chroma_idc == 3 is always false, preventing this true/fallthrough arm. The opposite arm #11 executes.
libavcodec/h264_mb.c:499#12 — The hl_motion_422_simple_16, list 0 specialization passes literal CHROMA_IDC=2 at h264_mc_template.c:82; chroma_idc == 3 is always false, preventing this true/fallthrough arm. The opposite arm #13 executes.
libavcodec/h264_mb.c:499#14 — The hl_motion_422_simple_16, list 1 specialization passes literal CHROMA_IDC=2 at h264_mc_template.c:163; chroma_idc == 3 is always false, preventing this true/fallthrough arm. The opposite arm #15 executes.
libavcodec/h264_mb.c:499#16 — The hl_motion_420_simple_16, list 0 specialization passes literal CHROMA_IDC=1 at h264_mc_template.c:82; chroma_idc == 3 is always false, preventing this true/fallthrough arm. The opposite arm #17 executes.
libavcodec/h264_mb.c:499#18 — The hl_motion_420_simple_16, list 1 specialization passes literal CHROMA_IDC=1 at h264_mc_template.c:163; chroma_idc == 3 is always false, preventing this true/fallthrough arm. The opposite arm #19 executes.
libavcodec/h264_mb.c:499#21 — The hl_motion_444_simple_8, list 0 specialization passes literal CHROMA_IDC=3 at h264_mc_template.c:82; chroma_idc == 3 is always true, preventing this false/jump arm. The opposite arm #20 executes.
libavcodec/h264_mb.c:499#23 — The hl_motion_444_simple_8, list 1 specialization passes literal CHROMA_IDC=3 at h264_mc_template.c:163; chroma_idc == 3 is always true, preventing this false/jump arm. The opposite arm #22 executes.
libavcodec/h264_mb.c:499#24 — The hl_motion_422_simple_8, list 0 specialization passes literal CHROMA_IDC=2 at h264_mc_template.c:82; chroma_idc == 3 is always false, preventing this true/fallthrough arm. The opposite arm #25 executes.
libavcodec/h264_mb.c:499#26 — The hl_motion_422_simple_8, list 1 specialization passes literal CHROMA_IDC=2 at h264_mc_template.c:163; chroma_idc == 3 is always false, preventing this true/fallthrough arm. The opposite arm #27 executes.
libavcodec/h264_mb.c:499#28 — The hl_motion_420_simple_8, list 0 specialization passes literal CHROMA_IDC=1 at h264_mc_template.c:82; chroma_idc == 3 is always false, preventing this true/fallthrough arm. The opposite arm #29 executes.
libavcodec/h264_mb.c:499#30 — The hl_motion_420_simple_8, list 1 specialization passes literal CHROMA_IDC=1 at h264_mc_template.c:163; chroma_idc == 3 is always false, preventing this true/fallthrough arm. The opposite arm #31 executes.


### mc_dir_part target audit, lines 273 and 283 (80 requested arms)

`test_r0_temp.py` has 16 passing CLI cases: all eight compiled chroma/depth/
complexity specializations, plain and explicit weighted prediction, L0/L1/
bidirectional motion, square and rectangular partitions, all P subpartition
sizes, and direct access plus edge emulation. Each case invokes ffmpeg via
`run_cli` and asserts successful exit, exact four-frame rawvideo bytes, and
empty error output.

Confirmed from the instrumented h264_mb.gcno function/block order: both lines
have ten branches per specialization, in this order:
0–9 = mc_part_444_complex; 10–19 = mc_part_422_complex;
20–29 = mc_part_420_complex; 30–39 = mc_part_422_simple_16;
40–49 = mc_part_420_simple_16; 50–59 = mc_part_444_simple_8;
60–69 = mc_part_422_simple_8; 70–79 = mc_part_420_simple_8.
Each group covers five inlined calls (weighted L0, weighted L1, weighted
single-list, standard L0, standard L1). h264_mb_template.c:34,38,253 fixes
CHROMA_IDC to literal 1,2,3; h264_mc_template.c:54–61 passes it through
mc_part_weighted/std into mc_dir_part. The caller cannot substitute a different
chroma_idc based on input syntax.

`agent-gcov show libavcodec/h264_mb.c 249-285` confirms all 80 arms of the
luma square test at line 251 execute. At the enclosing line 257 chroma guard,
all 40 feasible arms execute, including the false arms in every subsampled
copy. At both lines 273 and 283 all 20 feasible arms execute (0–9, 50–59).
All 80 requested arms belong to the other chroma copies and are unreachable:
the false enclosing guard skips the entire 4:4:4 block before either test.

libavcodec/h264_mb.c:273#36 — mc_part_422_simple_16 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#37 — mc_part_422_simple_16 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#38 — mc_part_422_simple_16 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#39 — mc_part_422_simple_16 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#40 — mc_part_420_simple_16 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#41 — mc_part_420_simple_16 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#42 — mc_part_420_simple_16 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#43 — mc_part_420_simple_16 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#44 — mc_part_420_simple_16 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#45 — mc_part_420_simple_16 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#46 — mc_part_420_simple_16 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#47 — mc_part_420_simple_16 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#48 — mc_part_420_simple_16 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#49 — mc_part_420_simple_16 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#60 — mc_part_422_simple_8 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#61 — mc_part_422_simple_8 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#62 — mc_part_422_simple_8 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#63 — mc_part_422_simple_8 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#64 — mc_part_422_simple_8 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#65 — mc_part_422_simple_8 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#66 — mc_part_422_simple_8 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#67 — mc_part_422_simple_8 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#68 — mc_part_422_simple_8 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#69 — mc_part_422_simple_8 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#70 — mc_part_420_simple_8 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#71 — mc_part_420_simple_8 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#72 — mc_part_420_simple_8 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#73 — mc_part_420_simple_8 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#74 — mc_part_420_simple_8 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#75 — mc_part_420_simple_8 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#76 — mc_part_420_simple_8 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#77 — mc_part_420_simple_8 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#78 — mc_part_420_simple_8 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:273#79 — mc_part_420_simple_8 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 273 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#10 — mc_part_422_complex passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#11 — mc_part_422_complex passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#12 — mc_part_422_complex passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#13 — mc_part_422_complex passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#14 — mc_part_422_complex passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#15 — mc_part_422_complex passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#16 — mc_part_422_complex passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#17 — mc_part_422_complex passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#18 — mc_part_422_complex passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#19 — mc_part_422_complex passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#20 — mc_part_420_complex passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#21 — mc_part_420_complex passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#22 — mc_part_420_complex passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#23 — mc_part_420_complex passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#24 — mc_part_420_complex passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#25 — mc_part_420_complex passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#26 — mc_part_420_complex passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#27 — mc_part_420_complex passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#28 — mc_part_420_complex passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#29 — mc_part_420_complex passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#30 — mc_part_422_simple_16 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#31 — mc_part_422_simple_16 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#32 — mc_part_422_simple_16 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#33 — mc_part_422_simple_16 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#34 — mc_part_422_simple_16 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#35 — mc_part_422_simple_16 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#36 — mc_part_422_simple_16 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#37 — mc_part_422_simple_16 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#38 — mc_part_422_simple_16 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#39 — mc_part_422_simple_16 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#40 — mc_part_420_simple_16 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#41 — mc_part_420_simple_16 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#42 — mc_part_420_simple_16 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#43 — mc_part_420_simple_16 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#44 — mc_part_420_simple_16 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#45 — mc_part_420_simple_16 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#46 — mc_part_420_simple_16 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#47 — mc_part_420_simple_16 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#48 — mc_part_420_simple_16 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#49 — mc_part_420_simple_16 passes literal CHROMA_IDC=1 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#60 — mc_part_422_simple_8 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#61 — mc_part_422_simple_8 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#62 — mc_part_422_simple_8 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#63 — mc_part_422_simple_8 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#64 — mc_part_422_simple_8 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.
libavcodec/h264_mb.c:283#65 — mc_part_422_simple_8 passes literal CHROMA_IDC=2 from h264_mb_template.c through h264_mc_template.c:54–61 and mc_part_weighted/std. The enclosing chroma_idc == 3 check at h264_mb.c:257 is always false, so line 283 is never evaluated and neither arm can execute.


### mc_dir_part field chroma edge check, line 292 (94 requested arms)

test_r0_temp.py contains 48 CLI decode cases. Each starts ffmpeg through run_cli
and compares all three decoded rawvideo frames byte for byte, checks success,
and requires an empty error log. The streams exercise all eight compiled motion
specializations, plain and explicit weighted L0/L1/bidirectional prediction,
8/10-bit samples, progressive and MBAFF field macroblocks, QP zero, interior and
bottom-edge positions, and motion above the top edge. All 48 cases pass.

The instrumented h264_mb.gcno confirms the copy order below. Each specialization
has five inlined mc_dir_part calls with four branches per call at line 292:

- 0-19: mc_part_444_complex
- 20-39: mc_part_422_complex
- 40-59: mc_part_420_complex
- 60-79: mc_part_422_simple_16
- 80-99: mc_part_420_simple_16
- 100-119: mc_part_444_simple_8
- 120-139: mc_part_422_simple_8
- 140-159: mc_part_420_simple_8

agent-target-check reports 0/94 requested arms taken. agent-gcov run pytest -q -n 0
agent_tests/<run>/gcov/system/test_r0_temp.py confirms that line 292
executes and all 20 feasible complex 4:2:0 branches (40-59) are taken; those
branches are outside the requested set. agent-gcov show libavcodec/h264_mb.c
285-294 confirms the earlier chroma returns, false chroma guards, and false
MB_FIELD guards in the simple copies. The blockers below are source invariants,
not failures to find suitable motion vectors.

libavcodec/h264_mb.c:292#0 — mc_part_444_complex: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#1 — mc_part_444_complex: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#2 — mc_part_444_complex: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#3 — mc_part_444_complex: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#4 — mc_part_444_complex: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#5 — mc_part_444_complex: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#6 — mc_part_444_complex: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#7 — mc_part_444_complex: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#8 — mc_part_444_complex: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#9 — mc_part_444_complex: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#10 — mc_part_444_complex: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#11 — mc_part_444_complex: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#12 — mc_part_444_complex: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#13 — mc_part_444_complex: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#14 — mc_part_444_complex: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#15 — mc_part_444_complex: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#16 — mc_part_444_complex: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#17 — mc_part_444_complex: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#18 — mc_part_444_complex: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#19 — mc_part_444_complex: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#20 — mc_part_422_complex: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#21 — mc_part_422_complex: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#22 — mc_part_422_complex: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#23 — mc_part_422_complex: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#24 — mc_part_422_complex: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#25 — mc_part_422_complex: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#26 — mc_part_422_complex: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#27 — mc_part_422_complex: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#28 — mc_part_422_complex: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#29 — mc_part_422_complex: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#30 — mc_part_422_complex: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#31 — mc_part_422_complex: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#32 — mc_part_422_complex: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#33 — mc_part_422_complex: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#34 — mc_part_422_complex: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#35 — mc_part_422_complex: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#36 — mc_part_422_complex: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#37 — mc_part_422_complex: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#38 — mc_part_422_complex: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#39 — mc_part_422_complex: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#60 — mc_part_422_simple_16: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#61 — mc_part_422_simple_16: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#62 — mc_part_422_simple_16: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#63 — mc_part_422_simple_16: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#64 — mc_part_422_simple_16: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#65 — mc_part_422_simple_16: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#66 — mc_part_422_simple_16: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#67 — mc_part_422_simple_16: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#68 — mc_part_422_simple_16: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#69 — mc_part_422_simple_16: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#70 — mc_part_422_simple_16: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#71 — mc_part_422_simple_16: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#72 — mc_part_422_simple_16: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#73 — mc_part_422_simple_16: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#74 — mc_part_422_simple_16: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#75 — mc_part_422_simple_16: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#76 — mc_part_422_simple_16: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#77 — mc_part_422_simple_16: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#78 — mc_part_422_simple_16: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#79 — mc_part_422_simple_16: The template fixes CHROMA_IDC=2 (h264_mb_template.c:38, h264_mc_template.c:54,59); chroma_idc == 1 at h264_mb.c:289 is false, short-circuiting before MB_FIELD(sl) and skipping the line 292 expression.
libavcodec/h264_mb.c:292#80 — mc_part_420_simple_16: MB_FIELD(sl) must be false in this simple copy. decode_slice at h264_slice.c:2698 sets sl->is_complex for MBAFF or field pictures, and ff_h264_hl_decode_mb at h264_mb.c:805-817 dispatches those to the complex copy. Progressive non-MBAFF slices initialize mb_field_decoding_flag=0 at h264_slice.c:1808; error concealment also clears it at h264dec.c:101. Thus the second operand at h264_mb.c:289 is false and skips line 292. Enabling field prediction reaches mc_part_420_complex, not this copy.
libavcodec/h264_mb.c:292#81 — mc_part_420_simple_16: MB_FIELD(sl) must be false in this simple copy. decode_slice at h264_slice.c:2698 sets sl->is_complex for MBAFF or field pictures, and ff_h264_hl_decode_mb at h264_mb.c:805-817 dispatches those to the complex copy. Progressive non-MBAFF slices initialize mb_field_decoding_flag=0 at h264_slice.c:1808; error concealment also clears it at h264dec.c:101. Thus the second operand at h264_mb.c:289 is false and skips line 292. Enabling field prediction reaches mc_part_420_complex, not this copy.
libavcodec/h264_mb.c:292#82 — mc_part_420_simple_16: MB_FIELD(sl) must be false in this simple copy. decode_slice at h264_slice.c:2698 sets sl->is_complex for MBAFF or field pictures, and ff_h264_hl_decode_mb at h264_mb.c:805-817 dispatches those to the complex copy. Progressive non-MBAFF slices initialize mb_field_decoding_flag=0 at h264_slice.c:1808; error concealment also clears it at h264dec.c:101. Thus the second operand at h264_mb.c:289 is false and skips line 292. Enabling field prediction reaches mc_part_420_complex, not this copy.
libavcodec/h264_mb.c:292#83 — mc_part_420_simple_16: MB_FIELD(sl) must be false in this simple copy. decode_slice at h264_slice.c:2698 sets sl->is_complex for MBAFF or field pictures, and ff_h264_hl_decode_mb at h264_mb.c:805-817 dispatches those to the complex copy. Progressive non-MBAFF slices initialize mb_field_decoding_flag=0 at h264_slice.c:1808; error concealment also clears it at h264dec.c:101. Thus the second operand at h264_mb.c:289 is false and skips line 292. Enabling field prediction reaches mc_part_420_complex, not this copy.
libavcodec/h264_mb.c:292#84 — mc_part_420_simple_16: MB_FIELD(sl) must be false in this simple copy. decode_slice at h264_slice.c:2698 sets sl->is_complex for MBAFF or field pictures, and ff_h264_hl_decode_mb at h264_mb.c:805-817 dispatches those to the complex copy. Progressive non-MBAFF slices initialize mb_field_decoding_flag=0 at h264_slice.c:1808; error concealment also clears it at h264dec.c:101. Thus the second operand at h264_mb.c:289 is false and skips line 292. Enabling field prediction reaches mc_part_420_complex, not this copy.
libavcodec/h264_mb.c:292#85 — mc_part_420_simple_16: MB_FIELD(sl) must be false in this simple copy. decode_slice at h264_slice.c:2698 sets sl->is_complex for MBAFF or field pictures, and ff_h264_hl_decode_mb at h264_mb.c:805-817 dispatches those to the complex copy. Progressive non-MBAFF slices initialize mb_field_decoding_flag=0 at h264_slice.c:1808; error concealment also clears it at h264dec.c:101. Thus the second operand at h264_mb.c:289 is false and skips line 292. Enabling field prediction reaches mc_part_420_complex, not this copy.
libavcodec/h264_mb.c:292#86 — mc_part_420_simple_16: MB_FIELD(sl) must be false in this simple copy. decode_slice at h264_slice.c:2698 sets sl->is_complex for MBAFF or field pictures, and ff_h264_hl_decode_mb at h264_mb.c:805-817 dispatches those to the complex copy. Progressive non-MBAFF slices initialize mb_field_decoding_flag=0 at h264_slice.c:1808; error concealment also clears it at h264dec.c:101. Thus the second operand at h264_mb.c:289 is false and skips line 292. Enabling field prediction reaches mc_part_420_complex, not this copy.
libavcodec/h264_mb.c:292#87 — mc_part_420_simple_16: MB_FIELD(sl) must be false in this simple copy. decode_slice at h264_slice.c:2698 sets sl->is_complex for MBAFF or field pictures, and ff_h264_hl_decode_mb at h264_mb.c:805-817 dispatches those to the complex copy. Progressive non-MBAFF slices initialize mb_field_decoding_flag=0 at h264_slice.c:1808; error concealment also clears it at h264dec.c:101. Thus the second operand at h264_mb.c:289 is false and skips line 292. Enabling field prediction reaches mc_part_420_complex, not this copy.
libavcodec/h264_mb.c:292#88 — mc_part_420_simple_16: MB_FIELD(sl) must be false in this simple copy. decode_slice at h264_slice.c:2698 sets sl->is_complex for MBAFF or field pictures, and ff_h264_hl_decode_mb at h264_mb.c:805-817 dispatches those to the complex copy. Progressive non-MBAFF slices initialize mb_field_decoding_flag=0 at h264_slice.c:1808; error concealment also clears it at h264dec.c:101. Thus the second operand at h264_mb.c:289 is false and skips line 292. Enabling field prediction reaches mc_part_420_complex, not this copy.
libavcodec/h264_mb.c:292#89 — mc_part_420_simple_16: MB_FIELD(sl) must be false in this simple copy. decode_slice at h264_slice.c:2698 sets sl->is_complex for MBAFF or field pictures, and ff_h264_hl_decode_mb at h264_mb.c:805-817 dispatches those to the complex copy. Progressive non-MBAFF slices initialize mb_field_decoding_flag=0 at h264_slice.c:1808; error concealment also clears it at h264dec.c:101. Thus the second operand at h264_mb.c:289 is false and skips line 292. Enabling field prediction reaches mc_part_420_complex, not this copy.
libavcodec/h264_mb.c:292#90 — mc_part_420_simple_16: MB_FIELD(sl) must be false in this simple copy. decode_slice at h264_slice.c:2698 sets sl->is_complex for MBAFF or field pictures, and ff_h264_hl_decode_mb at h264_mb.c:805-817 dispatches those to the complex copy. Progressive non-MBAFF slices initialize mb_field_decoding_flag=0 at h264_slice.c:1808; error concealment also clears it at h264dec.c:101. Thus the second operand at h264_mb.c:289 is false and skips line 292. Enabling field prediction reaches mc_part_420_complex, not this copy.
libavcodec/h264_mb.c:292#91 — mc_part_420_simple_16: MB_FIELD(sl) must be false in this simple copy. decode_slice at h264_slice.c:2698 sets sl->is_complex for MBAFF or field pictures, and ff_h264_hl_decode_mb at h264_mb.c:805-817 dispatches those to the complex copy. Progressive non-MBAFF slices initialize mb_field_decoding_flag=0 at h264_slice.c:1808; error concealment also clears it at h264dec.c:101. Thus the second operand at h264_mb.c:289 is false and skips line 292. Enabling field prediction reaches mc_part_420_complex, not this copy.
libavcodec/h264_mb.c:292#92 — mc_part_420_simple_16: MB_FIELD(sl) must be false in this simple copy. decode_slice at h264_slice.c:2698 sets sl->is_complex for MBAFF or field pictures, and ff_h264_hl_decode_mb at h264_mb.c:805-817 dispatches those to the complex copy. Progressive non-MBAFF slices initialize mb_field_decoding_flag=0 at h264_slice.c:1808; error concealment also clears it at h264dec.c:101. Thus the second operand at h264_mb.c:289 is false and skips line 292. Enabling field prediction reaches mc_part_420_complex, not this copy.
libavcodec/h264_mb.c:292#93 — mc_part_420_simple_16: MB_FIELD(sl) must be false in this simple copy. decode_slice at h264_slice.c:2698 sets sl->is_complex for MBAFF or field pictures, and ff_h264_hl_decode_mb at h264_mb.c:805-817 dispatches those to the complex copy. Progressive non-MBAFF slices initialize mb_field_decoding_flag=0 at h264_slice.c:1808; error concealment also clears it at h264dec.c:101. Thus the second operand at h264_mb.c:289 is false and skips line 292. Enabling field prediction reaches mc_part_420_complex, not this copy.
libavcodec/h264_mb.c:292#94 — mc_part_420_simple_16: MB_FIELD(sl) must be false in this simple copy. decode_slice at h264_slice.c:2698 sets sl->is_complex for MBAFF or field pictures, and ff_h264_hl_decode_mb at h264_mb.c:805-817 dispatches those to the complex copy. Progressive non-MBAFF slices initialize mb_field_decoding_flag=0 at h264_slice.c:1808; error concealment also clears it at h264dec.c:101. Thus the second operand at h264_mb.c:289 is false and skips line 292. Enabling field prediction reaches mc_part_420_complex, not this copy.
libavcodec/h264_mb.c:292#95 — mc_part_420_simple_16: MB_FIELD(sl) must be false in this simple copy. decode_slice at h264_slice.c:2698 sets sl->is_complex for MBAFF or field pictures, and ff_h264_hl_decode_mb at h264_mb.c:805-817 dispatches those to the complex copy. Progressive non-MBAFF slices initialize mb_field_decoding_flag=0 at h264_slice.c:1808; error concealment also clears it at h264dec.c:101. Thus the second operand at h264_mb.c:289 is false and skips line 292. Enabling field prediction reaches mc_part_420_complex, not this copy.
libavcodec/h264_mb.c:292#96 — mc_part_420_simple_16: MB_FIELD(sl) must be false in this simple copy. decode_slice at h264_slice.c:2698 sets sl->is_complex for MBAFF or field pictures, and ff_h264_hl_decode_mb at h264_mb.c:805-817 dispatches those to the complex copy. Progressive non-MBAFF slices initialize mb_field_decoding_flag=0 at h264_slice.c:1808; error concealment also clears it at h264dec.c:101. Thus the second operand at h264_mb.c:289 is false and skips line 292. Enabling field prediction reaches mc_part_420_complex, not this copy.
libavcodec/h264_mb.c:292#97 — mc_part_420_simple_16: MB_FIELD(sl) must be false in this simple copy. decode_slice at h264_slice.c:2698 sets sl->is_complex for MBAFF or field pictures, and ff_h264_hl_decode_mb at h264_mb.c:805-817 dispatches those to the complex copy. Progressive non-MBAFF slices initialize mb_field_decoding_flag=0 at h264_slice.c:1808; error concealment also clears it at h264dec.c:101. Thus the second operand at h264_mb.c:289 is false and skips line 292. Enabling field prediction reaches mc_part_420_complex, not this copy.
libavcodec/h264_mb.c:292#98 — mc_part_420_simple_16: MB_FIELD(sl) must be false in this simple copy. decode_slice at h264_slice.c:2698 sets sl->is_complex for MBAFF or field pictures, and ff_h264_hl_decode_mb at h264_mb.c:805-817 dispatches those to the complex copy. Progressive non-MBAFF slices initialize mb_field_decoding_flag=0 at h264_slice.c:1808; error concealment also clears it at h264dec.c:101. Thus the second operand at h264_mb.c:289 is false and skips line 292. Enabling field prediction reaches mc_part_420_complex, not this copy.
libavcodec/h264_mb.c:292#99 — mc_part_420_simple_16: MB_FIELD(sl) must be false in this simple copy. decode_slice at h264_slice.c:2698 sets sl->is_complex for MBAFF or field pictures, and ff_h264_hl_decode_mb at h264_mb.c:805-817 dispatches those to the complex copy. Progressive non-MBAFF slices initialize mb_field_decoding_flag=0 at h264_slice.c:1808; error concealment also clears it at h264dec.c:101. Thus the second operand at h264_mb.c:289 is false and skips line 292. Enabling field prediction reaches mc_part_420_complex, not this copy.
libavcodec/h264_mb.c:292#100 — mc_part_444_simple_8: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#101 — mc_part_444_simple_8: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#102 — mc_part_444_simple_8: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#103 — mc_part_444_simple_8: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#104 — mc_part_444_simple_8: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#105 — mc_part_444_simple_8: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#106 — mc_part_444_simple_8: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#107 — mc_part_444_simple_8: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#108 — mc_part_444_simple_8: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#109 — mc_part_444_simple_8: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#110 — mc_part_444_simple_8: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#111 — mc_part_444_simple_8: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#112 — mc_part_444_simple_8: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.
libavcodec/h264_mb.c:292#113 — mc_part_444_simple_8: The template fixes CHROMA_IDC=3 (h264_mb_template.c:253, h264_mc_template.c:54,59); chroma_idc == 3 at h264_mb.c:257 is true and returns at line 285 before the line 292 expression.


libavcodec/h264_mb.c:599#4 — hl_decode_mb_simple_16: gcov-dump maps this pair to the inlined chroma coefficient read at h264_mb_template.c:213. These reads are inside if (transform_bypass) at line 196, but this template has SIMPLE=1 and defines transform_bypass = !SIMPLE && (...) at line 51, so the enclosing condition is always false. QP-zero/bypass input is dispatched to hl_decode_mb_complex by h264_mb.c:804-817; 8/10-bit 4:2:0 and 4:2:2 bypass CLI decodes take only line 599 pairs 0-3.
libavcodec/h264_mb.c:599#5 — hl_decode_mb_simple_16: gcov-dump maps this pair to the inlined chroma coefficient read at h264_mb_template.c:213. These reads are inside if (transform_bypass) at line 196, but this template has SIMPLE=1 and defines transform_bypass = !SIMPLE && (...) at line 51, so the enclosing condition is always false. QP-zero/bypass input is dispatched to hl_decode_mb_complex by h264_mb.c:804-817; 8/10-bit 4:2:0 and 4:2:2 bypass CLI decodes take only line 599 pairs 0-3.
libavcodec/h264_mb.c:599#6 — hl_decode_mb_simple_16: gcov-dump maps this pair to the inlined chroma coefficient read at h264_mb_template.c:220. These reads are inside if (transform_bypass) at line 196, but this template has SIMPLE=1 and defines transform_bypass = !SIMPLE && (...) at line 51, so the enclosing condition is always false. QP-zero/bypass input is dispatched to hl_decode_mb_complex by h264_mb.c:804-817; 8/10-bit 4:2:0 and 4:2:2 bypass CLI decodes take only line 599 pairs 0-3.
libavcodec/h264_mb.c:599#7 — hl_decode_mb_simple_16: gcov-dump maps this pair to the inlined chroma coefficient read at h264_mb_template.c:220. These reads are inside if (transform_bypass) at line 196, but this template has SIMPLE=1 and defines transform_bypass = !SIMPLE && (...) at line 51, so the enclosing condition is always false. QP-zero/bypass input is dispatched to hl_decode_mb_complex by h264_mb.c:804-817; 8/10-bit 4:2:0 and 4:2:2 bypass CLI decodes take only line 599 pairs 0-3.
libavcodec/h264_mb.c:599#8 — hl_decode_mb_simple_8: gcov-dump maps this pair to the inlined chroma coefficient read at h264_mb_template.c:213. These reads are inside if (transform_bypass) at line 196, but this template has SIMPLE=1 and defines transform_bypass = !SIMPLE && (...) at line 51, so the enclosing condition is always false. QP-zero/bypass input is dispatched to hl_decode_mb_complex by h264_mb.c:804-817; 8/10-bit 4:2:0 and 4:2:2 bypass CLI decodes take only line 599 pairs 0-3.
libavcodec/h264_mb.c:599#9 — hl_decode_mb_simple_8: gcov-dump maps this pair to the inlined chroma coefficient read at h264_mb_template.c:213. These reads are inside if (transform_bypass) at line 196, but this template has SIMPLE=1 and defines transform_bypass = !SIMPLE && (...) at line 51, so the enclosing condition is always false. QP-zero/bypass input is dispatched to hl_decode_mb_complex by h264_mb.c:804-817; 8/10-bit 4:2:0 and 4:2:2 bypass CLI decodes take only line 599 pairs 0-3.
libavcodec/h264_mb.c:599#10 — hl_decode_mb_simple_8: gcov-dump maps this pair to the inlined chroma coefficient read at h264_mb_template.c:220. These reads are inside if (transform_bypass) at line 196, but this template has SIMPLE=1 and defines transform_bypass = !SIMPLE && (...) at line 51, so the enclosing condition is always false. QP-zero/bypass input is dispatched to hl_decode_mb_complex by h264_mb.c:804-817; 8/10-bit 4:2:0 and 4:2:2 bypass CLI decodes take only line 599 pairs 0-3.
libavcodec/h264_mb.c:599#11 — hl_decode_mb_simple_8: gcov-dump maps this pair to the inlined chroma coefficient read at h264_mb_template.c:220. These reads are inside if (transform_bypass) at line 196, but this template has SIMPLE=1 and defines transform_bypass = !SIMPLE && (...) at line 51, so the enclosing condition is always false. QP-zero/bypass input is dispatched to hl_decode_mb_complex by h264_mb.c:804-817; 8/10-bit 4:2:0 and 4:2:2 bypass CLI decodes take only line 599 pairs 0-3.
libavcodec/h264_mb.c:70#1 — unable: tried frame-threaded progressive and mixed frame/field direct prediction, complementary top/bottom fields in both orders with P and B second fields, and damaged P/B pictures with error concealment followed by IDR recovery. Complementary fields reach this line in list 0 with equal progress pointers, but the reference is the opposite field, so the structure comparison remains true (branch 0). Ordinary and concealed progressive references short-circuit on different progress pointers at line 69. A possible chunked self-reference route is blocked by pthread.c:50-53 disabling frame threading for AV_CODEC_FLAG2_CHUNKS, whereas h264_mc_template.c:79-80 calls await_references only with frame threading. No same-progress, same-structure CLI input was found; this records unsuccessful attempts, not a proof of impossibility.
libavcodec/h264_mb.c:83#1 — unable: tried frame-threaded progressive and mixed frame/field direct prediction, complementary top/bottom fields in both orders with P and B second fields, and damaged P/B pictures with error concealment followed by IDR recovery. Complementary fields reach this line in list 1 with equal progress pointers, but the reference is the opposite field, so the structure comparison remains true (branch 0). Ordinary and concealed progressive references short-circuit on different progress pointers at line 82. A possible chunked self-reference route is blocked by pthread.c:50-53 disabling frame threading for AV_CODEC_FLAG2_CHUNKS, whereas h264_mc_template.c:79-80 calls await_references only with frame threading. No same-progress, same-structure CLI input was found; this records unsuccessful attempts, not a proof of impossibility.

## hl_decode_mb_idct_luma: SIMPLE decoder copies

The instrumented build's gcno records order the inline copies as
`hl_decode_mb_444_complex`, `hl_decode_mb_complex`,
`hl_decode_mb_simple_16`, `hl_decode_mb_444_simple_8`, and
`hl_decode_mb_simple_8`. Thus branch pairs #4/#5, #6/#7, and #8/#9
belong to the last three, respectively. Line 751 has four edges per copy,
so #8–#11, #12–#15, and #16–#19 belong to those same simple copies.

`h264_mb.c:789–798` includes `h264_mb_template.c` with `SIMPLE=1`
for each simple decoder. `h264_mb_template.c:51` and `:266` initialize
`const int transform_bypass = !SIMPLE && (sl->qscale == 0 &&
h->ps.sps->transform_bypass)`, which is always zero in these copies.
The value is passed to the inline luma function at template lines 190 and
349. CLI input cannot override this compile-time constant. QP zero routes
to a complex decoder instead (`h264_mb.c:804–817`).

Verification: the CLI tests assert exact decoded bytes for 8/10-bit,
subsampled/4:4:4 streams, I16 prediction, sparse DC/AC residuals, and
4x4/8x8 inter transforms. Lossless cases take only complex-copy bypass
arms #0/#2. Ordinary cases take simple-copy false arms #5/#7/#9 at both
lines 741 and 763. An isolated 10-bit subsampled I16 test takes #5 at
741 and never enters 742. None of the 72 requested arms is reachable.

libavcodec/h264_mb.c:741#4 — hl_decode_mb_simple_16: h264_mb_template.c:51 sets transform_bypass = !SIMPLE && (...) with SIMPLE=1, so the true arm of if (transform_bypass) is impossible.
libavcodec/h264_mb.c:741#6 — hl_decode_mb_444_simple_8: h264_mb_template.c:266 sets transform_bypass = !SIMPLE && (...) with SIMPLE=1, so the true arm of if (transform_bypass) is impossible.
libavcodec/h264_mb.c:741#8 — hl_decode_mb_simple_8: h264_mb_template.c:51 sets transform_bypass = !SIMPLE && (...) with SIMPLE=1, so the true arm of if (transform_bypass) is impossible.
libavcodec/h264_mb.c:742#4 — hl_decode_mb_simple_16: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:742#5 — hl_decode_mb_simple_16: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:742#6 — hl_decode_mb_444_simple_8: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:266 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:742#7 — hl_decode_mb_444_simple_8: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:266 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:742#8 — hl_decode_mb_simple_8: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:742#9 — hl_decode_mb_simple_8: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:743#4 — hl_decode_mb_simple_16: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:743#5 — hl_decode_mb_simple_16: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:743#6 — hl_decode_mb_444_simple_8: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:266 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:743#7 — hl_decode_mb_444_simple_8: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:266 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:743#8 — hl_decode_mb_simple_8: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:743#9 — hl_decode_mb_simple_8: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:744#4 — hl_decode_mb_simple_16: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:744#5 — hl_decode_mb_simple_16: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:744#6 — hl_decode_mb_444_simple_8: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:266 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:744#7 — hl_decode_mb_444_simple_8: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:266 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:744#8 — hl_decode_mb_simple_8: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:744#9 — hl_decode_mb_simple_8: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:749#4 — hl_decode_mb_simple_16: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:749#5 — hl_decode_mb_simple_16: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:749#6 — hl_decode_mb_444_simple_8: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:266 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:749#7 — hl_decode_mb_444_simple_8: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:266 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:749#8 — hl_decode_mb_simple_8: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:749#9 — hl_decode_mb_simple_8: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:750#4 — hl_decode_mb_simple_16: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:750#5 — hl_decode_mb_simple_16: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:750#6 — hl_decode_mb_444_simple_8: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:266 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:750#7 — hl_decode_mb_444_simple_8: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:266 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:750#8 — hl_decode_mb_simple_8: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:750#9 — hl_decode_mb_simple_8: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:751#8 — hl_decode_mb_simple_16: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:751#9 — hl_decode_mb_simple_16: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:751#10 — hl_decode_mb_simple_16: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:751#11 — hl_decode_mb_simple_16: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:751#12 — hl_decode_mb_444_simple_8: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:266 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:751#13 — hl_decode_mb_444_simple_8: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:266 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:751#14 — hl_decode_mb_444_simple_8: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:266 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:751#15 — hl_decode_mb_444_simple_8: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:266 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:751#16 — hl_decode_mb_simple_8: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:751#17 — hl_decode_mb_simple_8: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:751#18 — hl_decode_mb_simple_8: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:751#19 — hl_decode_mb_simple_8: the enclosing h264_mb.c:741 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:763#4 — hl_decode_mb_simple_16: h264_mb_template.c:51 sets transform_bypass = !SIMPLE && (...) with SIMPLE=1, so the true arm of if (transform_bypass) is impossible.
libavcodec/h264_mb.c:763#6 — hl_decode_mb_444_simple_8: h264_mb_template.c:266 sets transform_bypass = !SIMPLE && (...) with SIMPLE=1, so the true arm of if (transform_bypass) is impossible.
libavcodec/h264_mb.c:763#8 — hl_decode_mb_simple_8: h264_mb_template.c:51 sets transform_bypass = !SIMPLE && (...) with SIMPLE=1, so the true arm of if (transform_bypass) is impossible.
libavcodec/h264_mb.c:764#4 — hl_decode_mb_simple_16: the enclosing h264_mb.c:763 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:764#5 — hl_decode_mb_simple_16: the enclosing h264_mb.c:763 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:764#6 — hl_decode_mb_444_simple_8: the enclosing h264_mb.c:763 if (transform_bypass) is always false because h264_mb_template.c:266 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:764#7 — hl_decode_mb_444_simple_8: the enclosing h264_mb.c:763 if (transform_bypass) is always false because h264_mb_template.c:266 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:764#8 — hl_decode_mb_simple_8: the enclosing h264_mb.c:763 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:764#9 — hl_decode_mb_simple_8: the enclosing h264_mb.c:763 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:766#4 — hl_decode_mb_simple_16: the enclosing h264_mb.c:763 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:766#5 — hl_decode_mb_simple_16: the enclosing h264_mb.c:763 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:766#6 — hl_decode_mb_444_simple_8: the enclosing h264_mb.c:763 if (transform_bypass) is always false because h264_mb_template.c:266 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:766#7 — hl_decode_mb_444_simple_8: the enclosing h264_mb.c:763 if (transform_bypass) is always false because h264_mb_template.c:266 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:766#8 — hl_decode_mb_simple_8: the enclosing h264_mb.c:763 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:766#9 — hl_decode_mb_simple_8: the enclosing h264_mb.c:763 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:767#4 — hl_decode_mb_simple_16: the enclosing h264_mb.c:763 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:767#5 — hl_decode_mb_simple_16: the enclosing h264_mb.c:763 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:767#6 — hl_decode_mb_444_simple_8: the enclosing h264_mb.c:763 if (transform_bypass) is always false because h264_mb_template.c:266 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:767#7 — hl_decode_mb_444_simple_8: the enclosing h264_mb.c:763 if (transform_bypass) is always false because h264_mb_template.c:266 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:767#8 — hl_decode_mb_simple_8: the enclosing h264_mb.c:763 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:767#9 — hl_decode_mb_simple_8: the enclosing h264_mb.c:763 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:768#4 — hl_decode_mb_simple_16: the enclosing h264_mb.c:763 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:768#5 — hl_decode_mb_simple_16: the enclosing h264_mb.c:763 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:768#6 — hl_decode_mb_444_simple_8: the enclosing h264_mb.c:763 if (transform_bypass) is always false because h264_mb_template.c:266 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:768#7 — hl_decode_mb_444_simple_8: the enclosing h264_mb.c:763 if (transform_bypass) is always false because h264_mb_template.c:266 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:768#8 — hl_decode_mb_simple_8: the enclosing h264_mb.c:763 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.
libavcodec/h264_mb.c:768#9 — hl_decode_mb_simple_8: the enclosing h264_mb.c:763 if (transform_bypass) is always false because h264_mb_template.c:51 initializes it with !SIMPLE and SIMPLE=1; this check is never reached.

libavcodec/h264_slice.c:1740#0 — This is the assertion-failure arm: it requires setup_finished != 0 with current_slice == 0 and sl == slice_ctx. h264_decode_frame resets setup_finished at h264dec.c:1114 before every packet. It is set only at h264dec.c:747 after successful slice queuing with current_slice == 1. Within the packet, ff_h264_queue_decode_slice rejects first_mb_addr == 0 while setup_finished is set (h264_slice.c:2198-2202), before either in-packet ff_h264_field_end call that could clear current_slice. The other field-end call occurs after decode_nal_units returns, so no further header is parsed before the next setup_finished reset. CHUNKS disables frame threading in pthread.c:51-53, so it cannot set setup_finished. Duplicate-IDR and separate-packet CLI tests do not enter this arm.
libavcodec/h264_slice.c:986#0 — A NULL active SPS cannot reach either caller of h264_slice_header_init. Slice parsing rejects a missing PPS at h264_slice.c:1781-1786; PPS parsing requires an existing SPS at h264_ps.c:732-738 and retains a reference to it. h264_init_ps installs that PPS's non-NULL SPS at h264_slice.c:1083 and dereferences it before calling initialization. The thread-copy caller rejects a NULL source SPS when the destination is initialized (h264_slice.c:350-351); otherwise it calls initialization only when the source context is initialized, which already requires a valid active SPS. Parameter-set replacement retains the old PPS's SPS reference.
libavcodec/h264_slice.c:1015#1 — Requires bit_depth_luma < 8. ff_h264_decode_seq_parameter_set rejects luma/chroma depths below 8 or above 14 at h264_ps.c:379-384 before publishing an SPS; baseline profiles assign depth 8. PPS references retain the validated SPS, including across parameter-set replacement and thread copying. The malformed long depth code is rejected before slice initialization.
libavcodec/h264_slice.c:1015#3 — Requires bit_depth_luma > 14. ff_h264_decode_seq_parameter_set rejects depths above 14 at h264_ps.c:379-384 before publishing an SPS; ff_h264_decode_picture_parameter_set also rejects luma depth > 14 at h264_ps.c:741-746. CLI depth-15 input emits illegal bit depth value (15, 15), then the subsequent valid picture decodes.
libavcodec/h264_slice.c:1016#1 — Requires bit_depth_luma == 11. ff_h264_decode_picture_parameter_set rejects this SPS at h264_ps.c:747-752 with Unimplemented luma bit depth=11 before publishing a PPS. A slice cannot select an SPS directly: it must reference a successfully parsed PPS, whose SPS reference is retained. get_pixel_format also rejects unsupported depths before the normal slice-initialization call. CLI depth-11 input is rejected at PPS parsing.
libavcodec/h264_slice.c:1016#2 — Requires bit_depth_luma == 13. ff_h264_decode_picture_parameter_set rejects this SPS at h264_ps.c:747-752 with Unimplemented luma bit depth=13 before publishing a PPS. A slice can select only a validated PPS with its retained SPS reference; replacing the SPS list entry cannot change that reference. get_pixel_format also rejects unsupported depths before the normal slice-initialization call. CLI depth-13 input is rejected at PPS parsing.
libavcodec/h264_slice.c:950#0 — This is the assertion-failure arm, requiring crop_right + crop_left >= h->width. SPS parsing rejects (crop_left + crop_right) * step_x >= 16 * mb_width at h264_ps.c:502, along with bounds that prevent arithmetic overflow, before publishing the SPS. Stored crop offsets are scaled by step_x. h264_init_ps sets h->width = 16 * the same SPS's mb_width immediately before init_dimensions. IGNORE_CROP instead zeros all crop offsets. CLI cropping equal to the coded width is rejected with crop values invalid.
libavcodec/h264_slice.c:951#0 — This is the assertion-failure arm, requiring crop_top + crop_bottom >= h->height. SPS parsing rejects (crop_top + crop_bottom) * step_y >= 16 * mb_height at h264_ps.c:503, including the interlaced scaling and overflow bounds, before publishing the SPS. h264_init_ps sets h->height from that same SPS's mb_height immediately before init_dimensions. IGNORE_CROP zeros the offsets. CLI cropping equal to the coded height is rejected with crop values invalid.
libavcodec/h264_slice.c:954#3 — Requires width_from_caller > 0 but height_from_caller <= 0. h264_init_context copies the caller dimensions at h264dec.c:297-298 only after avcodec_open2 checks both dimensions with av_image_check_size2 (avcodec.c:242-246); an invalid or missing height causes both dimensions to be zeroed by ff_set_dimensions. Later writes either copy this validated pair between thread contexts or clear both together at h264_slice.c:967-968. Matroska additionally rejects a 16x0 track at matroskadec.c:3226-3237, as verified by the CLI test.

libavcodec/h264_sei.c:236#1 — The NULL-buffer jump in the inlined bytestream2_init assertion cannot be taken by either CLI caller. h264_parser.c:337-342 checks init_get_bits8 success before reading the eight-bit NAL header and calling ff_h264_sei_decode; h2645_parse.c:637-639 checks init_get_bits success before h264_parse_nal_header reads the same eight bits and h264dec.c:611 calls SEI decoding. init_get_bits (get_bits.h:523-527) rejects a NULL buffer, so gb->buffer + get_bits_count(gb)/8 is the validated NAL buffer plus one byte, never NULL. get_bit_length (h2645_parse.c:348-378) retains at least the one-byte H.264 header, so even a header-only SEI has zero, not negative, remaining bytes. CLI tests with header-only and trailing-bits-only SEI NALs preserve the decoded picture and take only branch #0.
libavcodec/h264_sei.c:264#1 — The NULL-buffer jump in the inlined bytestream2_init assertion cannot be taken: line 236 initializes gbyte from a validated, non-NULL NAL buffer, and the type/size loops check bytes remaining before advancing it. Line 258 rejects any payload size exceeding the remaining NAL bytes; line 298 advances only by such a validated size. Thus gbyte.buffer remains within that allocation and cannot become NULL. The unsigned payload size is also bounded below INT_MAX by the enclosing bit reader, so conversion to bytestream2_init's signed size cannot make it negative. CLI zero-length and short payloads reach line 264 but take only branch #0; oversized declarations stop at line 258.
libavcodec/h264_sei.c:266#0 — init_get_bits8 cannot fail for the validated sub-payload. Both CLI callers first require successful initialization of the enclosing NAL bit reader (h264_parser.c:337-339; h2645_parse.c:637-639), whose init_get_bits check requires bit_size < INT_MAX - FFMAX(7, AV_INPUT_BUFFER_PADDING_SIZE*8) and a non-NULL buffer. The eight-bit NAL header and SEI type/size bytes are consumed before the line-258 check bounds size by the remaining bytes. Consequently size*8 is strictly smaller than the already accepted enclosing bit_size, size cannot exceed INT_MAX/8 or become negative, and gbyte.buffer is non-NULL. These exclude every error condition in get_bits.h:517-549. CLI declarations of 268435392, 268435456, and 2147483648 bytes are rejected as truncated at line 258 before payload initialization; accepted zero-length/short payloads take only line 266 branch #1.
