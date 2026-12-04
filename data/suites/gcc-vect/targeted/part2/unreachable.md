

vectorizable_load — this session: 19 passing CLI cases, 22/342 requested targets taken. The remaining entries distinguish a blocking check/backend restriction from an unsuccessful attempt (unable:). Coverage was measured with TESTGEN_GCOV=/usr/bin/gcov-11, matching the instrumented build.


































































































































































































































































































































Vectorizable-store CLI investigation (x86 cc1): 33 of 276 requested arms measured; remaining arms follow. Coverage was read with TESTGEN_GCOV=/usr/bin/gcov (11.4), matching the instrumented build. Negative GIMPLE mask tests assert the vectorizer rejection and the existing later maybe_gen_insn ICE; they are CLI diagnostic reproducers.


















































































































































































































































































































































































vectorizable_induction target audit: 15 cc1 CLI tests passed; 12 of 100 requested arms taken. Measurement used TESTGEN_GCOV=/usr/bin/gcov-11 because the installed default gcov (GCC 17) cannot read the instrumented GCC 11.4 data. Remaining arms follow; "unable" records experiments rather than an impossibility claim.

gcc/tree-vect-loop.cc:9576#0 — unable: Tried grouped and repeated IVs, nested matrix loops, disabled floating IVs, and typed enum/_Bool/_BitInt GIMPLE. Every PHI reaching this function was already relevant; SLP relevance marking or earlier analysis removed the unused cases.

gcc/tree-vect-loop.cc:9618#1 — unable: Tried inner exit values stored in separate restrict outputs, returned live, both stored and returned, used before increment, and used only as array indices; used runtime and fixed inner trip counts with -fno-tree-scev-cprop. Reached the exit-PHI check, but all retained exit PHIs were relevant. Index uses became relevant gather/scatter operands.

gcc/tree-vect-loop.cc:9634#0 — The assertion-failure arm requires a PHI owned by a different loop. Analysis invokes this function on header induction PHIs of LOOP_VINFO_LOOP, or its inner loop selected by nested_in_vect_loop_p; iv_loop is precisely that owner.

gcc/tree-vect-loop.cc:9636#0 — The enclosing check needs !nunits.is_constant(). This x86 cc1 supplies only fixed-length vector modes, including AVX-512; changing -march does not make TYPE_VECTOR_SUBPARTS scalable.

gcc/tree-vect-loop.cc:9636#2 — The enclosing check needs !nunits.is_constant(). This x86 cc1 supplies only fixed-length vector modes, including AVX-512; changing -march does not make TYPE_VECTOR_SUBPARTS scalable.

gcc/tree-vect-loop.cc:9636#3 — The enclosing check needs !nunits.is_constant(). This x86 cc1 supplies only fixed-length vector modes, including AVX-512; changing -march does not make TYPE_VECTOR_SUBPARTS scalable.

gcc/tree-vect-loop.cc:9636#4 — The enclosing check needs !nunits.is_constant(). This x86 cc1 supplies only fixed-length vector modes, including AVX-512; changing -march does not make TYPE_VECTOR_SUBPARTS scalable.

gcc/tree-vect-loop.cc:9639#0 — The enclosing check needs !nunits.is_constant(). This x86 cc1 supplies only fixed-length vector modes, including AVX-512; changing -march does not make TYPE_VECTOR_SUBPARTS scalable.

gcc/tree-vect-loop.cc:9639#1 — The enclosing check needs !nunits.is_constant(). This x86 cc1 supplies only fixed-length vector modes, including AVX-512; changing -march does not make TYPE_VECTOR_SUBPARTS scalable.

gcc/tree-vect-loop.cc:9646#1 — FLOAT_TYPE_P starts with SCALAR_FLOAT_TYPE_P(vectype). vectype was chosen as an SLP vector type and used by TYPE_VECTOR_SUBPARTS, so it cannot be scalar REAL_TYPE.

gcc/tree-vect-loop.cc:9646#3 — The COMPLEX_TYPE alternative in FLOAT_TYPE_P cannot hold: vectype is an SLP VECTOR_TYPE, not a scalar complex type.

gcc/tree-vect-loop.cc:9646#5 — This arm requires the VECTOR_TYPE alternative in FLOAT_TYPE_P to fail after the scalar-real and complex alternatives failed. vectype is necessarily VECTOR_TYPE, as required by TYPE_VECTOR_SUBPARTS at 9589.

gcc/tree-vect-loop.cc:9655#0 — The assertion-failure arm requires a null evolution step. vect_analyze_scalar_cycles_1 checks both evolution base and step before marking vect_induction_def (tree-vect-loop.cc:403-406); the def-type gate at 9580 excludes other PHIs.

gcc/tree-vect-loop.cc:9667#3 — A BOOLEAN_TYPE step would take this arm, but x86 _Bool has precision 1 in QImode (precision 8). The type_has_mode_precision_p check at 9656-9663 rejects it before the second INTEGRAL_TYPE_P dispatch. Explicit _Bool GIMPLE reached that rejection; ordinary C promotes boolean arithmetic.

gcc/tree-vect-loop.cc:9673#2 — This arm requires supported PLUS_EXPR but unsupported MINUS_EXPR for the same step_vectype. The x86 integer and real SIMD addition/subtraction patterns use paired plusminus definitions with the same ISA predicates (gcc/config/i386/sse.md); scalar word modes likewise support both. Unsupported PLUS_EXPR returns at the preceding operand before this arm.

gcc/tree-vect-loop.cc:9676#1 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9676#2 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9676#4 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9678#0 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9678#1 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9681#0 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9681#1 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9687#0 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9687#1 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9687#2 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9687#3 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9688#0 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9688#1 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9702#0 — unable: Tried grouped/repeated integer and floating inductions, nested constant/runtime-step matrix loops, and explicit enum/_Bool/_BitInt GIMPLE. Reached invariant-child type setup, but outer induction preheader children were null and accepted nested external/internal children stayed compatible; no failed vect_maybe_update_slp_op_vectype call reached this rejection.

gcc/tree-vect-loop.cc:9705#0 — unable: Tried grouped/repeated integer and floating inductions, nested matrix loops, and typed GIMPLE with reports enabled and disabled. No incompatible invariant child reached the failure at 9702, so this diagnostic remained unexecuted.

gcc/tree-vect-loop.cc:9705#1 — unable: Tried grouped/repeated integer and floating inductions, nested matrix loops, and typed GIMPLE with reports enabled and disabled. No incompatible invariant child reached the failure at 9702, so this diagnostic remained unexecuted.

gcc/tree-vect-loop.cc:9772#0 — The assertion-failure arm requires nunits*nvects not divisible by the SLP lane group. SLP analysis establishes the vectorization factor and vect_get_num_copies to cover whole groups before transformation; accepted induction nodes preserve that divisibility.

gcc/tree-vect-loop.cc:9778#1 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9778#3 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9778#5 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9780#0 — The assertion-failure arm requires a nonnull init_node for a nonnested induction. The induction SLP builder skips the outer-loop preheader operand (tree-vect-slp.cc:2178-2181), so that child is null. Nested inductions bypass this assertion.

gcc/tree-vect-loop.cc:9805#0 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9805#1 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9814#1 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9814#3 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9814#5 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9829#0 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9829#1 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9831#0 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9831#1 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9867#1 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9867#3 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9867#5 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9903#0 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9903#1 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9905#0 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9905#1 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9905#2 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9905#3 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9905#4 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9905#5 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9905#6 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9905#7 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9911#0 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9911#1 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9920#0 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9920#1 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9921#0 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9921#1 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9922#0 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9922#1 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9938#0 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9938#1 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9945#0 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9945#1 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9945#2 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9945#3 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:9953#0 — A null step_mul requires the variable-lane/noninvariant fallback at 9866-9900: the fixed-lane/invariant path always assigns a vector at 9896. x86 cannot enter that fallback, so the !step_mul arm cannot be taken even when masked alignment supplies peel_mul.

gcc/tree-vect-loop.cc:9955#0 — Entry requires a null step_mul in the masked-peel path. Fixed-lane/invariant IV construction always defines step_mul; the fallback that omits it requires scalable lanes or SELECT_VL, neither exposed by this x86 backend.

gcc/tree-vect-loop.cc:9955#1 — Entry requires a null step_mul in the masked-peel path. Fixed-lane/invariant IV construction always defines step_mul; the fallback that omits it requires scalable lanes or SELECT_VL, neither exposed by this x86 backend.

gcc/tree-vect-loop.cc:9976#0 — lupdate_mul_stmts is populated only when the update-statement selector at 9828 chooses it, requiring !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. That requires IFN_SELECT_VL, unsupported by x86; it remains null.

gcc/tree-vect-loop.cc:9991#1 — This jump arm requires a null step_mul after !nested_in_vect_loop held. Every nonnested x86 induction uses the fixed-lane/invariant path and sets step_mul at 9896. Nested inductions short-circuit at the preceding operand.

gcc/tree-vect-loop.cc:9994#0 — The assertion-failure arm cannot occur: the local invariant variable is initialized to true at 9865 and never assigned another value anywhere in vectorizable_induction.

gcc/tree-vect-loop.cc:10012#1 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:10012#3 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:10012#5 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:10018#0 — The assertion-failure arm requires zero generated IVs. Accepted nonnested nodes have positive group_size, constant lane count, and nivs=lcm(group_size,const_nunits)/const_nunits >= 1; the preceding loop generates at least one IV.

gcc/tree-vect-loop.cc:10032#1 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:10032#3 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:10032#5 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:10045#0 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:10045#1 — The enclosing fallback requires a nonconstant vector lane count or !LOOP_VINFO_IV_INCREMENT_INVARIANT_P. All x86 vector modes have constant lanes. The increment predicate is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328), and vect_verify_loop_lens clears that flag without IFN_SELECT_VL support (tree-vect-loop.cc:2496); only the RISC-V backend defines select_vl. Thus x86 always takes the constant/invariant path.

gcc/tree-vect-loop.cc:10081#0 — The assertion-failure arm requires edge insertion to create a basic block. pe is the normalized loop preheader edge with a single-successor source, and initialization is inserted in that preheader; it does not split a critical edge.


vect_gather_scatter_fn_p — this session: 1 passing CLI test; 4556#0 taken (1/83 requested branches). The x86 optab restriction blocks 81 targets; 4546#0 remains unable. Coverage measured with TESTGEN_GCOV=/usr/bin/gcov-11.

gcc/tree-vect-data-refs.cc:4546#0 — unable: Tried byte/short/int/64-bit/float/double/_Bool/_BitInt indirect loads and stores, packed-record gathers, 128-bit indices, large strided loads and scalar-word, AVX2 and AVX-512 modes. Surviving loads had matching vector-element and memory sizes; long double was rejected during data-reference type selection. An explicit -fgimple byte-memory-to-int load was rejected before vectorization with "non-trivial conversion in mem_ref". No accepted width-mismatched gather/scatter was established.

gcc/tree-vect-data-refs.cc:4566#1 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4577#0 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4577#1 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4580#0 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4580#1 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4580#2 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4580#3 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4581#0 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4581#1 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4585#0 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4585#1 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4597#0 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4597#1 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4597#2 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4597#3 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4597#4 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4597#5 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4598#0 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4598#1 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4598#2 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4598#3 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4602#0 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4602#1 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4607#0 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4607#1 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4608#0 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4608#1 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4608#2 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4608#3 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4608#4 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4608#5 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4611#0 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4611#1 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4612#0 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4612#1 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4618#0 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4618#1 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4626#0 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4626#1 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4626#2 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4626#3 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4628#0 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4628#1 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4634#0 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4634#1 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4635#0 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4635#1 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4635#2 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4635#3 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4635#4 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4635#5 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4642#0 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4642#1 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4645#0 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4645#1 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4653#0 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4653#1 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4653#2 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4653#3 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4653#4 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4653#5 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4654#0 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4654#1 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4654#2 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4654#3 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4656#0 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4656#1 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4661#0 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4661#1 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4662#0 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4662#1 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4662#2 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4662#3 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4662#4 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4662#5 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4665#0 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4665#1 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4666#0 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4666#1 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4673#0 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.

gcc/tree-vect-data-refs.cc:4673#1 — The 4566 configs.is_empty() guard returns false: this x86 cc1 has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. internal_gather_scatter_fn_supported_p rejects CODE_FOR_nothing, so vect_gather_scatter_get_configs never appends a configuration; AVX2/AVX-512 gather/scatter builtins do not supply those optabs.


vect_analyze_loop_2 — this session: four focused CLI tests pass; agent-target-check measures 2/71 requested arms taken (2641#0 and 2662#1). The remaining 69 arms are recorded individually below. Backend restrictions apply to the supplied x86 cc1; unable entries describe unsuccessful attempts, not impossibility. Coverage used TESTGEN_GCOV=/usr/bin/gcov-11.

gcc/tree-vect-loop.cc:2171#0 — LOOP_VINFO_EPILOGUE_P is defined as orig_loop_info != NULL. The epilogue arm assigns that non-null pointer; the other arm assigns the non-null loop_vinfo supplied by vect_analyze_loop_1. This is the assertion-failure edge.

gcc/tree-vect-loop.cc:2224#2 — This is the assertion-failure edge. vect_analyze_loop_1 calls the initial analysis with suggested_unroll_factor pointing to its local variable and an initial factor of 1; its second analysis sets the factor > 1 but passes NULL for suggested_unroll_factor.

gcc/tree-vect-loop.cc:2313#0 — This is the assertion-failure edge. The constructor starts with empty masks, and the only goto start_over follows mask_set.empty() and release_vec_loop_controls. SLP graph discovery before this assertion does not register loop masks; operation analysis registers them later.

gcc/tree-vect-loop.cc:2323#0 — This is the assertion-failure edge. vect_make_slp_decision either rejects a loop with no vectorizable statements or computes a nonzero VF from its accepted SLP instances; multiplying by a suggested factor > 1 preserves nonzero VF.

gcc/tree-vect-loop.cc:2331#3 — The requested edge requires tree_fits_shwi_p(num_iters) followed by tree_to_shwi(num_iters) <= 0. Counted-loop iteration counts are unsigned; vect_analyze_loop_form rejects integer_zerop(number_of_iterations) before calling this analysis. Larger unsigned constants fail tree_fits_shwi_p instead, and symbolic/uncounted values also fail that first test.

gcc/tree-vect-loop.cc:2363#0 — ok was checked immediately after vect_prune_runtime_alias_test_list at 2353. The only intervening assignment is vect_enhance_data_refs_alignment, whose returns at 2282, 2845, 2976 and 2983 are all opt_result::success(). It cannot produce the failure tested here.

gcc/tree-vect-loop.cc:2379#1 — unable: Tried ordinary, invariant and pure-arithmetic loops, reduction/live-out loops, SIMD calls, masked groups, gaps, and early exits on SSE2/AVX2/AVX-512 and scalar word modes. Successful operation analysis either registered masks or cleared CAN_USE_PARTIAL_VECTORS; no loop kept that flag true with empty masks.

gcc/tree-vect-loop.cc:2380#2 — The condition at 2378-2380 requires nonempty masks AND nonempty lengths. This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2380#4 — The condition at 2378-2380 requires nonempty masks AND nonempty lengths. This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2382#0 — The condition at 2378-2380 requires nonempty masks AND nonempty lengths. This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2382#1 — The condition at 2378-2380 requires nonempty masks AND nonempty lengths. This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2395#1 — unable: Tried ordinary, invariant and pure-arithmetic loops, reduction/live-out loops, SIMD calls, masked groups, gaps, and early exits. Successful operation analysis either registered masks or cleared CAN_USE_PARTIAL_VECTORS; the empty-mask else arm was not reached.

gcc/tree-vect-loop.cc:2398#1 — The requested first-operand short circuit requires vect_verify_full_masking to succeed. Its can_produce_all_loop_masks_p requires IFN_WHILE_ULT; this x86 build has no while_ult optab patterns, so verification fails and the AVX-512 verifier is called instead.

gcc/tree-vect-loop.cc:2402#0 — unable: Tried pure arithmetic/invariant/live-out loops and SIMD calls as well as SSE2/AVX2/AVX-512 and word-mode memory loops. No accepted loop kept CAN_USE_PARTIAL_VECTORS true while leaving masks empty, so the call to vect_verify_loop_lens was not reached.

gcc/tree-vect-loop.cc:2402#1 — vect_verify_loop_lens cannot return true for this x86 backend: get_len_load_store_mode cannot find LEN_LOAD/LEN_STORE or MASK_LEN_LOAD/MASK_LEN_STORE optabs. Even an empty-mask loop reaching this call would fail its empty-lens/unsupported-mode checks.

gcc/tree-vect-loop.cc:2411#0 — unable: Tried gapped load groups (strides 3 through 16, widths 1 through 3, partial-vector-usage 0/1/2), bounded early exits with constant strides up to 128, and indirect/runtime-stride gathers into fixed global arrays with partial vectors disabled. Ordinary gaps could peel or failed SLP analysis; indirect/runtime indices failed ref_within_array_bound and operation analysis before the MUST_USE_PARTIAL_VECTORS policy rejection.

gcc/tree-vect-loop.cc:2418#0 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2419#0 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2419#1 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2420#2 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2420#3 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2420#4 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2420#5 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2420#6 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2420#7 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2421#0 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2484#0 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2488#0 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2488#1 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2489#0 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2489#1 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2489#2 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2489#3 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2489#4 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2489#5 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2489#6 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2489#7 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2490#0 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2490#1 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2493#0 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2493#1 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2494#0 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2494#1 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2496#0 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2496#1 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2496#2 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2496#3 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2496#4 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2496#5 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2507#0 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2507#1 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2508#0 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2508#1 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2509#0 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2509#1 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2510#0 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2510#1 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2511#0 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2511#1 — This x86 backend has no LEN_LOAD/LEN_STORE, mask-length, strided-length, conditional-length, or SELECT_VL optab patterns. Its vec_extract expansion requires a const_int index, so the live-out fallback cannot record a length control either. LOOP_VINFO_LENS stays empty and vect_verify_loop_lens cannot set vect_partial_vectors_len; the length-style/decrementing-IV guards prevent this edge.

gcc/tree-vect-loop.cc:2551#2 — unable: Tried nested loops, nonlinear IVs, fixed and symbolic trip counts, multiple/early exits, and gapped groups. Nonlinear IV failures took the first vect_can_advance_ivs_p short circuit; loops reaching slpeel_can_duplicate_loop_p had accepted loop forms and copyable blocks, so its rejection edge remained untaken.

gcc/tree-vect-loop.cc:2588#3 — The requested second OR operand succeeds only if LOOP_REQUIRES_VERSIONING_FOR_SPEC_READ is true. max_spec_read_amount starts at zero and is updated only under !vf.is_constant() in get_load_store_type. This x86 build has NUM_POLY_INT_COEFFS == 1, so every VF is constant and this field remains zero.

gcc/tree-vect-loop.cc:2616#3 — The requested edge requires ordered_p(th, niters_th) to be false. This x86 build has NUM_POLY_INT_COEFFS == 1; both values are constants and therefore always ordered, even when alignment peeling or gap peeling contributes to niters_th.

gcc/tree-vect-loop.cc:2622#0 — This is the assertion-failure edge. vectorization_factor snapshots the final VF after applying suggested unrolling at 2322. Subsequent alignment, operation, partial-vector, peeling and cost analyses do not assign a different VF before this comparison; the reset on the retry path jumps back before the snapshot.

gcc/tree-vect-loop.cc:2633#0 — This is the assertion-failure edge. Each goto again (unsupported SLP operations, failed epilogue creation, or failed costing) first assigns ok = opt_result::failure_at(...). No successful result reaches this label.

gcc/tree-vect-loop.cc:2651#0 — unable: Tried reductions, nonlinear/live-only inductions, invariant and constant stores, external SIMD calls, invariant early-break conditions, and SLP failures on multiple x86 modes. Roots inspected in the retry path remained vect_internal_def. Constant/external children did not become a non-internal instance root; BB constructor cases do not invoke this loop analysis.

gcc/tree-vect-loop.cc:2663#1 — The requested first-operand short circuit requires vect_store_lanes_supported(..., false) != IFN_LAST. The x86 machine descriptions supply no vec_store_lanes or mask_len_store_lanes optab patterns, so this support probe always returns IFN_LAST.

gcc/tree-vect-loop.cc:2669#1 — The requested first-operand short circuit of STMT_VINFO_GROUPED_ACCESS requires vinfo->dr_aux.dr == NULL. vect_gather_slp_loads adds a node to SLP_INSTANCE_LOADS only after STMT_VINFO_DATA_REF(representative) exists and is a read. No data-reference object is removed between gathering at 2329 and this retry loop.

gcc/tree-vect-loop.cc:2676#1 — The requested first-operand short circuit requires vect_load_lanes_supported(..., false) != IFN_LAST. The x86 machine descriptions supply no vec_load_lanes or mask_len_load_lanes optab patterns, so this support probe always returns IFN_LAST.

gcc/tree-vect-loop.cc:2722#1 — The requested edge skips delete because vector_costs is NULL. init_cost assigns a newly allocated target cost object at 2344 before every path to again. The only reset to NULL in this function follows this delete and then jumps to start_over; any subsequent retry must pass through init_cost again.


<!-- Reduction epilogue targets: cc1 CLI tests in test_r0_temp.py. -->

gcc/tree-vect-loop.cc:5357#0 — unable: Tried rectangular double reductions with int, unsigned, float and double accumulators, fixed and dynamic inner bounds, zero and nonzero initial values, and inner-loop novector pragmas. Fixed-bound cases report Detected double reduction and OUTER LOOP VECTORIZED, but vectorizable_reduction rewrites the instance-root statement def type at 7879-7883 before epilogue generation, and this test still sees no vect_double_reduction_def.

gcc/tree-vect-loop.cc:5360#0 — Assertion-failure edge: double reductions are PHI cycles, not linear SLP reduction chains. Reduction-chain discovery does not turn their PHI roots into is_reduc_chain instances; a valid double reduction therefore has slp_reduc true.

gcc/tree-vect-loop.cc:5360#1 — unable: Tried the fixed/dynamic rectangular double-reduction matrix, several accumulator types, initial values and novector inner loops. Outer loops vectorized and double reductions were detected, but their instance-root def type was rewritten during vectorizable_reduction and the enclosing 5357 arm was never entered.

gcc/tree-vect-loop.cc:5364#0 — Assertion-failure edge: vectorizable_reduction assigns VECT_REDUC_INFO_VECTYPE from the analyzed SLP operation vector type at 7217-7218. Unsupported or missing vector types fail SLP operation analysis before transformation calls this epilogue.

gcc/tree-vect-loop.cc:5365#1 — TYPE_MODE scalar-type arm requires vectype not to be VECTOR_TYPE. VECT_REDUC_INFO_VECTYPE is the analyzed SLP vector type; get_related_vectype_for_scalar_type constructs VECTOR_TYPE even when its machine mode is a scalar word mode.

gcc/tree-vect-loop.cc:5373#1 — unable: Tried rectangular double reductions with fixed and dynamic inner loops, nonzero initial values and several types. Successful outer-loop vectorizations still had their root statement def type rewritten at 7879-7883; double_reduc remained false in this epilogue.

gcc/tree-vect-loop.cc:5399#0 — Assertion-failure edge: a double-reduction inner PHI is classified as a nested cycle; vect_is_simple_reduction only assigns COND_REDUCTION when !nested_in_vect_loop. A conditional operation left as TREE_CODE_REDUCTION fails the commutative/associative reduction check. A valid conditional epilogue cannot have double_reduc true.

gcc/tree-vect-loop.cc:5409#0 — Assertion-failure edge: accepted COND_EXPR nodes are transformed by vectorizable_condition into VEC_COND_EXPR. Fold/extract-last reductions are handled separately and do not enter this conditional-index epilogue.

gcc/tree-vect-loop.cc:5417#0 — Assertion-failure edge: COND_REDUCTION is assigned to a recognized reduction path with COND_EXPR operations. The walk from the instance root to its reduction PHI visits those conditions and pushes their vector predicates into ccompares.

gcc/tree-vect-loop.cc:5425#1 — TYPE_MODE scalar-type arm requires a non-VECTOR_TYPE vectype; the reduction vector type comes from successful SLP vector-type analysis, including when represented using an integer word mode.

gcc/tree-vect-loop.cc:5558#2 — direct_slp_reduc requires !TYPE_VECTOR_SUBPARTS(vectype).is_constant(). This x86 build has NUM_POLY_INT_COEFFS == 1, so every vector length is constant.

gcc/tree-vect-loop.cc:5563#1 — ANY_INTEGRAL_TYPE_P outer BOOLEAN_TYPE shortcut requires vectype itself to be a scalar boolean. Reduction analysis supplies VECTOR_TYPE, including for vector masks.

gcc/tree-vect-loop.cc:5563#3 — ANY_INTEGRAL_TYPE_P outer INTEGER_TYPE shortcut requires vectype itself to be a scalar integer. Word-mode vectorization still constructs VECTOR_TYPE rather than an INTEGER_TYPE tree.

gcc/tree-vect-loop.cc:5563#5 — ANY_INTEGRAL_TYPE_P outer BITINT_TYPE shortcut requires a scalar bit-precise vectype. Reduction analysis supplies VECTOR_TYPE and canonicalizes bit-precise integer components to mode-precision INTEGER_TYPE.

gcc/tree-vect-loop.cc:5563#7 — ANY_INTEGRAL_TYPE_P outer COMPLEX_TYPE shortcut requires a complex vectype. Successful reduction vector types are VECTOR_TYPE; vectorizable_reduction also rejects non-pointer, non-integral, non-scalar-floating operation types.

gcc/tree-vect-loop.cc:5563#9 — ANY_INTEGRAL_TYPE_P requires a non-VECTOR_TYPE here after excluding scalar integral and complex types. The epilogue receives an analyzed VECTOR_TYPE, even for scalar word machine modes.

gcc/tree-vect-loop.cc:5563#11 — Requires an ENUMERAL_TYPE vector component. get_related_vectype_for_scalar_type explicitly rebuilds integral components whose tree code is not INTEGER_TYPE as mode-precision INTEGER_TYPE, including enums.

gcc/tree-vect-loop.cc:5563#16 — Requires a BITINT_TYPE vector component. get_related_vectype_for_scalar_type explicitly canonicalizes integral components whose tree code is not INTEGER_TYPE to mode-precision INTEGER_TYPE, including _BitInt.

gcc/tree-vect-loop.cc:5564#0 — Requires REFERENCE_TYPE in POINTER_TYPE_P(vectype). Successful reduction vectype is VECTOR_TYPE, and pointer scalar elements are canonicalized to integer vector components.

gcc/tree-vect-loop.cc:5564#2 — Requires the pointer/reference branch of TYPE_OVERFLOW_UNDEFINED, which tests flag_wrapv_pointer. Both POINTER_TYPE_P alternatives are false for the analyzed VECTOR_TYPE, so neither pointer-wrap flag arm is evaluated.

gcc/tree-vect-loop.cc:5564#3 — Requires the pointer/reference branch of TYPE_OVERFLOW_UNDEFINED, which tests flag_wrapv_pointer. Both POINTER_TYPE_P alternatives are false for the analyzed VECTOR_TYPE, so neither pointer-wrap flag arm is evaluated.

gcc/tree-vect-loop.cc:5565#1 — Requires a function code with signed integral reduction vector type and undefined overflow. Reduction analysis converts COND arithmetic internal functions to their tree codes at 7455-7465; the remaining supported function reductions are floating-point FMIN/FMAX, which fail ANY_INTEGRAL_TYPE_P before this operand.

gcc/tree-vect-loop.cc:5566#1 — The macro-expanded outer ENUMERAL_TYPE shortcut requires vectype itself to be an enum. Reduction analysis supplies VECTOR_TYPE and canonicalizes enum scalar components to INTEGER_TYPE.

gcc/tree-vect-loop.cc:5566#3 — The macro-expanded POINTER_TYPE shortcut requires vectype itself to be a pointer. The epilogue receives VECTOR_TYPE, and scalar pointer operands are converted to integer vector components by vector-type selection.

gcc/tree-vect-loop.cc:5589#1 — Requires direct_slp_reduc true. Its definition requires variable-length vector subparts, impossible with this x86 build's NUM_POLY_INT_COEFFS == 1.

gcc/tree-vect-loop.cc:5590#1 — Requires slp_reduc false after the first OR operand !slp_reduc was false. Short-circuit evaluation reaches this operand only when slp_reduc is true.

gcc/tree-vect-loop.cc:5629#3 — unable: Tried ordinary, grouped and mixed-width reductions with vectorized epilogues and accumulator reuse, then early-exit reductions with zero/nonzero initial values, fixed/non-multiple/runtime bounds and vect-partial-vector-usage=0. Reused-accumulator cases had the required skip-edge successor; early-exit cases failed earlier reuse guards and never reached the unequal-successor comparison.

gcc/tree-vect-loop.cc:5649#1 — VECTOR_BOOLEAN_TYPE_P first operand requires TREE_CODE(vectype) != VECTOR_TYPE for this edge. All accepted reduction vector types, including mask and word-mode types, are VECTOR_TYPE.

gcc/tree-vect-loop.cc:5651#1 — Requires vectype to equal the mask fallback vector type. The fallback is built with get_related_vectype_for_scalar_type, which canonicalizes BOOLEAN_TYPE scalar components to INTEGER_TYPE. A VECTOR_BOOLEAN_TYPE_P vector and that fallback have different component types and cannot be the same tree.

gcc/tree-vect-loop.cc:5770#1 — Requires COND_REDUCTION with reduc_fn != IFN_LAST after the earlier if at 5663-5664 has already handled exactly that combination. Reaching this else-if with COND_REDUCTION implies reduc_fn == IFN_LAST.

gcc/tree-vect-loop.cc:5883#0 — The enclosing direct_slp_reduc arm requires a variable-length reduction vector. NUM_POLY_INT_COEFFS == 1 in this x86 build makes TYPE_VECTOR_SUBPARTS(vectype).is_constant() true, so direct_slp_reduc is always false.

gcc/tree-vect-loop.cc:5890#0 — The enclosing direct_slp_reduc arm requires a variable-length reduction vector. NUM_POLY_INT_COEFFS == 1 in this x86 build makes TYPE_VECTOR_SUBPARTS(vectype).is_constant() true, so direct_slp_reduc is always false.

gcc/tree-vect-loop.cc:5890#1 — The enclosing direct_slp_reduc arm requires a variable-length reduction vector. NUM_POLY_INT_COEFFS == 1 in this x86 build makes TYPE_VECTOR_SUBPARTS(vectype).is_constant() true, so direct_slp_reduc is always false.

gcc/tree-vect-loop.cc:5891#0 — The enclosing direct_slp_reduc arm requires a variable-length reduction vector. NUM_POLY_INT_COEFFS == 1 in this x86 build makes TYPE_VECTOR_SUBPARTS(vectype).is_constant() true, so direct_slp_reduc is always false.

gcc/tree-vect-loop.cc:5891#1 — The enclosing direct_slp_reduc arm requires a variable-length reduction vector. NUM_POLY_INT_COEFFS == 1 in this x86 build makes TYPE_VECTOR_SUBPARTS(vectype).is_constant() true, so direct_slp_reduc is always false.

gcc/tree-vect-loop.cc:5914#0 — The enclosing direct_slp_reduc arm requires a variable-length reduction vector. NUM_POLY_INT_COEFFS == 1 in this x86 build makes TYPE_VECTOR_SUBPARTS(vectype).is_constant() true, so direct_slp_reduc is always false.

gcc/tree-vect-loop.cc:5914#1 — The enclosing direct_slp_reduc arm requires a variable-length reduction vector. NUM_POLY_INT_COEFFS == 1 in this x86 build makes TYPE_VECTOR_SUBPARTS(vectype).is_constant() true, so direct_slp_reduc is always false.

gcc/tree-vect-loop.cc:5917#0 — The enclosing direct_slp_reduc arm requires a variable-length reduction vector. NUM_POLY_INT_COEFFS == 1 in this x86 build makes TYPE_VECTOR_SUBPARTS(vectype).is_constant() true, so direct_slp_reduc is always false.

gcc/tree-vect-loop.cc:5917#1 — The enclosing direct_slp_reduc arm requires a variable-length reduction vector. NUM_POLY_INT_COEFFS == 1 in this x86 build makes TYPE_VECTOR_SUBPARTS(vectype).is_constant() true, so direct_slp_reduc is always false.

gcc/tree-vect-loop.cc:5922#0 — The enclosing direct_slp_reduc arm requires a variable-length reduction vector. NUM_POLY_INT_COEFFS == 1 in this x86 build makes TYPE_VECTOR_SUBPARTS(vectype).is_constant() true, so direct_slp_reduc is always false.

gcc/tree-vect-loop.cc:5922#1 — The enclosing direct_slp_reduc arm requires a variable-length reduction vector. NUM_POLY_INT_COEFFS == 1 in this x86 build makes TYPE_VECTOR_SUBPARTS(vectype).is_constant() true, so direct_slp_reduc is always false.

gcc/tree-vect-loop.cc:5964#2 — Assertion-failure edge: when !slp_reduc, the combine-inputs block at 5588-5612 unconditionally reduces any multiple reduction inputs to one before this assertion. Scalar-result generation always starts with at least one reduction input.

gcc/tree-vect-loop.cc:5994#3 — Requires unchanged lane count after a changed mode from ix86_split_reduction. The x86 hook only maps 256/512-bit vectors to 128-bit vectors of the same element type, strictly reducing the number of lanes; all other modes are returned unchanged and skip this block.

gcc/tree-vect-loop.cc:5997#1 — Assertion-failure edges: this block requires one reduction input. SLP groups represented by one input have a power-of-two group size dividing the original lane count; ix86_split_reduction chooses a power-of-two smaller lane count. Their least common multiple is a power of two no greater than the original lane count.

gcc/tree-vect-loop.cc:5997#2 — Assertion-failure edges: this block requires one reduction input. SLP groups represented by one input have a power-of-two group size dividing the original lane count; ix86_split_reduction chooses a power-of-two smaller lane count. Their least common multiple is a power of two no greater than the original lane count.

gcc/tree-vect-loop.cc:6001#2 — Requires a reduction chain with a changed split mode reaching the else-if. For !slp_reduc, the earlier combine-inputs block ensures reduc_inputs.length() == 1. A changed split mode therefore takes the preceding if at 5985-5986, preventing this second split-mode condition from succeeding.

gcc/tree-vect-loop.cc:6001#4 — Requires a reduction chain with a changed split mode reaching the else-if. For !slp_reduc, the earlier combine-inputs block ensures reduc_inputs.length() == 1. A changed split mode therefore takes the preceding if at 5985-5986, preventing this second split-mode condition from succeeding.

gcc/tree-vect-loop.cc:6007#1 — TYPE_MODE scalar-type arm requires a non-VECTOR_TYPE reduction vectype. The earlier vector-type analysis constructs VECTOR_TYPE even when a scalar integer machine mode represents it.

gcc/tree-vect-loop.cc:6019#5 — Requires MODE_VECTOR_FRACT. The x86 generated mode table has MIN_MODE_VECTOR_FRACT == MAX_MODE_VECTOR_FRACT == VOIDmode, and reduction analysis rejects fixed-point operation types before epilogue generation.

gcc/tree-vect-loop.cc:6019#7 — Requires MODE_VECTOR_UFRACT. The x86 generated mode table has no vector unsigned-fractional modes, and vectorizable_reduction rejects fixed-point operation types.

gcc/tree-vect-loop.cc:6019#9 — Requires MODE_VECTOR_ACCUM. The x86 generated mode table has no vector accumulator modes, and vectorizable_reduction rejects fixed-point operation types.

gcc/tree-vect-loop.cc:6019#10 — Requires MODE_VECTOR_UACCUM. The x86 generated mode table has no vector unsigned-accumulator modes; reduction analysis only accepts pointer, integral or scalar floating-point operation types.

gcc/tree-vect-loop.cc:6020#1 — Requires MODE_VECTOR_BOOL in the expanded VECTOR_MODE_P test. The generated x86 mode table has MIN_MODE_VECTOR_BOOL == MAX_MODE_VECTOR_BOOL == VOIDmode. Native AVX-512 masks use scalar QI/HI/SI/DI machine modes instead.

gcc/tree-vect-loop.cc:6190#2 — Assertion-failure edge: epilogue adjustment initialization requires initial_values.length() == 1 at 8400-8406. An unchained SLP reduction stores one initial value per scalar PHI, so a non-null adjustment for slp_reduc implies group_size == 1.

gcc/tree-vect-loop.cc:6192#0 — adjustment_def is initialized to NULL at 5368 and is assigned from reduction metadata only in the non-double branch at 5373-5376. No intervening code assigns it, so entering if(adjustment_def) at 6188 guarantees double_reduc is false.

gcc/tree-vect-loop.cc:6194#0 — The enclosing double_reduc adjustment block is dead: adjustment_def starts NULL and the double_reduc branch at 5373 deliberately leaves it NULL. The outer if(adjustment_def) excludes all double_reduc executions.

gcc/tree-vect-loop.cc:6194#1 — The enclosing double_reduc adjustment block is dead: adjustment_def starts NULL and the double_reduc branch at 5373 deliberately leaves it NULL. The outer if(adjustment_def) excludes all double_reduc executions.

gcc/tree-vect-loop.cc:6202#0 — Assertion-failure edge: the adjustment comes from the scalar reduction PHI initial value (or a compatible reused scalar adjustment). Scalar PHI inputs have the scalar result type; vector initial definitions are stored separately and are not epilogue adjustments.

gcc/tree-vect-loop.cc:6248#0 — Assertion-failure edge: analysis fixes one scalar live-out for a reduction chain, or group_size scalar live-outs for an SLP group. Each accepted epilogue scheme produces exactly that many scalar results; unsupported group/vector layouts are rejected during reduction analysis.

gcc/tree-vect-loop.cc:6263#0 — Assertion-failure edge: vectorization operates in loop-closed SSA form. Non-debug uses outside the reduction loop of a value defined inside it are exit PHIs inserted by loop-closed SSA rewriting.

gcc/tree-vect-loop.cc:6278#0 — unify_with_main_loop_p is enabled only for a reused-accumulator epilogue whose exit block has the skip-edge destination as its sole successor. The epilogue exit PHI has one non-debug use in the result-merging PHI at that destination; downstream scalar uses are after the merge, so the single_imm_use failure requires breaking this constructed SSA layout.

gcc/tree-vect-loop.cc:6290#2 — unable: Tried returns_twice functions and __builtin_setjmp before/after reductions, repeated outer loops, backward branches, fixed trip counts divisible by the VF, and volatile computed-goto label tables. Reductions vectorized, but their loop-exit names fed ordinary PHIs or copies before the abnormal dispatcher/label PHIs. The direct use edge inspected here remained non-abnormal.

gcc/tree-vect-loop.cc:6290#4 — unable: Tried returns_twice functions and __builtin_setjmp before/after reductions, repeated outer loops, backward branches, fixed trip counts divisible by the VF, and volatile computed-goto label tables. Reductions vectorized, but their loop-exit names fed ordinary PHIs or copies before the abnormal dispatcher/label PHIs. The direct use edge inspected here remained non-abnormal.

gcc/tree-vect-loop.cc:6292#0 — Assertion-failure edge: an SSA name used as a PHI argument on an EDGE_ABNORMAL edge is marked SSA_NAME_OCCURS_IN_ABNORMAL_PHI by SSA construction and maintained by CFG/PHI updates (including add_phi_arg). This assertion checks that invariant after the edge flag test.

gcc/tree-vect-loop.cc:6292#1 — unable: Tried returns_twice/setjmp with runtime and fixed trip counts, repeated/backward control flow, and computed gotos after reductions. Vectorized reduction results reached copies or normal merge PHIs before abnormal PHIs, leaving the enclosing abnormal-use arm at 6290 untaken.



vectorizable_live_operation — this session: 27 passing CLI cases, 15/55 requested targets taken. Remaining targets below distinguish source/backend barriers from unsuccessful attempts (unable:). Measured using TESTGEN_GCOV=/usr/bin/gcov-11.

gcc/tree-vect-loop.cc:10208#0 — The analysis callers can_vectorize_live_stmts and vect_slp_analyze_node_operations_1 require STMT_VINFO_LIVE_P; vect_bb_slp_mark_live_stmts sets it immediately before calling. Transformation only visits SLP_TREE_LIVE_LANES saved by those successful analyses, and does not clear the live flag. The first assertion operand is therefore true; neither evaluation of the early-break operand nor assertion failure is exposed by the CLI.

gcc/tree-vect-loop.cc:10208#2 — The analysis callers can_vectorize_live_stmts and vect_slp_analyze_node_operations_1 require STMT_VINFO_LIVE_P; vect_bb_slp_mark_live_stmts sets it immediately before calling. Transformation only visits SLP_TREE_LIVE_LANES saved by those successful analyses, and does not clear the live flag. The first assertion operand is therefore true; neither evaluation of the early-break operand nor assertion failure is exposed by the CLI.

gcc/tree-vect-loop.cc:10208#3 — The analysis callers can_vectorize_live_stmts and vect_slp_analyze_node_operations_1 require STMT_VINFO_LIVE_P; vect_bb_slp_mark_live_stmts sets it immediately before calling. Transformation only visits SLP_TREE_LIVE_LANES saved by those successful analyses, and does not clear the live flag. The first assertion operand is therefore true; neither evaluation of the early-break operand nor assertion failure is exposed by the CLI.

gcc/tree-vect-loop.cc:10228#0 — EXTRACT_LAST_REDUCTION is selected at tree-vect-loop.cc:7317-7328 only when IFN_FOLD_EXTRACT_LAST or IFN_LEN_FOLD_EXTRACT_LAST is supported. The available x86 backend has neither optab pattern. Conditional last-value reductions instead use the other conditional-reduction implementations.

gcc/tree-vect-loop.cc:10264#0 — BB SLP marks all internal-node scalar statements relevant in vect_mark_slp_stmts_relevant before operation analysis. For loops, standalone live invariant assignments have relevance vect_unused_in_scope, whereas live-root discovery at tree-vect-slp.cc:6034 requires vect_used_only_live; statements reached through relevant uses are marked relevant by the worklist. A GIMPLE k+7 assignment retained inside the loop with loop-invariant motion/PRE/FRE disabled was marked relevant 0, live 1 and left outside the SLP graph.

gcc/tree-vect-loop.cc:10266#0 — The irrelevant-statement body at 10264 is excluded by SLP relevance marking and live-root discovery: BB nodes are marked relevant, and loop live roots require vect_used_only_live rather than vect_unused_in_scope. Preserved GIMPLE invariant k+7 remained outside the SLP graph. In addition, vect_stmt_relevant_p promotes nonsimple/noninvariant live statements to vect_used_only_live, excluding failure of this assertion for an irrelevant live statement.

gcc/tree-vect-loop.cc:10266#1 — The irrelevant-statement body at 10264 is excluded by SLP relevance marking and live-root discovery: BB nodes are marked relevant, and loop live roots require vect_used_only_live rather than vect_unused_in_scope. Preserved GIMPLE invariant k+7 remained outside the SLP graph. In addition, vect_stmt_relevant_p promotes nonsimple/noninvariant live statements to vect_used_only_live, excluding failure of this assertion for an irrelevant live statement.

gcc/tree-vect-loop.cc:10267#0 — The dump check is behind the excluded irrelevant-statement body at 10264. BB SLP marks internal scalar statements relevant; loop live-root discovery requires vect_used_only_live and does not build a root for live invariant statements with vect_unused_in_scope. Retaining a GIMPLE invariant assignment and disabling motion/PRE/FRE did not change that root-selection check.

gcc/tree-vect-loop.cc:10267#1 — The dump check is behind the excluded irrelevant-statement body at 10264. BB SLP marks internal scalar statements relevant; loop live-root discovery requires vect_used_only_live and does not build a root for live invariant statements with vect_unused_in_scope. Retaining a GIMPLE invariant assignment and disabling motion/PRE/FRE did not change that root-selection check.

gcc/tree-vect-loop.cc:10274#0 — This is the failure arm of gcc_assert(slp_index >= 0). All callers obtain the lane index from FOR_EACH_VEC_ELT, an unsigned BB lane counter, or the saved SLP_TREE_LIVE_LANES list populated with those indices; the CLI cannot supply a negative lane index.

gcc/tree-vect-loop.cc:10289#0 — The x86 build has NUM_POLY_INT_COEFFS == 1 (_build/gcc/insn-modes.h). pos and the positive TYPE_VECTOR_SUBPARTS denominator are compile-time constants, so can_div_trunc_p can always compute their truncated quotient and remainder. Its inability-to-divide path requires a variable-length polynomial vector configuration unavailable in this cc1.

gcc/tree-vect-loop.cc:10291#0 — The preceding can_div_trunc_p cannot fail for constant pos and positive constant nunits in this x86 build (NUM_POLY_INT_COEFFS == 1). Therefore the diagnostic body is excluded with or without dump flags.

gcc/tree-vect-loop.cc:10291#1 — The preceding can_div_trunc_p cannot fail for constant pos and positive constant nunits in this x86 build (NUM_POLY_INT_COEFFS == 1). Therefore the diagnostic body is excluded with or without dump flags.

gcc/tree-vect-loop.cc:10322#0 — The available x86 backend has no extract_last optab pattern. direct_internal_fn_supported_p(IFN_EXTRACT_LAST, vectype, OPTIMIZE_FOR_SPEED) is false for its supported vector modes; changing -march among SSE/AVX/AVX-512 cannot add an absent optab implementation.

gcc/tree-vect-loop.cc:10327#0 — can_vec_extract_var_idx_p tests whether the vec_extract instruction accepts a register index. The x86 scalar vec_extract expansions in config/i386/sse.md require const_int_operand (and the half-vector expansions require a constant 0/1). Thus their index predicate rejects the register used by this capability check.

gcc/tree-vect-loop.cc:10328#0 — This TYPE_MODE(vectype) macro arm requires a non-VECTOR_TYPE. vectype is the SLP vector type whose TYPE_VECTOR_SUBPARTS is already used at 10201 and which is selected as a vector type by SLP type analysis.

gcc/tree-vect-loop.cc:10328#3 — This TYPE_MODE(TREE_TYPE(vectype)) macro arm requires a vector element type. SLP vector type selection builds vectors of supported scalar integral/pointer/floating/Boolean elements, not vectors of vector elements.

gcc/tree-vect-loop.cc:10362#2 — For every nonreduction live loop node, analysis at 10301-10340 disables partial vectors if the SLP lane count is not 1, if there are multiple copies, or if neither EXTRACT_LAST nor variable-index vec_extract is supported. Both extraction capabilities are absent from this x86 backend, so successful live-value transformation has USING_PARTIAL_VECTORS_P false. Both FULLY_MASKED_P and FULLY_WITH_LENGTH_P short-circuit on that flag, excluding the requested later operands/lane test and assertion-failure arm.

gcc/tree-vect-loop.cc:10362#4 — For every nonreduction live loop node, analysis at 10301-10340 disables partial vectors if the SLP lane count is not 1, if there are multiple copies, or if neither EXTRACT_LAST nor variable-index vec_extract is supported. Both extraction capabilities are absent from this x86 backend, so successful live-value transformation has USING_PARTIAL_VECTORS_P false. Both FULLY_MASKED_P and FULLY_WITH_LENGTH_P short-circuit on that flag, excluding the requested later operands/lane test and assertion-failure arm.

gcc/tree-vect-loop.cc:10362#5 — For every nonreduction live loop node, analysis at 10301-10340 disables partial vectors if the SLP lane count is not 1, if there are multiple copies, or if neither EXTRACT_LAST nor variable-index vec_extract is supported. Both extraction capabilities are absent from this x86 backend, so successful live-value transformation has USING_PARTIAL_VECTORS_P false. Both FULLY_MASKED_P and FULLY_WITH_LENGTH_P short-circuit on that flag, excluding the requested later operands/lane test and assertion-failure arm.

gcc/tree-vect-loop.cc:10362#6 — For every nonreduction live loop node, analysis at 10301-10340 disables partial vectors if the SLP lane count is not 1, if there are multiple copies, or if neither EXTRACT_LAST nor variable-index vec_extract is supported. Both extraction capabilities are absent from this x86 backend, so successful live-value transformation has USING_PARTIAL_VECTORS_P false. Both FULLY_MASKED_P and FULLY_WITH_LENGTH_P short-circuit on that flag, excluding the requested later operands/lane test and assertion-failure arm.

gcc/tree-vect-loop.cc:10362#8 — For every nonreduction live loop node, analysis at 10301-10340 disables partial vectors if the SLP lane count is not 1, if there are multiple copies, or if neither EXTRACT_LAST nor variable-index vec_extract is supported. Both extraction capabilities are absent from this x86 backend, so successful live-value transformation has USING_PARTIAL_VECTORS_P false. Both FULLY_MASKED_P and FULLY_WITH_LENGTH_P short-circuit on that flag, excluding the requested later operands/lane test and assertion-failure arm.

gcc/tree-vect-loop.cc:10362#9 — For every nonreduction live loop node, analysis at 10301-10340 disables partial vectors if the SLP lane count is not 1, if there are multiple copies, or if neither EXTRACT_LAST nor variable-index vec_extract is supported. Both extraction capabilities are absent from this x86 backend, so successful live-value transformation has USING_PARTIAL_VECTORS_P false. Both FULLY_MASKED_P and FULLY_WITH_LENGTH_P short-circuit on that flag, excluding the requested later operands/lane test and assertion-failure arm.

gcc/tree-vect-loop.cc:10362#10 — For every nonreduction live loop node, analysis at 10301-10340 disables partial vectors if the SLP lane count is not 1, if there are multiple copies, or if neither EXTRACT_LAST nor variable-index vec_extract is supported. Both extraction capabilities are absent from this x86 backend, so successful live-value transformation has USING_PARTIAL_VECTORS_P false. Both FULLY_MASKED_P and FULLY_WITH_LENGTH_P short-circuit on that flag, excluding the requested later operands/lane test and assertion-failure arm.

gcc/tree-vect-loop.cc:10362#11 — For every nonreduction live loop node, analysis at 10301-10340 disables partial vectors if the SLP lane count is not 1, if there are multiple copies, or if neither EXTRACT_LAST nor variable-index vec_extract is supported. Both extraction capabilities are absent from this x86 backend, so successful live-value transformation has USING_PARTIAL_VECTORS_P false. Both FULLY_MASKED_P and FULLY_WITH_LENGTH_P short-circuit on that flag, excluding the requested later operands/lane test and assertion-failure arm.

gcc/tree-vect-loop.cc:10401#1 — FOR_EACH_IMM_USE_STMT has already selected a statement containing a use of lhs, so the inner use iterator has at least one operand. Its body unconditionally breaks at 10434 after processing the first operand; it cannot reach the empty/exhausted inner-iterator arm.

gcc/tree-vect-loop.cc:10405#0 — This is the assertion-failure arm. Loop-closed SSA construction ensures every nondebug out-of-loop use of lhs is a PHI argument on an exit edge of this loop. The vectorization pipeline builds/maintains that form before these uses are visited.

gcc/tree-vect-loop.cc:10439#2 — This is the failure arm of the assertion that remaining uses are debug statements or inside the loop. The preceding loop replaces and removes each out-of-loop LC-SSA PHI use of lhs at 10429-10434, leaving exactly the uses permitted by this assertion.

gcc/tree-vect-loop.cc:10446#1 — VECTOR_BOOLEAN_TYPE_P first checks VECTOR_TYPE. SLP type selection and the earlier TYPE_VECTOR_SUBPARTS(vectype) at 10201 require a vector type; this non-vector operand arm is excluded even when the element is not Boolean.

gcc/tree-vect-loop.cc:10453#1 — unable: Tried ordinary BB arithmetic/comparison lanes, vector parameters, a vector SSA definition initialized by a literal constant, and GIMPLE copies, casts and identity operations starting at slp. Accepted live nodes always produced a freshly defined SSA lane extract; literal scalar assignments were external/constant leaves rather than live internal nodes. No non-SSA extraction result was obtained.

gcc/tree-vect-loop.cc:10457#1 — unable: Tried vector-parameter identity permutations, literal-initialized vector SSA inputs, scalar constants/casts and GIMPLE identity operations. The parameter reached the default-definition arm, but every accepted internal live node still had an SSA vec_lhs. A constant/non-SSA vector definition retaining a live scalar lane was not established.

gcc/tree-vect-loop.cc:10489#1 — unable: Tried default vector parameters, constant-initialized vector SSA inputs, Boolean extraction, and GIMPLE scalar copies/casts/identity operations. new_tree was always a fresh lane-extract definition, never a default SSA definition; only vec_lhs could remain a default definition.

gcc/tree-vect-loop.cc:10491#1 — unable: Tried ordinary and Boolean BB lanes, constant-initialized vectors, default vector parameters and GIMPLE identity operations. The first TREE_CODE(new_tree)==SSA_NAME operand (attributed to this line) always held for accepted live nodes; no non-SSA new_tree survived analysis/transformation.

gcc/tree-vect-loop.cc:10491#2 — unable: Tried 288 shared BB expression/store combinations, 84 packs spanning loop boundaries, and 30 explicit vector constructors with mixed scalar operands and store orderings. External leaves retained their scalar computations or insertion-place analysis rejected early uses; accepted lane-extract definitions continued to dominate the non-PHI uses. Cross-loop cases reached the later LC-SSA fallback, not this dominance fallback.

gcc/tree-vect-loop.cc:10491#4 — unable: Tried 288 shared BB expression/store combinations, 84 packs spanning loop boundaries, and 30 explicit vector constructors with mixed scalar operands and store orderings. External leaves retained their scalar computations or insertion-place analysis rejected early uses; accepted lane-extract definitions continued to dominate the non-PHI uses. Cross-loop cases reached the later LC-SSA fallback, not this dominance fallback.

gcc/tree-vect-loop.cc:10494#0 — unable: Tried shared BB arithmetic/store packs, mixed explicit vector constructors, and preheader/inner-loop packs with PRE/FRE/invariant motion disabled, with and without dumps. The guard at 10488-10492 did not find an accepted non-PHI use preceding the vector definition; early uses were rejected during insertion-place analysis or kept scalar as external leaves.

gcc/tree-vect-loop.cc:10494#1 — unable: Tried shared BB arithmetic/store packs, mixed explicit vector constructors, and preheader/inner-loop packs with PRE/FRE/invariant motion disabled, with and without dumps. The guard at 10488-10492 did not find an accepted non-PHI use preceding the vector definition; early uses were rejected during insertion-place analysis or kept scalar as external leaves.

gcc/tree-vect-loop.cc:10509#1 — unable: Tried default vector parameters, constant-initialized vectors and GIMPLE copies/casts/identity operations. Extraction always created a new SSA definition, so new_tree never satisfied SSA_NAME_IS_DEFAULT_DEF. The successful default-definition case applies to vec_lhs at 10511 instead.

gcc/tree-vect-loop.cc:10510#1 — unable: Tried literal vector definitions, scalar constant assignments/casts and GIMPLE identity operations as well as vector parameters. Every accepted live internal node used an SSA vec_lhs; literal leaves did not acquire live internal scalar lanes.

gcc/tree-vect-loop.cc:10520#1 — unable: Tried ordinary/Boolean BB lanes, GIMPLE constant and identity operations, and literal-initialized/default vector inputs. The first TREE_CODE(new_tree)==SSA_NAME operand attributed to this line always held. Child, sibling and outer-scope loops took the requested later flow_loop_nested_p arms, but did not produce a non-SSA new_tree.



## vect_check_gather_scatter CLI targets

Measured with TESTGEN_GCOV=/usr/bin/gcov-11 agent-target-check: 13 passing tests, 12 of 59 requested branches taken. The GCC 17 cc1 was itself instrumented by GCC 11; its B14* coverage format requires the system gcov-11 reader. The tests invoke cc1 through run_cli and do not inspect coverage data.

gcc/tree-vect-data-refs.cc:4733#3 — vect_find_stmt_data_reference at 5085-5097 rejects a data-reference-bearing GIMPLE_CALL unless it is internal MASK_LOAD or MASK_STORE. Thus a noninternal call cannot reach this test with a data reference.

gcc/tree-vect-data-refs.cc:4736#0 — The x86 backend has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. supports_vec_gather_load_p/supports_vec_scatter_store_p therefore return false, and vect_recog_gather_scatter_pattern requires gs_info.ifn != IFN_LAST before creating a gather/scatter IFN. Direct GIMPLE gather/scatter calls cannot bypass this: get_references_in_stmt treats these IFNs as memory-clobbering calls, and vect_find_stmt_data_reference only accepts MASK_LOAD/MASK_STORE data-reference calls. The internal_gather_scatter_fn_p true body is never entered in this build.

gcc/tree-vect-data-refs.cc:4744#0 — The x86 backend has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. supports_vec_gather_load_p/supports_vec_scatter_store_p therefore return false, and vect_recog_gather_scatter_pattern requires gs_info.ifn != IFN_LAST before creating a gather/scatter IFN. Direct GIMPLE gather/scatter calls cannot bypass this: get_references_in_stmt treats these IFNs as memory-clobbering calls, and vect_find_stmt_data_reference only accepts MASK_LOAD/MASK_STORE data-reference calls. The internal_gather_scatter_fn_p true body is never entered in this build.

gcc/tree-vect-data-refs.cc:4744#1 — The x86 backend has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. supports_vec_gather_load_p/supports_vec_scatter_store_p therefore return false, and vect_recog_gather_scatter_pattern requires gs_info.ifn != IFN_LAST before creating a gather/scatter IFN. Direct GIMPLE gather/scatter calls cannot bypass this: get_references_in_stmt treats these IFNs as memory-clobbering calls, and vect_find_stmt_data_reference only accepts MASK_LOAD/MASK_STORE data-reference calls. The internal_gather_scatter_fn_p true body is never entered in this build.

gcc/tree-vect-data-refs.cc:4744#2 — The x86 backend has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. supports_vec_gather_load_p/supports_vec_scatter_store_p therefore return false, and vect_recog_gather_scatter_pattern requires gs_info.ifn != IFN_LAST before creating a gather/scatter IFN. Direct GIMPLE gather/scatter calls cannot bypass this: get_references_in_stmt treats these IFNs as memory-clobbering calls, and vect_find_stmt_data_reference only accepts MASK_LOAD/MASK_STORE data-reference calls. The internal_gather_scatter_fn_p true body is never entered in this build.

gcc/tree-vect-data-refs.cc:4744#3 — The x86 backend has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. supports_vec_gather_load_p/supports_vec_scatter_store_p therefore return false, and vect_recog_gather_scatter_pattern requires gs_info.ifn != IFN_LAST before creating a gather/scatter IFN. Direct GIMPLE gather/scatter calls cannot bypass this: get_references_in_stmt treats these IFNs as memory-clobbering calls, and vect_find_stmt_data_reference only accepts MASK_LOAD/MASK_STORE data-reference calls. The internal_gather_scatter_fn_p true body is never entered in this build.

gcc/tree-vect-data-refs.cc:4744#4 — The x86 backend has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. supports_vec_gather_load_p/supports_vec_scatter_store_p therefore return false, and vect_recog_gather_scatter_pattern requires gs_info.ifn != IFN_LAST before creating a gather/scatter IFN. Direct GIMPLE gather/scatter calls cannot bypass this: get_references_in_stmt treats these IFNs as memory-clobbering calls, and vect_find_stmt_data_reference only accepts MASK_LOAD/MASK_STORE data-reference calls. The internal_gather_scatter_fn_p true body is never entered in this build.

gcc/tree-vect-data-refs.cc:4744#5 — The x86 backend has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. supports_vec_gather_load_p/supports_vec_scatter_store_p therefore return false, and vect_recog_gather_scatter_pattern requires gs_info.ifn != IFN_LAST before creating a gather/scatter IFN. Direct GIMPLE gather/scatter calls cannot bypass this: get_references_in_stmt treats these IFNs as memory-clobbering calls, and vect_find_stmt_data_reference only accepts MASK_LOAD/MASK_STORE data-reference calls. The internal_gather_scatter_fn_p true body is never entered in this build.

gcc/tree-vect-data-refs.cc:4744#6 — The x86 backend has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. supports_vec_gather_load_p/supports_vec_scatter_store_p therefore return false, and vect_recog_gather_scatter_pattern requires gs_info.ifn != IFN_LAST before creating a gather/scatter IFN. Direct GIMPLE gather/scatter calls cannot bypass this: get_references_in_stmt treats these IFNs as memory-clobbering calls, and vect_find_stmt_data_reference only accepts MASK_LOAD/MASK_STORE data-reference calls. The internal_gather_scatter_fn_p true body is never entered in this build.

gcc/tree-vect-data-refs.cc:4744#7 — The x86 backend has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. supports_vec_gather_load_p/supports_vec_scatter_store_p therefore return false, and vect_recog_gather_scatter_pattern requires gs_info.ifn != IFN_LAST before creating a gather/scatter IFN. Direct GIMPLE gather/scatter calls cannot bypass this: get_references_in_stmt treats these IFNs as memory-clobbering calls, and vect_find_stmt_data_reference only accepts MASK_LOAD/MASK_STORE data-reference calls. The internal_gather_scatter_fn_p true body is never entered in this build.

gcc/tree-vect-data-refs.cc:4745#0 — The x86 backend has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. supports_vec_gather_load_p/supports_vec_scatter_store_p therefore return false, and vect_recog_gather_scatter_pattern requires gs_info.ifn != IFN_LAST before creating a gather/scatter IFN. Direct GIMPLE gather/scatter calls cannot bypass this: get_references_in_stmt treats these IFNs as memory-clobbering calls, and vect_find_stmt_data_reference only accepts MASK_LOAD/MASK_STORE data-reference calls. The internal_gather_scatter_fn_p true body is never entered in this build.

gcc/tree-vect-data-refs.cc:4745#1 — The x86 backend has no gather_load, mask_gather_load, mask_len_gather_load, scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns. supports_vec_gather_load_p/supports_vec_scatter_store_p therefore return false, and vect_recog_gather_scatter_pattern requires gs_info.ifn != IFN_LAST before creating a gather/scatter IFN. Direct GIMPLE gather/scatter calls cannot bypass this: get_references_in_stmt treats these IFNs as memory-clobbering calls, and vect_find_stmt_data_reference only accepts MASK_LOAD/MASK_STORE data-reference calls. The internal_gather_scatter_fn_p true body is never entered in this build.

gcc/tree-vect-data-refs.cc:4748#3 — The only initial data-reference calls accepted by vect_find_stmt_data_reference are IFN_MASK_LOAD and IFN_MASK_STORE. IFN_MASK_STORE makes the second equality true; another IFN cannot reach the false second equality here. A recognized gather/scatter pattern would return at 4746 instead.

gcc/tree-vect-data-refs.cc:4754#3 — This TYPE_MODE macro jump requires vectype to be a non-VECTOR_TYPE. vect_analyze_data_refs obtains vectype from get_vectype_for_scalar_type and rejects missing types before calling vect_check_gather_scatter; the other callers likewise pass the selected vector type. Even word-mode vectors retain VECTOR_TYPE.

gcc/tree-vect-data-refs.cc:4756#1 — This TYPE_MODE macro jump requires vectype to be a non-VECTOR_TYPE. vect_analyze_data_refs obtains vectype from get_vectype_for_scalar_type and rejects missing types before calling vect_check_gather_scatter; the other callers likewise pass the selected vector type. Even word-mode vectors retain VECTOR_TYPE.

gcc/tree-vect-data-refs.cc:4762#1 — For the only accepted masked data-reference IFNs, get_references_in_stmt constructs DR_REF with fold_build2(MEM_REF, ..., call_arg_0, zero). Thus masked_p implies the artificial reference is MEM_REF at this first check.

gcc/tree-vect-data-refs.cc:4763#1 — unable: Tried ordinary masked gathers, pointer PHIs, runtime pointer strides, invariant masked pointers and GIMPLE MASK_LOAD with an address of an array element. Every masked reference that reached this check used an SSA address. Invariant/minimal-address accesses were classified as invariant loads or rejected earlier; no accepted masked reference with a non-SSA base operand reached the check.

gcc/tree-vect-data-refs.cc:4764#1 — get_references_in_stmt builds the artificial MEM_REF for MASK_LOAD/MASK_STORE using build_int_cst(TREE_TYPE(call_arg_1), 0) as operand 1. No earlier operation in vect_check_gather_scatter changes that reference before this zero-offset test.

gcc/tree-vect-data-refs.cc:4765#3 — unable: Tried masked pointer PHIs, runtime strides, invariant pointer loads and GIMPLE masked addresses of invariant array elements with loop invariant motion/PRE/FRE disabled. The calls reaching vect_check_gather_scatter still had addresses defined in the loop. Invariant masked loads took the invariant/unsupported-load paths before this check could test an invariant SSA address.

gcc/tree-vect-data-refs.cc:4848#0 — unable: Tried pointer-table accesses with invariant columns, preserved SSA copies, a loop-local cast of an external unsigned-short index to a pointer, and GIMPLE masked addresses of invariant array elements. Scalar data-reference analysis recognized truly invariant addresses with step 0; gather candidates peeled to loads/PHIs defined in the loop. No invariant SSA offset reached this return.

gcc/tree-vect-data-refs.cc:4860#0 — unable: Tried ordinary and GIMPLE array references with variable/invariant indices, packed fields, explicit BIT_FIELD_REF and array-valued MEM_REF with nonzero offsets. get_inner_reference produced constant, SSA, PLUS, MULT and conversion offsets. I did not obtain a valid reference whose returned offset was a top-level ternary expression.

gcc/tree-vect-data-refs.cc:4903#0 — The requested arm requires use_ifn_p to be true. The x86 backend provides gathers/scatters through TARGET_VECTORIZE_BUILTIN_GATHER/SCATTER, with no gather_load/scatter_store-family convert optab patterns in its machine descriptions or generated insn codes. Both supports_vec_gather_load_p and supports_vec_scatter_store_p return false for every supported vector mode, so the preceding use_ifn_p guard short-circuits these operands/bodies. Tested baseline SSE, Haswell AVX2 and Ice Lake AVX-512, including gather/scatter enable/disable options.

gcc/tree-vect-data-refs.cc:4903#1 — The requested arm requires use_ifn_p to be true. The x86 backend provides gathers/scatters through TARGET_VECTORIZE_BUILTIN_GATHER/SCATTER, with no gather_load/scatter_store-family convert optab patterns in its machine descriptions or generated insn codes. Both supports_vec_gather_load_p and supports_vec_scatter_store_p return false for every supported vector mode, so the preceding use_ifn_p guard short-circuits these operands/bodies. Tested baseline SSE, Haswell AVX2 and Ice Lake AVX-512, including gather/scatter enable/disable options.

gcc/tree-vect-data-refs.cc:4911#0 — The requested arm requires use_ifn_p to be true. The x86 backend provides gathers/scatters through TARGET_VECTORIZE_BUILTIN_GATHER/SCATTER, with no gather_load/scatter_store-family convert optab patterns in its machine descriptions or generated insn codes. Both supports_vec_gather_load_p and supports_vec_scatter_store_p return false for every supported vector mode, so the preceding use_ifn_p guard short-circuits these operands/bodies. Tested baseline SSE, Haswell AVX2 and Ice Lake AVX-512, including gather/scatter enable/disable options.

gcc/tree-vect-data-refs.cc:4911#2 — The requested arm requires use_ifn_p to be true. The x86 backend provides gathers/scatters through TARGET_VECTORIZE_BUILTIN_GATHER/SCATTER, with no gather_load/scatter_store-family convert optab patterns in its machine descriptions or generated insn codes. Both supports_vec_gather_load_p and supports_vec_scatter_store_p return false for every supported vector mode, so the preceding use_ifn_p guard short-circuits these operands/bodies. Tested baseline SSE, Haswell AVX2 and Ice Lake AVX-512, including gather/scatter enable/disable options.

gcc/tree-vect-data-refs.cc:4911#3 — The requested arm requires use_ifn_p to be true. The x86 backend provides gathers/scatters through TARGET_VECTORIZE_BUILTIN_GATHER/SCATTER, with no gather_load/scatter_store-family convert optab patterns in its machine descriptions or generated insn codes. Both supports_vec_gather_load_p and supports_vec_scatter_store_p return false for every supported vector mode, so the preceding use_ifn_p guard short-circuits these operands/bodies. Tested baseline SSE, Haswell AVX2 and Ice Lake AVX-512, including gather/scatter enable/disable options.

gcc/tree-vect-data-refs.cc:4911#4 — The requested arm requires use_ifn_p to be true. The x86 backend provides gathers/scatters through TARGET_VECTORIZE_BUILTIN_GATHER/SCATTER, with no gather_load/scatter_store-family convert optab patterns in its machine descriptions or generated insn codes. Both supports_vec_gather_load_p and supports_vec_scatter_store_p return false for every supported vector mode, so the preceding use_ifn_p guard short-circuits these operands/bodies. Tested baseline SSE, Haswell AVX2 and Ice Lake AVX-512, including gather/scatter enable/disable options.

gcc/tree-vect-data-refs.cc:4929#3 — This second POINTER_TYPE_P macro jump requires TREE_CODE(TREE_TYPE(op0)) == REFERENCE_TYPE after excluding POINTER_TYPE. cc1 is the C frontend; neither C declarations nor its GIMPLE type-name parser can introduce the C++ REFERENCE_TYPE needed for this arm.

gcc/tree-vect-data-refs.cc:4936#0 — The requested arm requires use_ifn_p to be true. The x86 backend provides gathers/scatters through TARGET_VECTORIZE_BUILTIN_GATHER/SCATTER, with no gather_load/scatter_store-family convert optab patterns in its machine descriptions or generated insn codes. Both supports_vec_gather_load_p and supports_vec_scatter_store_p return false for every supported vector mode, so the preceding use_ifn_p guard short-circuits these operands/bodies. Tested baseline SSE, Haswell AVX2 and Ice Lake AVX-512, including gather/scatter enable/disable options.

gcc/tree-vect-data-refs.cc:4936#1 — The requested arm requires use_ifn_p to be true. The x86 backend provides gathers/scatters through TARGET_VECTORIZE_BUILTIN_GATHER/SCATTER, with no gather_load/scatter_store-family convert optab patterns in its machine descriptions or generated insn codes. Both supports_vec_gather_load_p and supports_vec_scatter_store_p return false for every supported vector mode, so the preceding use_ifn_p guard short-circuits these operands/bodies. Tested baseline SSE, Haswell AVX2 and Ice Lake AVX-512, including gather/scatter enable/disable options.

gcc/tree-vect-data-refs.cc:4937#0 — The requested arm requires use_ifn_p to be true. The x86 backend provides gathers/scatters through TARGET_VECTORIZE_BUILTIN_GATHER/SCATTER, with no gather_load/scatter_store-family convert optab patterns in its machine descriptions or generated insn codes. Both supports_vec_gather_load_p and supports_vec_scatter_store_p return false for every supported vector mode, so the preceding use_ifn_p guard short-circuits these operands/bodies. Tested baseline SSE, Haswell AVX2 and Ice Lake AVX-512, including gather/scatter enable/disable options.

gcc/tree-vect-data-refs.cc:4937#1 — The requested arm requires use_ifn_p to be true. The x86 backend provides gathers/scatters through TARGET_VECTORIZE_BUILTIN_GATHER/SCATTER, with no gather_load/scatter_store-family convert optab patterns in its machine descriptions or generated insn codes. Both supports_vec_gather_load_p and supports_vec_scatter_store_p return false for every supported vector mode, so the preceding use_ifn_p guard short-circuits these operands/bodies. Tested baseline SSE, Haswell AVX2 and Ice Lake AVX-512, including gather/scatter enable/disable options.

gcc/tree-vect-data-refs.cc:4937#2 — The requested arm requires use_ifn_p to be true. The x86 backend provides gathers/scatters through TARGET_VECTORIZE_BUILTIN_GATHER/SCATTER, with no gather_load/scatter_store-family convert optab patterns in its machine descriptions or generated insn codes. Both supports_vec_gather_load_p and supports_vec_scatter_store_p return false for every supported vector mode, so the preceding use_ifn_p guard short-circuits these operands/bodies. Tested baseline SSE, Haswell AVX2 and Ice Lake AVX-512, including gather/scatter enable/disable options.

gcc/tree-vect-data-refs.cc:4937#3 — The requested arm requires use_ifn_p to be true. The x86 backend provides gathers/scatters through TARGET_VECTORIZE_BUILTIN_GATHER/SCATTER, with no gather_load/scatter_store-family convert optab patterns in its machine descriptions or generated insn codes. Both supports_vec_gather_load_p and supports_vec_scatter_store_p return false for every supported vector mode, so the preceding use_ifn_p guard short-circuits these operands/bodies. Tested baseline SSE, Haswell AVX2 and Ice Lake AVX-512, including gather/scatter enable/disable options.

gcc/tree-vect-data-refs.cc:4938#0 — The requested arm requires use_ifn_p to be true. The x86 backend provides gathers/scatters through TARGET_VECTORIZE_BUILTIN_GATHER/SCATTER, with no gather_load/scatter_store-family convert optab patterns in its machine descriptions or generated insn codes. Both supports_vec_gather_load_p and supports_vec_scatter_store_p return false for every supported vector mode, so the preceding use_ifn_p guard short-circuits these operands/bodies. Tested baseline SSE, Haswell AVX2 and Ice Lake AVX-512, including gather/scatter enable/disable options.

gcc/tree-vect-data-refs.cc:4938#2 — The requested arm requires use_ifn_p to be true. The x86 backend provides gathers/scatters through TARGET_VECTORIZE_BUILTIN_GATHER/SCATTER, with no gather_load/scatter_store-family convert optab patterns in its machine descriptions or generated insn codes. Both supports_vec_gather_load_p and supports_vec_scatter_store_p return false for every supported vector mode, so the preceding use_ifn_p guard short-circuits these operands/bodies. Tested baseline SSE, Haswell AVX2 and Ice Lake AVX-512, including gather/scatter enable/disable options.

gcc/tree-vect-data-refs.cc:4938#3 — The requested arm requires use_ifn_p to be true. The x86 backend provides gathers/scatters through TARGET_VECTORIZE_BUILTIN_GATHER/SCATTER, with no gather_load/scatter_store-family convert optab patterns in its machine descriptions or generated insn codes. Both supports_vec_gather_load_p and supports_vec_scatter_store_p return false for every supported vector mode, so the preceding use_ifn_p guard short-circuits these operands/bodies. Tested baseline SSE, Haswell AVX2 and Ice Lake AVX-512, including gather/scatter enable/disable options.

gcc/tree-vect-data-refs.cc:4938#4 — The requested arm requires use_ifn_p to be true. The x86 backend provides gathers/scatters through TARGET_VECTORIZE_BUILTIN_GATHER/SCATTER, with no gather_load/scatter_store-family convert optab patterns in its machine descriptions or generated insn codes. Both supports_vec_gather_load_p and supports_vec_scatter_store_p return false for every supported vector mode, so the preceding use_ifn_p guard short-circuits these operands/bodies. Tested baseline SSE, Haswell AVX2 and Ice Lake AVX-512, including gather/scatter enable/disable options.

gcc/tree-vect-data-refs.cc:4961#3 — The requested arm requires use_ifn_p to be true. The x86 backend provides gathers/scatters through TARGET_VECTORIZE_BUILTIN_GATHER/SCATTER, with no gather_load/scatter_store-family convert optab patterns in its machine descriptions or generated insn codes. Both supports_vec_gather_load_p and supports_vec_scatter_store_p return false for every supported vector mode, so the preceding use_ifn_p guard short-circuits these operands/bodies. Tested baseline SSE, Haswell AVX2 and Ice Lake AVX-512, including gather/scatter enable/disable options.

gcc/tree-vect-data-refs.cc:4963#1 — TARGET_VECTORIZE_BUILTIN_GATHER is unconditionally defined as ix86_vectorize_builtin_gather in config/i386/i386.cc. Target feature flags may make that function return NULL_TREE, but do not make the target hook function pointer null; the requested null-hook jump is excluded.

gcc/tree-vect-data-refs.cc:4967#1 — TARGET_VECTORIZE_BUILTIN_SCATTER is unconditionally defined as ix86_vectorize_builtin_scatter in config/i386/i386.cc. Target feature flags may make that function return NULL_TREE, but do not make the target hook function pointer null; the requested null-hook jump is excluded.

gcc/tree-vect-data-refs.cc:4989#2 — unable: Tried widened enum, Boolean and _BitInt offsets, external-index pointer casts, invariant pointer columns, preserved SSA copies and invariant GIMPLE array addresses. Accepted gather candidates ended with loop-defined SSA offsets. Truly invariant addresses were handled as step-zero accesses, and invariant SSA peeling would return earlier at 4848; no widening path set offtype then left an external SSA offset for this final guard.

gcc/tree-vect-data-refs.cc:4995#0 — The requested arm requires use_ifn_p to be true. The x86 backend provides gathers/scatters through TARGET_VECTORIZE_BUILTIN_GATHER/SCATTER, with no gather_load/scatter_store-family convert optab patterns in its machine descriptions or generated insn codes. Both supports_vec_gather_load_p and supports_vec_scatter_store_p return false for every supported vector mode, so the preceding use_ifn_p guard short-circuits these operands/bodies. Tested baseline SSE, Haswell AVX2 and Ice Lake AVX-512, including gather/scatter enable/disable options.

gcc/tree-vect-data-refs.cc:4997#0 — The requested arm requires use_ifn_p to be true. The x86 backend provides gathers/scatters through TARGET_VECTORIZE_BUILTIN_GATHER/SCATTER, with no gather_load/scatter_store-family convert optab patterns in its machine descriptions or generated insn codes. Both supports_vec_gather_load_p and supports_vec_scatter_store_p return false for every supported vector mode, so the preceding use_ifn_p guard short-circuits these operands/bodies. Tested baseline SSE, Haswell AVX2 and Ice Lake AVX-512, including gather/scatter enable/disable options.

gcc/tree-vect-data-refs.cc:4997#1 — The requested arm requires use_ifn_p to be true. The x86 backend provides gathers/scatters through TARGET_VECTORIZE_BUILTIN_GATHER/SCATTER, with no gather_load/scatter_store-family convert optab patterns in its machine descriptions or generated insn codes. Both supports_vec_gather_load_p and supports_vec_scatter_store_p return false for every supported vector mode, so the preceding use_ifn_p guard short-circuits these operands/bodies. Tested baseline SSE, Haswell AVX2 and Ice Lake AVX-512, including gather/scatter enable/disable options.

gcc/tree-vect-data-refs.cc:5010#1 — TARGET_VECTORIZE_BUILTIN_GATHER is unconditionally defined as ix86_vectorize_builtin_gather in config/i386/i386.cc. Target feature flags may make that function return NULL_TREE, but do not make the target hook function pointer null; the requested null-hook jump is excluded.

gcc/tree-vect-data-refs.cc:5015#1 — TARGET_VECTORIZE_BUILTIN_SCATTER is unconditionally defined as ix86_vectorize_builtin_scatter in config/i386/i386.cc. Target feature flags may make that function return NULL_TREE, but do not make the target hook function pointer null; the requested null-hook jump is excluded.


Length-verification target (vect_verify_loop_lens, lines 1256-1354): test_r0_temp.py contains 12 passing user-interface compilations. The target checker measured 0/58 target branches. Coverage was collected with TESTGEN_GCOV=/usr/bin/gcov (GCC 11.4); the default GCC 17 reader rejects this instrumented build's B14* files. The nonempty-length path is blocked by the compiled x86 backend; the empty-length return is recorded as unable, not proven impossible.

gcc/tree-vect-loop.cc:1258#0 — unable: Tried memory-free last-square/mixed/float-induction live results, invariant results, ordinary and do-while nested loops with sum/XOR/OR and conditional inner updates, constant/runtime counts, and memory tails; used SSE2, Haswell and Ice Lake with vect-partial-vector-usage=2 and disabled SCEV propagation, loop invariant motion, PRE/FRE, DCE and complete peeling in the preservation variants. Last-value loops disable partial vectors at the extract-last support check; invariant-only loops fail with no stmts to vectorize; successful reduction/outer-loop and AVX-512 tail candidates record masks and take vect_verify_full_masking at 2395-2398. I did not reach the call at 2402 with partial vectors still enabled and both controls collections empty.

gcc/tree-vect-loop.cc:1258#1 — This arm requires a nonempty LOOP_VINFO_LENS. All vect_record_loop_len callers require length load/store/lane/gather/conditional/reduction optabs absent from gcc/config/i386 and generated insn-codes.h, except the live-result path at 10329. That path requires can_vec_extract_var_idx_p, which fails because x86 vec_extract expanders use const_int_operand for the index. No CLI target-feature option adds any of these patterns.

gcc/tree-vect-loop.cc:1261#0 — LOOP_VINFO_LENS cannot become nonempty on this x86_64 cc1: all vect_record_loop_len callers require unsupported length optabs or can_vec_extract_var_idx_p; the x86 vec_extract expanders require const_int_operand. The empty-length guard at 1258 returns before this check.

gcc/tree-vect-loop.cc:1261#1 — LOOP_VINFO_LENS cannot become nonempty on this x86_64 cc1: all vect_record_loop_len callers require unsupported length optabs or can_vec_extract_var_idx_p; the x86 vec_extract expanders require const_int_operand. The empty-length guard at 1258 returns before this check.

gcc/tree-vect-loop.cc:1261#2 — LOOP_VINFO_LENS cannot become nonempty on this x86_64 cc1: all vect_record_loop_len callers require unsupported length optabs or can_vec_extract_var_idx_p; the x86 vec_extract expanders require const_int_operand. The empty-length guard at 1258 returns before this check.

gcc/tree-vect-loop.cc:1261#3 — LOOP_VINFO_LENS cannot become nonempty on this x86_64 cc1: all vect_record_loop_len callers require unsupported length optabs or can_vec_extract_var_idx_p; the x86 vec_extract expanders require const_int_operand. The empty-length guard at 1258 returns before this check.

gcc/tree-vect-loop.cc:1261#4 — LOOP_VINFO_LENS cannot become nonempty on this x86_64 cc1: all vect_record_loop_len callers require unsupported length optabs or can_vec_extract_var_idx_p; the x86 vec_extract expanders require const_int_operand. The empty-length guard at 1258 returns before this check.

gcc/tree-vect-loop.cc:1261#5 — LOOP_VINFO_LENS cannot become nonempty on this x86_64 cc1: all vect_record_loop_len callers require unsupported length optabs or can_vec_extract_var_idx_p; the x86 vec_extract expanders require const_int_operand. The empty-length guard at 1258 returns before this check.

gcc/tree-vect-loop.cc:1261#6 — LOOP_VINFO_LENS cannot become nonempty on this x86_64 cc1: all vect_record_loop_len callers require unsupported length optabs or can_vec_extract_var_idx_p; the x86 vec_extract expanders require const_int_operand. The empty-length guard at 1258 returns before this check.

gcc/tree-vect-loop.cc:1261#7 — LOOP_VINFO_LENS cannot become nonempty on this x86_64 cc1: all vect_record_loop_len callers require unsupported length optabs or can_vec_extract_var_idx_p; the x86 vec_extract expanders require const_int_operand. The empty-length guard at 1258 returns before this check.

gcc/tree-vect-loop.cc:1261#8 — LOOP_VINFO_LENS cannot become nonempty on this x86_64 cc1: all vect_record_loop_len callers require unsupported length optabs or can_vec_extract_var_idx_p; the x86 vec_extract expanders require const_int_operand. The empty-length guard at 1258 returns before this check.

gcc/tree-vect-loop.cc:1261#9 — LOOP_VINFO_LENS cannot become nonempty on this x86_64 cc1: all vect_record_loop_len callers require unsupported length optabs or can_vec_extract_var_idx_p; the x86 vec_extract expanders require const_int_operand. The empty-length guard at 1258 returns before this check.

gcc/tree-vect-loop.cc:1261#10 — LOOP_VINFO_LENS cannot become nonempty on this x86_64 cc1: all vect_record_loop_len callers require unsupported length optabs or can_vec_extract_var_idx_p; the x86 vec_extract expanders require const_int_operand. The empty-length guard at 1258 returns before this check.

gcc/tree-vect-loop.cc:1261#11 — LOOP_VINFO_LENS cannot become nonempty on this x86_64 cc1: all vect_record_loop_len callers require unsupported length optabs or can_vec_extract_var_idx_p; the x86 vec_extract expanders require const_int_operand. The empty-length guard at 1258 returns before this check.

gcc/tree-vect-loop.cc:1261#12 — LOOP_VINFO_LENS cannot become nonempty on this x86_64 cc1: all vect_record_loop_len callers require unsupported length optabs or can_vec_extract_var_idx_p; the x86 vec_extract expanders require const_int_operand. The empty-length guard at 1258 returns before this check.

gcc/tree-vect-loop.cc:1261#13 — LOOP_VINFO_LENS cannot become nonempty on this x86_64 cc1: all vect_record_loop_len callers require unsupported length optabs or can_vec_extract_var_idx_p; the x86 vec_extract expanders require const_int_operand. The empty-length guard at 1258 returns before this check.

gcc/tree-vect-loop.cc:1265#0 — LOOP_VINFO_LENS cannot become nonempty on this x86_64 cc1: all vect_record_loop_len callers require unsupported length optabs or can_vec_extract_var_idx_p; the x86 vec_extract expanders require const_int_operand. The empty-length guard at 1258 returns before this check.

gcc/tree-vect-loop.cc:1265#1 — The successful-load-mode arm requires get_len_load_store_mode to return a mode. target_supports_len_load_store_p in optabs-tree.cc checks len_load and mask_len_load handlers; both are CODE_FOR_nothing for every x86 vector mode and VnQI fallback.

gcc/tree-vect-loop.cc:1268#0 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1268#1 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1278#0 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1278#1 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1280#0 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1280#1 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1287#0 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1287#1 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1287#2 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1287#3 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1287#4 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1287#5 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1296#0 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1296#1 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1299#0 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1299#1 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1318#0 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1318#1 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1319#0 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1319#1 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1319#2 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1319#3 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1319#4 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1319#5 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1323#0 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1323#1 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1330#0 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1330#1 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1330#2 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1330#3 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1334#0 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1334#1 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1334#2 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1334#3 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1334#4 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1334#5 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1341#0 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1341#1 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1343#0 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.

gcc/tree-vect-loop.cc:1343#1 — get_len_load_store_mode(vector_mode, true).exists at 1265 cannot succeed: x86 has neither len_load nor mask_len_load optab patterns, including the VnQI fallback. Its failure returns at 1267 before this check.


vect_setup_realignment — 12 passing run_cli compilations in test_r0_temp.py cover known/unknown unaligned loop loads, basic-block SLP, and outer-loop loads with fixed/varying inner steps, under four x86 target configurations. agent-gcov with TESTGEN_GCOV=/usr/bin/gcov-11 confirms the alignment prerequisite executes but both explicit-scheme returns (6796/6798) and vect_setup_realignment remain unexecuted. All 56 requested arms are blocked by the compiled backend, as recorded below.

gcc/tree-vect-data-refs.cc:6311#0 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6311#1 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6317#0 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6317#1 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6317#2 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6317#3 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6352#0 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6352#1 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6352#2 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6352#3 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6355#0 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6355#1 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6372#0 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6372#1 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6377#0 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6377#1 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6381#0 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6381#1 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6385#0 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6385#1 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6388#0 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6388#1 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6391#0 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6391#1 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6397#0 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6397#1 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6402#0 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6402#1 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6407#0 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6407#1 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6419#0 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6419#1 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6428#0 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6428#1 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6431#0 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6431#1 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6443#0 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6443#1 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6449#0 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6449#1 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6455#0 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6455#1 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6459#0 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6459#1 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6473#0 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6473#1 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6480#0 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6480#1 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6490#0 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6490#1 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6493#0 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6493#1 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6496#0 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6496#1 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6497#0 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.

gcc/tree-vect-data-refs.cc:6497#1 — vect_supportable_dr_alignment at 6779 requires can_implement_p(vec_realign_load_optab, mode) before returning dr_explicit_realign or dr_explicit_realign_optimized. This x86_64-pc-linux-gnu cc1 has no vec_realign_load machine-description pattern for any mode (including -m32, SSE, AVX2 and AVX-512), and this direct optab has no libfunc fallback. All three vect_setup_realignment call sites in vectorizable_load require one of those schemes, so the function cannot be entered through this compiler CLI.


gcc/tree-vect-loop.cc:4062#3 — LOOP_REQUIRES_VERSIONING_FOR_SPEC_READ requires max_spec_read_amount > 0. Its only assignment is inside !vf.is_constant() in get_load_store_type (tree-vect-stmts.cc:2666-2673). This x86 cc1 has constant vector lengths, so the field stays zero and this speculative-read versioning operand cannot hold.

gcc/tree-vect-loop.cc:4108#2 — This edge requires tree_fits_shwi_p(num_iters) to hold but tree_to_shwi(num_iters) <= 0. Iteration analysis builds unsigned counts, so a fitting count can only be nonpositive when zero; vect_analyze_loop_form rejects integer_zerop(number_of_iterations) at tree-vect-loop.cc:1638-1642 before creating the loop_vinfo. Uncounted loops use chrec_dont_know, which fails tree_fits_shwi_p.

gcc/tree-vect-loop.cc:4138#2 — This edge requires tree_fits_shwi_p(num_iters) to hold but tree_to_shwi(num_iters) <= 0. Iteration analysis builds unsigned counts, so a fitting count can only be nonpositive when zero; vect_analyze_loop_form rejects integer_zerop(number_of_iterations) at tree-vect-loop.cc:1638-1642 before creating the loop_vinfo. Uncounted loops use chrec_dont_know, which fails tree_fits_shwi_p.

gcc/tree-vect-loop.cc:4190#1 — This edge requires using partial vectors with an empty mask vector. Successful partial-vector verification on this x86 target uses vect_verify_full_masking_avx512, which rejects empty masks. The alternative length verifier has no supported length-load/store modes (1265-1269), so this target cannot supply partial vectors with no masks.

gcc/tree-vect-loop.cc:4191#3 — This edge requires a fully masked loop whose style differs from vect_partial_vectors_avx512. The only other mask style is vect_partial_vectors_while_ult; its verifier fails the unsupported IFN_WHILE_ULT check at 907-912. Successful x86 full masking therefore always has the AVX-512 style.

gcc/tree-vect-loop.cc:4243#0 — These deeper tests of the else-if require a partial-vector loop to reach it after the AVX-512 mask condition failed. On x86 the only successfully verified partial style is AVX-512 masking, which takes the preceding if; WHILE_ULT and length styles fail their backend-support checks. Nonpartial loops short-circuit this else-if before these tests.

gcc/tree-vect-loop.cc:4243#1 — These deeper tests of the else-if require a partial-vector loop to reach it after the AVX-512 mask condition failed. On x86 the only successfully verified partial style is AVX-512 masking, which takes the preceding if; WHILE_ULT and length styles fail their backend-support checks. Nonpartial loops short-circuit this else-if before these tests.

gcc/tree-vect-loop.cc:4244#0 — These deeper tests of the else-if require a partial-vector loop to reach it after the AVX-512 mask condition failed. On x86 the only successfully verified partial style is AVX-512 masking, which takes the preceding if; WHILE_ULT and length styles fail their backend-support checks. Nonpartial loops short-circuit this else-if before these tests.

gcc/tree-vect-loop.cc:4244#2 — These deeper tests of the else-if require a partial-vector loop to reach it after the AVX-512 mask condition failed. On x86 the only successfully verified partial style is AVX-512 masking, which takes the preceding if; WHILE_ULT and length styles fail their backend-support checks. Nonpartial loops short-circuit this else-if before these tests.

gcc/tree-vect-loop.cc:4244#3 — These deeper tests of the else-if require a partial-vector loop to reach it after the AVX-512 mask condition failed. On x86 the only successfully verified partial style is AVX-512 masking, which takes the preceding if; WHILE_ULT and length styles fail their backend-support checks. Nonpartial loops short-circuit this else-if before these tests.

gcc/tree-vect-loop.cc:4244#4 — These deeper tests of the else-if require a partial-vector loop to reach it after the AVX-512 mask condition failed. On x86 the only successfully verified partial style is AVX-512 masking, which takes the preceding if; WHILE_ULT and length styles fail their backend-support checks. Nonpartial loops short-circuit this else-if before these tests.

gcc/tree-vect-loop.cc:4251#0 — Entering the while_ult mask-cost block requires vect_partial_vectors_while_ult. vect_verify_full_masking requires direct_internal_fn_supported_p(IFN_WHILE_ULT, ...) in can_produce_all_loop_masks_p (tree-vect-loop.cc:907-912); this x86 backend has no while_ult pattern, so it fails to find a cmp_type and returns false at 1097-1100. The AVX-512 fallback selects a different style and takes the preceding if.

gcc/tree-vect-loop.cc:4251#1 — Entering the while_ult mask-cost block requires vect_partial_vectors_while_ult. vect_verify_full_masking requires direct_internal_fn_supported_p(IFN_WHILE_ULT, ...) in can_produce_all_loop_masks_p (tree-vect-loop.cc:907-912); this x86 backend has no while_ult pattern, so it fails to find a cmp_type and returns false at 1097-1100. The AVX-512 fallback selects a different style and takes the preceding if.

gcc/tree-vect-loop.cc:4253#0 — Entering the while_ult mask-cost block requires vect_partial_vectors_while_ult. vect_verify_full_masking requires direct_internal_fn_supported_p(IFN_WHILE_ULT, ...) in can_produce_all_loop_masks_p (tree-vect-loop.cc:907-912); this x86 backend has no while_ult pattern, so it fails to find a cmp_type and returns false at 1097-1100. The AVX-512 fallback selects a different style and takes the preceding if.

gcc/tree-vect-loop.cc:4253#1 — Entering the while_ult mask-cost block requires vect_partial_vectors_while_ult. vect_verify_full_masking requires direct_internal_fn_supported_p(IFN_WHILE_ULT, ...) in can_produce_all_loop_masks_p (tree-vect-loop.cc:907-912); this x86 backend has no while_ult pattern, so it fails to find a cmp_type and returns false at 1097-1100. The AVX-512 fallback selects a different style and takes the preceding if.

gcc/tree-vect-loop.cc:4255#0 — Entering the while_ult mask-cost block requires vect_partial_vectors_while_ult. vect_verify_full_masking requires direct_internal_fn_supported_p(IFN_WHILE_ULT, ...) in can_produce_all_loop_masks_p (tree-vect-loop.cc:907-912); this x86 backend has no while_ult pattern, so it fails to find a cmp_type and returns false at 1097-1100. The AVX-512 fallback selects a different style and takes the preceding if.

gcc/tree-vect-loop.cc:4255#1 — Entering the while_ult mask-cost block requires vect_partial_vectors_while_ult. vect_verify_full_masking requires direct_internal_fn_supported_p(IFN_WHILE_ULT, ...) in can_produce_all_loop_masks_p (tree-vect-loop.cc:907-912); this x86 backend has no while_ult pattern, so it fails to find a cmp_type and returns false at 1097-1100. The AVX-512 fallback selects a different style and takes the preceding if.

gcc/tree-vect-loop.cc:4276#0 — Entering the length-cost block requires nonempty loop lengths and successful vect_verify_loop_lens. That verifier rejects missing get_len_load_store_mode(..., true/false) at tree-vect-loop.cc:1265-1269. The x86 machine descriptions have no len_load, len_store, mask_len_load or mask_len_store patterns; the generated insn-opinit.cc confirms these partial-vector optabs are unsupported. AVX-512 partial vectors use masks instead of lengths.

gcc/tree-vect-loop.cc:4276#2 — Entering the length-cost block requires nonempty loop lengths and successful vect_verify_loop_lens. That verifier rejects missing get_len_load_store_mode(..., true/false) at tree-vect-loop.cc:1265-1269. The x86 machine descriptions have no len_load, len_store, mask_len_load or mask_len_store patterns; the generated insn-opinit.cc confirms these partial-vector optabs are unsupported. AVX-512 partial vectors use masks instead of lengths.

gcc/tree-vect-loop.cc:4276#3 — Entering the length-cost block requires nonempty loop lengths and successful vect_verify_loop_lens. That verifier rejects missing get_len_load_store_mode(..., true/false) at tree-vect-loop.cc:1265-1269. The x86 machine descriptions have no len_load, len_store, mask_len_load or mask_len_store patterns; the generated insn-opinit.cc confirms these partial-vector optabs are unsupported. AVX-512 partial vectors use masks instead of lengths.

gcc/tree-vect-loop.cc:4276#4 — Entering the length-cost block requires nonempty loop lengths and successful vect_verify_loop_lens. That verifier rejects missing get_len_load_store_mode(..., true/false) at tree-vect-loop.cc:1265-1269. The x86 machine descriptions have no len_load, len_store, mask_len_load or mask_len_store patterns; the generated insn-opinit.cc confirms these partial-vector optabs are unsupported. AVX-512 partial vectors use masks instead of lengths.

gcc/tree-vect-loop.cc:4284#0 — Entering the length-cost block requires nonempty loop lengths and successful vect_verify_loop_lens. That verifier rejects missing get_len_load_store_mode(..., true/false) at tree-vect-loop.cc:1265-1269. The x86 machine descriptions have no len_load, len_store, mask_len_load or mask_len_store patterns; the generated insn-opinit.cc confirms these partial-vector optabs are unsupported. AVX-512 partial vectors use masks instead of lengths.

gcc/tree-vect-loop.cc:4284#1 — Entering the length-cost block requires nonempty loop lengths and successful vect_verify_loop_lens. That verifier rejects missing get_len_load_store_mode(..., true/false) at tree-vect-loop.cc:1265-1269. The x86 machine descriptions have no len_load, len_store, mask_len_load or mask_len_store patterns; the generated insn-opinit.cc confirms these partial-vector optabs are unsupported. AVX-512 partial vectors use masks instead of lengths.

gcc/tree-vect-loop.cc:4284#2 — Entering the length-cost block requires nonempty loop lengths and successful vect_verify_loop_lens. That verifier rejects missing get_len_load_store_mode(..., true/false) at tree-vect-loop.cc:1265-1269. The x86 machine descriptions have no len_load, len_store, mask_len_load or mask_len_store patterns; the generated insn-opinit.cc confirms these partial-vector optabs are unsupported. AVX-512 partial vectors use masks instead of lengths.

gcc/tree-vect-loop.cc:4284#3 — Entering the length-cost block requires nonempty loop lengths and successful vect_verify_loop_lens. That verifier rejects missing get_len_load_store_mode(..., true/false) at tree-vect-loop.cc:1265-1269. The x86 machine descriptions have no len_load, len_store, mask_len_load or mask_len_store patterns; the generated insn-opinit.cc confirms these partial-vector optabs are unsupported. AVX-512 partial vectors use masks instead of lengths.

gcc/tree-vect-loop.cc:4289#0 — Entering the length-cost block requires nonempty loop lengths and successful vect_verify_loop_lens. That verifier rejects missing get_len_load_store_mode(..., true/false) at tree-vect-loop.cc:1265-1269. The x86 machine descriptions have no len_load, len_store, mask_len_load or mask_len_store patterns; the generated insn-opinit.cc confirms these partial-vector optabs are unsupported. AVX-512 partial vectors use masks instead of lengths.

gcc/tree-vect-loop.cc:4289#1 — Entering the length-cost block requires nonempty loop lengths and successful vect_verify_loop_lens. That verifier rejects missing get_len_load_store_mode(..., true/false) at tree-vect-loop.cc:1265-1269. The x86 machine descriptions have no len_load, len_store, mask_len_load or mask_len_store patterns; the generated insn-opinit.cc confirms these partial-vector optabs are unsupported. AVX-512 partial vectors use masks instead of lengths.

gcc/tree-vect-loop.cc:4289#2 — Entering the length-cost block requires nonempty loop lengths and successful vect_verify_loop_lens. That verifier rejects missing get_len_load_store_mode(..., true/false) at tree-vect-loop.cc:1265-1269. The x86 machine descriptions have no len_load, len_store, mask_len_load or mask_len_store patterns; the generated insn-opinit.cc confirms these partial-vector optabs are unsupported. AVX-512 partial vectors use masks instead of lengths.

gcc/tree-vect-loop.cc:4289#3 — Entering the length-cost block requires nonempty loop lengths and successful vect_verify_loop_lens. That verifier rejects missing get_len_load_store_mode(..., true/false) at tree-vect-loop.cc:1265-1269. The x86 machine descriptions have no len_load, len_store, mask_len_load or mask_len_store patterns; the generated insn-opinit.cc confirms these partial-vector optabs are unsupported. AVX-512 partial vectors use masks instead of lengths.

gcc/tree-vect-loop.cc:4297#0 — Entering the length-cost block requires nonempty loop lengths and successful vect_verify_loop_lens. That verifier rejects missing get_len_load_store_mode(..., true/false) at tree-vect-loop.cc:1265-1269. The x86 machine descriptions have no len_load, len_store, mask_len_load or mask_len_store patterns; the generated insn-opinit.cc confirms these partial-vector optabs are unsupported. AVX-512 partial vectors use masks instead of lengths.

gcc/tree-vect-loop.cc:4297#1 — Entering the length-cost block requires nonempty loop lengths and successful vect_verify_loop_lens. That verifier rejects missing get_len_load_store_mode(..., true/false) at tree-vect-loop.cc:1265-1269. The x86 machine descriptions have no len_load, len_store, mask_len_load or mask_len_store patterns; the generated insn-opinit.cc confirms these partial-vector optabs are unsupported. AVX-512 partial vectors use masks instead of lengths.

gcc/tree-vect-loop.cc:4298#0 — Entering the length-cost block requires nonempty loop lengths and successful vect_verify_loop_lens. That verifier rejects missing get_len_load_store_mode(..., true/false) at tree-vect-loop.cc:1265-1269. The x86 machine descriptions have no len_load, len_store, mask_len_load or mask_len_store patterns; the generated insn-opinit.cc confirms these partial-vector optabs are unsupported. AVX-512 partial vectors use masks instead of lengths.

gcc/tree-vect-loop.cc:4298#1 — Entering the length-cost block requires nonempty loop lengths and successful vect_verify_loop_lens. That verifier rejects missing get_len_load_store_mode(..., true/false) at tree-vect-loop.cc:1265-1269. The x86 machine descriptions have no len_load, len_store, mask_len_load or mask_len_store patterns; the generated insn-opinit.cc confirms these partial-vector optabs are unsupported. AVX-512 partial vectors use masks instead of lengths.

gcc/tree-vect-loop.cc:4302#0 — Entering the length-cost block requires nonempty loop lengths and successful vect_verify_loop_lens. That verifier rejects missing get_len_load_store_mode(..., true/false) at tree-vect-loop.cc:1265-1269. The x86 machine descriptions have no len_load, len_store, mask_len_load or mask_len_store patterns; the generated insn-opinit.cc confirms these partial-vector optabs are unsupported. AVX-512 partial vectors use masks instead of lengths.

gcc/tree-vect-loop.cc:4302#1 — Entering the length-cost block requires nonempty loop lengths and successful vect_verify_loop_lens. That verifier rejects missing get_len_load_store_mode(..., true/false) at tree-vect-loop.cc:1265-1269. The x86 machine descriptions have no len_load, len_store, mask_len_load or mask_len_store patterns; the generated insn-opinit.cc confirms these partial-vector optabs are unsupported. AVX-512 partial vectors use masks instead of lengths.

gcc/tree-vect-loop.cc:4302#2 — Entering the length-cost block requires nonempty loop lengths and successful vect_verify_loop_lens. That verifier rejects missing get_len_load_store_mode(..., true/false) at tree-vect-loop.cc:1265-1269. The x86 machine descriptions have no len_load, len_store, mask_len_load or mask_len_store patterns; the generated insn-opinit.cc confirms these partial-vector optabs are unsupported. AVX-512 partial vectors use masks instead of lengths.

gcc/tree-vect-loop.cc:4302#3 — Entering the length-cost block requires nonempty loop lengths and successful vect_verify_loop_lens. That verifier rejects missing get_len_load_store_mode(..., true/false) at tree-vect-loop.cc:1265-1269. The x86 machine descriptions have no len_load, len_store, mask_len_load or mask_len_store patterns; the generated insn-opinit.cc confirms these partial-vector optabs are unsupported. AVX-512 partial vectors use masks instead of lengths.

gcc/tree-vect-loop.cc:4306#0 — Entering the length-cost block requires nonempty loop lengths and successful vect_verify_loop_lens. That verifier rejects missing get_len_load_store_mode(..., true/false) at tree-vect-loop.cc:1265-1269. The x86 machine descriptions have no len_load, len_store, mask_len_load or mask_len_store patterns; the generated insn-opinit.cc confirms these partial-vector optabs are unsupported. AVX-512 partial vectors use masks instead of lengths.

gcc/tree-vect-loop.cc:4306#1 — Entering the length-cost block requires nonempty loop lengths and successful vect_verify_loop_lens. That verifier rejects missing get_len_load_store_mode(..., true/false) at tree-vect-loop.cc:1265-1269. The x86 machine descriptions have no len_load, len_store, mask_len_load or mask_len_store patterns; the generated insn-opinit.cc confirms these partial-vector optabs are unsupported. AVX-512 partial vectors use masks instead of lengths.

gcc/tree-vect-loop.cc:4321#0 — Entering the length-cost block requires nonempty loop lengths and successful vect_verify_loop_lens. That verifier rejects missing get_len_load_store_mode(..., true/false) at tree-vect-loop.cc:1265-1269. The x86 machine descriptions have no len_load, len_store, mask_len_load or mask_len_store patterns; the generated insn-opinit.cc confirms these partial-vector optabs are unsupported. AVX-512 partial vectors use masks instead of lengths.

gcc/tree-vect-loop.cc:4321#1 — Entering the length-cost block requires nonempty loop lengths and successful vect_verify_loop_lens. That verifier rejects missing get_len_load_store_mode(..., true/false) at tree-vect-loop.cc:1265-1269. The x86 machine descriptions have no len_load, len_store, mask_len_load or mask_len_store patterns; the generated insn-opinit.cc confirms these partial-vector optabs are unsupported. AVX-512 partial vectors use masks instead of lengths.

gcc/tree-vect-loop.cc:4325#0 — Entering the length-cost block requires nonempty loop lengths and successful vect_verify_loop_lens. That verifier rejects missing get_len_load_store_mode(..., true/false) at tree-vect-loop.cc:1265-1269. The x86 machine descriptions have no len_load, len_store, mask_len_load or mask_len_store patterns; the generated insn-opinit.cc confirms these partial-vector optabs are unsupported. AVX-512 partial vectors use masks instead of lengths.

gcc/tree-vect-loop.cc:4325#1 — Entering the length-cost block requires nonempty loop lengths and successful vect_verify_loop_lens. That verifier rejects missing get_len_load_store_mode(..., true/false) at tree-vect-loop.cc:1265-1269. The x86 machine descriptions have no len_load, len_store, mask_len_load or mask_len_store patterns; the generated insn-opinit.cc confirms these partial-vector optabs are unsupported. AVX-512 partial vectors use masks instead of lengths.

gcc/tree-vect-loop.cc:4335#0 — Entering the length-cost block requires nonempty loop lengths and successful vect_verify_loop_lens. That verifier rejects missing get_len_load_store_mode(..., true/false) at tree-vect-loop.cc:1265-1269. The x86 machine descriptions have no len_load, len_store, mask_len_load or mask_len_store patterns; the generated insn-opinit.cc confirms these partial-vector optabs are unsupported. AVX-512 partial vectors use masks instead of lengths.

gcc/tree-vect-loop.cc:4335#1 — Entering the length-cost block requires nonempty loop lengths and successful vect_verify_loop_lens. That verifier rejects missing get_len_load_store_mode(..., true/false) at tree-vect-loop.cc:1265-1269. The x86 machine descriptions have no len_load, len_store, mask_len_load or mask_len_store patterns; the generated insn-opinit.cc confirms these partial-vector optabs are unsupported. AVX-512 partial vectors use masks instead of lengths.

gcc/tree-vect-loop.cc:4398#1 — This edge requires tree_fits_shwi_p(num_iters) to hold but tree_to_shwi(num_iters) <= 0. Iteration analysis builds unsigned counts, so a fitting count can only be nonpositive when zero; vect_analyze_loop_form rejects integer_zerop(number_of_iterations) at tree-vect-loop.cc:1638-1642 before creating the loop_vinfo. Uncounted loops use chrec_dont_know, which fails tree_fits_shwi_p.

gcc/tree-vect-loop.cc:4399#5 — LOOP_REQUIRES_VERSIONING_FOR_SPEC_READ requires max_spec_read_amount > 0. Its only assignment is inside !vf.is_constant() in get_load_store_type (tree-vect-stmts.cc:2666-2673). This x86 cc1 has constant vector lengths, so the field stays zero and this speculative-read versioning operand cannot hold.

gcc/tree-vect-loop.cc:4402#3 — LOOP_REQUIRES_VERSIONING_FOR_SPEC_READ requires max_spec_read_amount > 0. Its only assignment is inside !vf.is_constant() in get_load_store_type (tree-vect-stmts.cc:2666-2673). This x86 cc1 has constant vector lengths, so the field stays zero and this speculative-read versioning operand cannot hold.

gcc/tree-vect-loop.cc:4522#1 — The enclosing if at 4495 already requires LOOP_VINFO_USING_PARTIAL_VECTORS_P. Nothing in that block changes the flag before the identical test at 4522, so the false arm cannot be taken.

gcc/tree-vect-loop.cc:4563#1 — unable: Tried dynamic cost models across SSE/AVX/AVX-512, alignment peeling, alias checks, reductions, and nested loops with inner cost factors 512-10000 and up to 1024 independent stores. The ordinary positive-saving floor-division calculation always took the <= arm. Large nested estimates produced wrapped costs but completed cases still did not take the target; the largest cases hit the 180-second CLI timeout. No claim of impossibility under cost-arithmetic overflow.

gcc/tree-vect-loop.cc:4577#0 — For full vectors, reaching this else-if means min_profitable_iters >= assumed_vf + peel_iters_prologue, so it cannot be smaller than peel_iters_prologue. For x86 partial vectors, fully masked alignment sets peel_iters_prologue to zero at 4089-4090. The exception in vect_use_loop_mask_for_alignment_p requires a nonlinear IV plus early breaks, but the pre-cost epilogue check at 2544-2560 calls vect_can_advance_ivs_p, whose vect_can_peel_nonlinear_iv_p rejects partial vectors (tree-vect-loop-manip.cc:2421-2434). Length-based partial vectors are unavailable on this target.

gcc/tree-vect-loop.cc:4609#1 — unable: Tried AVX-512 partial-vector usage=2, fixed/runtime counts, alignment offsets, early exits with negating and shifting inductions, and nested gapped loads with inner factors 8-4096. Accepted partial loops retained positive outside_overhead; nonlinear early exits were rejected before costing because they could not create the required epilogue, and nested gapped loads did not reach partial-vector costing.

gcc/tree-vect-loop.cc:4612#1 — The enclosing else-if at 4600 already requires LOOP_VINFO_USING_PARTIAL_VECTORS_P. Cost arithmetic between that guard and 4612 does not change the flag, so the repeated condition cannot be false.


<!-- vect_find_stmt_data_reference: CLI coverage, 31/46 requested arms; 12 passing tests. -->
gcc/tree-vect-data-refs.cc:5119#1 — create_data_ref zero-initializes the innermost behavior; dr_analyze_innermost assigns base_address, offset, init and step together only after all failure exits (tree-data-ref.cc:1263-1266). A present base cannot coexist with a missing offset.

gcc/tree-vect-data-refs.cc:5120#1 — dr_analyze_innermost assigns all four innermost fields together at tree-data-ref.cc:1263-1266; reaching this operand with a present base and offset guarantees that init is present.

gcc/tree-vect-data-refs.cc:5121#0 — dr_analyze_innermost assigns base_address, offset, init and step together. Failure leaves all four null and short-circuits at 5118; success makes the final !DR_STEP operand false.

gcc/tree-vect-data-refs.cc:5127#1 — newdr is allocated with XCNEW and its innermost fields are assigned together by dr_analyze_innermost; after DR_BASE_ADDRESS(newdr) succeeds, DR_OFFSET(newdr) cannot be null.

gcc/tree-vect-data-refs.cc:5128#1 — dr_analyze_innermost has no failure exits between its four final field assignments; a recovered reference with base and offset necessarily has init.

gcc/tree-vect-data-refs.cc:5129#1 — dr_analyze_innermost has no failure exits between its four final field assignments; a recovered reference with base, offset and init necessarily has step.

gcc/tree-vect-data-refs.cc:5130#1 — on this x86 target, dr_analyze_innermost builds init from ssize_int(pbytepos) plus the two constant offsets returned by split_constant_offset. Fixed-size x86 object layouts make that sum an INTEGER_CST; variable displacement goes into offset instead.

gcc/tree-vect-data-refs.cc:5131#3 — create_data_ref(NULL, ...) invokes dr_analyze_innermost with a null analysis loop. Its BB mode sets both base_iv.step and offset_iv.step to ssize_int(0), so every successfully recovered DR_STEP is zero.

gcc/tree-vect-data-refs.cc:5144#1 — unable: tried negative index multipliers, byte accesses, wide and _BitInt(65)/__int128 indices, runtime-stride VLA rows/columns, and SSA chain limits 0/1/2/3/4/8/64. Recognized MULT_EXPR scales stayed unsigned sizetype constants that fit HOST_WIDE_INT; dynamic or wide scales stayed behind SSA names or conversions before this test.

gcc/tree-vect-data-refs.cc:5150#2 — unable: tried pointer-to-integer casts, widening/narrowing integer and _BitInt conversions, address constants, and limited SSA-definition expansion. Reconstructed conversions used NOP_EXPR (fold_convert_loc does this for integral/pointer types), so the CONVERT_EXPR arm remained untaken.

gcc/tree-vect-data-refs.cc:5159#4 — unable: ordinary casts were canonicalized to NOP_EXPR by gimplify_conversion. Tried an always_inline __GIMPLE helper with unary plus, including explicit SSA and startwith("loop"), with propagation/folding passes disabled; the frontend retained NON_LVALUE_EXPR and rejected it as an invalid unary operand before vectorization.

gcc/tree-vect-data-refs.cc:5174#0 — a simduid loop sets cfun->has_simduid_loops. Before analyzing any such loop, pass_vectorize calls note_simd_array_uses, which evaluates DECL_UID(SSA_NAME_VAR(gimple_call_arg(stmt,0))) for every GOMP_SIMD_LANE call (tree-vectorizer.cc:425). A literal UID fails there before vect_find_stmt_data_reference; the tested __GIMPLE literal-UID helper crashed in note_simd_array_uses.

gcc/tree-vect-data-refs.cc:5175#1 — note_simd_array_uses runs before loop analysis when has_simduid_loops is set and dereferences DECL_UID(SSA_NAME_VAR(lane_uid)) at tree-vectorizer.cc:425. An SSA UID with no associated declaration cannot get past that earlier dereference; generated OpenMP UIDs are VAR_DECL-backed SSA names.

gcc/tree-vect-data-refs.cc:5175#3 — SSA_NAME_VAR returns null for an IDENTIFIER_NODE-backed SSA name. note_simd_array_uses dereferences DECL_UID of that result at tree-vectorizer.cc:425 before loop analysis, preventing this later IDENTIFIER_NODE arm from being reached.

gcc/tree-vect-data-refs.cc:5190#0 — the lane-recovery block requires loop != NULL. The only loop caller, vect_get_datarefs_in_loop (tree-vect-loop.cc:2004), passes dataref_groups=NULL. The SLP caller passes a nonnull groups vector but loop=NULL (tree-vect-slp.cc:10784), so it cannot enter lane recovery.



## Loop-length controls: supplied x86 cc1 (10740–10863)

The ten CLI cases in test_r0_temp.py compile ordinary C for x86-64, Haswell,
and Ice Lake with vect-partial-vector-usage=1/2. They cover mixed-width memory,
interleaving, fixed and runtime tails, live-out values, gather/scatter,
conditional arithmetic, an ordered reduction, and an early exit. All ten pass.
`TESTGEN_GCOV=/usr/bin/gcov-11 agent-gcov run pytest
agent_tests/<run>/gcov/system/test_r0_temp.py -q` confirms neither target
function is entered. The gcov override is needed because the instrumented
objects were built with GCC 11.4, while the default gcov is GCC 17.

These are backend restrictions of this supplied x86 compiler, not claims about
GCC builds for other architectures. All ten recording call sites were audited:
tree-vect-stmts.cc:1456/1501/1564 need length-controlled lane, gather/scatter or
contiguous memory support; 3746/6856 need a supported conditional-length IFN;
12213 needs LEN_FOLD_EXTRACT_LAST; 12888 needs VCOND_MASK_LEN;
tree-vect-loop.cc:6888/7895 need MASK_LEN_FOLD_LEFT_PLUS. None of their length
optabs exists in this x86 backend's generated insn-opinit.cc. The remaining
caller at tree-vect-loop.cc:10329 requires can_vec_extract_var_idx_p at 10327.
The x86 vec_extract expanders in sse.md and mmx.md require const_int_operand
(or a narrower constant predicate); optabs.cc:4565–4588 tests a register index,
so that support check returns false. Coverage directly observes the false
checks at tree-vect-stmts.cc:1560 and tree-vect-loop.cc:10327–10328 and the
mask-recording fallback at tree-vect-stmts.cc:1572.

Length retrieval during transformation additionally requires a length-based
partial-vector loop. vect_verify_loop_lens rejects missing length loads/stores
at tree-vect-loop.cc:1265–1269 before assigning vect_partial_vectors_len at 1352;
the caller disables partial vectors at 2402–2403. The supplied backend instead
uses masks, including AVX-512 masked tails. There is no CLI option to add the
missing target optabs or change the extraction operand predicate.

gcc/tree-vect-loop.cc:10785#0 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10785#1 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10788#0 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10788#1 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10791#0 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10791#1 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10799#0 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10799#1 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10801#0 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10801#1 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10810#0 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10810#1 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10810#2 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10810#3 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10814#0 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10814#1 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10814#2 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10814#3 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10818#0 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10818#1 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10823#0 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10823#1 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10829#0 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10829#1 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10833#0 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10833#1 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10833#2 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10833#3 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10842#0 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10842#1 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10849#0 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10849#1 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10852#0 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10852#1 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10859#0 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10859#1 — Length-based transformation requires vect_verify_loop_lens to accept get_len_load_store_mode at 1265–1269; x86 has no len_load/len_store or mask_len memory optabs, so the verifier cannot set vect_partial_vectors_len and vect_get_loop_len is never called.

gcc/tree-vect-loop.cc:10743#0 — Every vect_record_loop_len caller is gated by an unavailable x86 length optab, except 10329, whose can_vec_extract_var_idx_p check at 10327 fails because x86 vec_extract requires a constant index. The function cannot be entered through this cc1 CLI; see the caller audit above.

gcc/tree-vect-loop.cc:10743#1 — Every vect_record_loop_len caller is gated by an unavailable x86 length optab, except 10329, whose can_vec_extract_var_idx_p check at 10327 fails because x86 vec_extract requires a constant index. The function cannot be entered through this cc1 CLI; see the caller audit above.

gcc/tree-vect-loop.cc:10744#0 — Every vect_record_loop_len caller is gated by an unavailable x86 length optab, except 10329, whose can_vec_extract_var_idx_p check at 10327 fails because x86 vec_extract requires a constant index. The function cannot be entered through this cc1 CLI; see the caller audit above.

gcc/tree-vect-loop.cc:10744#1 — Every vect_record_loop_len caller is gated by an unavailable x86 length optab, except 10329, whose can_vec_extract_var_idx_p check at 10327 fails because x86 vec_extract requires a constant index. The function cannot be entered through this cc1 CLI; see the caller audit above.

gcc/tree-vect-loop.cc:10754#0 — Every vect_record_loop_len caller is gated by an unavailable x86 length optab, except 10329, whose can_vec_extract_var_idx_p check at 10327 fails because x86 vec_extract requires a constant index. The function cannot be entered through this cc1 CLI; see the caller audit above.

gcc/tree-vect-loop.cc:10754#1 — Every vect_record_loop_len caller is gated by an unavailable x86 length optab, except 10329, whose can_vec_extract_var_idx_p check at 10327 fails because x86 vec_extract requires a constant index. The function cannot be entered through this cc1 CLI; see the caller audit above.

gcc/tree-vect-loop.cc:10758#0 — Every vect_record_loop_len caller is gated by an unavailable x86 length optab, except 10329, whose can_vec_extract_var_idx_p check at 10327 fails because x86 vec_extract requires a constant index. The function cannot be entered through this cc1 CLI; see the caller audit above.

gcc/tree-vect-loop.cc:10758#1 — Every vect_record_loop_len caller is gated by an unavailable x86 length optab, except 10329, whose can_vec_extract_var_idx_p check at 10327 fails because x86 vec_extract requires a constant index. The function cannot be entered through this cc1 CLI; see the caller audit above.

gcc/tree-vect-loop.cc:10758#2 — Every vect_record_loop_len caller is gated by an unavailable x86 length optab, except 10329, whose can_vec_extract_var_idx_p check at 10327 fails because x86 vec_extract requires a constant index. The function cannot be entered through this cc1 CLI; see the caller audit above.

gcc/tree-vect-loop.cc:10758#3 — Every vect_record_loop_len caller is gated by an unavailable x86 length optab, except 10329, whose can_vec_extract_var_idx_p check at 10327 fails because x86 vec_extract requires a constant index. The function cannot be entered through this cc1 CLI; see the caller audit above.

gcc/tree-vect-loop.cc:10758#4 — Every vect_record_loop_len caller is gated by an unavailable x86 length optab, except 10329, whose can_vec_extract_var_idx_p check at 10327 fails because x86 vec_extract requires a constant index. The function cannot be entered through this cc1 CLI; see the caller audit above.

gcc/tree-vect-loop.cc:10758#5 — Every vect_record_loop_len caller is gated by an unavailable x86 length optab, except 10329, whose can_vec_extract_var_idx_p check at 10327 fails because x86 vec_extract requires a constant index. The function cannot be entered through this cc1 CLI; see the caller audit above.

gcc/tree-vect-loop.cc:10758#6 — Every vect_record_loop_len caller is gated by an unavailable x86 length optab, except 10329, whose can_vec_extract_var_idx_p check at 10327 fails because x86 vec_extract requires a constant index. The function cannot be entered through this cc1 CLI; see the caller audit above.

gcc/tree-vect-loop.cc:10758#7 — Every vect_record_loop_len caller is gated by an unavailable x86 length optab, except 10329, whose can_vec_extract_var_idx_p check at 10327 fails because x86 vec_extract requires a constant index. The function cannot be entered through this cc1 CLI; see the caller audit above.


<!-- r0 ordered reductions and integer induction CLI branch audit -->

gcc/tree-vect-loop.cc:6431#0 — The failure edge requires a nested fold-left statement. Nested-cycle PHIs return from vectorizable_reduction before fold-left classification (6993-7027), and in-order double reductions are rejected at 7643-7665; ordinary, conditional and chained reductions retain the nonnested invariant.

gcc/tree-vect-loop.cc:6437#0 — Assertion-failure edge: vectorizable_reduction rejects internal operations whose conditional_internal_fn_code is ERROR_MARK at 7495-7504; vect_transform_reduction also validates cond_fn_p at 8040-8058 before calling this function.

gcc/tree-vect-loop.cc:6441#0 — Assertion-failure edge: fold_left_reduction_fn only accepts PLUS_EXPR and MINUS_EXPR (3254-3259), which both have two operands. Supported COND_ADD/COND_SUB operations map to those same binary codes before this assertion.

gcc/tree-vect-loop.cc:6443#0 — Assertion-failure edge: vect_transform_reduction sets vectype_in to SLP_TREE_VECTYPE(slp_node) at 8016, exactly the expression used for vectype_out here. Its lane-reducing exception cannot apply to the PLUS/MINUS fold-left operations accepted by fold_left_reduction_fn.

gcc/tree-vect-loop.cc:6457#2 — Assertion-failure edge: binary GIMPLE assignments have two operands. Conditional reductions are checked for exactly four arguments by the caller assertion at 8047-8050, so a malformed conditional call fails before entering this function.

gcc/tree-vect-loop.cc:6482#3 — LOOP_VINFO_FULLY_MASKED_P would need partial-vector use with an empty mask set. x86 partial-vector reductions register masks at 7886-7899; the alternative length-only strategy fails vect_verify_loop_lens at 1265-1269 because this target has no length load/store optabs.

gcc/tree-vect-loop.cc:6489#0 — Assertion-failure edge: vect_reduction_update_partial_vector_usage disables partial vectors when HONOR_SIGN_DEPENDENT_ROUNDING is true (6747-6758). This x86 target has no masked fold-left operation to avoid that guard.

gcc/tree-vect-loop.cc:6504#3 — LOOP_VINFO_FULLY_MASKED_P would need partial-vector use with an empty mask set. x86 partial-vector reductions register masks at 7886-7899; the alternative length-only strategy fails vect_verify_loop_lens at 1265-1269 because this target has no length load/store optabs.

gcc/tree-vect-loop.cc:6516#2 — A true length-control test requires a nonempty LOOP_VINFO_LENS. The reduction analysis only records lengths for IFN_MASK_LEN_FOLD_LEFT_PLUS at 7894-7896, which x86 does not implement; vect_verify_loop_lens also rejects the unavailable length load/store optabs at 1265-1269.

gcc/tree-vect-loop.cc:6516#4 — A true length-control test requires a nonempty LOOP_VINFO_LENS. The reduction analysis only records lengths for IFN_MASK_LEN_FOLD_LEFT_PLUS at 7894-7896, which x86 does not implement; vect_verify_loop_lens also rejects the unavailable length load/store optabs at 1265-1269.

gcc/tree-vect-loop.cc:6522#0 — The enclosing fully-with-length block cannot be entered: x86 has no MASK_LEN_FOLD_LEFT_PLUS or length load/store optabs; reduction analysis records masks rather than lengths at 7894-7899.

gcc/tree-vect-loop.cc:6522#1 — The enclosing fully-with-length block cannot be entered: x86 has no MASK_LEN_FOLD_LEFT_PLUS or length load/store optabs; reduction analysis records masks rather than lengths at 7894-7899.

gcc/tree-vect-loop.cc:6527#0 — All these edges require reduc_fn != IFN_LAST. x86 has no fold_left_plus machine pattern; direct_internal_fn_supported_p fails at 7564-7565 and reduction analysis changes reduc_fn to IFN_LAST at 7583 before transformation. Strict additions, subtractions, chains and explicit conditional operations all use the open-coded fallback.

gcc/tree-vect-loop.cc:6527#2 — All these edges require reduc_fn != IFN_LAST. x86 has no fold_left_plus machine pattern; direct_internal_fn_supported_p fails at 7564-7565 and reduction analysis changes reduc_fn to IFN_LAST at 7583 before transformation. Strict additions, subtractions, chains and explicit conditional operations all use the open-coded fallback.

gcc/tree-vect-loop.cc:6527#3 — All these edges require reduc_fn != IFN_LAST. x86 has no fold_left_plus machine pattern; direct_internal_fn_supported_p fails at 7564-7565 and reduction analysis changes reduc_fn to IFN_LAST at 7583 before transformation. Strict additions, subtractions, chains and explicit conditional operations all use the open-coded fallback.

gcc/tree-vect-loop.cc:6527#4 — All these edges require reduc_fn != IFN_LAST. x86 has no fold_left_plus machine pattern; direct_internal_fn_supported_p fails at 7564-7565 and reduction analysis changes reduc_fn to IFN_LAST at 7583 before transformation. Strict additions, subtractions, chains and explicit conditional operations all use the open-coded fallback.

gcc/tree-vect-loop.cc:6535#1 — A fully masked x86 reduction always has a nonempty loop mask set (recorded at 7886-7899) and a nonnull mask (assigned at 6506-6512). The remaining operand, mask_reduc_fn == IFN_LAST, always holds because x86 has no fold-left reduction optabs and analysis clears reduc_fn at 7583. These invariants exclude the missing short-circuit edges; the length-only alternative also fails vect_verify_loop_lens at 1265-1269.

gcc/tree-vect-loop.cc:6536#3 — A fully masked x86 reduction always has a nonempty loop mask set (recorded at 7886-7899) and a nonnull mask (assigned at 6506-6512). The remaining operand, mask_reduc_fn == IFN_LAST, always holds because x86 has no fold-left reduction optabs and analysis clears reduc_fn at 7583. These invariants exclude the missing short-circuit edges; the length-only alternative also fails vect_verify_loop_lens at 1265-1269.

gcc/tree-vect-loop.cc:6536#5 — A fully masked x86 reduction always has a nonempty loop mask set (recorded at 7886-7899) and a nonnull mask (assigned at 6506-6512). The remaining operand, mask_reduc_fn == IFN_LAST, always holds because x86 has no fold-left reduction optabs and analysis clears reduc_fn at 7583. These invariants exclude the missing short-circuit edges; the length-only alternative also fails vect_verify_loop_lens at 1265-1269.

gcc/tree-vect-loop.cc:6543#1 — The true path requires reduc_fn or mask_reduc_fn other than IFN_LAST. x86 has no fold_left_plus, mask_fold_left_plus or mask_len_fold_left_plus pattern; analysis clears the unsupported reduc_fn at 7583 and get_masked_reduction_fn returns IFN_LAST for that argument.

gcc/tree-vect-loop.cc:6543#4 — The true path requires reduc_fn or mask_reduc_fn other than IFN_LAST. x86 has no fold_left_plus, mask_fold_left_plus or mask_len_fold_left_plus pattern; analysis clears the unsupported reduc_fn at 7583 and get_masked_reduction_fn returns IFN_LAST for that argument.

gcc/tree-vect-loop.cc:6545#0 — The enclosing condition at 6543 is always false for x86 fold-left reductions: the target has no native fold_left_plus, mask_fold_left_plus or mask_len_fold_left_plus optabs. Analysis sets reduc_fn to IFN_LAST at 7583, and get_masked_reduction_fn returns IFN_LAST. Neither arm can be evaluated here.

gcc/tree-vect-loop.cc:6545#1 — The enclosing condition at 6543 is always false for x86 fold-left reductions: the target has no native fold_left_plus, mask_fold_left_plus or mask_len_fold_left_plus optabs. Analysis sets reduc_fn to IFN_LAST at 7583, and get_masked_reduction_fn returns IFN_LAST. Neither arm can be evaluated here.

gcc/tree-vect-loop.cc:6545#2 — The enclosing condition at 6543 is always false for x86 fold-left reductions: the target has no native fold_left_plus, mask_fold_left_plus or mask_len_fold_left_plus optabs. Analysis sets reduc_fn to IFN_LAST at 7583, and get_masked_reduction_fn returns IFN_LAST. Neither arm can be evaluated here.

gcc/tree-vect-loop.cc:6545#3 — The enclosing condition at 6543 is always false for x86 fold-left reductions: the target has no native fold_left_plus, mask_fold_left_plus or mask_len_fold_left_plus optabs. Analysis sets reduc_fn to IFN_LAST at 7583, and get_masked_reduction_fn returns IFN_LAST. Neither arm can be evaluated here.

gcc/tree-vect-loop.cc:6545#4 — The enclosing condition at 6543 is always false for x86 fold-left reductions: the target has no native fold_left_plus, mask_fold_left_plus or mask_len_fold_left_plus optabs. Analysis sets reduc_fn to IFN_LAST at 7583, and get_masked_reduction_fn returns IFN_LAST. Neither arm can be evaluated here.

gcc/tree-vect-loop.cc:6545#5 — The enclosing condition at 6543 is always false for x86 fold-left reductions: the target has no native fold_left_plus, mask_fold_left_plus or mask_len_fold_left_plus optabs. Analysis sets reduc_fn to IFN_LAST at 7583, and get_masked_reduction_fn returns IFN_LAST. Neither arm can be evaluated here.

gcc/tree-vect-loop.cc:6548#0 — The enclosing condition at 6543 is always false for x86 fold-left reductions: the target has no native fold_left_plus, mask_fold_left_plus or mask_len_fold_left_plus optabs. Analysis sets reduc_fn to IFN_LAST at 7583, and get_masked_reduction_fn returns IFN_LAST. Neither arm can be evaluated here.

gcc/tree-vect-loop.cc:6548#1 — The enclosing condition at 6543 is always false for x86 fold-left reductions: the target has no native fold_left_plus, mask_fold_left_plus or mask_len_fold_left_plus optabs. Analysis sets reduc_fn to IFN_LAST at 7583, and get_masked_reduction_fn returns IFN_LAST. Neither arm can be evaluated here.

gcc/tree-vect-loop.cc:6548#2 — The enclosing condition at 6543 is always false for x86 fold-left reductions: the target has no native fold_left_plus, mask_fold_left_plus or mask_len_fold_left_plus optabs. Analysis sets reduc_fn to IFN_LAST at 7583, and get_masked_reduction_fn returns IFN_LAST. Neither arm can be evaluated here.

gcc/tree-vect-loop.cc:6548#3 — The enclosing condition at 6543 is always false for x86 fold-left reductions: the target has no native fold_left_plus, mask_fold_left_plus or mask_len_fold_left_plus optabs. Analysis sets reduc_fn to IFN_LAST at 7583, and get_masked_reduction_fn returns IFN_LAST. Neither arm can be evaluated here.

gcc/tree-vect-loop.cc:6558#0 — The native-internal-function block at 6543 cannot be entered on x86, which has no fold-left reduction optabs. Chained reductions can produce multiple vector operands, but all use vect_expand_fold_left in the else block at 6567 instead of reaching this test.

gcc/tree-vect-loop.cc:6558#1 — The native-internal-function block at 6543 cannot be entered on x86, which has no fold-left reduction optabs. Chained reductions can produce multiple vector operands, but all use vect_expand_fold_left in the else block at 6567 instead of reaching this test.

gcc/tree-vect-loop.cc:6388#0 — The requested switch edge is the IFN_FOLD_LEFT_PLUS case. x86 has no fold_left_plus pattern, so direct_internal_fn_supported_p at 7564-7565 fails and analysis sets reduc_fn to IFN_LAST at 7583 before any of the get_masked_reduction_fn callers; the switch always takes default.

gcc/tree-vect-loop.cc:6399#0 — Entry requires the IFN_FOLD_LEFT_PLUS switch case. x86 has no fold_left_plus pattern, so reduction analysis clears that function to IFN_LAST at 7583; get_masked_reduction_fn returns at its default case before evaluating either support check.

gcc/tree-vect-loop.cc:6399#1 — Entry requires the IFN_FOLD_LEFT_PLUS switch case. x86 has no fold_left_plus pattern, so reduction analysis clears that function to IFN_LAST at 7583; get_masked_reduction_fn returns at its default case before evaluating either support check.

gcc/tree-vect-loop.cc:6402#0 — Entry requires the IFN_FOLD_LEFT_PLUS switch case. x86 has no fold_left_plus pattern, so reduction analysis clears that function to IFN_LAST at 7583; get_masked_reduction_fn returns at its default case before evaluating either support check.

gcc/tree-vect-loop.cc:6402#1 — Entry requires the IFN_FOLD_LEFT_PLUS switch case. x86 has no fold_left_plus pattern, so reduction analysis clears that function to IFN_LAST at 7583; get_masked_reduction_fn returns at its default case before evaluating either support check.

gcc/tree-vect-loop.cc:6621#2 — This macro edge requires REFERENCE_TYPE after excluding POINTER_TYPE (TYPE_OVERFLOW_UNDEFINED expands POINTER_TYPE_P). cc1 C/GIMPLE input cannot declare reference-typed induction PHIs. OpenMP creates reference-typed receiver parameters, but those are invariant nonconstant bases and fail the INTEGER_CST check at 6615 rather than reaching this test.

gcc/tree-vect-loop.cc:6629#0 — The overflow check is in 131072-bit widest_int arithmetic, not the induction type. max_stmt_executions obtains its bound from 576-bit bound_wide_int (cfgloop.h:47, cfgloop.cc:2040), and cc1 caps integer constants at 65535-bit _BitInt (c-decl.cc:13058). Their product fits well below 131072 bits; signed steps use signed arithmetic and unsigned/pointer steps are zero-extended.

gcc/tree-vect-loop.cc:6634#0 — The overflow check is in 131072-bit widest_int arithmetic. The preceding product uses at most a 65535-bit integer constant and a 576-bit iteration bound, leaving far more than the 65535 bits needed to add the base. Ordinary narrow induction overflow is reported by the precision comparison at 6637, not this widest_int overflow check.


gcc/tree-vect-loop.cc:9239#0 — The caller vectorizable_induction dispatches here only when induction_type != vect_step_op_add (9584); recognition at 260-282 assigns only neg, mul, shl, or shr, all greater than add. This is the assertion-failure edge.

gcc/tree-vect-loop.cc:9242#0 — vect_get_num_copies returns the exact positive quotient VF * SLP_TREE_LANES / TYPE_VECTOR_SUBPARTS (tree-vectorizer.h:2361); SLP vector-factor analysis at tree-vect-slp.cc:8745-8756 makes VF a common multiple of the required lane count. Zero copies would violate this prerequisite.

gcc/tree-vect-loop.cc:9245#0 — vect_is_simple_iv_evolution rejects nonlinear evolution and vect_analyze_scalar_cycles at 392-394 only calls vect_is_nonlinear_iv_evolution when LOOP_VINFO_LOOP(loop_vinfo) == loop. A nonlinear IV in an inner loop is never classified as an induction for outer-loop vectorization.

gcc/tree-vect-loop.cc:9247#0 — The enclosing nested-loop test at 9245 cannot succeed: nonlinear induction recognition is gated on LOOP_VINFO_LOOP(loop_vinfo) == loop at 392-394.

gcc/tree-vect-loop.cc:9247#1 — The enclosing nested-loop test at 9245 cannot succeed: nonlinear induction recognition is gated on LOOP_VINFO_LOOP(loop_vinfo) == loop at 392-394.

gcc/tree-vect-loop.cc:9254#0 — iv_loop is assigned loop at 9253, and the preceding nested_in_vect_loop_p test rejects a PHI in an inner loop. The induction PHI is therefore in iv_loop; this arm is assertion failure.

gcc/tree-vect-loop.cc:9268#1 — This edge requires an ENUMERAL_TYPE vector element. get_related_vectype_for_scalar_type (tree-vect-stmts.cc:13412-13417) canonicalizes every integral component whose code is not INTEGER_TYPE into an INTEGER_TYPE.

gcc/tree-vect-loop.cc:9268#3 — This edge requires a BOOLEAN_TYPE vector element. get_related_vectype_for_scalar_type canonicalizes integral components, including bool, to INTEGER_TYPE (tree-vect-stmts.cc:13412-13417).

gcc/tree-vect-loop.cc:9268#4 — This edge requires the vector component to fail the INTEGER_TYPE test. Nonlinear recognition requires integral initial values (243-245), and get_related_vectype_for_scalar_type canonicalizes all integral vector elements to INTEGER_TYPE (tree-vect-stmts.cc:13412-13417).

gcc/tree-vect-loop.cc:9268#6 — This edge is beyond the INTEGER_TYPE operand in INTEGRAL_TYPE_P. get_related_vectype_for_scalar_type canonicalizes all integral components, including _BitInt, to INTEGER_TYPE, so that earlier operand short-circuits.

gcc/tree-vect-loop.cc:9268#7 — This edge is beyond the INTEGER_TYPE operand in INTEGRAL_TYPE_P. get_related_vectype_for_scalar_type canonicalizes all integral components, including _BitInt, to INTEGER_TYPE, so that earlier operand short-circuits.

gcc/tree-vect-loop.cc:9270#0 — The enclosing nonintegral-component condition cannot hold: recognition rejects nonintegral initial values (243-245), and vector type construction canonicalizes integral elements to INTEGER_TYPE (tree-vect-stmts.cc:13412-13417).

gcc/tree-vect-loop.cc:9270#1 — The enclosing nonintegral-component condition cannot hold: recognition rejects nonintegral initial values (243-245), and vector type construction canonicalizes integral elements to INTEGER_TYPE (tree-vect-stmts.cc:13412-13417).

gcc/tree-vect-loop.cc:9279#1 — This arm requires a null step_expr. vect_is_nonlinear_iv_evolution stores either the INTEGER_CST -1 for negation or a checked constant RHS for multiplication/shifts at 261-290; scalar-cycle analysis also asserts the nonnull evolution part at 405.

gcc/tree-vect-loop.cc:9279#3 — This arm requires a null init_expr. Recognition requires a two-argument PHI and obtains its initial value from the loop preheader edge (238-245); vect_phi_initial_value reads that same valid entry value.

gcc/tree-vect-loop.cc:9279#4 — This is the assertion-failure edge for a non-INTEGER_CST step. Nonlinear recognition explicitly checks the multiply/shift RHS at 269-272 and synthesizes an integer -1 for negation at 261.

gcc/tree-vect-loop.cc:9298#4 — This is the default/gcc_unreachable switch edge. The add operation is routed elsewhere at 9584; recognition only assigns the four explicitly handled nonlinear operation enums at 260-282.

gcc/tree-vect-loop.cc:9304#1 — This edge requires init_expr to be REAL_CST. Nonlinear recognition rejects nonintegral initial values at 243-245, and integral PHI constants are INTEGER_CST.

gcc/tree-vect-loop.cc:9312#1 — TYPE_MODE expands to VECTOR_TYPE_P ? vector_type_mode : raw mode (tree.h:2455). This edge requires a nonvector vectype, but SLP_TREE_VECTYPE comes from vector type construction and TYPE_VECTOR_SUBPARTS(vectype) has already been used at 9235.

gcc/tree-vect-loop.cc:9333#0 — The configured x86 compiler has poly_int<1u, unsigned long> vector factors. poly_int<N,C>::is_constant (poly-int.h:557) always returns true for N == 1, so !vf.is_constant() cannot hold.

gcc/tree-vect-loop.cc:9424#0 — This assertion-failure edge requires edge insertion to split the loop-preheader edge. Vectorizer loop setup supplies a dedicated preheader with one normal successor; gimple_find_edge_insert_loc inserts into that predecessor without creating a new block (gimple-iterator.cc:797-842).

gcc/tree-vect-loop.cc:9430#0 — vect_create_nonlinear_iv_step emits no statements on this target: negation does nothing, multiplication computes a constant with wide_int, and shifts fold INTEGER_CST step * constant VF. poly_int<1> ensures VF is constant; stmts remains NULL.

gcc/tree-vect-loop.cc:9433#0 — The enclosing if(stmts) at 9430 cannot succeed: nonlinear steps are constant-folded for this poly_int<1> target, and negation generates no step.

gcc/tree-vect-loop.cc:9433#1 — The enclosing if(stmts) at 9430 cannot succeed: nonlinear steps are constant-folded for this poly_int<1> target, and negation generates no step.

gcc/tree-vect-loop.cc:9481#0 — nested_in_vect_loop is initialized to false at 9216 and is never assigned again in this function. This edge is the impossible assertion-failure arm.

gcc/tree-vect-loop.cc:9165#4 — This is the default/gcc_unreachable switch edge. Both callers pass the already-validated induction_type from vectorizable_nonlinear_induction; recognition only sets neg, mul, shl, and shr and the switch at 9298 rejects anything else.

gcc/tree-vect-loop.cc:9150#0 — This edge requires new_name not to be a constant. The caller obtains it from vect_create_nonlinear_iv_step, which returns an INTEGER_CST for multiply/shift with constant VF on this poly_int<1> target. Negation returns before this assertion.

gcc/tree-vect-loop.cc:9150#2 — This is the assertion-failure edge after both CONSTANT_CLASS_P and SSA_NAME fail. Step construction returns an INTEGER_CST for fixed VF multiply/shifts; negation returns before the assertion.

gcc/tree-vect-loop.cc:9150#3 — This edge requires a nonconstant SSA_NAME step. On this poly_int<1> target, the vector factor and step_expr are constants; vect_create_nonlinear_iv_step folds every non-negation step to INTEGER_CST. Negation returns at 9147.

gcc/tree-vect-loop.cc:9122#0 — This is assertion failure for nonconstant VF. The configured target uses poly_int<1>, whose is_constant is always true (poly-int.h:557), and multiplication is additionally checked at 9333 before transformation.

gcc/tree-vect-loop.cc:9032#2 — This is the assertion-failure arm for a nonconstant skip_niters with early_exit_p false. Alignment peeling checks constant/nonnegative mask skips in vect_can_peel_nonlinear_iv_p (tree-vect-loop-manip.cc:2470-2474); ordinary epilogue updates require known iteration counts for shifts/multiply (2423-2426). Variable early-exit updates pass early_exit_p true.

gcc/tree-vect-loop.cc:9035#3 — This is the default/gcc_unreachable switch edge. The direct alignment caller passes a validated nonlinear operation; vect_update_ivs_after_vectorizer handles add separately at tree-vect-loop-manip.cc:2679 and passes only recognized nonlinear enums.

gcc/tree-vect-loop.cc:9045#0 — Negation can reach this function only from vectorizable_nonlinear_induction at 9415, which explicitly passes early_exit_p=false. The other caller, vect_update_ivs_after_vectorizer, bypasses this function for vect_step_op_neg at tree-vect-loop-manip.cc:2697-2698.

gcc/tree-vect-loop.cc:9086#0 — This is the assertion-failure edge for a nonconstant multiply skip. vect_can_peel_nonlinear_iv_p rejects unknown iteration counts for multiply at tree-vect-loop-manip.cc:2425-2426, rejects early-break multiply at 2437-2438, and rejects nonconstant alignment skips at 2470-2474.


Alignment enhancement session: test_r0_temp.py exercises 10/40 requested edges. The remaining edges are listed below; the loop-copy case is an unsuccessful attempt, not a claim of impossibility. Coverage used TESTGEN_GCOV=/usr/bin/gcov-11.

gcc/tree-vect-data-refs.cc:2347#0 — This cc1 has NUM_POLY_INT_COEFFS=1 (_build/gcc/insn-modes.h). poly_int<1>::is_constant() always returns true, so !vf.is_constant() at 2346 prevents evaluating dr_safe_speculative_read_required.
gcc/tree-vect-data-refs.cc:2347#1 — NUM_POLY_INT_COEFFS=1 makes !vf.is_constant() false at 2346; the speculative-read operand is never evaluated.
gcc/tree-vect-data-refs.cc:2348#0 — The first operand of the condition, !vf.is_constant(), is always false for this x86 build's poly_int<1> vectorization factors.
gcc/tree-vect-data-refs.cc:2348#2 — !vf.is_constant() is always false with NUM_POLY_INT_COEFFS=1, preventing evaluation of the known-bounds operand.
gcc/tree-vect-data-refs.cc:2348#3 — !vf.is_constant() is always false with NUM_POLY_INT_COEFFS=1, preventing evaluation of the known-bounds operand.
gcc/tree-vect-data-refs.cc:2348#4 — The whole condition cannot hold: its first operand !vf.is_constant() is false for every vectorization factor supported by this cc1.
gcc/tree-vect-data-refs.cc:2445#1 — STMT_VINFO_GROUPED_ACCESS first tests stmt_info->dr_aux.dr. Here stmt_info comes from the data-reference object returned by lookup_dr, so that pointer is nonnull. Ungrouped references take the second operand's false edge instead.
gcc/tree-vect-data-refs.cc:2464#1 — The instrumented object's conditional jump at this line requires dr_size > target_align (a zero quotient). x86 uses the vector type's natural alignment; accepted scalar/scalar-equivalent references are no larger than that vector alignment. Single-element word vectors have equal sizes and still take branch 0; __int128 candidates without a supported vector type fail data-reference analysis.
gcc/tree-vect-data-refs.cc:2493#5 — Reaching the second ivloop0 test requires the earlier (ivloop && !ivloop0) to be false. If the second ivloop test holds, ivloop0 must therefore already be nonnull; this null edge contradicts the earlier operand.
gcc/tree-vect-data-refs.cc:2532#1 — unable: Tried ordinary, reverse, grouped and early-exit loops, plus const/pure returns_twice calls with OpenMP SIMD clones. The const case reached enhancement but remained copyable and even vectorized; the pure case was rejected earlier as clobbering memory. No noncopyable loop surviving the earlier vectorizer analyses was established.
gcc/tree-vect-data-refs.cc:2587#0 — Both outside-cost accumulators start at zero. vect_get_peeling_costs_all_drs calls vect_get_load_cost with record_prologue_costs=false, so its only prologue-cost update is disabled; stores do not update outside_cost. With a first_store both remain zero; without one store_outside_cost is INT_MAX. load_outside_cost cannot exceed it.
gcc/tree-vect-data-refs.cc:2678#0 — A best known-alignment choice with npeel==0 disables do_peeling at 2635-2636 unless one_dr_unsupportable. That exception selects unsupportable_dr_info at 2642-2643; it was recorded only in the unknown-alignment arm at 2469-2510 and fails the known-alignment guard at 2673. Thus reaching 2678 with do_peeling and known alignment requires nonzero npeel.
gcc/tree-vect-data-refs.cc:2687#0 — The enclosing !npeel arm at 2678 is blocked: zero known-alignment choices disable peeling at 2635-2636, while the unsupported-reference exception selects a reference with unknown alignment and fails 2673.
gcc/tree-vect-data-refs.cc:2687#1 — The enclosing !npeel arm at 2678 is blocked by the zero-choice handling at 2635-2636 and the known-alignment guard at 2673.
gcc/tree-vect-data-refs.cc:2692#0 — The enclosing !npeel arm at 2678 is blocked by the zero-choice handling at 2635-2636 and the known-alignment guard at 2673.
gcc/tree-vect-data-refs.cc:2692#1 — The enclosing !npeel arm at 2678 is blocked by the zero-choice handling at 2635-2636 and the known-alignment guard at 2673.
gcc/tree-vect-data-refs.cc:2706#1 — This is the null dr_aux.dr operand of STMT_VINFO_GROUPED_ACCESS. dr0_info->stmt belongs to an existing data reference; the ungrouped case instead takes the second operand's false edge.
gcc/tree-vect-data-refs.cc:2724#3 — This is the switch's unmatched/default edge. vect_peeling_supportable returns only peeling_known_supported, peeling_maybe_supported or peeling_unsupported, and all three have explicit cases here (all three were executed).
gcc/tree-vect-data-refs.cc:2757#1 — DR_TARGET_ALIGNMENT is poly_uint64 with NUM_POLY_INT_COEFFS=1, so target_align.is_constant(&target_align_c) always returns true.
gcc/tree-vect-data-refs.cc:2763#0 — The enclosing else at 2757 requires a nonconstant target alignment; poly_int<1>::is_constant always succeeds in this fixed-width x86 build.
gcc/tree-vect-data-refs.cc:2763#1 — The enclosing else at 2757 requires a nonconstant target alignment; poly_int<1>::is_constant always succeeds in this fixed-width x86 build.
gcc/tree-vect-data-refs.cc:2784#3 — LOOP_VINFO_NITERS_KNOWN_P expands to tree_fits_shwi_p(num_iters) && tree_to_shwi(num_iters)>0. Iteration counts are unsigned; a fitting nonpositive count must be zero, which vect_analyze_loop_form rejects at tree-vect-loop.cc:1638-1641. Wrapping unsigned-char and unsigned-long-long loops were explicitly rejected with "number of iterations = 0" before enhancement.
gcc/tree-vect-data-refs.cc:2960#0 — Assertion failure would require do_peeling && !try_peeling_with_versioning. That combination already returns success at 2813-2834; if combined versioning is disabled, 2932-2933 clears do_peeling instead.
gcc/tree-vect-data-refs.cc:2981#1 — This assertion edge requires do_peeling still true. Peeling alone returns earlier at 2813-2834; combined peeling either returns inside the do_versioning block or is cleared at 2932-2933.
gcc/tree-vect-data-refs.cc:2981#2 — This assertion edge requires do_versioning true after falling through its enclosing success block; the do_versioning block unconditionally returns at 2977.
gcc/tree-vect-data-refs.cc:2141#0 — The sorted vector is a copy of LOOP_VINFO_DATAREFS, whose entries are distinct data_reference objects. gcc_qsort compares distinct elements of its sorting network/merge ranges, never an element against itself; identical memory expressions still have separate data_reference objects.
gcc/tree-vect-data-refs.cc:2078#2 — This operand requires !DR_TARGET_ALIGNMENT(dr_info).is_constant(&alignment), which is false for every poly_int<1> target alignment in this cc1.
gcc/tree-vect-data-refs.cc:1955#2 — This operand requires !DR_TARGET_ALIGNMENT(dr_info).is_constant(&alignment), which is false for every poly_int<1> target alignment in this cc1.
gcc/tree-vect-data-refs.cc:1726#1 — TYPE_MODE expands to VECTOR_TYPE_P ? vector_type_mode : type_common.mode. STMT_VINFO_VECTYPE is a vector type, and TYPE_VECTOR_SUBPARTS(vectype) at 1725 already requires VECTOR_TYPE, excluding the non-vector arm.
gcc/tree-vect-data-refs.cc:1730#1 — This is the null dr_aux.dr operand of STMT_VINFO_GROUPED_ACCESS. dr_info->stmt comes from an existing data reference passed through vect_relevant_for_alignment_p; ungrouped references take the second operand's false edge instead.


Lane-reducing/partial-reduction/cycle-PHI session: 6 passing CLI cases; 9/50 requested branches taken (agent-target-check, TESTGEN_GCOV=/usr/bin/gcov-11). Remaining 41 targets follow. Entries marked unable describe unsuccessful attempts rather than proven impossibility.

gcc/tree-vect-loop.cc:6799#3 — The widening-pattern recognizers require inputs narrower than the accumulator. A one-bit BOOLEAN_TYPE cannot be a widening accumulator; ordinary C _Bool += is canonicalized through a comparison/Boolean operation instead. Boolean sum/dot/SAD inputs did not produce a Boolean lane-reducing statement.

gcc/tree-vect-loop.cc:6799#6 — DOT_PROD_EXPR, WIDEN_SUM_EXPR and SAD_EXPR are introduced only after the pattern recognizers find integral widening operands and a supported integer reduction optab. Floating reductions use ordinary arithmetic; pointer arithmetic uses POINTER_PLUS_EXPR. No nonintegral lane-reducing result is introduced by this frontend/backend.

gcc/tree-vect-loop.cc:6803#0 — vectorizable_reduction checks type_has_mode_precision_p(op.type) at 7211 before analyzing the lane-reducing statement. Its only exceptions are bitwise AND/OR/XOR, which are not lane-reducing opcodes. Tried 31-, 32- and 63-bit accumulators; unsupported precisions stop at that earlier gate.

gcc/tree-vect-loop.cc:6810#0 — unable: Tried mixed dot/SAD/widening-sum chains, separate reductions, enum and BitInt accumulators, and coupled reductions. Every lane-reducing node reaching this point had cycle_info and reduction metadata; no pattern surviving SLP with cycle_info.id == -1 was found.

gcc/tree-vect-loop.cc:6815#0 — This is the assertion-failure edge. vect_reassociating_reduction_p rejects nested_in_vect_loop_p before constructing any of the three lane-reducing patterns (tree-vect-patterns.cc:1071-1074).

gcc/tree-vect-loop.cc:6816#0 — This is the assertion-failure edge. The lane-reducing pattern gate vect_reassociating_reduction_p excludes needs_fold_left_reduction_p and requires an arithmetic reduction; conditional reductions do not match the PLUS_EXPR patterns. Accepted lane-reducing cycles are TREE_CODE_REDUCTION.

gcc/tree-vect-loop.cc:6825#0 — vect_is_simple_use can fail only for vect_unknown_def_type. A built SLP internal child supplies a classified SSA definition (or a permutation explicitly returning true); external/constant children explicitly return true. Non-simple scalar operands are rejected during GIMPLE/SLP construction before this lane analysis.

gcc/tree-vect-loop.cc:6828#0 — The enclosing 6825 failure is blocked: built SLP children are classified SSA definitions, permutations, external definitions or constants, all accepted by vect_is_simple_use. No path reaches this diagnostic guard.

gcc/tree-vect-loop.cc:6828#1 — The enclosing 6825 failure is blocked: built SLP children are classified SSA definitions, permutations, external definitions or constants, all accepted by vect_is_simple_use. Disabling dumps does not bypass that preceding check.

gcc/tree-vect-loop.cc:6838#0 — unable: Tried integer, enum, Boolean and partial/full-width BitInt reductions, mixed operand widths, scalar word vectors and SSE/AVX targets. Accepted lane-reducing operands already had vectypes; unsupported types were rejected earlier. No scalar-type lookup returning NULL at this fallback was established.

gcc/tree-vect-loop.cc:6842#0 — vect_is_simple_use returns SLP_TREE_VECTYPE(slp_op). If present, vect_maybe_update_slp_op_vectype compares that type with itself; internal children unconditionally succeed. If absent, the fallback supplies an integer data vector, so the external Boolean-vector rejection cannot apply to these integer lane-reducing operands.

gcc/tree-vect-loop.cc:6844#0 — The enclosing vect_maybe_update_slp_op_vectype call at 6842 succeeds: it receives the existing child type itself, an internal child, or a newly established non-Boolean integer vector type. The diagnostic body has no entry.

gcc/tree-vect-loop.cc:6844#1 — The enclosing vect_maybe_update_slp_op_vectype call at 6842 succeeds: it receives the existing child type itself, an internal child, or a newly established non-Boolean integer vector type. Disabling dumps does not bypass that preceding check.

gcc/tree-vect-loop.cc:6854#1 — unable: Tried narrow coupled add/XOR/OR accumulators used in dot products, in both update orders, and carried narrow values. Their scalar-cycle/SLP analyses rejected the loops before lane analysis. Ordinary accepted dot/SAD inputs were internal/external definitions rather than a second reduction cycle.

gcc/tree-vect-loop.cc:6854#3 — unable: Tried coupled and nested reductions plus mixed-lane chains. No surviving lane-reducing input with vect_double_reduction_def outside the designated reduction operand was obtained; nested pattern recognition rejects outer-loop reassociation.

gcc/tree-vect-loop.cc:6854#4 — The requested last-operand true edge needs vect_nested_cycle. vect_reassociating_reduction_p rejects nested lane-reducing patterns, and 6850 skips the designated reduction operand before this check. Nested cycles do not survive as another lane-reducing operand.

gcc/tree-vect-loop.cc:6860#0 — This is the assertion-failure edge. Operand zero has just passed 6834-6839, which either retains its vectype or obtains one and returns false on NULL; 6842 installs it on an external child. Internal children were typed during SLP analysis.

gcc/tree-vect-loop.cc:6865#0 — vect_get_num_copies_for_invariant divides positive VF times SLP lanes by positive vector lanes, rounding up. All quantities are compile-time constants on this fixed-width x86 build (NUM_POLY_INT_COEFFS=1), so both the division and constant remainder tests succeed.

gcc/tree-vect-loop.cc:6869#0 — The enclosing 6865 failure requires an indeterminate vector-count division/remainder. VF, SLP lanes and vector lanes are constants on this x86 build, so vect_get_num_copies_for_invariant succeeds before this guard.

gcc/tree-vect-loop.cc:6869#1 — The enclosing 6865 failure requires an indeterminate vector-count division/remainder. VF, SLP lanes and vector lanes are constants on this x86 build; disabling dumps cannot reach the blocked body.

gcc/tree-vect-loop.cc:6874#0 — This is the assertion-failure edge. Successful ceil(VF * SLP_TREE_LANES / vector_lanes) at 6865 is at least one: all three counts are positive for a built vectorization node.

gcc/tree-vect-loop.cc:6879#1 — On this x86 backend the surviving lane-reducing patterns are DOT_PROD_EXPR and SAD_EXPR, which use_mask_by_cond_expr_p explicitly accepts. TREE_CODE_REDUCTION excludes both fold-left rejection clauses, so the helper returns true. WIDEN_SUM has no x86 widening-sum optab and is rejected during pattern recognition.

gcc/tree-vect-loop.cc:6887#0 — get_masked_reduction_fn returns MASK_LEN_FOLD_LEFT_PLUS only for IFN_FOLD_LEFT_PLUS. This function requires TREE_CODE_REDUCTION at 6816; its reduction function is not a fold-left function. The x86 backend also provides no mask-length fold-left optab.

gcc/tree-vect-loop.cc:6723#1 — unable: Tried builtin min/max reductions and explicit GIMPLE unmasked FMIN/FMAX, alongside ordinary and conditional reductions. Unmasked internal FMIN/FMAX lacked target support and did not reach this helper; accepted internal conditional operations have a mask index. No accepted unmasked internal reduction operation reached this test.

gcc/tree-vect-loop.cc:6728#3 — unable: Tried integer add/multiply/subtract, floating min/max, induction-only loops, mixed-lane chains, and AVX512 with DQ/BW disabled. Unsupported conditional operations reached 6732 via a failed optab, rather than cond_fn == IFN_LAST. WIDEN_SUM has no x86 optab and never survived pattern recognition.

gcc/tree-vect-loop.cc:6739#1 — fold_left_reduction_fn supplies IFN_FOLD_LEFT_PLUS for addition/subtraction. The x86 machine descriptions provide no fold_left_plus optab, so vectorizable_reduction replaces it with IFN_LAST at 7583. Other supported open-coded fold-left operations also use IFN_LAST.

gcc/tree-vect-loop.cc:6749#1 — For FOLD_LEFT_REDUCTION, VECT_REDUC_INFO_FN is IFN_FOLD_LEFT_PLUS or IFN_LAST, as assigned by fold_left_reduction_fn and the support check at 7583. Neither takes a mask; internal_fn_mask_index returns -1 for both. Masked replacements are selected separately, not stored in this field.

gcc/tree-vect-loop.cc:6750#1 — This macro edge would require vectype_in itself to be REAL_TYPE. Both callers pass a VECTOR_TYPE obtained from an SLP node; the scalar REAL_TYPE short-circuit cannot hold.

gcc/tree-vect-loop.cc:6750#3 — This macro edge would require vectype_in itself to be COMPLEX_TYPE. Both callers pass a VECTOR_TYPE obtained from an SLP node; the complex-type short-circuit cannot hold.

gcc/tree-vect-loop.cc:6750#5 — This macro edge would require vectype_in to be neither REAL_TYPE, COMPLEX_TYPE nor VECTOR_TYPE. Both callers pass an SLP vector type, so the VECTOR_TYPE test cannot fail.

gcc/tree-vect-loop.cc:6674#2 — The switch default is gcc_unreachable. Its caller uses mask_by_cond_expr, derived from use_mask_by_cond_expr_p, which returns true only for DOT_PROD_EXPR and SAD_EXPR. Both have explicit switch cases.

gcc/tree-vect-loop.cc:8322#1 — The EXTRACT_LAST_REDUCTION assignment at 7317-7328 requires supported IFN_FOLD_EXTRACT_LAST or IFN_LEN_FOLD_EXTRACT_LAST. Neither optab exists in the x86 backend, so conditional reductions use other reduction types instead.

gcc/tree-vect-loop.cc:8352#0 — This is the assertion-failure edge. vectorizable_reduction rejects COND_REDUCTION when SLP_TREE_LANES != 1 at 7305-7306, before converting it to INTEGER_INDUC_COND_REDUCTION at 7375. The transform therefore receives a one-lane node.

gcc/tree-vect-loop.cc:8379#0 — This is the assertion-failure edge. vectorizable_reduction assigns slp_node_instance->reduc_phis = slp_node before its cycle analysis; the transform dispatch receives that analyzed cycle PHI. Nested cycles use the separate branch above this assertion.

gcc/tree-vect-loop.cc:8428#0 — This is the assertion-failure edge. vect_find_reusable_accumulator already checks the same constant_multiple_p(old vector lanes, new vector lanes) and returns false on failure before recording the reused accumulator.

gcc/tree-vect-loop.cc:8447#1 — The first TYPE_MODE macro would need a non-VECTOR_TYPE vectype_out. It is SLP_TREE_VECTYPE(slp_node), a vector type established during analysis, so TYPE_MODE always calls vector_type_mode.

gcc/tree-vect-loop.cc:8447#3 — The second TYPE_MODE macro would need a non-VECTOR_TYPE TREE_TYPE(def). def is the reused vector accumulator or the vector returned by vect_create_partial_epilog; both have vector type.

gcc/tree-vect-loop.cc:8447#4 — unable: Tried 128/256/512-bit main and epilogue reductions, signed/unsigned and mixed-width chains, fixed/bounded/variable trip counts, and dynamically aligned Atom peeling. Accumulator reuse and partial reduction executed, but resulting fixed-width x86 modes always matched. No different-mode epilogue was produced.

gcc/tree-vect-loop.cc:8450#0 — unable: Tried fixed and variable trip counts, mixed-sign accumulator reuse, reduced epilogue widths and dynamic alignment peeling. The preceding 8447 mode-mismatch check always compared equal x86 vector modes, preventing this vector arm of TYPE_MODE from executing.

gcc/tree-vect-loop.cc:8450#1 — TYPE_MODE(vectype_out) can take its scalar arm only if vectype_out is not VECTOR_TYPE. It comes from SLP_TREE_VECTYPE(slp_node), which is a vector type. In addition, tested x86 accumulator conversions never entered the enclosing mode-mismatch body.

gcc/tree-vect-loop.cc:8470#1 — This edge requires gsi_end_p(gsi), an empty source block. A main_loop_edge source has the niters assignment inserted by vect_do_peeling (4103-4123); a skip_this_loop_edge source is a loop guard containing GIMPLE_COND. Either selected edge therefore has a nonempty source block.



Data-reference alignment and grouped-load session: 29 cc1 CLI cases. Coverage measured with TESTGEN_GCOV=/usr/bin/gcov-11. None of the 45 requested branches was taken; 40 have backend/type/invariant blockers below and 5 remain unsuccessful attempts.

gcc/tree-vect-data-refs.cc:6698#1 — TYPE_MODE takes its non-vector-type arm only when TREE_CODE(vectype) != VECTOR_TYPE. Both callers pass a vectorizer vector type; using an integer word machine mode still leaves vectype a VECTOR_TYPE (gcc/tree.h:2455).

gcc/tree-vect-data-refs.cc:6780#0 — The explicit-realignment block requires can_implement_p(vec_realign_load_optab, mode) at 6779. This x86 cc1 has no vec_realign_load machine-description patterns or libfunc, so that prerequisite is false for every available vector/word mode and short-circuits the requested edge.

gcc/tree-vect-data-refs.cc:6780#2 — The explicit-realignment block requires can_implement_p(vec_realign_load_optab, mode) at 6779. This x86 cc1 has no vec_realign_load machine-description patterns or libfunc, so that prerequisite is false for every available vector/word mode and short-circuits the requested edge.

gcc/tree-vect-data-refs.cc:6780#3 — The explicit-realignment block requires can_implement_p(vec_realign_load_optab, mode) at 6779. This x86 cc1 has no vec_realign_load machine-description patterns or libfunc, so that prerequisite is false for every available vector/word mode and short-circuits the requested edge.

gcc/tree-vect-data-refs.cc:6780#4 — The explicit-realignment block requires can_implement_p(vec_realign_load_optab, mode) at 6779. This x86 cc1 has no vec_realign_load machine-description patterns or libfunc, so that prerequisite is false for every available vector/word mode and short-circuits the requested edge.

gcc/tree-vect-data-refs.cc:6781#0 — The explicit-realignment block requires can_implement_p(vec_realign_load_optab, mode) at 6779. This x86 cc1 has no vec_realign_load machine-description patterns or libfunc, so that prerequisite is false for every available vector/word mode and short-circuits the requested edge.

gcc/tree-vect-data-refs.cc:6781#1 — The explicit-realignment block requires can_implement_p(vec_realign_load_optab, mode) at 6779. This x86 cc1 has no vec_realign_load machine-description patterns or libfunc, so that prerequisite is false for every available vector/word mode and short-circuits the requested edge.

gcc/tree-vect-data-refs.cc:6786#0 — The explicit-realignment block requires can_implement_p(vec_realign_load_optab, mode) at 6779. This x86 cc1 has no vec_realign_load machine-description patterns or libfunc, so that prerequisite is false for every available vector/word mode and short-circuits the requested edge.

gcc/tree-vect-data-refs.cc:6786#1 — The explicit-realignment block requires can_implement_p(vec_realign_load_optab, mode) at 6779. This x86 cc1 has no vec_realign_load machine-description patterns or libfunc, so that prerequisite is false for every available vector/word mode and short-circuits the requested edge.

gcc/tree-vect-data-refs.cc:6786#2 — The explicit-realignment block requires can_implement_p(vec_realign_load_optab, mode) at 6779. This x86 cc1 has no vec_realign_load machine-description patterns or libfunc, so that prerequisite is false for every available vector/word mode and short-circuits the requested edge.

gcc/tree-vect-data-refs.cc:6786#3 — The explicit-realignment block requires can_implement_p(vec_realign_load_optab, mode) at 6779. This x86 cc1 has no vec_realign_load machine-description patterns or libfunc, so that prerequisite is false for every available vector/word mode and short-circuits the requested edge.

gcc/tree-vect-data-refs.cc:6787#0 — The explicit-realignment block requires can_implement_p(vec_realign_load_optab, mode) at 6779. This x86 cc1 has no vec_realign_load machine-description patterns or libfunc, so that prerequisite is false for every available vector/word mode and short-circuits the requested edge.

gcc/tree-vect-data-refs.cc:6787#1 — The explicit-realignment block requires can_implement_p(vec_realign_load_optab, mode) at 6779. This x86 cc1 has no vec_realign_load machine-description patterns or libfunc, so that prerequisite is false for every available vector/word mode and short-circuits the requested edge.

gcc/tree-vect-data-refs.cc:6787#2 — The explicit-realignment block requires can_implement_p(vec_realign_load_optab, mode) at 6779. This x86 cc1 has no vec_realign_load machine-description patterns or libfunc, so that prerequisite is false for every available vector/word mode and short-circuits the requested edge.

gcc/tree-vect-data-refs.cc:6787#3 — The explicit-realignment block requires can_implement_p(vec_realign_load_optab, mode) at 6779. This x86 cc1 has no vec_realign_load machine-description patterns or libfunc, so that prerequisite is false for every available vector/word mode and short-circuits the requested edge.

gcc/tree-vect-data-refs.cc:6790#0 — The explicit-realignment block requires can_implement_p(vec_realign_load_optab, mode) at 6779. This x86 cc1 has no vec_realign_load machine-description patterns or libfunc, so that prerequisite is false for every available vector/word mode and short-circuits the requested edge.

gcc/tree-vect-data-refs.cc:6790#1 — The explicit-realignment block requires can_implement_p(vec_realign_load_optab, mode) at 6779. This x86 cc1 has no vec_realign_load machine-description patterns or libfunc, so that prerequisite is false for every available vector/word mode and short-circuits the requested edge.

gcc/tree-vect-data-refs.cc:6793#0 — The explicit-realignment block requires can_implement_p(vec_realign_load_optab, mode) at 6779. This x86 cc1 has no vec_realign_load machine-description patterns or libfunc, so that prerequisite is false for every available vector/word mode and short-circuits the requested edge.

gcc/tree-vect-data-refs.cc:6793#1 — The explicit-realignment block requires can_implement_p(vec_realign_load_optab, mode) at 6779. This x86 cc1 has no vec_realign_load machine-description patterns or libfunc, so that prerequisite is false for every available vector/word mode and short-circuits the requested edge.

gcc/tree-vect-data-refs.cc:6793#2 — The explicit-realignment block requires can_implement_p(vec_realign_load_optab, mode) at 6779. This x86 cc1 has no vec_realign_load machine-description patterns or libfunc, so that prerequisite is false for every available vector/word mode and short-circuits the requested edge.

gcc/tree-vect-data-refs.cc:6793#3 — The explicit-realignment block requires can_implement_p(vec_realign_load_optab, mode) at 6779. This x86 cc1 has no vec_realign_load machine-description patterns or libfunc, so that prerequisite is false for every available vector/word mode and short-circuits the requested edge.

gcc/tree-vect-data-refs.cc:6794#0 — The explicit-realignment block requires can_implement_p(vec_realign_load_optab, mode) at 6779. This x86 cc1 has no vec_realign_load machine-description patterns or libfunc, so that prerequisite is false for every available vector/word mode and short-circuits the requested edge.

gcc/tree-vect-data-refs.cc:6794#1 — The explicit-realignment block requires can_implement_p(vec_realign_load_optab, mode) at 6779. This x86 cc1 has no vec_realign_load machine-description patterns or libfunc, so that prerequisite is false for every available vector/word mode and short-circuits the requested edge.

gcc/tree-vect-data-refs.cc:6795#0 — The explicit-realignment block requires can_implement_p(vec_realign_load_optab, mode) at 6779. This x86 cc1 has no vec_realign_load machine-description patterns or libfunc, so that prerequisite is false for every available vector/word mode and short-circuits the requested edge.

gcc/tree-vect-data-refs.cc:6795#1 — The explicit-realignment block requires can_implement_p(vec_realign_load_optab, mode) at 6779. This x86 cc1 has no vec_realign_load machine-description patterns or libfunc, so that prerequisite is false for every available vector/word mode and short-circuits the requested edge.

gcc/tree-vect-data-refs.cc:6795#2 — The explicit-realignment block requires can_implement_p(vec_realign_load_optab, mode) at 6779. This x86 cc1 has no vec_realign_load machine-description patterns or libfunc, so that prerequisite is false for every available vector/word mode and short-circuits the requested edge.

gcc/tree-vect-data-refs.cc:6795#3 — The explicit-realignment block requires can_implement_p(vec_realign_load_optab, mode) at 6779. This x86 cc1 has no vec_realign_load machine-description patterns or libfunc, so that prerequisite is false for every available vector/word mode and short-circuits the requested edge.

gcc/tree-vect-data-refs.cc:6673#3 — unable: Tried external, common, weak, internal, used, explicit-section, TLS, local static and stack arrays with x86-64/Haswell, -fPIC and -fno-toplevel-reorder. Coverage takes every other edge on this line. Variables satisfying decl_in_symtab_p always had a nonnull symtab_node::get; no user input producing the missing-node short circuit was found.

gcc/tree-vect-data-refs.cc:6641#0 — No vec_mask_len_load_lanes pattern is installed by the x86 backend. vect_lanes_optab_supported_p returns false when the array mode is unavailable or convert_optab_handler returns CODE_FOR_nothing (68-101); this success arm requires a lane-load instruction from another backend.

gcc/tree-vect-data-refs.cc:6647#0 — No vec_mask_load_lanes pattern is installed by the x86 backend. vect_lanes_optab_supported_p returns false when the array mode is unavailable or convert_optab_handler returns CODE_FOR_nothing (68-101); this success arm requires a lane-load instruction from another backend.

gcc/tree-vect-data-refs.cc:6654#0 — No vec_load_lanes pattern is installed by the x86 backend. vect_lanes_optab_supported_p returns false when the array mode is unavailable or convert_optab_handler returns CODE_FOR_nothing (68-101); this success arm requires a lane-load instruction from another backend.

gcc/tree-vect-data-refs.cc:6524#1 — TYPE_MODE takes its non-vector-type arm only when TREE_CODE(vectype) != VECTOR_TYPE. Both callers pass a vectorizer vector type; using an integer word machine mode still leaves vectype a VECTOR_TYPE (gcc/tree.h:2455).

gcc/tree-vect-data-refs.cc:6551#1 — This VECTOR_MODE_P arm requires MODE_VECTOR_BOOL. The instrumented x86 build declares zero modes in that class (_build/gcc/insn-modes.h:957-962); command-line ISA switches cannot introduce machine modes omitted from the build.

gcc/tree-vect-data-refs.cc:6551#7 — This VECTOR_MODE_P arm requires MODE_VECTOR_FRACT. The instrumented x86 build declares zero modes in that class (_build/gcc/insn-modes.h:957-962); command-line ISA switches cannot introduce machine modes omitted from the build.

gcc/tree-vect-data-refs.cc:6551#9 — This VECTOR_MODE_P arm requires MODE_VECTOR_UFRACT. The instrumented x86 build declares zero modes in that class (_build/gcc/insn-modes.h:957-962); command-line ISA switches cannot introduce machine modes omitted from the build.

gcc/tree-vect-data-refs.cc:6551#11 — This VECTOR_MODE_P arm requires MODE_VECTOR_ACCUM. The instrumented x86 build declares zero modes in that class (_build/gcc/insn-modes.h:957-962); command-line ISA switches cannot introduce machine modes omitted from the build.

gcc/tree-vect-data-refs.cc:6551#12 — This VECTOR_MODE_P arm requires MODE_VECTOR_UACCUM. The instrumented x86 build declares zero modes in that class (_build/gcc/insn-modes.h:957-962); command-line ISA switches cannot introduce machine modes omitted from the build.

gcc/tree-vect-data-refs.cc:6557#0 — The enclosing rejection requires a nonconstant GET_MODE_NUNITS(mode). This x86 build has NUM_POLY_INT_COEFFS == 1 (_build/gcc/insn-modes.h:979), so poly_int<1,...>::is_constant always succeeds. All available vector lengths are constant; the variable-length rejection and its dump check cannot execute.

gcc/tree-vect-data-refs.cc:6559#0 — The enclosing rejection requires a nonconstant GET_MODE_NUNITS(mode). This x86 build has NUM_POLY_INT_COEFFS == 1 (_build/gcc/insn-modes.h:979), so poly_int<1,...>::is_constant always succeeds. All available vector lengths are constant; the variable-length rejection and its dump check cannot execute.

gcc/tree-vect-data-refs.cc:6559#1 — The enclosing rejection requires a nonconstant GET_MODE_NUNITS(mode). This x86 build has NUM_POLY_INT_COEFFS == 1 (_build/gcc/insn-modes.h:979), so poly_int<1,...>::is_constant always succeeds. All available vector lengths are constant; the variable-length rejection and its dump check cannot execute.

gcc/tree-vect-data-refs.cc:6592#0 — unable: Tried grouped loads with grouped output stores, unsupported division/multiplication, strides 2/3/4/8, byte/short/int/64-bit/float/double/_Float16 elements, OpenMP simdlen 2/4/8/16, 32/64-bit ABIs, scalar word modes, SSE/SSE2, AVX, AVX2, XOP and AVX-512 (including no-BW and FP16). Rejected triples returned at the FIRST permutation check (6578); triples reaching the SECOND check (6592) accepted it. Could not reach the second-shuffle rejection or either dump arm in its body.

gcc/tree-vect-data-refs.cc:6594#0 — unable: Tried grouped loads with grouped output stores, unsupported division/multiplication, strides 2/3/4/8, byte/short/int/64-bit/float/double/_Float16 elements, OpenMP simdlen 2/4/8/16, 32/64-bit ABIs, scalar word modes, SSE/SSE2, AVX, AVX2, XOP and AVX-512 (including no-BW and FP16). Rejected triples returned at the FIRST permutation check (6578); triples reaching the SECOND check (6592) accepted it. Could not reach the second-shuffle rejection or either dump arm in its body.

gcc/tree-vect-data-refs.cc:6594#1 — unable: Tried grouped loads with grouped output stores, unsupported division/multiplication, strides 2/3/4/8, byte/short/int/64-bit/float/double/_Float16 elements, OpenMP simdlen 2/4/8/16, 32/64-bit ABIs, scalar word modes, SSE/SSE2, AVX, AVX2, XOP and AVX-512 (including no-BW and FP16). Rejected triples returned at the FIRST permutation check (6578); triples reaching the SECOND check (6592) accepted it. Could not reach the second-shuffle rejection or either dump arm in its body.

gcc/tree-vect-data-refs.cc:6606#0 — This is the assertion-failure edge of gcc_assert(pow2p_hwi(count)). The guard at 6541 already returns for count != 3 with exact_log2(count) == -1, and the count == 3 arm is separate at 6554. Only powers of two reach this assertion.

gcc/tree-vect-data-refs.cc:6620#1 — unable: Tried power-of-two grouped loads and fallback after unsupported SLP arithmetic across scalar-word, SSE/SSE2, AVX, AVX2, XOP, AVX-512 and narrow OpenMP simdlen variants. Cases either failed the even-index shuffle at 6615 or accepted both even and odd shuffles; no input accepted even and rejected odd at 6620.


Loop-form and profitability CLI session: `test_r0_temp.py` has 23 passing pytest cases. `TESTGEN_GCOV=/usr/bin/gcov-11 agent-target-check` reports 33/50 requested branches taken. The remaining 17 branches are recorded below; unsuccessful experiments are explicitly labelled unable.

gcc/tree-vect-loop.cc:1456#0 — unable: Tried if-converted conditional loops, SIMD-if kernels, and counted/uncounted early-exit forms. Every case reaching the scalar-loop check retained a main scalar exit. Switch and abnormal-exit combinations without an analyzable main exit instead failed the initial vec_init_loop_exit_info(loop) check at 1447; no case with a valid vector-copy exit and an invalid scalar-copy exit was found.

gcc/tree-vect-loop.cc:1506#0 — gimple_empty_block_p returns false for a block containing PHIs (gcc/tree-cfg.cc:6413). The preceding has_phi check rejects PHI-free loops. For a normalized innermost loop that passes the internal-control-flow scan, the loop-carried PHIs are in its header; an empty header cannot satisfy both requirements. Nested loops take the other arm of the loop->inner check.

gcc/tree-vect-loop.cc:1575#0 — Loop initialization requires LOOPS_NORMAL, including preheaders and simple latches (gcc/tree-ssa-loop.cc:357 and gcc/cfgloop.h:319). disambiguate_loops_with_multiple_latches and create_preheaders canonicalize all incoming edges into one preheader edge and one latch edge before these callers run. Source loops with multiple entries/backedges are normalized or rejected earlier.

gcc/tree-vect-loop.cc:1585#2 — This arm needs PHIs in a latch for which empty_block_p already returned true. gimple_empty_block_p explicitly returns false when phi_nodes(bb) is nonempty (gcc/tree-cfg.cc:6417), so the first OR operand rejects every such block before the second operand can hold.

gcc/tree-vect-loop.cc:1633#0 — unable: Tried unsigned wraparound do-loops, full 32/64-bit iteration ranges, huge constant bounds, and inner loops with overflow assumptions (start+65, step 4), with header copying and loop invariant motion disabled as well. Symbolic assumptions reached the inner-assumption rejection and wrapped counts reached 1638, but no false assumptions reached 1633. number_of_iterations_exit_assumptions itself returns false for constant-false assumptions; those inputs became uncounted at 1620 instead. Did not find a later may_be_zero combination that folds assumptions to false.

gcc/tree-vect-loop.cc:1644#0 — This arm requires a count fitting HOST_WIDE_INT but <= 0. Scalar-evolution iteration counts use unsigned types (gcc/tree-ssa-loop-niter.cc:974,1441,1576); zero is already rejected at 1638, and unsigned constants above HOST_WIDE_INT_MAX fail tree_fits_shwi_p at 1643. Thus a fitting count reaching this test is positive.

gcc/tree-vect-loop.cc:1399#1 — This arm requires a live, irrelevant vect_reduction_def. vect_stmt_relevant_p promotes live non-invariant statements to vect_used_only_live (gcc/tree-vect-stmts.cc:422-430), which satisfies STMT_VINFO_RELEVANT_P and bypasses this condition. A reduction necessarily has a loop-carried operand, so it cannot use the all-operands-invariant exception. Pattern replacements are also forced relevant in vect_mark_relevant.

gcc/tree-vect-loop.cc:1399#3 — This arm requires a live, irrelevant vect_double_reduction_def. Its cycle operands are non-invariant; vect_stmt_relevant_p promotes it to vect_used_only_live before scalar costing, and the STMT_VINFO_RELEVANT_P guard at 1397 prevents entry. Only invariant live assignments survived as irrelevant in the GIMPLE experiment; those took the non-cycle comparisons.

gcc/tree-vect-loop.cc:1399#5 — This arm requires a live, irrelevant vect_nested_cycle. A live nested cycle has a loop-carried operand and therefore fails is_simple_and_all_uses_invariant; relevance marking promotes it before the scalar-cost pass. Relevant statements short-circuit at 1397. PHIs themselves are not visited by the scalar-cost statement iterator.

gcc/tree-vect-loop.cc:1744#3 — LOOP_VINFO_NITERS_KNOWN_P needs a fitting count <= 0 for this edge. The iteration count is the unsigned value accepted by vect_analyze_loop_form; that function rejects zero at 1638. Huge unsigned counts fail tree_fits_shwi_p, and uncounted loops carry chrec_dont_know. No nonpositive fitting count can reach this costing helper.

gcc/tree-vect-loop.cc:1782#3 — The false second operand of LOOP_VINFO_NITERS_KNOWN_P requires a fitting count <= 0. vect_create_loop_vinfo copies the unsigned count accepted by loop-form analysis, which already rejected zero at 1638. Negative counts are not produced; out-of-range unsigned constants fail the first operand.

gcc/tree-vect-loop.cc:1795#1 — This arm requires the main loop to use its mask for alignment. Epilogue analysis is entered only when LOOP_VINFO_PEELING_FOR_NITER(first_loop_vinfo) holds (3079), which is assigned only when the main loop is NOT using partial vectors (2138). vect_use_loop_mask_for_alignment_p requires LOOP_VINFO_FULLY_MASKED_P, which requires partial vectors. The retained main_loop_info therefore cannot satisfy this helper during epilogue costing.

gcc/tree-vect-loop.cc:1798#3 — This edge requires the original vectorization factor to differ from its constant_lower_bound. This x86 build has NUM_POLY_INT_COEFFS == 1 (_build/gcc/insn-modes.h:979), so every vectorization factor is constant and equal to that lower bound. Unknown prologue peeling can bypass the comparison but cannot make it unequal.

gcc/tree-vect-loop.cc:1857#3 — This edge requires nonzero alignment peeling under VECT_COST_MODEL_VERY_CHEAP. vect_enhance_data_refs_alignment sets max_allowed_peel = 0 whenever loop_cost_model(loop) <= VECT_COST_MODEL_CHEAP (gcc/tree-vect-data-refs.cc:2748-2750), disabling nonzero alignment peeling. Epilogue analysis is additionally disabled for the very-cheap model (3085).

gcc/tree-vect-loop.cc:1893#3 — The second test in LOOP_VINFO_NITERS_KNOWN_P would have to reject a fitting nonpositive count. Scalar-evolution counts are unsigned and zero was rejected by loop-form analysis at 1638. The costing analysis runs before transformation changes iteration counts.

gcc/tree-vect-loop.cc:1914#3 — This is the speculative-read versioning arm of LOOP_REQUIRES_VERSIONING. max_spec_read_amount starts at zero, and its only nonzero assignment is guarded by !vf.is_constant() in gcc/tree-vect-stmts.cc:2666-2673. All x86 vectorization factors in this build are constant (NUM_POLY_INT_COEFFS == 1), so LOOP_REQUIRES_VERSIONING_FOR_SPEC_READ cannot hold. SIMD-if versioning, the requested branch #13, was reached separately.

gcc/tree-vect-loop.cc:1929#2 — This arm of !LOOP_VINFO_NITERS_KNOWN_P requires tree_fits_shwi_p(count) to succeed and count > 0 to fail. Accepted scalar-evolution counts are unsigned, zero is rejected at 1638, and values exceeding HOST_WIDE_INT_MAX fail the first operand. Changing the cost model does not change that invariant.

Reduction recognition and peeling CLI session (`test_r0_temp.py`):

gcc/tree-vect-loop.cc:3844#1 — The identical loop-membership test on def_stmt_info->stmt already succeeded at 3772-3774. def_stmt is that same statement, and no intervening code moves statements or changes the loop tree. This repeated check cannot fail.

gcc/tree-vect-loop.cc:3882#0 — check_reduction_path already required gimple_extract_op to succeed for every statement in this same path at 3538. Between validation and this second extraction, only vectorizer metadata and local variables change; the statements and their operands are unchanged. This is the gcc_unreachable assertion arm.

gcc/tree-vect-loop.cc:3916#3 — This arm requires the second test in LOOP_VINFO_NITERS_KNOWN_P to reject a fitting, nonpositive iteration count. Scalar-evolution counts are unsigned; vect_analyze_loop_form rejects zero at 1638, and unsigned counts exceeding HOST_WIDE_INT_MAX fail the first test, tree_fits_shwi_p. Thus no accepted fitting count can fail the positive-count test.

gcc/tree-vect-loop.cc:3916#4 — This arm requires peel_iters_prologue == -1 after a known positive trip count. The costing caller at 4137 runs only after its npeel < 0 arm was excluded at 4120. The other caller, vect_get_known_peeling_cost, is passed only a nonnegative peeling-table candidate, estimated_npeels = vect_vf_for_cost / 2, or zero (tree-vect-data-refs.cc:1996,2601,2659). Unknown alignment is replaced by an estimate before calling this helper; the -1 sentinel never reaches it.

gcc/tree-vect-loop.cc:3947#2 — The second operand of LOOP_VINFO_NITERS_KNOWN_P would have to reject a fitting nonpositive count. The unsigned count accepted by loop-form analysis cannot be negative and zero was rejected at 1638; larger-than-HOST_WIDE_INT_MAX constants fail the first operand instead.

gcc/tree-vect-loop.cc:3553#1 — A path entry is a use on a statement defining the preceding SSA value. Of the SSA-defining statement kinds, gimple_extract_op accepts assignments and eligible calls; PHIs and asm fail extraction at 3538. GIMPLE_COND is extractable but cannot define an SSA value on this backward def-use path. Once the assignment arm is excluded, every surviving statement is a gcall.

gcc/tree-vect-loop.cc:3555#1 — For an extractable call, gimple_extract copies exactly gimple_call_num_args operands and sets op.num_ops to that same count (gimple-match-exports.cc:809-846). A path use must be one of these argument slots, so its address matches before opi reaches op.num_ops. An indirect callee SSA use cannot evade this: extraction rejects a callee that is not an address of a compatible builtin FUNCTION_DECL.

gcc/tree-vect-loop.cc:3583#0 — unable: This edge is the CONVERT_EXPR success arm after the NOP_EXPR comparison failed. Ordinary C conversions are canonicalized to NOP_EXPR by gimplify_conversion (gimplify.cc:3270-3272), and -fgimple casts directly emit NOP_EXPR (c/gimple-parser.cc:840). Preserved signed/unsigned and view-conversion chains reached the later conversion checks but not this edge. Also tried GIMPLE unary plus with propagation disabled; build_unary_op created NON_LVALUE_EXPR and the frontend rejected it as an invalid unary operand before vectorization. No CLI input retaining CONVERT_EXPR was found.


Loop transformation session: 29 passing CLI cases take 11/43 requested arms. The remaining 32 arms are recorded below; "unable" identifies unsuccessful attempts rather than an impossibility claim.

gcc/tree-vect-loop.cc:11065#0 — vec_info::set_vinfo_for_stmt gives each original analyzed PHI a positive UID. The epilogue is a copy preserving those UIDs. This is the assertion-failure arm for violating that registration/copy invariant.

gcc/tree-vect-loop.cc:11079#0 — vec_info::set_vinfo_for_stmt gives every analyzed non-debug statement a positive UID, and epilogue copying preserves it. Debug statements are skipped before this assertion; the requested arm requires a broken registration/copy invariant.

gcc/tree-vect-loop.cc:11086#3 — related_stmt links are created between distinct original and newly allocated pattern stmt_vec_infos by vect_set_pattern_stmt/vect_init_pattern_stmt (and add_pattern_stmt). They never link a stmt_vec_info to itself, so the related_vinfo == stmt_vinfo arm cannot hold.

gcc/tree-vect-loop.cc:11095#1 — For an original statement with a related pattern root, vect_set_pattern_stmt/vect_init_pattern_stmt establish reciprocal links. Following the pattern root link here returns the original stmt_vinfo, so related_vinfo cannot be NULL at this subtest.

gcc/tree-vect-loop.cc:11095#2 — The reciprocal original/pattern-root links established by vect_set_pattern_stmt/vect_init_pattern_stmt return stmt_vinfo here. This assertion-failure arm requires a nonnull different stmt_vec_info and violates that invariant.

gcc/tree-vect-loop.cc:11106#0 — Original data-reference statements were registered with positive UIDs by vec_info::set_vinfo_for_stmt, and their epilogue copies preserve the UID. The requested arm is the assertion failure for violating that invariant.

gcc/tree-vect-loop.cc:11145#0 — unable: Tried conditional stores, multiple store/break blocks, local-array clobbers, and explicit GIMPLE loops. No degenerate virtual PHI survived in a single-predecessor block recorded for early-exit motion; the parser also explicitly reconstructs virtual SSA rather than accepting virtual operands.

gcc/tree-vect-loop.cc:11152#0 — unable: Tried conditional-store diamonds, multiple early exits, local-array clobbers, and explicit GIMPLE loops. No recorded degenerate virtual PHI reached the body at 11145, so neither immediate-use iterator was entered. GIMPLE input cannot explicitly specify virtual operands.

gcc/tree-vect-loop.cc:11152#1 — unable: Tried conditional-store diamonds, multiple early exits, local-array clobbers, and explicit GIMPLE loops. No recorded degenerate virtual PHI reached the body at 11145, so neither immediate-use iterator was entered. GIMPLE input cannot explicitly specify virtual operands.

gcc/tree-vect-loop.cc:11154#0 — unable: Tried conditional-store diamonds, multiple early exits, local-array clobbers, and explicit GIMPLE loops. No recorded degenerate virtual PHI reached the body at 11145, so neither immediate-use iterator was entered. GIMPLE input cannot explicitly specify virtual operands.

gcc/tree-vect-loop.cc:11154#1 — unable: Tried conditional-store diamonds, multiple early exits, local-array clobbers, and explicit GIMPLE loops. No recorded degenerate virtual PHI reached the body at 11145, so neither immediate-use iterator was entered. GIMPLE input cannot explicitly specify virtual operands.

gcc/tree-vect-loop.cc:11166#0 — unable: Tried early stores, conditional stores, local-array clobbers, alias versioning and explicit GIMPLE with cleanup passes disabled. Each recorded store reaching motion still had its registered stmt_vec_info; none was elided during peeling/versioning.

gcc/tree-vect-loop.cc:11191#1 — unable: Tried early stores with shared exits, distinct immediate-return exits, multiple breaks and fully masked alignment peeling. Every visited nondominated exit destination had a virtual PHI; no accepted store-motion input reached a destination without one.

gcc/tree-vect-loop.cc:11203#1 — The sole call in vect_transform_loop is guarded by if (LOOP_VINFO_EARLY_BREAKS(loop_vinfo)) at 11458. The callee therefore cannot short-circuit because that flag is false.

gcc/tree-vect-loop.cc:11229#1 — vect_compute_type_for_early_break_scalar_iv chooses sizetype, unsigned_type_for(cand_type), or build_nonstandard_integer_type. These are integer types, so the POINTER_TYPE alternative of POINTER_TYPE_P cannot hold.

gcc/tree-vect-loop.cc:11229#2 — vect_compute_type_for_early_break_scalar_iv chooses only integer types (sizetype, unsigned_type_for, or build_nonstandard_integer_type). The REFERENCE_TYPE alternative of POINTER_TYPE_P cannot hold.

gcc/tree-vect-loop.cc:11267#1 — This loop breaks on the first non-main exit. Counted early-break loops have such an exit; uncounted loops cannot use partial vectors and thus cannot set the masked-peeling niters_skip needed to enter this block. Normal completion of the exit scan is excluded.

gcc/tree-vect-loop.cc:11268#1 — unable: Tried counted-before-break, counted-after-break, two and three exits, header-count loops, immediate returns, partial-vector alignment, and disabled header copying. In accepted masked-peeling loops the first enumerated edge was always an alternate exit, so the scan broke before encountering the main exit.

gcc/tree-vect-loop.cc:11274#0 — A counted early-break loop has a non-main exit, and the scan assigns exit_bb before breaking. The requested arm is the assertion failure for a missing alternate exit; uncounted single-exit loops cannot enter masked alignment peeling.

gcc/tree-vect-loop.cc:11287#0 — unable: Tried inverted count exits, count tests in the header, and -fno-tree-ch/-fno-tree-loop-ivcanon. Accepted loops had an empty latch with a preceding exit condition, so standard_iv_increment_position selected insert_after=false. Forms retaining latch work were rejected as "latch block not empty".

gcc/tree-vect-loop.cc:11352#3 — The speculative-read versioning operand uses max_spec_read_amount, initialized to zero and set in get_load_store_type only under !vf.is_constant(). This x86 build has NUM_POLY_INT_COEFFS=1, so that operand cannot hold.

gcc/tree-vect-loop.cc:11425#1 — unable: Tried exact vector multiples, runtime bounds rounded to multiples, counts above LONG_MAX, and full unsigned wraparound counts. Large constants bypass the signed-fit subtest; full wraparound counts are rejected by vect_analyze_loop_form with "number of iterations = 0". No nonpositive signed-fit count reached this subtest.

gcc/tree-vect-loop.cc:11427#3 — NUM_POLY_INT_COEFFS=1 in the generated x86 insn-modes.h makes vf constant. constant_lower_bound(vf) equals vf, so known_eq(lowest_vf, vf) cannot be false.

gcc/tree-vect-loop.cc:11448#0 — vect_analyze_loop_form rejects EDGE_COUNT(loop->header->preds) != 2 at lines 1575-1578 before transformation. The requested assertion-failure arm requires violating that accepted loop-form invariant.

gcc/tree-vect-loop.cc:11484#1 — vect_analyze_loop_2 requires vect_make_slp_decision to succeed. That function returns decided_to_slp > 0, requiring at least one SLP instance; the accepted instances remain until vect_transform_loop frees them after this check.

gcc/tree-vect-loop.cc:11540#1 — unable: Tried natural inbranch SIMD calls and explicit GIMPLE MASK_CALLs with ignored, unused and live results. Every MASK_CALL surviving SLP scheduling still had its original registered stmt_vec_info; generated vector calls were external clone calls rather than unregistered MASK_CALLs.

gcc/tree-vect-loop.cc:11541#1 — vect_schedule_slp calls vect_remove_slp_scalar_calls on the accepted SLP roots. It replaces covered scalar calls with zero assignments or NOPs before this sweep, so relevant MASK_CALLs selected for vectorization no longer reach this test as calls.

gcc/tree-vect-loop.cc:11542#3 — vect_stmt_relevant_p sets a live call to vect_used_only_live. Its is_simple_and_all_uses_invariant exception only accepts gassign, never gcall. Thus a live MASK_CALL fails the preceding !STMT_VINFO_RELEVANT_P test and cannot take this live-true arm.

gcc/tree-vect-loop.cc:11615#1 — On this x86 build NUM_POLY_INT_COEFFS=1. Both main_iters and the positive vector factor are constants, so can_div_trunc_p succeeds and can_div_away_from_zero_p returns true; its false arm requires nonconstant polynomial division.

gcc/tree-vect-loop.cc:11660#0 — The generated x86 insn-modes.h defines NUM_POLY_INT_COEFFS=1. All poly_uint64 vector factors are constant, so !vf.is_constant() is always false.

gcc/tree-vect-loop.cc:11663#0 — The enclosing !vf.is_constant() test at 11660 is false for every vector mode of this x86 build (NUM_POLY_INT_COEFFS=1).

gcc/tree-vect-loop.cc:11663#1 — The enclosing !vf.is_constant() test at 11660 is false for every vector mode of this x86 build (NUM_POLY_INT_COEFFS=1).



Memory-reference construction CLI session (`test_r0_temp.py`): 32 passing cases take 5/46 requested branches. Coverage was collected with the matching system gcov-11 reader (TESTGEN_GCOV=/usr/bin/gcov-11); the workspace gcov binary has a different version. The remaining targets are recorded individually below.

gcc/tree-vect-data-refs.cc:5778#0 — All load/store transformation callers supply a nonnull dr_increment (vect_get_data_ptr_step or vect_get_strided_load_store_ops). The only omitted iv_step is vect_setup_realignment at 6404, guarded by dr_explicit_realign_optimized. vect_supportable_dr_alignment requires vec_realign_load_optab for that scheme; the x86 backend has no vec_realign_load pattern. Thus the first iv_step test always short-circuits before these arms on this build.

gcc/tree-vect-data-refs.cc:5778#2 — All load/store transformation callers supply a nonnull dr_increment (vect_get_data_ptr_step or vect_get_strided_load_store_ops). The only omitted iv_step is vect_setup_realignment at 6404, guarded by dr_explicit_realign_optimized. vect_supportable_dr_alignment requires vec_realign_load_optab for that scheme; the x86 backend has no vec_realign_load pattern. Thus the first iv_step test always short-circuits before these arms on this build.

gcc/tree-vect-data-refs.cc:5778#3 — All load/store transformation callers supply a nonnull dr_increment (vect_get_data_ptr_step or vect_get_strided_load_store_ops). The only omitted iv_step is vect_setup_realignment at 6404, guarded by dr_explicit_realign_optimized. vect_supportable_dr_alignment requires vec_realign_load_optab for that scheme; the x86 backend has no vec_realign_load pattern. Thus the first iv_step test always short-circuits before these arms on this build.

gcc/tree-vect-data-refs.cc:5778#4 — All load/store transformation callers supply a nonnull dr_increment (vect_get_data_ptr_step or vect_get_strided_load_store_ops). The only omitted iv_step is vect_setup_realignment at 6404, guarded by dr_explicit_realign_optimized. vect_supportable_dr_alignment requires vec_realign_load_optab for that scheme; the x86 backend has no vec_realign_load pattern. Thus the first iv_step test always short-circuits before these arms on this build.

gcc/tree-vect-data-refs.cc:5778#5 — All load/store transformation callers supply a nonnull dr_increment (vect_get_data_ptr_step or vect_get_strided_load_store_ops). The only omitted iv_step is vect_setup_realignment at 6404, guarded by dr_explicit_realign_optimized. vect_supportable_dr_alignment requires vec_realign_load_optab for that scheme; the x86 backend has no vec_realign_load pattern. Thus the first iv_step test always short-circuits before these arms on this build.

gcc/tree-vect-data-refs.cc:5791#0 — Assertion failure: vec_info instances entering memory transformation are loop_vec_info or bb_vec_info. The loop case was excluded at 5782, leaving a valid bb_vec_info.

gcc/tree-vect-data-refs.cc:5793#0 — All ordinary vectorizable_load/vectorizable_store calls pass NULL for ptr_incr. Its sole nonnull caller is vect_setup_realignment under dr_explicit_realign_optimized; BB alignment analysis selects dr_explicit_realign instead (6793-6798), and x86 lacks the required vec_realign_load optab in either case.

gcc/tree-vect-data-refs.cc:5810#0 — unable: Tried vector parameters, escaped stack vectors, global vectors, loops over vector lanes, and -fgimple BIT_FIELD_REF loads from vector parameters and vector memory, with SRA/peeling disabled. C subscripting produced VIEW_CONVERT_EXPR<int[8]> bases, and preserved BIT_FIELD_REF references remained scalar-typed DR_BASE_OBJECTs in dr_analyze_indices. The diagnostic continued to report array/pointer/record references; no VECTOR_TYPE base reached this test.

gcc/tree-vect-data-refs.cc:5894#0 — Assertion failure: pe is loop_preheader_edge(loop), whose source is a preheader with a single successor. gsi_insert_seq_on_edge_immediate inserts there without splitting the edge, so it returns no new block.

gcc/tree-vect-data-refs.cc:5908#5 — Requires only_init=true in a loop with at_loop different from the vectorized loop. Ordinary callers set only_init only for SIMD lane accesses and pass that loop as at_loop; vect_analyze_data_refs rejects nested SIMD lane accesses at 5300-5305. The alternative caller permitting an inner at_loop is optimized explicit realignment, unsupported by the x86 vec_realign_load optab.

gcc/tree-vect-data-refs.cc:5915#0 — Assertion failure for a zero-step reference requiring a loop pointer recurrence. get_load_store_type handles invariant accesses separately (VMAT_INVARIANT), and SIMD lane accesses use only_init and return at 5908. The updating path is reserved for evolving memory references.

gcc/tree-vect-data-refs.cc:5917#0 — The transformation callers explicitly provide dr_increment. Only vect_setup_realignment omits iv_step, and its optimized explicit-realignment scheme requires vec_realign_load_optab, absent from this x86 backend.

gcc/tree-vect-data-refs.cc:5922#0 — The enclosing iv_step==NULL_TREE arm at 5917 is unavailable: all normal memory transformations provide an increment, and the only default-increment caller is optimized explicit realignment, requiring vec_realign_load_optab absent from this x86 backend. Descending memory tests therefore negate the increment in vect_get_data_ptr_bump, not here.

gcc/tree-vect-data-refs.cc:5922#1 — The enclosing iv_step==NULL_TREE arm at 5917 is unavailable: all normal memory transformations provide an increment, and the only default-increment caller is optimized explicit realignment, requiring vec_realign_load_optab absent from this x86 backend. Descending memory tests therefore negate the increment in vect_get_data_ptr_bump, not here.

gcc/tree-vect-data-refs.cc:5932#1 — Requires !loop_vinfo after entering the updating path. For BB vectorization, only_init is forced true at 5792 and the !loop_vinfo arm at 5908 returns the initial pointer, so BB vectorization never reaches create_iv here.

gcc/tree-vect-data-refs.cc:5932#3 — LOOP_VINFO_IV_INCREMENT_INVARIANT_P is !LOOP_VINFO_USING_SELECT_VL_P. Selection of a variable increment is cleared unless direct_internal_fn_supported_p(IFN_SELECT_VL,...) succeeds (tree-vect-loop.cc:2493-2501); x86 has no select_vl instruction/optab pattern.

gcc/tree-vect-data-refs.cc:5938#0 — All normal memory-transformation callers pass ptr_incr=NULL. Only vect_setup_realignment supplies &inc, under dr_explicit_realign_optimized; x86 has no vec_realign_load optab needed to select that scheme.

gcc/tree-vect-data-refs.cc:5944#2 — Requires nested_in_vect_loop and only_init. SIMD lane accesses set only_init, but vect_analyze_data_refs rejects them when nested in the vectorized loop. The other only_init caller is optimized explicit realignment, unavailable without the x86 vec_realign_load optab.

gcc/tree-vect-data-refs.cc:5951#0 — Assertion failure excluded by the immediately preceding return: execution reaches this assertion only after !nested_in_vect_loop || only_init evaluated false, which proves nested_in_vect_loop.

gcc/tree-vect-data-refs.cc:5952#1 — The return at 5944 excludes only_init=true before this repeated test. Reaching the false arm would contradict that unchanged local variable.

gcc/tree-vect-data-refs.cc:5964#0 — All load/store transformation callers pass ptr_incr=NULL. The sole nonnull caller, vect_setup_realignment, sets only_init=true and therefore always returns at 5944 before this inner-loop update, even on a backend supporting explicit realignment.

gcc/tree-vect-data-refs.cc:5689#0 — Assertion failure: dest is freshly created at 5661. SSA_NAME_VAR(addr_base)==dest admits only an SSA name newly made by force_gimple_operand; make_ssa_name_fn initializes pointer info to NULL. Existing SSA pointer bases take the false comparison instead.

gcc/tree-vect-data-refs.cc:5558#1 — All names passed to this helper are fresh: the address helper checks a newly created dest SSA name, and create_iv allocates both recurrence names with make_ssa_name. make_ssa_name_fn initializes SSA_NAME_PTR_INFO to NULL, and no intervening operation adds pointer info to those names. If DR_PTR_INFO exists the preceding if handles it; otherwise this test is true.

gcc/tree-vect-data-refs.cc:5519#2 — This is the vect_pointer_var switch case. Every call to vect_get_new_ssa_name in the source supplies vect_simple_var or vect_scalar_var; pointer construction uses vect_get_new_vect_var instead. The CLI cannot choose the internal enum argument.

gcc/tree-vect-data-refs.cc:5519#3 — Default gcc_unreachable arm: all callers use the declared vect_simple_var or vect_scalar_var enum constants. No source-language input supplies an arbitrary vect_var_kind.

gcc/tree-vect-data-refs.cc:6000#1 — After excluding SSA_NAME, every pointer producer supplies an is_gimple_min_invariant value: vect_create_addr_base_for_vector_ref uses force_gimple_operand(...,true,...), and SIMD lane shortcuts and the invariant bump path return ADDR_EXPR values. There is no non-SSA, non-invariant pointer producer for this interface.

gcc/tree-vect-data-refs.cc:5481#4 — Default gcc_unreachable arm: all callers supply one of vect_simple_var, vect_scalar_var, vect_mask_var or vect_pointer_var. The enum argument is internal and cannot be specified by C or GIMPLE input.

gcc/tree-vect-data-refs.cc:6066#1 — This arm requires a nonnull vectype that fails the VECTOR_TYPE subtest in VECTOR_BOOLEAN_TYPE_P. All callers supply a vector type constructed by vectorizer type selection or NULL for a scalar destination; NULL bypasses the macro. Word-mode vectors still have tree code VECTOR_TYPE.

gcc/tree-vect-data-refs.cc:6071#0 — Assertion failure: scalar_dest comes from a registered scalar SSA definition (assignment/call lhs or PHI result). Vectorizable operations reject a non-SSA destination before transformation; reductions likewise pass their original SSA accumulator.

gcc/tree-vect-data-refs.cc:6092#1 — The false VECTOR_TYPE alternative inside TYPE_MODE requires a nonvector vectype. The sole caller, the single-lane-SLP retry in vect_analyze_loop_2, passes SLP_TREE_VECTYPE of an analyzed SLP instance, which is always a VECTOR_TYPE even when implemented using scalar word mode.

gcc/tree-vect-data-refs.cc:6106#1 — Requires MODE_VECTOR_BOOL. The generated x86 _build/gcc/insn-modes.h defines NUM_MODE_VECTOR_BOOL=0 and both class bounds as VOIDmode; this target has no machine mode in that class. AVX-512 predicates use scalar integer modes rather than MODE_VECTOR_BOOL.

gcc/tree-vect-data-refs.cc:6106#7 — Requires MODE_VECTOR_FRACT. The generated x86 _build/gcc/insn-modes.h defines NUM_MODE_VECTOR_FRACT=0 and both class bounds as VOIDmode; this target has no machine mode in that class. AVX-512 predicates use scalar integer modes rather than MODE_VECTOR_BOOL.

gcc/tree-vect-data-refs.cc:6106#9 — Requires MODE_VECTOR_UFRACT. The generated x86 _build/gcc/insn-modes.h defines NUM_MODE_VECTOR_UFRACT=0 and both class bounds as VOIDmode; this target has no machine mode in that class. AVX-512 predicates use scalar integer modes rather than MODE_VECTOR_BOOL.

gcc/tree-vect-data-refs.cc:6106#11 — Requires MODE_VECTOR_ACCUM. The generated x86 _build/gcc/insn-modes.h defines NUM_MODE_VECTOR_ACCUM=0 and both class bounds as VOIDmode; this target has no machine mode in that class. AVX-512 predicates use scalar integer modes rather than MODE_VECTOR_BOOL.

gcc/tree-vect-data-refs.cc:6106#12 — Requires MODE_VECTOR_UACCUM. The generated x86 _build/gcc/insn-modes.h defines NUM_MODE_VECTOR_UACCUM=0 and both class bounds as VOIDmode; this target has no machine mode in that class. AVX-512 predicates use scalar integer modes rather than MODE_VECTOR_BOOL.

gcc/tree-vect-data-refs.cc:6115#0 — GET_MODE_NUNITS cannot be nonconstant: _build/gcc/insn-modes.h defines NUM_POLY_INT_COEFFS=1, so every poly_uint64 mode lane count is constant on this x86 build.

gcc/tree-vect-data-refs.cc:6117#0 — The enclosing !GET_MODE_NUNITS(mode).is_constant(&nelt) arm at 6115 cannot hold with NUM_POLY_INT_COEFFS=1 in the generated x86 insn-modes.h. Both dump settings are consequently unreachable here.

gcc/tree-vect-data-refs.cc:6117#1 — The enclosing !GET_MODE_NUNITS(mode).is_constant(&nelt) arm at 6115 cannot hold with NUM_POLY_INT_COEFFS=1 in the generated x86 insn-modes.h. Both dump settings are consequently unreachable here.

gcc/tree-vect-data-refs.cc:6173#0 — Assertion failure excluded by the earlier count validation: count values other than 3 or powers of two return at 6096-6102. The count==3 case takes the separate arm at 6109, leaving only powers of two at this assertion.

gcc/tree-vect-data-refs.cc:6177#0 — All generated x86 vector integer/float modes have power-of-two lane counts greater than one. The sole caller also explicitly skips TYPE_VECTOR_SUBPARTS==1 at tree-vect-loop.cc:2662. Scalar word modes fail VECTOR_MODE_P before this test, so no odd lane count reaches it.

gcc/tree-vect-data-refs.cc:6192#1 — unable: Tried grouped stores of 2/3/4/8 elements for byte, short, int, long long, float and double, using Pentium3 SSE1, Athlon 3DNow/MMX, SSE2, AVX without AVX2, AVX2 and AVX-512/Sapphire Rapids, plus cheap/very-cheap/dynamic retry costs and scalar word modes. Unsupported permutations failed the low-half check at 6187; every mode that passed that check also supported the high-half permutation at 6192.



Loop-analysis and reduction-helper CLI session (`test_r0_temp.py`): remaining requested branches.

gcc/tree-vect-loop.cc:2936#1 — The vectorizer visits real loops, never the artificial root. Every visited loop has a nonnull loop_outer; a source program cannot request analysis of the root loop.

gcc/tree-vect-loop.cc:2936#3 — loop->aux is assigned only the result of vect_analyze_loop (tree-vectorizer.cc:1101). A failed analysis stores NULL; a successful result has VECTORIZABLE_P set at tree-vect-loop.cc:2628. Thus an existing outer-loop vinfo cannot have this flag false.

gcc/tree-vect-loop.cc:3032#1 — This is the null-pointer delete arm. The enclosing first_loop_vinfo && vect_joust_loop_vinfos condition proves first_loop_vinfo nonnull before the delete.

gcc/tree-vect-loop.cc:3039#1 — This is the null-pointer delete arm. The enclosing if (loop_vinfo) at 3010 establishes a nonnull analysis result; it is not cleared before the delete.

gcc/tree-vect-loop.cc:3049#2 — When autodetection leaves vector_mode VOID, no vector type has been recorded in used_vector_modes. vect_chooses_same_modes_p then returns true for every alternative, so vect_analyze_loop_1 skips all remaining modes. mode_i == vector_modes.length() short-circuits before this VOID-mode-true operand. Verified with unsupported long-double and __int128 loads.

gcc/tree-vect-loop.cc:3106#1 — The generated x86 _build/gcc/insn-opinit.cc:3550 implements partial_vectors_supported_p as return false. Therefore its negation cannot take the false arm, regardless of AVX-512 flags.

gcc/tree-vect-loop.cc:3144#0 — unable: Tried SSE2, AVX2, AVX-512, scalar word modes, 32-bit SSE1/SSE2 and _Float16 copies with cost comparison on/off and partial-vector usage 0/1/2. The same-mode skip was exercised, but always with another mode remaining; V2HF autodetection reached larger-mode epilogue failures and did not skip the final V4QI entry here.

gcc/tree-vect-loop.cc:3160#0 — unable: Tried nested loops, mixed types, unsupported modes, dynamic cost comparisons, SIMD lengths, reductions and user/target unroll retries on SSE2/AVX2/AVX-512. Epilogue failures were nonfatal; scalar/data-reference checks that set fatal had already succeeded for the main loop. No input produced a fatal epilogue reanalysis.

gcc/tree-vect-loop.cc:3170#0 — Assertion failure: if (!vect_epilogues) returns at 3079 before epilogue analysis. vect_epilogues is not modified afterwards, so it is necessarily true here.

gcc/tree-vect-loop.cc:3171#1 — The null-pointer delete arm contradicts orig_loop_vinfo->epilogue_vinfo in the enclosing condition at 3166; that pointer is not changed before the delete.

gcc/tree-vect-loop.cc:3178#1 — The null-pointer delete arm contradicts the enclosing if (loop_vinfo) at 3163. loop_vinfo is cleared only after the delete.

gcc/tree-vect-loop.cc:3226#1 — Epilogue analysis cannot add alignment versioning: vect_analyze_loop_2 skips vect_enhance_data_refs_alignment for epilogues at 2356-2362. The epilogue vinfo starts with an empty may_misalign_stmts list.

gcc/tree-vect-loop.cc:3226#3 — Speculative-read versioning is for early-break loops with variable VF. Epilogue selection excludes EARLY_BREAKS at 3072, and this x86 build has NUM_POLY_INT_COEFFS=1, so its max_spec_read_amount remains zero.

gcc/tree-vect-loop.cc:3226#5 — Epilogues skip vect_analyze_data_ref_dependence at tree-vect-data-refs.cc:827. The main loop already supplies alias versioning; the fresh epilogue has no may_alias_ddrs to populate comp_alias_ddrs.

gcc/tree-vect-loop.cc:3226#7 — Epilogues skip dependency-driven alias versioning (tree-vect-data-refs.cc:827). Their may_alias_ddrs list is empty, so vect_prune_runtime_alias_test_list returns at 4120 before constructing check_unequal_addrs.

gcc/tree-vect-loop.cc:3226#9 — Epilogues skip vect_analyze_data_ref_dependence, which is the source of check_nonzero and alias lower-bound requirements. Their fresh check_nonzero and may_alias_ddrs lists stay empty, leaving lower_bounds empty.

gcc/tree-vect-loop.cc:3226#11 — vect_create_loop_vinfo records niter assumptions only under !orig_loop_info (1688-1689). Every epilogue is created with a nonnull orig_loop_info, so its num_iters_assumptions remains NULL.

gcc/tree-vect-loop.cc:3226#12 — SIMD-if versioning requires loop->simduid and a matching GOMP_SIMD_LANE call (_loop_vec_info constructor, 818-828). Epilogue selection requires !loop->simduid at 3073; the epilogue simd_if_cond stays NULL.

gcc/tree-vect-loop.cc:3226#14 — Assertion-failure arm: a successfully analyzed epilogue inherits the main-loop guards and introduces no independent versioning. Alignment enhancement is skipped, alias dependence analysis is skipped, niter assumptions are not recorded, and SIMDUID/early-break loops are excluded from epilogue selection.

gcc/tree-vect-loop.cc:3226#15 — Requires evaluating the second clause of the assertion, hence an independently versioned epilogue. Alignment enhancement and alias dependence analysis are skipped for epilogues, niter assumptions are only recorded for main loops, and SIMDUID/early-break loops are excluded before epilogue analysis.

gcc/tree-vect-loop.cc:3229#1 — Generated x86 insn-modes.h defines NUM_POLY_INT_COEFFS=1. Both poly_uint64 thresholds are constants, so ordered_p(lowest_th, th) always returns true.

gcc/tree-vect-loop.cc:2870#1 — Null-pointer delete arm: loop_vinfo was returned by vect_create_loop_vinfo, which allocates a new _loop_vec_info. Successful unroll analysis cannot make this pointer null.

gcc/tree-vect-loop.cc:2874#1 — Null-pointer delete arm: unroll_vinfo is allocated by vect_create_loop_vinfo immediately before the retry and is never assigned another value. Failed analysis changes the result flag, not this pointer. User-requested and dependence-limited unroll failures do not make it null.

gcc/tree-vect-loop.cc:2914#1 — Null-pointer delete arm: loop_vinfo is freshly allocated by vect_create_loop_vinfo, or replaced by a freshly allocated successful unroll_vinfo. Analysis failure never clears the local pointer.

gcc/tree-vect-loop.cc:2758#0 — Assertion failure: both candidates compared by vect_joust_loop_vinfos were created for the same loop argument in this vect_analyze_loop invocation. Neither candidate changes its stored loop pointer.

gcc/tree-vect-loop.cc:3254#2 — MINUS_EXPR is canonicalized to PLUS_EXPR by check_reduction_path at 3565-3567 before VECT_REDUC_INFO_CODE is recorded. Conditional subtraction is likewise canonicalized to conditional addition, then to PLUS_EXPR before this helper is called.

gcc/tree-vect-loop.cc:3335#3 — Only mask vectors reach this helper. possible_vector_mask_operation_p (tree-vect-patterns.cc:7315) admits bitwise AND/IOR/XOR as binary mask-producing reduction operations; MIN/MAX/PLUS/MULT are assigned nonmask vectors. Those mask reductions map to the three explicit sbool cases; attempted GIMPLE Boolean MIN/MAX/PLUS reductions were rejected with incompatible/nonmask PHI handling.

gcc/tree-vect-loop.cc:3393#1 — The function-code caller in vectorizable_reduction must first pass reduction_fn_for_scalar_code; its only accepted function codes are FMIN/FMAX, which this switch handles. Other calls pass tree codes (if-conversion and vect_expand_fold_left) or already accepted reduction codes. Grouped copysign/atan2/hypot/pow/fmod/fdim stop at no reduc code for scalar code before neutral-op lookup.

gcc/tree-vect-loop.cc:3449#0 — Requires FIXED_POINT_TYPE. This x86 C frontend rejects _Accum/_Fract, including _Sat forms, with fixed-point types not supported for this target. Pointer and complex types reach the helper but fail this first type check.

gcc/tree-vect-loop.cc:3449#2 — Requires a FIXED_POINT_TYPE with TYPE_SATURATING set. The x86 frontend rejects fixed-point declarations, and get_related_vectype_for_scalar_type also accepts only integral, pointer and scalar floating types.

gcc/tree-vect-loop.cc:3449#3 — Requires a FIXED_POINT_TYPE with TYPE_SATURATING clear. The x86 frontend rejects nonsaturating fixed-point declarations before vectorization; pointer/complex types short-circuit at the preceding FIXED_POINT_TYPE test.

gcc/tree-vect-loop.cc:2093#1 — Requires masked_p == 0. x86 vector_costs initializes m_masked_epilogue to -1 and only ever assigns 1 (i386.cc:27529); vect_analyze_loop otherwise supplies/reset masked_p to -1. The CLI partial-vector parameter does not set this internal argument to zero.

gcc/tree-vect-loop.cc:2098#0 — unable: Tried bounded global-array early exits with positive/negative strides, grouped loads, live/nonlive indices, gaps, gather enabled, layout candidate limits, and partial-vector usage 0/1/2 on AVX-512. Accepted cases left MUST_USE_PARTIAL_VECTORS false. Strided speculative loads failed permutation/alignment checks or used contiguous lowering before a required-partial-vector decision could survive to this check; no required-partial case reached it.

gcc/tree-vect-loop.cc:2124#0 — unable: Tried bounded global-array early exits with positive/negative strides, grouped loads, live/nonlive indices, gaps, gather enabled, layout candidate limits, and partial-vector usage 0/1/2 on AVX-512. Accepted cases left MUST_USE_PARTIAL_VECTORS false. Strided speculative loads failed permutation/alignment checks or used contiguous lowering before a required-partial-vector decision could survive to this check; no required-partial case reached it.

gcc/tree-vect-loop.cc:2125#0 — unable: Tried bounded global-array early exits with positive/negative strides, grouped loads, live/nonlive indices, gaps, gather enabled, layout candidate limits, and partial-vector usage 0/1/2 on AVX-512. Accepted cases left MUST_USE_PARTIAL_VECTORS false. Strided speculative loads failed permutation/alignment checks or used contiguous lowering before a required-partial-vector decision could survive to this check; no required-partial case reached it.

gcc/tree-vect-loop.cc:2125#1 — unable: Tried bounded global-array early exits with positive/negative strides, grouped loads, live/nonlive indices, gaps, gather enabled, layout candidate limits, and partial-vector usage 0/1/2 on AVX-512. Accepted cases left MUST_USE_PARTIAL_VECTORS false. Strided speculative loads failed permutation/alignment checks or used contiguous lowering before a required-partial-vector decision could survive to this check; no required-partial case reached it.



Loop-mask/live-out/profile target session: 9 passing CLI tests; 2/49 requested edges taken (10997#3 and 11004#1). The remaining edges are recorded below. Backend restrictions refer to this x86 cc1 build. Entries marked unable describe unsuccessful attempts, not proofs of impossibility.

gcc/tree-vect-loop.cc:10626#0 — vect_verify_full_masking assigns vect_partial_vectors_while_ult only after can_produce_all_loop_masks_p accepts IFN_WHILE_ULT (902-915, 1059-1106). The x86 backend has no while_ult optab; all accepted masked loops use vect_partial_vectors_avx512. This arm is inside the unavailable while_ult path.

gcc/tree-vect-loop.cc:10634#0 — vect_verify_full_masking assigns vect_partial_vectors_while_ult only after can_produce_all_loop_masks_p accepts IFN_WHILE_ULT (902-915, 1059-1106). The x86 backend has no while_ult optab; all accepted masked loops use vect_partial_vectors_avx512. This arm is inside the unavailable while_ult path.

gcc/tree-vect-loop.cc:10634#1 — vect_verify_full_masking assigns vect_partial_vectors_while_ult only after can_produce_all_loop_masks_p accepts IFN_WHILE_ULT (902-915, 1059-1106). The x86 backend has no while_ult optab; all accepted masked loops use vect_partial_vectors_avx512. This arm is inside the unavailable while_ult path.

gcc/tree-vect-loop.cc:10637#0 — vect_verify_full_masking assigns vect_partial_vectors_while_ult only after can_produce_all_loop_masks_p accepts IFN_WHILE_ULT (902-915, 1059-1106). The x86 backend has no while_ult optab; all accepted masked loops use vect_partial_vectors_avx512. This arm is inside the unavailable while_ult path.

gcc/tree-vect-loop.cc:10637#1 — vect_verify_full_masking assigns vect_partial_vectors_while_ult only after can_produce_all_loop_masks_p accepts IFN_WHILE_ULT (902-915, 1059-1106). The x86 backend has no while_ult optab; all accepted masked loops use vect_partial_vectors_avx512. This arm is inside the unavailable while_ult path.

gcc/tree-vect-loop.cc:10648#0 — vect_verify_full_masking assigns vect_partial_vectors_while_ult only after can_produce_all_loop_masks_p accepts IFN_WHILE_ULT (902-915, 1059-1106). The x86 backend has no while_ult optab; all accepted masked loops use vect_partial_vectors_avx512. This arm is inside the unavailable while_ult path.

gcc/tree-vect-loop.cc:10648#1 — vect_verify_full_masking assigns vect_partial_vectors_while_ult only after can_produce_all_loop_masks_p accepts IFN_WHILE_ULT (902-915, 1059-1106). The x86 backend has no while_ult optab; all accepted masked loops use vect_partial_vectors_avx512. This arm is inside the unavailable while_ult path.

gcc/tree-vect-loop.cc:10656#0 — vect_verify_full_masking assigns vect_partial_vectors_while_ult only after can_produce_all_loop_masks_p accepts IFN_WHILE_ULT (902-915, 1059-1106). The x86 backend has no while_ult optab; all accepted masked loops use vect_partial_vectors_avx512. This arm is inside the unavailable while_ult path.

gcc/tree-vect-loop.cc:10656#1 — vect_verify_full_masking assigns vect_partial_vectors_while_ult only after can_produce_all_loop_masks_p accepts IFN_WHILE_ULT (902-915, 1059-1106). The x86 backend has no while_ult optab; all accepted masked loops use vect_partial_vectors_avx512. This arm is inside the unavailable while_ult path.

gcc/tree-vect-loop.cc:10661#0 — vect_verify_full_masking assigns vect_partial_vectors_while_ult only after can_produce_all_loop_masks_p accepts IFN_WHILE_ULT (902-915, 1059-1106). The x86 backend has no while_ult optab; all accepted masked loops use vect_partial_vectors_avx512. This arm is inside the unavailable while_ult path.

gcc/tree-vect-loop.cc:10661#1 — vect_verify_full_masking assigns vect_partial_vectors_while_ult only after can_produce_all_loop_masks_p accepts IFN_WHILE_ULT (902-915, 1059-1106). The x86 backend has no while_ult optab; all accepted masked loops use vect_partial_vectors_avx512. This arm is inside the unavailable while_ult path.

gcc/tree-vect-loop.cc:10666#1 — vect_get_loop_mask is called for loop masks established by full-mask verification. That verification selects while_ult or avx512; length-based loops use vect_get_loop_len. After excluding while_ult at 10626, a valid mask request must have avx512 style; this edge leads to gcc_unreachable at 10731.

gcc/tree-vect-loop.cc:10678#0 — Assertion-failure edge: vect_verify_full_masking_avx512 (1154-1186) groups masks by scalars per iteration and stores rgm->factor from the selected vector type. The total scalar count divided by that selected mask lane count is the stored factor; valid requests preserve that equality.

gcc/tree-vect-loop.cc:10706#0 — Assertion-failure edge: AVX-512 full-mask verification chooses the mask with the fewest vectors for the same scalar group (1177-1186). Supported x86 lane counts are powers of two, so a larger selected mask has an integral multiple of the requested lanes; constant_multiple_p must succeed.

gcc/tree-vect-loop.cc:10707#1 — TYPE_MODE non-vector fallback: rgm->type is assigned truth_type_for(vectype) by vect_verify_full_masking_avx512 at 1179. It is a VECTOR_TYPE even when its machine mode is a scalar integer mask mode.

gcc/tree-vect-loop.cc:10707#2 — Assertion-failure edge: vect_verify_full_masking_avx512 explicitly rejects masks whose GET_MODE_CLASS(TYPE_MODE(mask_type)) is not MODE_INT at 1205-1210, before this transformation can run.

gcc/tree-vect-loop.cc:10709#1 — TYPE_MODE non-vector fallback: mask_type is truth_type_for(vectype) at 10708, which constructs a vector Boolean tree type. Scalar register representation does not make that tree an INTEGER_TYPE.

gcc/tree-vect-loop.cc:10709#2 — Assertion-failure edge: this path requires AVX-512 masks; truth_type_for of every supported x86 AVX-512 vector uses an integer mask machine mode. Non-integer-mode masks fail full-mask verification at 1205-1210.

gcc/tree-vect-loop.cc:10716#1 — TYPE_MODE non-vector fallback: rgm->type remains the VECTOR_TYPE created by truth_type_for in full-mask verification; no input option turns that tree into a scalar type.

gcc/tree-vect-loop.cc:10724#1 — TYPE_MODE non-vector fallback: mask_type was just constructed with truth_type_for(vectype) at 10708, so the vector_type_mode arm must be used.

gcc/tree-vect-loop.cc:10726#1 — The mask is a fresh SSA name created at 10690. The VIEW_CONVERT_EXPR at 10714 converts its Boolean vector tree type to a distinct scalar integer tree type and emits a statement into seq. That statement remains even when the subsequent shift or integer conversion folds, so seq cannot be null.

gcc/tree-vect-loop.cc:10603#0 — Assertion-failure edge: callers pass a positive vector-copy count. vect_get_num_copies (tree-vectorizer.h:2361) divides the positive VF times SLP_TREE_LANES by the supported vector lane count; analysis requires exact, nonzero copies before recording masks.

gcc/tree-vect-loop.cc:10546#0 — The sole call at 11381-11382 is guarded by uncounted_p ? false : loop_niters_no_overflow(loop_vinfo). Uncounted loops never enter this helper, so its assertion-failure edge is excluded.

gcc/tree-vect-loop.cc:10549#3 — LOOP_VINFO_NITERS_KNOWN_P tests tree_fits_shwi_p(num_iters) followed by tree_to_shwi(num_iters)>0. This edge requires a fitting constant that is nonpositive. The iteration count is unsigned and vect_analyze_loop_form rejects constant zero at 1638-1641; overflowing full-range counters are rejected there too.

gcc/tree-vect-loop.cc:10554#0 — Assertion-failure edge: the enclosing LOOP_VINFO_NITERS_KNOWN_P requires tree_fits_shwi_p(cst_niters), which requires an INTEGER_CST.

gcc/tree-vect-loop.cc:10555#0 — Assertion-failure edge: vect_get_loop_niters forms num_iters from num_itersm1+1 at 628-645. If folding makes num_iters constant while num_itersm1 is not, it explicitly reconstructs constant num_itersm1 at 633-642 before loop analysis succeeds.

gcc/tree-vect-loop.cc:10556#1 — Inside the known-positive-constant case, num_itersm1 is num_iters-1 in the same unsigned iteration type (vect_get_loop_niters, 628-645). A positive constant num_iters has not wrapped to zero, so widening these constants preserves num_itersm1 < num_iters. Zero iteration counts are rejected at 1638.

gcc/tree-vect-loop.cc:10563#1 — unable: Tried runtime and full-range unsigned counters, 8/16/32/64-bit wrapping counters, pointer-end loops, and signed/unsigned nonunit steps with parity/overflow assumptions. Also disabled aggressive loop optimizations and finite-loop assumptions. Every loop that reached this helper already had an upper bound; full-range constant-zero loops stopped at vect_analyze_loop_form:1638.

gcc/tree-vect-loop.cc:10958#3 — This edge needs an in-loop continuation with multiple predecessors. vect_analyze_loop_form:1472-1479 rejects internal branching unless one successor leaves the loop, and 1580-1591 requires an empty latch. Thus accepted early-break loops are a linear chain with single-predecessor continuation blocks, ending in that latch; the multi-predecessor header is not the immediate continuation of an exit test.

gcc/tree-vect-loop.cc:11006#1 — unable: Tried explicit zero, uninitialized and very small GIMPLE profiles, precise/adjusted/guessed qualities, short and long trip estimates, rare/common exit probabilities, alias versioning, and Atom alignment peeling. Zero-entry original profiles returned through the flat-profile path at 10977; transformed nonflat loops kept nonzero entry counts. Did not produce a nonflat loop with zero entry_count at 11006.

gcc/tree-vect-loop.cc:11012#0 — unable: Tried explicit zero, uninitialized and very small GIMPLE profiles, precise/adjusted/guessed qualities, short and long trip estimates, rare/common exit probabilities, alias versioning, and Atom alignment peeling. Zero-entry original profiles returned through the flat-profile path at 10977; transformed nonflat loops kept nonzero entry counts. Did not produce a nonflat loop with zero entry_count at 11006. Therefore neither comparison arm below that guard was reached.

gcc/tree-vect-loop.cc:11012#1 — unable: Tried explicit zero, uninitialized and very small GIMPLE profiles, precise/adjusted/guessed qualities, short and long trip estimates, rare/common exit probabilities, alias versioning, and Atom alignment peeling. Zero-entry original profiles returned through the flat-profile path at 10977; transformed nonflat loops kept nonzero entry counts. Did not produce a nonflat loop with zero entry_count at 11006. Therefore neither comparison arm below that guard was reached.

gcc/tree-vect-loop.cc:10096#2 — Assertion-failure edge after the single_pred_p operand. vec_transform_loop:11340-11348 splits a non-single-predecessor main exit unless LOOP_VINFO_EARLY_BREAKS is true, exactly establishing the asserted disjunction before live-out transformation.

gcc/tree-vect-loop.cc:10115#0 — A nonzero-bitstart live-out reaches this condition only after vectorizable_live_operation analysis at 10298-10345. For partial vectors it requires one SLP lane, one copy, and IFN_EXTRACT_LAST or variable-index vec_extract support. x86 has no extract_last optab and its vec_extract expanders require const_int_operand (config/i386/sse.md:14288-14296), so analysis clears CAN_USE_PARTIAL_VECTORS_P. Early-break first-lane live-outs instead take the bitstart==0 path at 10107.

gcc/tree-vect-loop.cc:10115#2 — A nonzero-bitstart live-out reaches this condition only after vectorizable_live_operation analysis at 10298-10345. For partial vectors it requires one SLP lane, one copy, and IFN_EXTRACT_LAST or variable-index vec_extract support. x86 has no extract_last optab and its vec_extract expanders require const_int_operand (config/i386/sse.md:14288-14296), so analysis clears CAN_USE_PARTIAL_VECTORS_P. Early-break first-lane live-outs instead take the bitstart==0 path at 10107.

gcc/tree-vect-loop.cc:10115#3 — A nonzero-bitstart live-out reaches this condition only after vectorizable_live_operation analysis at 10298-10345. For partial vectors it requires one SLP lane, one copy, and IFN_EXTRACT_LAST or variable-index vec_extract support. x86 has no extract_last optab and its vec_extract expanders require const_int_operand (config/i386/sse.md:14288-14296), so analysis clears CAN_USE_PARTIAL_VECTORS_P. Early-break first-lane live-outs instead take the bitstart==0 path at 10107.

gcc/tree-vect-loop.cc:10115#4 — A nonzero-bitstart live-out reaches this condition only after vectorizable_live_operation analysis at 10298-10345. For partial vectors it requires one SLP lane, one copy, and IFN_EXTRACT_LAST or variable-index vec_extract support. x86 has no extract_last optab and its vec_extract expanders require const_int_operand (config/i386/sse.md:14288-14296), so analysis clears CAN_USE_PARTIAL_VECTORS_P. Early-break first-lane live-outs instead take the bitstart==0 path at 10107.

gcc/tree-vect-loop.cc:10125#0 — vect_verify_loop_lens:1266-1274 requires supported length load and store modes; x86 has no len_load/len_store optabs. In addition, partial live-out analysis at 10322-10344 rejects x86 variable-index extraction. The length-based body containing this assertion is not selected.

gcc/tree-vect-loop.cc:10125#1 — vect_verify_loop_lens:1266-1274 requires supported length load and store modes; x86 has no len_load/len_store optabs. In addition, partial live-out analysis at 10322-10344 rejects x86 variable-index extraction. The length-based body containing this assertion is not selected.

gcc/tree-vect-loop.cc:10145#0 — A nonzero-bitstart live-out reaches this condition only after vectorizable_live_operation analysis at 10298-10345. For partial vectors it requires one SLP lane, one copy, and IFN_EXTRACT_LAST or variable-index vec_extract support. x86 has no extract_last optab and its vec_extract expanders require const_int_operand (config/i386/sse.md:14288-14296), so analysis clears CAN_USE_PARTIAL_VECTORS_P. Early-break first-lane live-outs instead take the bitstart==0 path at 10107.

gcc/tree-vect-loop.cc:10145#2 — A nonzero-bitstart live-out reaches this condition only after vectorizable_live_operation analysis at 10298-10345. For partial vectors it requires one SLP lane, one copy, and IFN_EXTRACT_LAST or variable-index vec_extract support. x86 has no extract_last optab and its vec_extract expanders require const_int_operand (config/i386/sse.md:14288-14296), so analysis clears CAN_USE_PARTIAL_VECTORS_P. Early-break first-lane live-outs instead take the bitstart==0 path at 10107.

gcc/tree-vect-loop.cc:10145#3 — A nonzero-bitstart live-out reaches this condition only after vectorizable_live_operation analysis at 10298-10345. For partial vectors it requires one SLP lane, one copy, and IFN_EXTRACT_LAST or variable-index vec_extract support. x86 has no extract_last optab and its vec_extract expanders require const_int_operand (config/i386/sse.md:14288-14296), so analysis clears CAN_USE_PARTIAL_VECTORS_P. Early-break first-lane live-outs instead take the bitstart==0 path at 10107.

gcc/tree-vect-loop.cc:10145#4 — A nonzero-bitstart live-out reaches this condition only after vectorizable_live_operation analysis at 10298-10345. For partial vectors it requires one SLP lane, one copy, and IFN_EXTRACT_LAST or variable-index vec_extract support. x86 has no extract_last optab and its vec_extract expanders require const_int_operand (config/i386/sse.md:14288-14296), so analysis clears CAN_USE_PARTIAL_VECTORS_P. Early-break first-lane live-outs instead take the bitstart==0 path at 10107.

gcc/tree-vect-loop.cc:10153#0 — The fully-masked live-out body requires IFN_EXTRACT_LAST. x86 has no extract_last optab, and its alternative vec_extract patterns accept only constant indices; vectorizable_live_operation:10322-10344 therefore disables partial vectors for this live-out before transformation. The SLP lane invariant is also validated at 10304-10313 and 10362-10365.

gcc/tree-vect-loop.cc:10153#1 — The fully-masked live-out body requires IFN_EXTRACT_LAST. x86 has no extract_last optab, and its alternative vec_extract patterns accept only constant indices; vectorizable_live_operation:10322-10344 therefore disables partial vectors for this live-out before transformation. The SLP lane invariant is also validated at 10304-10313 and 10362-10365.

gcc/tree-vect-loop.cc:10172#1 — VECTOR_BOOLEAN_TYPE_P first tests TREE_CODE(vectype)==VECTOR_TYPE. The vectype passed here is SLP_TREE_VECTYPE and has already been used with TYPE_VECTOR_SUBPARTS and vector_element_bits_tree in the caller. It must remain a VECTOR_TYPE, including integer-mode Boolean mask vectors.

gcc/tree-vect-loop.cc:10180#1 — unable: Tried ordinary and Boolean live-outs, full-width and partial-vector settings, and early exits with live induction values. Every accepted extraction emitted stmts: the zero-bitstart path uses gimple_build, and the nonzero-bitstart path materializes a BIT_FIELD_REF with force_gimple_operand. Did not establish an input whose extraction folds to an existing scalar SSA name or constant, leaving stmts null.


Data-reference dependence target session (test_r0_temp.py): remaining requested edges. Backend restrictions below refer to this x86 cc1 build; entries marked unable are unsuccessful attempts, not impossibility claims.

gcc/tree-vect-data-refs.cc:313#1 — This is the first unvectorizable-reference arm leading to gcc_unreachable at 315. Loop analysis requires vect_analyze_data_refs and vect_analyze_data_ref_accesses to succeed before dependence analysis (tree-vect-loop.cc:2206-2268); unsupported loop references return failure rather than being marked unvectorizable. Mark-and-continue paths are restricted to BB vectorization, which uses a separate dependence helper.
gcc/tree-vect-data-refs.cc:314#0 — This is the second unvectorizable-reference arm leading to gcc_unreachable at 315. Loop-reference analysis rejects unsupported references before calling this helper; the paths that retain unvectorizable references belong to BB analysis, whose dependence helper is vect_slp_analyze_data_ref_dependence.
gcc/tree-vect-data-refs.cc:321#1 — Self DDRs are not created for this caller: vect_analyze_data_ref_dependences passes compute_self_and_rr=false to compute_all_dependences (815-819), which enumerates distinct references with j=i+1 and only creates self relations when that flag is true (tree-data-ref.cc:5837-5854).
gcc/tree-vect-data-refs.cc:322#2 — Read/read DDRs are excluded by compute_all_dependences with compute_self_and_rr=false; its pair filter requires at least one write (tree-data-ref.cc:5839).
gcc/tree-vect-data-refs.cc:340#0 — This short-circuit edge requires the read/read combination in the read-A/write-B test. Read/read relations are excluded by compute_all_dependences(false) and would also have returned at 322. DR_IS_WRITE is exactly the negation of DR_IS_READ (tree-data-ref.h:191-192).
gcc/tree-vect-data-refs.cc:341#1 — This redundant classification edge requires read-A after the first read-A/write-B term failed. With read/read excluded at construction and 322, a read-A relation must have write-B and take the earlier term. DR_IS_WRITE is the Boolean complement of DR_IS_READ.
gcc/tree-vect-data-refs.cc:437#1 — A null indicator requires a null DR_STEP in dr_step_indicator. vect_analyze_data_refs rejects missing step information unless it marks a gather/scatter reference; the gather/scatter path returns at 346-355, before the distance-zero indicator check.
gcc/tree-vect-data-refs.cc:437#2 — unable: Tried invariant read/modify/write references, variable strides, invariant-versus-affine accesses under safelen, and nested loops with an invariant inner read. Ordinary zero-step stores fail vect_analyze_data_ref_access at 3359-3364; invariant-versus-affine relations used the empty-distance-vector path; the accepted nested zero-step case required safelen and did not enter this guard.
gcc/tree-vect-data-refs.cc:437#4 — unable: The true whole-condition edge remained untaken with the same zero-step, invariant, strided and nested cases used for 437#2. Accepted distance-zero accesses had nonzero constant or dynamic indicators; zero-step stores failed access analysis, while accepted safelen loops skipped the indicator condition.
gcc/tree-vect-data-refs.cc:446#1 — This requires dist<0 after dist==0 was handled at 404. find_loop_nest puts the vectorized loop first (tree-data-ref.cc:6296-6301), so loop_depth is zero. build_classic_dist_vector normalizes vectors to lexicographically nonnegative form (5480-5532); their first component cannot be negative.
gcc/tree-vect-data-refs.cc:237#3 — This requires a negative nonzero dist. The vectorized loop is first in find_loop_nest, so loop_depth is zero; classic dependence vectors are normalized to lexicographically nonnegative form. Negative inner components were exercised at 462, but cannot be the component selected here.
gcc/tree-vect-data-refs.cc:265#1 — The caller checks both STMT_VINFO_GATHER_SCATTER_P flags at 346-347 and returns from that path before invoking this helper at 391-393. This gather/scatter rejection edge is therefore excluded here.
gcc/tree-vect-data-refs.cc:266#1 — The caller's gather/scatter guard at 346-355 returns before vect_analyze_possibly_independent_ddr; this short-circuit rejection edge cannot see a gather/scatter reference. Disabling runtime alias checks exercised the later alias-test-failure path, not this edge.
gcc/tree-vect-data-refs.cc:168#1 — STMT_VINFO_GROUPED_ACCESS first checks stmt->dr_aux.dr. The caller obtains both statements by lookup_dr from the DDR references; vect_analyze_data_refs has already installed those references in dr_aux.dr. This null-data-reference short circuit cannot occur.
gcc/tree-vect-data-refs.cc:169#1 — The second statement's dr_aux.dr is likewise installed by vect_analyze_data_refs and used by the caller's lookup_dr. This is the null-data-reference operand of STMT_VINFO_GROUPED_ACCESS, not the ordinary ungrouped-access case.
gcc/tree-vect-data-refs.cc:75#1 — TYPE_MODE's scalar fallback requires a non-VECTOR_TYPE. Both load/store lane-support callers pass vector types selected for SLP or loop vectorization; a scalar machine representation does not change the tree type to a scalar type.
gcc/tree-vect-data-refs.cc:76#1 — This x86 target does not override TARGET_ARRAY_MODE. The default hook hook_optmode_mode_uhwi_none (target.def:3724-3739) always returns no mode, so the hook-result-exists arm cannot be taken.
gcc/tree-vect-data-refs.cc:92#1 — convert_optab_handler must return a supported lane load/store instruction. The x86 machine descriptions provide none of vec_load_lanes, vec_store_lanes, or their mask/length forms; every such handler is CODE_FOR_nothing and returns at 98.
gcc/tree-vect-data-refs.cc:101#0 — Blocked by the CODE_FOR_nothing return at 92-98: this x86 backend has no load/store-lanes optabs.
gcc/tree-vect-data-refs.cc:101#1 — Blocked by the CODE_FOR_nothing return at 92-98: this x86 backend has no load/store-lanes optabs, regardless of dump settings.
gcc/tree-vect-data-refs.cc:106#0 — Blocked by the unsupported lane-optab return at 92-98. The x86 backend cannot reach the supported-instruction block containing the elsvals test.
gcc/tree-vect-data-refs.cc:106#1 — Blocked by the unsupported lane-optab return at 92-98. The x86 backend cannot reach the supported-instruction block even when elsvals is null.
gcc/tree-vect-data-refs.cc:674#1 — This requires a data reference that is neither read nor write. DR_IS_WRITE is defined as !DR_IS_READ; the preceding read case at 672 already handled every read.
gcc/tree-vect-data-refs.cc:723#1 — A statement with no data reference continues at 645; the remaining references are loads/stores with memory SSA operands. After excluding vdefs at 715, the remaining load necessarily has a vuse, preventing this no-vuse edge.
gcc/tree-vect-data-refs.cc:734#0 — Assertion-failure edge. vect_analyze_loop_form rejects internal branching and requires the canonical single-entry loop shape (tree-vect-loop.cc:1472-1479,1580-1591). Backward traversal follows the resulting chain of single-predecessor blocks until reaching the two-predecessor header.
gcc/tree-vect-data-refs.cc:739#0 — unable: Tried before/after/two early exits, debug statements, stores to sink, and a forced in-loop label. All processed single-predecessor blocks had no virtual PHI. Traversal stops at the multi-predecessor loop header before testing its memory PHI; no accepted case retained a virtual PHI in an earlier processed block.
gcc/tree-vect-data-refs.cc:750#0 — Assertion-failure edge. The destination is the loop latch or its single predecessor (576-579). Accepted innermost early-break loops have both in the current loop; outer-loop analysis requires a single-exit inner loop and its specific connection to the outer latch (tree-vect-loop.cc:1536-1543), excluding an outer-to-inner destination transition.
gcc/tree-vect-data-refs.cc:757#0 — single_pred returns single_pred_edge(bb)->src (basic-block.h:354-356), not a nullable result indicating multiple predecessors. That edge has a nonnull source basic block; single_pred_edge also asserts the single-predecessor invariant. Thus the returned block pointer cannot be null in a valid CFG.

gcc/tree-vect-data-refs.cc:5242#0 — Assertion-failure edge: create_data_ref sets DR_REF from the nonnull memory reference collected by get_references_in_stmt; no CLI option supplies a null data-reference object.
gcc/tree-vect-data-refs.cc:5244#0 — Assertion-failure edge: vect_find_stmt_data_reference rejects statements with multiple data refs; fresh statement vectorization info has an empty dr_aux before the one reference is attached.
gcc/tree-vect-data-refs.cc:5249#3 — dr_analyze_innermost assigns base_address, offset, init and step together at tree-data-ref.cc:1263-1266 after all failure returns. A failed analysis leaves all four zero, so the earlier null-base test short-circuits before a null-offset test. SIMD-lane repair also supplies all four fields.
gcc/tree-vect-data-refs.cc:5249#5 — dr_analyze_innermost publishes all four innermost fields together at tree-data-ref.cc:1263-1266. A null init with a valid base and offset is not produced; failed analysis short-circuits at the null base.
gcc/tree-vect-data-refs.cc:5250#0 — Reaching this arm requires a null DR_STEP after nonnull base, offset and init. dr_analyze_innermost publishes the four fields together only on success; SIMD-lane repair explicitly sets its step.
gcc/tree-vect-data-refs.cc:5254#3 — vect_find_stmt_data_reference rejects gimple_has_volatile_ops at lines 5057-5059 before vect_analyze_data_refs receives the reference. The volatile-read arm cannot survive this check.
gcc/tree-vect-data-refs.cc:5257#3 — vect_find_stmt_data_reference rejects gimple_has_volatile_ops at lines 5057-5059 before analysis. The volatile-write arm cannot survive this check.
gcc/tree-vect-data-refs.cc:5264#3 — DR_IS_WRITE is the complement of DR_IS_READ, and volatile references have already been rejected at 5057. Therefore at least one of maybe_gather and maybe_scatter is true.
gcc/tree-vect-data-refs.cc:5299#0 — unable: Tried OpenMP SIMD private scalars and arrays, variable and fixed inner trip counts, declare-simd linear pointer calls, and disabling loop invariant motion/PRE/FRE. The fixed nest reached outer-loop analysis, but inner accesses to the outer lane were invariant in the inner loop and analyzed with step zero, without the aux lane marker. A lane first used inside the inner loop was lowered to lane zero. Scalar SIMD reached this check only with nested_in_vect_loop_p false.
gcc/tree-vect-data-refs.cc:5309#1 — get_base_address strips handled components and returns the remaining tree (tree.cc:13283); it cannot return null for the valid DR_REF supplied by create_data_ref. This is the null-base short-circuit arm.
gcc/tree-vect-data-refs.cc:5417#1 — The only null-fatal caller is BB SLP analysis (tree-vect-slp.cc:10416). Its no-vectype case continues at 5409-5415 before this check; loop analysis always passes &fatal (tree-vect-loop.cc:2213).
gcc/tree-vect-data-refs.cc:5447#1 — A null fatal pointer occurs only for BB SLP analysis. gatherscatter can become GATHER/SCATTER only under the loop_vec_info gate at 5261, so BB analysis never enters the block containing 5447; loop analysis passes &fatal.
gcc/tree-vect-data-refs.cc:5462#0 — Assertion-failure edge: i is the FOR_EACH_VEC_ELT index for the unchanged local datarefs vector. All failures return and all continues advance the index; normal loop exit has i == datarefs.length().
gcc/tree-vect-data-refs.cc:4471#1 — This x86 build has no gather_load/mask_gather_load/mask_len_gather_load or corresponding scatter optab handlers (none in generated insn-opinit.cc). internal_gather_scatter_fn_supported_p therefore cannot select an IFN; ifn stays IFN_LAST. Hardware gathers use the x86 builtin hook instead.
gcc/tree-vect-data-refs.cc:4477#0 — internal_gather_scatter_fn_supported_p rejects missing optab handlers with CODE_FOR_nothing. This x86 build implements hardware gathers through builtin hooks and has none of the six gather/scatter IFN optab handlers, so which_ifn always returns IFN_LAST.
gcc/tree-vect-data-refs.cc:4492#0 — The else block requires an earlier successful IFN selection. The x86 build lacks all gather/scatter IFN optab handlers, so ifn remains IFN_LAST and execution never reaches this support check.
gcc/tree-vect-data-refs.cc:4492#1 — The else block requires an earlier successful IFN selection. The x86 build lacks all gather/scatter IFN optab handlers, so ifn remains IFN_LAST and execution never reaches this support check.
gcc/tree-vect-data-refs.cc:4386#0 — The only caller, vect_gather_scatter_get_configs, checks offset_vectype at 4446-4448 and continues when it is null before calling which_ifn at 4473.
gcc/tree-vect-data-refs.cc:4389#0 — The x86 build has no gather/scatter IFN optab handlers. internal_gather_scatter_fn_supported_p requires convert_optab_handler != CODE_FOR_nothing (internal-fn.cc:5499-5503), which fails even with AVX2/AVX512 enabled; x86 uses builtin hooks.
gcc/tree-vect-data-refs.cc:4392#0 — The x86 build has no MASK_GATHER_LOAD or MASK_SCATTER_STORE optab handlers. The mandatory convert_optab_handler != CODE_FOR_nothing check in internal_gather_scatter_fn_supported_p fails.
gcc/tree-vect-data-refs.cc:4395#0 — The x86 build has no MASK_LEN_GATHER_LOAD or MASK_LEN_SCATTER_STORE optab handlers. The mandatory convert_optab_handler != CODE_FOR_nothing check in internal_gather_scatter_fn_supported_p fails.
gcc/tree-vect-data-refs.cc:6211#0 — No vec_mask_len_store_lanes handler exists in the x86 machine descriptions or generated insn-opinit.cc. vect_lanes_optab_supported_p returns false when convert_optab_handler is CODE_FOR_nothing (lines 94-103), or earlier when no array mode exists.
gcc/tree-vect-data-refs.cc:6217#0 — No vec_mask_store_lanes handler exists in this x86 build. vect_lanes_optab_supported_p rejects CODE_FOR_nothing at lines 94-103 (or rejects the array mode earlier), so it cannot return IFN_MASK_STORE_LANES.
gcc/tree-vect-data-refs.cc:6224#0 — No vec_store_lanes handler exists in this x86 build. vect_lanes_optab_supported_p rejects CODE_FOR_nothing at lines 94-103 (or rejects the array mode earlier), so it cannot return IFN_STORE_LANES.
gcc/tree-vect-data-refs.cc:4275#1 — This edge requires vect_compile_time_alias to return -1. With poly_int<1> and the preceding constant-step and poly-int segment-length checks, both ranges have exact constant positions and sizes: ranges_known_overlap_p and !ranges_maybe_overlap_p exhaust the cases, so the result is 1 or 0.
gcc/tree-vect-data-refs.cc:4289#1 — This edge requires res != 1 after the res == 0 case has continued. The only remaining possible value would be -1, but vect_compile_time_alias decides exact overlap/disjointness for the fixed-width poly_int<1> ranges admitted by 4265-4268.
gcc/tree-vect-data-refs.cc:4054#1 — dr_analyze_innermost builds DR_INIT from pbytepos and constant offsets extracted by split_constant_offset (tree-data-ref.cc:1229-1240). It is an integer/poly-int constant whenever analysis succeeds; variable components remain in base/offset. SIMD-lane repair preserves a checked INTEGER_CST init.
gcc/tree-vect-data-refs.cc:4055#1 — The same DR_INIT construction invariant applies to the second reference: dr_analyze_innermost uses pbytepos plus split_constant_offset constants, while SIMD-lane repair requires INTEGER_CST. A non-poly-int init cannot reach this test.
gcc/tree-vect-data-refs.cc:4056#2 — The preceding poly_int_tree_p checks have supplied two poly_int<1> values. This fixed-width x86 build has only the constant coefficient, so ordered_p is always true and its negation cannot enter the rejection arm.

gcc/tree-vect-loop.cc:2022#1 — unable: Tried ordinary external calls with/without SIMD clones, indirect calls, masked aggregate calls, and pause/clflush/mfence/emms/memcpy builtins under omp simd. Every direct declaration reaching this test had a cgraph node; indirect calls stopped at the null-fndecl check. Did not find a CLI input that leaves fndecl nonnull and node null.
gcc/tree-vect-loop.cc:2030#1 — Requires get_base_address(op) to return null for a nonnull reference argument. get_base_address (tree.cc:13283) strips handled components and optional ADDR_EXPR wrappers, then returns the remaining tree; valid reference operands have a nonnull base. Aggregate MEM_REF arguments exercise the opposite arm.
gcc/tree-vect-loop.cc:2041#0 — Requires a null get_base_address result in the negated call-result test. get_base_address (tree.cc:13283) returns the nonnull remaining tree of a valid reference. GIMPLE memory call results take #1 here because the enclosing condition negates the reference/base test.
gcc/tree-vect-loop.cc:1122#0 — The only caller at 2395-2398 first checks that LOOP_VINFO_MASKS is nonempty. vect_verify_full_masking releases rgc_vec on failure, not mask_set, so the AVX512 fallback still has nonempty masks.
gcc/tree-vect-loop.cc:1131#1 — unable: Tried unsigned 32/64/128-bit counts, wraparound != loops with steps 1/2/3/4/7, pointer-step and floating-count uncounted loops, disabling finite-loop/aggressive-loop assumptions, and a 256-bit _BitInt count. Counted loops reaching masking retained a max-iteration bound; uncounted loops disable partial vectors at 2173-2175; _BitInt lowering produced nested/unsupported loops before masking.
gcc/tree-vect-loop.cc:1144#1 — build_nonstandard_integer_type cannot return null for these supported integer-mode widths: tree.cc:7383 returns a cached type or allocates INTEGER_TYPE and returns type_hash_canon. Allocation failure terminates compilation rather than returning null.
gcc/tree-vect-loop.cc:1195#1 — This is TYPE_MODE's non-VECTOR_TYPE fallback edge. rgc.type comes from truth_type_for(vectype) at 1173; vectype is a vector, and truth_type_for/build_truth_vector_type_for always return VECTOR_TYPE, including integer-machine-mode masks.
gcc/tree-vect-loop.cc:1196#2 — Requires an integer-mode mask with element precision other than one. build_truth_vector_type_for_mode (tree.cc:10546) sets esize=1 for non-vector machine modes, including MODE_INT. Masks with wider boolean elements use vector modes and short-circuit at the preceding mode-class test.
gcc/tree-vect-loop.cc:1204#1 — iv_type is selected with precision >= min_precision(iv_limit). vect_iv_limit_for_partial_vectors rounds a nonnegative bound down to a VF boundary and adds max_vf, so iv_limit >= max_vf and that precision is >= min_ni_width. If iv_limit is unknown, iv_precision stays UINT_MAX and the function returns at 1148 before this test.
gcc/tree-vect-loop.cc:1219#0 — build_nonstandard_integer_type always returns a cached or newly canonicalized INTEGER_TYPE for these integer-mode precisions (tree.cc:7383-7414); it has no null-result path.
gcc/tree-vect-loop.cc:1009#0 — The sole caller at 2395 explicitly checks !LOOP_VINFO_MASKS(loop_vinfo).is_empty() before entering this function.
gcc/tree-vect-loop.cc:1050#1 — unable: Tried unsigned 32/64/128-bit iteration counts, wraparound != counts with several steps, huge fixed counts, pointer-step/floating uncounted loops, disabling finite/aggressive-loop assumptions, and unsigned _BitInt(256). Counted loops reaching the check still had max_loop_iterations information; uncounted loops disable partial vectors at 2173-2175, while _BitInt lowering prevented reaching masking.
gcc/tree-vect-loop.cc:1062#1 — The null-this_type short circuit cannot occur: build_nonstandard_integer_type returns a cached or newly canonicalized INTEGER_TYPE for supported scalar integer widths (tree.cc:7383-7414).
gcc/tree-vect-loop.cc:1062#2 — Requires can_produce_all_loop_masks_p to succeed. This fixed x86 backend has no while_ult optab handler (machine descriptions/generated insn-opinit.cc); nonempty mask_set creates a typed rgroup, whose IFN_WHILE_ULT support check at 909-913 fails for every scalar comparison type.
gcc/tree-vect-loop.cc:1062#4 — The whole-condition true edge requires IFN_WHILE_ULT support. This x86 backend has no while_ult handler, so can_produce_all_loop_masks_p rejects every nonempty typed mask group.
gcc/tree-vect-loop.cc:1089#0 — Blocked by 1062: this x86 backend has no IFN_WHILE_ULT handler, so no comparison type enters the successful-mask block at 1088.
gcc/tree-vect-loop.cc:1089#1 — Blocked by 1062: this x86 backend has no IFN_WHILE_ULT handler, so no comparison type enters the successful-mask block at 1088.
gcc/tree-vect-loop.cc:1089#2 — Blocked by 1062: this x86 backend has no IFN_WHILE_ULT handler, so no comparison type enters the successful-mask block at 1088.
gcc/tree-vect-loop.cc:1089#3 — Blocked by 1062: this x86 backend has no IFN_WHILE_ULT handler, so no comparison type enters the successful-mask block at 1088.
gcc/tree-vect-loop.cc:1091#0 — Blocked by the failed can_produce_all_loop_masks_p at 1062: x86 supplies no IFN_WHILE_ULT handler. Changing pointer mode with -m32 cannot enter this block.
gcc/tree-vect-loop.cc:1091#1 — Blocked by the failed can_produce_all_loop_masks_p at 1062: x86 supplies no IFN_WHILE_ULT handler. Changing pointer mode with -m32 cannot enter this block.
gcc/tree-vect-loop.cc:1091#2 — Blocked by the failed can_produce_all_loop_masks_p at 1062: x86 supplies no IFN_WHILE_ULT handler. Changing pointer mode with -m32 cannot enter this block.
gcc/tree-vect-loop.cc:1091#3 — Blocked by the failed can_produce_all_loop_masks_p at 1062: x86 supplies no IFN_WHILE_ULT handler. Changing pointer mode with -m32 cannot enter this block.
gcc/tree-vect-loop.cc:1097#1 — A nonnull cmp_type is assigned only inside the successful can_produce_all_loop_masks_p block at 1089-1090. The fixed x86 backend has no IFN_WHILE_ULT handler, so cmp_type remains null.
gcc/tree-vect-loop.cc:972#3 — This is the >0 failure inside LOOP_VINFO_NITERS_KNOWN_P (tree-vectorizer.h:1417), after tree_fits_shwi_p succeeded. Counted loop trip counts are nonnegative, and vect_analyze_loop_form rejects constant zero at 1638-1641 before creating loop_vinfo; uncounted/symbolic counts fail the earlier fits test. Huge unsigned constants also fail fits rather than representing negative counts.
gcc/tree-vect-loop.cc:984#3 — Requires LOOP_VINFO_VECT_FACTOR.is_constant to be false. This x86 build has NUM_POLY_INT_COEFFS=1 (_build/gcc/insn-modes.h:979), so its poly_uint64 vectorization factors are always constant; scalable vector factors cannot be requested through this compiler's target options.


Reduction initialization, accumulator reuse, and cost model targets (this session):

gcc/tree-vect-loop.cc:4923#2 — Assertion-failure edge: the caller at 8386-8390 supplies one initial value per reduction PHI; reduction chains use one value and a neutral operand. Failing this edge would require breaking the initialization invariant checked by gcc_assert.
gcc/tree-vect-loop.cc:4941#0 — This x86 build defines NUM_POLY_INT_COEFFS=1 (_build/gcc/insn-modes.h:979). TYPE_VECTOR_SUBPARTS is always constant, so is_constant cannot fail.
gcc/tree-vect-loop.cc:4954#1 — VECTOR_BOOLEAN_TYPE_P expands to a VECTOR_TYPE test followed by an element-type test. This is the non-VECTOR_TYPE edge; TYPE_VECTOR_SUBPARTS at 4941 already requires a VECTOR_TYPE.
gcc/tree-vect-loop.cc:4977#1 — This is the non-VECTOR_TYPE short circuit in VECTOR_BOOLEAN_TYPE_P. TYPE_VECTOR_SUBPARTS at 4941 already requires vector_type to be a VECTOR_TYPE.
gcc/tree-vect-loop.cc:5004#1 — At 4941, is_constant always succeeds in this NUM_POLY_INT_COEFFS=1 build and sets nunits to TYPE_VECTOR_SUBPARTS(vector_type). Consequently known_eq with nunits cannot be false.
gcc/tree-vect-loop.cc:5007#0 — Blocked by the always-true vector construction test at 5002-5004: NUM_POLY_INT_COEFFS=1 makes 4941 set nunits to the exact vector lane count, so multiple_p/known_eq succeeds. The scalable-vector fallback at 5007 and its shift/insert loops cannot be entered.
gcc/tree-vect-loop.cc:5007#1 — Blocked by the always-true vector construction test at 5002-5004: NUM_POLY_INT_COEFFS=1 makes 4941 set nunits to the exact vector lane count, so multiple_p/known_eq succeeds. The scalable-vector fallback at 5007 and its shift/insert loops cannot be entered.
gcc/tree-vect-loop.cc:5014#0 — Blocked by the always-true vector construction test at 5002-5004: NUM_POLY_INT_COEFFS=1 makes 4941 set nunits to the exact vector lane count, so multiple_p/known_eq succeeds. The scalable-vector fallback at 5007 and its shift/insert loops cannot be entered.
gcc/tree-vect-loop.cc:5014#1 — Blocked by the always-true vector construction test at 5002-5004: NUM_POLY_INT_COEFFS=1 makes 4941 set nunits to the exact vector lane count, so multiple_p/known_eq succeeds. The scalable-vector fallback at 5007 and its shift/insert loops cannot be entered.
gcc/tree-vect-loop.cc:5014#2 — Blocked by the always-true vector construction test at 5002-5004: NUM_POLY_INT_COEFFS=1 makes 4941 set nunits to the exact vector lane count, so multiple_p/known_eq succeeds. The scalable-vector fallback at 5007 and its shift/insert loops cannot be entered.
gcc/tree-vect-loop.cc:5014#3 — Blocked by the always-true vector construction test at 5002-5004: NUM_POLY_INT_COEFFS=1 makes 4941 set nunits to the exact vector lane count, so multiple_p/known_eq succeeds. The scalable-vector fallback at 5007 and its shift/insert loops cannot be entered.
gcc/tree-vect-loop.cc:5014#4 — Blocked by the always-true vector construction test at 5002-5004: NUM_POLY_INT_COEFFS=1 makes 4941 set nunits to the exact vector lane count, so multiple_p/known_eq succeeds. The scalable-vector fallback at 5007 and its shift/insert loops cannot be entered.
gcc/tree-vect-loop.cc:5014#5 — Blocked by the always-true vector construction test at 5002-5004: NUM_POLY_INT_COEFFS=1 makes 4941 set nunits to the exact vector lane count, so multiple_p/known_eq succeeds. The scalable-vector fallback at 5007 and its shift/insert loops cannot be entered.
gcc/tree-vect-loop.cc:5016#0 — Blocked by the always-true vector construction test at 5002-5004: NUM_POLY_INT_COEFFS=1 makes 4941 set nunits to the exact vector lane count, so multiple_p/known_eq succeeds. The scalable-vector fallback at 5007 and its shift/insert loops cannot be entered.
gcc/tree-vect-loop.cc:5016#1 — Blocked by the always-true vector construction test at 5002-5004: NUM_POLY_INT_COEFFS=1 makes 4941 set nunits to the exact vector lane count, so multiple_p/known_eq succeeds. The scalable-vector fallback at 5007 and its shift/insert loops cannot be entered.
gcc/tree-vect-loop.cc:4891#0 — Assertion-failure edge: initialization with a reused accumulator is called at 8410-8415 only when main_loop_edge exists. vect_do_peeling sets main_loop_edge and skip_main_loop_edge together (tree-vect-loop-manip.cc:4124-4125); without a skip path no initialization sequence is emitted.
gcc/tree-vect-loop.cc:5046#0 — Assertion-failure edge for a null SLP node. Callers pass the current analyzed SLP node; a null node is not a reduction node and cannot satisfy the surrounding SLP analysis/transformation invariants.
gcc/tree-vect-loop.cc:5070#1 — This is the first, non-VECTOR_TYPE short circuit in VECTOR_BOOLEAN_TYPE_P. vectype is SLP_TREE_VECTYPE for the reduction PHI and has already been selected/validated as a VECTOR_TYPE.
gcc/tree-vect-loop.cc:5070#3 — This is TYPE_MODE(vectype) taking its non-VECTOR_TYPE fallback. The preceding VECTOR_BOOLEAN_TYPE_P test explicitly requires VECTOR_TYPE before evaluating TYPE_MODE.
gcc/tree-vect-loop.cc:5087#0 — Assertion-failure edge: main_loop_edge denotes the merge of main-loop and guard paths. The incoming value is the SSA result of its merge PHI, created by loop peeling; constants are PHI arguments, not the incoming PHI result.
gcc/tree-vect-loop.cc:5090#0 — Assertion-failure edge: the incoming SSA value is the merge PHI created at main_loop_edge->dest by loop peeling. Both main-loop and skip-edge values are arguments of this same PHI.
gcc/tree-vect-loop.cc:5108#2 — unable: Tried independent groups of 2/3/4/5/8 accumulators, reduction chains, mixed-width dot/SAD reductions, and overlapping groups sharing their first accumulator with reversed peer orders under Haswell and AVX512, unlimited and dynamic cost models. No equal-length main/epilogue result lists with differing entries reached std::equal; lookups either failed earlier or matched.
gcc/tree-vect-loop.cc:5125#1 — This is TYPE_MODE(vectype) taking its non-VECTOR_TYPE fallback. TYPE_VECTOR_SUBPARTS(vectype) at 5115 and 5121 already requires VECTOR_TYPE, including vector types represented in scalar machine modes.
gcc/tree-vect-loop.cc:5129#1 — unable: This edge requires get_related_vectype_for_scalar_type at 5124-5125 to return null. Tried integer/floating/Boolean reductions, narrow word modes, and AVX512 with VL/BW/DQ disabled. Surviving reusable accumulators had valid intermediate vector types; other candidates were rejected before this check.
gcc/tree-vect-loop.cc:5129#3 — This is TYPE_MODE(prev_vectype) taking its non-VECTOR_TYPE fallback. prev_vectype starts as TREE_TYPE(accumulator->reduc_input), checked using TYPE_VECTOR_SUBPARTS at 5115, and is subsequently assigned only the nonnull vector returned by get_related_vectype_for_scalar_type.
gcc/tree-vect-loop.cc:5130#1 — This is TYPE_MODE(intermediate_vectype) taking its non-VECTOR_TYPE fallback. The preceding null check rejects failure, and get_related_vectype_for_scalar_type constructs successful results with build_vector_type_for_mode (tree-vect-stmts.cc:13464).
gcc/tree-vect-loop.cc:5149#0 — Assertion-failure edge: an epilogue adjustment is installed only for initial_values.length()==1 at 8401-8408 (or inherited from such a reduction). The preceding matching scalar-result count check excludes a multi-PHI epilogue from reusing that accumulator.
gcc/tree-vect-loop.cc:4726#1 — The sole call to vect_model_reduction_cost is vectorizable_reduction at 7860. That function unconditionally uses LOOP_VINFO_LOOP(loop_vinfo) at 7046 before calling the model; BB SLP does not invoke this loop-reduction analysis with null loop_vinfo.
gcc/tree-vect-loop.cc:4734#1 — TYPE_MODE non-VECTOR_TYPE fallback: vectype is SLP_TREE_VECTYPE(node), selected and validated as a vector during reduction analysis before the sole call at 7860. A vector represented in an integer machine mode still has TREE_CODE VECTOR_TYPE.
gcc/tree-vect-loop.cc:4739#0 — This edge calls gcc_unreachable. Accepted reduction operations are binary/ternary assignments or recognized builtin/internal calls, which gimple_extract_op supports. The earlier extraction and reduction-code checks at 7188-7240 reject unsupported operations before cost modeling.
gcc/tree-vect-loop.cc:4742#0 — EXTRACT_LAST_REDUCTION is set only after IFN_FOLD_EXTRACT_LAST or IFN_LEN_FOLD_EXTRACT_LAST support succeeds at 7315-7328. This x86 backend has neither fold_extract_last nor len_fold_extract_last optab handlers (no entries in generated insn-opinit.cc).
gcc/tree-vect-loop.cc:4751#0 — FOLD_LEFT_REDUCTION uses IFN_FOLD_LEFT_PLUS for plus/minus (fold_left_reduction_fn). This x86 backend has no fold_left_plus handler; the mandatory support check at 7563-7583 resets reduc_fn to IFN_LAST, so the native-fold cost arm cannot execute.
gcc/tree-vect-loop.cc:4789#1 — The !loop short-circuit true edge requires a null loop. The only caller is loop reduction analysis, whose loop_vinfo and LOOP_VINFO_LOOP are already dereferenced and used before 7860; BB SLP does not call this model.
gcc/tree-vect-loop.cc:4831#1 — This is the EXTRACT_LAST_REDUCTION short circuit. Its assignment at 7328 is gated by FOLD_EXTRACT_LAST/LEN_FOLD_EXTRACT_LAST support, and this x86 backend provides neither optab handler.
gcc/tree-vect-loop.cc:4846#5 — This VECTOR_MODE_P short circuit requires MODE_VECTOR_FRACT. This x86 build has no vector fixed-point modes (MIN_MODE_VECTOR_FRACT is VOIDmode), and vector type selection accepts only integral/pointer/scalar-floating components.
gcc/tree-vect-loop.cc:4846#7 — This VECTOR_MODE_P short circuit requires MODE_VECTOR_UFRACT. MIN_MODE_VECTOR_UFRACT is VOIDmode in this x86 build, and get_related_vectype_for_scalar_type rejects fixed-point scalar components.
gcc/tree-vect-loop.cc:4846#9 — This VECTOR_MODE_P short circuit requires MODE_VECTOR_ACCUM. MIN_MODE_VECTOR_ACCUM is VOIDmode in this x86 build; fixed-point components also fail get_related_vectype_for_scalar_type.
gcc/tree-vect-loop.cc:4846#10 — This last VECTOR_MODE_P operand requires MODE_VECTOR_UACCUM. MIN_MODE_VECTOR_UACCUM is VOIDmode in this x86 build; the vectorizer accepts integral/pointer/scalar-floating components, not fixed-point accumulator types.
gcc/tree-vect-loop.cc:4848#1 — This edge is the MODE_VECTOR_BOOL short circuit from the expanded VECTOR_MODE_P macro (confirmed in object debug line mapping). MIN_MODE_VECTOR_BOOL is VOIDmode for this x86 backend; AVX512 mask types use scalar integer machine modes instead.
gcc/tree-vect-loop.cc:4848#3 — unable: Tried generic product/bitwise/min/max epilogues on baseline SSE2, SSE without SSE2, Sandy Bridge AVX without AVX2, Haswell, AVX512 with BW/VL/DQ disabled, and scalar word vectors with SIMD disabled. Real vector modes that reached have_whole_vector_shift passed the shift/permutation checks; scalar word modes short-circuited at VECTOR_MODE_P.


Recurrence, BB PHI, emulated-vector, and loop-closed PHI targets (this session):

gcc/tree-vect-loop.cc:8718#1 — The null loop_vinfo short circuit is excluded by the callers: vect_analyze_stmt calls this routine only in its is_a<loop_vec_info>(vinfo) arm (tree-vect-stmts.cc:13158-13169), and transformation casts the same loop analysis object.
gcc/tree-vect-loop.cc:8759#2 — Requires !nunits.is_constant(). This x86 build has NUM_POLY_INT_COEFFS=1 (_build/gcc/insn-modes.h:979), so TYPE_VECTOR_SUBPARTS is always constant, including scalar word-mode vectors.
gcc/tree-vect-loop.cc:8759#4 — Requires !nunits.is_constant(). This x86 build has NUM_POLY_INT_COEFFS=1 (_build/gcc/insn-modes.h:979), so TYPE_VECTOR_SUBPARTS is always constant, including scalar word-mode vectors.
gcc/tree-vect-loop.cc:8761#0 — The enclosing 8759 condition requires a nonconstant vector lane count. NUM_POLY_INT_COEFFS=1 makes nunits.is_constant() always true, so neither dump-enabled arm is entered.
gcc/tree-vect-loop.cc:8761#1 — The enclosing 8759 condition requires a nonconstant vector lane count. NUM_POLY_INT_COEFFS=1 makes nunits.is_constant() always true, so neither dump-enabled arm is entered.
gcc/tree-vect-loop.cc:8777#1 — Expanded TYPE_MODE non-VECTOR_TYPE fallback. vectype is SLP_TREE_VECTYPE and has already been used by TYPE_VECTOR_SUBPARTS at 8730. Vector types implemented in scalar integer modes still have TREE_CODE VECTOR_TYPE.
gcc/tree-vect-loop.cc:8777#3 — Expanded TYPE_MODE non-VECTOR_TYPE fallback. vectype is SLP_TREE_VECTYPE and has already been used by TYPE_VECTOR_SUBPARTS at 8730. Vector types implemented in scalar integer modes still have TREE_CODE VECTOR_TYPE.
gcc/tree-vect-loop.cc:8799#0 — unable: Tried loaded Boolean and comparison recurrences with constant, uniform, and argument initializers; grouped integer/floating recurrences; and Boolean select, arithmetic, store, AND, and conditional-store uses on SSE2, AVX2, and AVX512. Surviving latch types were compatible; mask/invariant mismatches were rejected at 8786 before this check.
gcc/tree-vect-loop.cc:8869#1 — unable: Tried placing the latch load last in the scalar body, including no-header-copy and preserved-loop variants. Uses preceding the latch definition fail the dominance check in vect_phi_first_order_recurrence_p (320-329); disabling header copying also produced "latch block not empty". Debug information reaches the skip/iteration edges, but a nonnull following statement remains at loop exit.
gcc/tree-vect-loop.cc:8577#2 — Requires a null slp_node after recognizing a PHI. Analysis passes the actual node from vect_analyze_stmt, which dereferences and validates it before dispatch (tree-vect-stmts.cc:13130-13136); transformation receives the scheduled SLP node.
gcc/tree-vect-loop.cc:8580#0 — BB stmt_vec_info objects start with vect_internal_def (tree-vectorizer.cc:728-735). Induction/reduction/recurrence classifications are assigned only by loop analysis; BB PHI analysis cannot receive one of those loop classifications.
gcc/tree-vect-loop.cc:8590#0 — A missing child is created by skip_args in vect_build_slp_tree_2 only inside its loop_vec_info PHI handling (tree-vect-slp.cc:2155-2209,2965-2969), or by loop reduction construction. BB SLP builds all incoming PHI children and does not execute those loop-only paths.
gcc/tree-vect-loop.cc:8592#0 — The enclosing !child arm at 8590 needs a skipped loop PHI operand. BB SLP does not use the loop-only skip_args/reduction construction paths, so its incoming PHI children are nonnull.
gcc/tree-vect-loop.cc:8592#1 — The enclosing !child arm at 8590 needs a skipped loop PHI operand. BB SLP does not use the loop-only skip_args/reduction construction paths, so its incoming PHI children are nonnull.
gcc/tree-vect-loop.cc:8660#0 — Assertion-failure edge. vect_schedule_scc schedules a cyclic PHI only when an incoming child is ready (tree-vect-slp.cc:12800-12842). That child supplies vector operands and creates new_phis in 8645-8652; taking this edge would violate the scheduling invariant.
gcc/tree-vect-loop.cc:8892#1 — Expanded TYPE_MODE non-VECTOR_TYPE fallback. All callers pass selected SLP vector operand/result types, validated as VECTOR_TYPE by vector type construction and TYPE_VECTOR_SUBPARTS. An emulated vector with an integer machine mode is still a VECTOR_TYPE tree.
gcc/tree-vect-loop.cc:8892#3 — Expanded TYPE_MODE non-VECTOR_TYPE fallback. All callers pass selected SLP vector operand/result types, validated as VECTOR_TYPE by vector type construction and TYPE_VECTOR_SUBPARTS. An emulated vector with an integer machine mode is still a VECTOR_TYPE tree.
gcc/tree-vect-loop.cc:8892#7 — Expanded TYPE_MODE non-VECTOR_TYPE fallback. All callers pass selected SLP vector operand/result types, validated as VECTOR_TYPE by vector type construction and TYPE_VECTOR_SUBPARTS. An emulated vector with an integer machine mode is still a VECTOR_TYPE tree.
gcc/tree-vect-loop.cc:8892#11 — Expanded TYPE_MODE non-VECTOR_TYPE fallback. All callers pass selected SLP vector operand/result types, validated as VECTOR_TYPE by vector type construction and TYPE_VECTOR_SUBPARTS. An emulated vector with an integer machine mode is still a VECTOR_TYPE tree.
gcc/tree-vect-loop.cc:8892#13 — The expanded VECTOR_MODE_P operand requires MODE_VECTOR_FRACT. This x86 build has MIN_MODE_VECTOR_FRACT=VOIDmode (_build/gcc/insn-modes.h:924-934), and get_related_vectype_for_scalar_type rejects fixed-point scalar elements at tree-vect-stmts.cc:13386-13392.
gcc/tree-vect-loop.cc:8892#15 — Expanded TYPE_MODE non-VECTOR_TYPE fallback. All callers pass selected SLP vector operand/result types, validated as VECTOR_TYPE by vector type construction and TYPE_VECTOR_SUBPARTS. An emulated vector with an integer machine mode is still a VECTOR_TYPE tree.
gcc/tree-vect-loop.cc:8892#17 — The expanded VECTOR_MODE_P operand requires MODE_VECTOR_UFRACT. This x86 build has MIN_MODE_VECTOR_UFRACT=VOIDmode (_build/gcc/insn-modes.h:924-934), and get_related_vectype_for_scalar_type rejects fixed-point scalar elements at tree-vect-stmts.cc:13386-13392.
gcc/tree-vect-loop.cc:8892#19 — Expanded TYPE_MODE non-VECTOR_TYPE fallback. All callers pass selected SLP vector operand/result types, validated as VECTOR_TYPE by vector type construction and TYPE_VECTOR_SUBPARTS. An emulated vector with an integer machine mode is still a VECTOR_TYPE tree.
gcc/tree-vect-loop.cc:8892#21 — The expanded VECTOR_MODE_P operand requires MODE_VECTOR_ACCUM. This x86 build has MIN_MODE_VECTOR_ACCUM=VOIDmode (_build/gcc/insn-modes.h:924-934), and get_related_vectype_for_scalar_type rejects fixed-point scalar elements at tree-vect-stmts.cc:13386-13392.
gcc/tree-vect-loop.cc:8892#23 — Expanded TYPE_MODE non-VECTOR_TYPE fallback. All callers pass selected SLP vector operand/result types, validated as VECTOR_TYPE by vector type construction and TYPE_VECTOR_SUBPARTS. An emulated vector with an integer machine mode is still a VECTOR_TYPE tree.
gcc/tree-vect-loop.cc:8892#25 — The expanded VECTOR_MODE_P operand requires MODE_VECTOR_UACCUM. This x86 build has MIN_MODE_VECTOR_UACCUM=VOIDmode (_build/gcc/insn-modes.h:924-934), and get_related_vectype_for_scalar_type rejects fixed-point scalar elements at tree-vect-stmts.cc:13386-13392.
gcc/tree-vect-loop.cc:8893#1 — This branch belongs to the MODE_VECTOR_BOOL test expanded from VECTOR_MODE_P on the preceding source line (confirmed by gcno block 6). MIN_MODE_VECTOR_BOOL=VOIDmode on x86; AVX512 masks instead use scalar integer modes.
gcc/tree-vect-loop.cc:8893#3 — This is the non-VECTOR_TYPE short circuit inside VECTOR_BOOLEAN_TYPE_P, not its element-is-Boolean test. All callers supply selected VECTOR_TYPE operands/results, even when their machine representation is a scalar integer mode.
gcc/tree-vect-loop.cc:8894#0 — unable: Tried mask relations and bitwise operations with SSE2, AVX2, AVX512, SSE without SSE2, and 32/64-bit word vectors with SIMD disabled. Ordinary word vectors have INTEGER_TYPE elements and short-circuit at 8893; SSE masks short-circuit at VECTOR_MODE_P; scalar-mode AVX512 truth vectors reach this line with one-bit elements. No nonvector-mode Boolean vector with precision greater than one reached this check.
gcc/tree-vect-loop.cc:8513#1 — The null loop_vinfo short circuit is excluded by vect_analyze_stmt: vectorizable_lc_phi is invoked only under is_a<loop_vec_info>(vinfo), with that object passed via as_a (tree-vect-stmts.cc:13158-13167).
gcc/tree-vect-loop.cc:8516#0 — unable: Tried nested last-value, invariant, Boolean, and integer reductions, explicit SSA loop-closed PHIs, and recognized integer/floating double reductions. Every one-argument PHI reaching this check had vect_internal_def. Successful ordinary double-reduction analysis resets its instance root to vect_internal_def at 7876-7880; mixed-width attempts failed earlier with "multiple types in nested loop".
gcc/tree-vect-loop.cc:8517#0 — unable: The 8516 operand never became true in nested reductions, fixed/runtime inner bounds, explicit SSA invariant/constant/comparison exit PHIs, or recognized double reductions. The instance-root normalization at 7876-7880 left the tested exit PHIs as vect_internal_def, so neither second-operand arm executed.
gcc/tree-vect-loop.cc:8517#1 — unable: The 8516 operand never became true in nested reductions, fixed/runtime inner bounds, explicit SSA invariant/constant/comparison exit PHIs, or recognized double reductions. The instance-root normalization at 7876-7880 left the tested exit PHIs as vect_internal_def, so neither second-operand arm executed.
gcc/tree-vect-loop.cc:8522#0 — unable: Tried explicit SSA exit PHIs forwarding external Boolean arguments, constants, and comparisons, with integer conversions and conditional selections, disabling copy propagation and loop invariant motion. The PHIs survived and reached LC analysis, but each external/constant child accepted the chosen vector type; internal children return true immediately from vect_maybe_update_slp_op_vectype.
gcc/tree-vect-loop.cc:8525#0 — unable: Ran LC-PHI invariant/constant/comparison cases both with and without dumps, including grouped Boolean uses and preserved SSA PHIs. No child type rejection occurred at 8522, so this diagnostic block was not entered.
gcc/tree-vect-loop.cc:8525#1 — unable: Ran LC-PHI invariant/constant/comparison cases both with and without dumps, including grouped Boolean uses and preserved SSA PHIs. No child type rejection occurred at 8522, so this diagnostic block was not entered.
gcc/tree-vect-loop.cc:8532#0 — unable: Tried nested Boolean reductions, last comparisons/loaded Booleans, explicit SSA exit PHIs with conversion and selection uses, and SSE2/AVX2/AVX512 targets. Validated LC PHIs and their children retained compatible vector types; no missed-mask-promotion case reached this rejection.
gcc/tree-vect-loop.cc:8536#0 — unable: Tried LC Boolean data and mask uses with reporting enabled and disabled. Analysis reached the conversion-compatibility check at 8532 but accepted it, leaving both dump arms unexecuted.
gcc/tree-vect-loop.cc:8536#1 — unable: Tried LC Boolean data and mask uses with reporting enabled and disabled. Analysis reached the conversion-compatibility check at 8532 but accepted it, leaving both dump arms unexecuted.

gcc/tree-vect-loop.cc:11777#2 — Assertion-failure edge: get_loop_body(loop) supplies blocks in that loop or a nested loop, and split_block preserves loop membership. The two nested-loop success arms are covered; an unrelated bb_loop would violate that invariant.
gcc/tree-vect-loop.cc:11788#1 — Loop vectorization runs after pass_tree_loop_init calls loop_optimizer_init and rewrite_into_loop_closed_ssa (tree-ssa-loop.cc:357-359), which establish dominators. Its analysis and transformations require and retain CDI_DOMINATORS through this call.
gcc/tree-vect-loop.cc:11850#2 — vect_find_stmt_data_reference rejects gimple_has_volatile_ops at tree-vect-data-refs.cc:5057 before a loop can be vectorized. Existing clobbers are removed at tree-vect-loop.cc:11464-11479; generated vector stores do not introduce volatile operands.
gcc/tree-vect-loop.cc:11855#0 — unable: Tried ordinary conditional stores and explicit GIMPLE NOPs and no-result GOMP_SIMD_LANE calls. NOPs disappeared before sinking; the no-result call caused data-reference analysis to reject the loop. All statements reaching this check still had an LHS.
gcc/tree-vect-loop.cc:11859#0 — After the preceding VDEF/volatile rejection, value-producing statements in valid SSA have SSA_NAME results. Memory LHS statements have a VDEF and stop at 11849; non-SSA clobbers are explicitly removed at 11464-11479 before sinking.
gcc/tree-vect-loop.cc:11879#0 — unable: Compiled conditional, aliasing, shared-producer, and outer-vectorized nested loops with -g, with SLP both enabled and disabled. Debug statements survived in the dumps, but scanned immediate uses were non-debug; dead scalar producers were removed or debug binds reset before this use walk.
gcc/tree-vect-loop.cc:11891#2 — unable: Tried aliasing and restrict stores, overlapping and ordered loads, shared producers, multiple masks, and explicit GIMPLE stores. Loads reaching this condition used the same virtual memory version as last_store; backward scanning stopped at intervening VDEFs at 11849.
gcc/tree-vect-loop.cc:11891#4 — unable: Tried aliasing and restrict stores, overlapping and ordered loads, shared producers, multiple masks, and explicit GIMPLE stores. No differing-VUSE load passed the producer-use checks; memory-writing statements stopped backward scanning at 11849, so the whole mismatch condition never became true.
gcc/tree-vect-loop.cc:11933#0 — On x86 the reachable callers at 1047 and 1129 run during analysis, before vect_prepare_for_masked_peels sets MASK_SKIP_NITERS at tree-vect-loop-manip.cc:3000. The only later caller is vect_rgroup_iv_might_wrap_p, whose WHILE_ULT/length-control callers are unavailable on this backend; AVX512 uses its separate control builder.
gcc/tree-vect-loop.cc:11937#0 — The enclosing niters_skip test cannot be true on this x86 call path: analysis calls precede vect_prepare_for_masked_peels, and transformation-time calls require unsupported WHILE_ULT or length controls. Constant alignment offsets did not change this ordering.
gcc/tree-vect-loop.cc:11937#1 — The enclosing niters_skip test cannot be true on this x86 call path: analysis calls precede vect_prepare_for_masked_peels, and transformation-time calls require unsupported WHILE_ULT or length controls. Runtime alignment did not change this ordering.
gcc/tree-vect-loop.cc:11965#0 — The function is called only from length-control costing (4306) and the WHILE_ULT/length control constructor (tree-vect-loop-manip.cc:1045). This x86 build has no WHILE_ULT or length-memory optabs; AVX512 selects vect_set_loop_condition_partial_vectors_avx512 at 1588 instead.
gcc/tree-vect-loop.cc:11965#1 — The function is called only from length-control costing (4306) and the WHILE_ULT/length control constructor (tree-vect-loop-manip.cc:1045). This x86 build has no WHILE_ULT or length-memory optabs; AVX512 selects vect_set_loop_condition_partial_vectors_avx512 at 1588 instead.
gcc/tree-vect-loop.cc:11972#0 — The containing function has no reachable caller on this x86 backend: WHILE_ULT/length optabs are absent (_build/gcc/insn-opinit.cc:3550), and AVX512 controls are constructed by a different function that does not call this helper.
gcc/tree-vect-loop.cc:11972#1 — The containing function has no reachable caller on this x86 backend: WHILE_ULT/length optabs are absent (_build/gcc/insn-opinit.cc:3550), and AVX512 controls are constructed by a different function that does not call this helper.
gcc/tree-vect-loop.cc:9519#0 — Assertion-failure edge. At 9787-9789 the caller computes candidate_nivs as least_common_multiple(group_sizep,const_nunits)/const_nunits with positive lane counts. This quotient cannot be zero; repeated-induction tests execute the successful check.
gcc/tree-vect-loop.cc:9520#0 — Assertion-failure edge excluded by the explicit candidate_nivs < nivs guard at 9790 immediately before the sole call to this helper.
gcc/tree-vect-loop.cc:9524#0 — Assertion-failure edge excluded by group_size % const_nunits == 0 at 9784. In this arm nivs=lcm(group_size,const_nunits)/const_nunits=group_size/const_nunits, so nivs*const_nunits equals group_size.
gcc/tree-vect-loop.cc:8943#3 — The default/gcc_unreachable switch arm. The caller handles additive induction separately at 9584 and validates the nonlinear opcode in its earlier switch before calling at 9418. Multiplication, negation, and both shifts execute all three valid dispatch arms in the tests.
gcc/tree-vect-loop.cc:8990#0 — Assertion-failure edge requiring a nonconstant poly_uint64. This build defines NUM_POLY_INT_COEFFS as 1 (_build/gcc/insn-modes.h:979), so every such lane count is constant.
gcc/tree-vect-loop.cc:5171#1 — Non-VECTOR_TYPE short circuit inside VECTOR_BOOLEAN_TYPE_P. Both callers supply vector accumulator definitions and selected vector reduction types; vector construction/TYPE_VECTOR_SUBPARTS in the callers already require VECTOR_TYPE.
gcc/tree-vect-loop.cc:5171#5 — Non-VECTOR_TYPE fallback inside TYPE_MODE(TREE_TYPE(vec_def)). This operand is evaluated only after VECTOR_BOOLEAN_TYPE_P has established that this same type is a Boolean VECTOR_TYPE.
gcc/tree-vect-loop.cc:5171#6 — Assertion-failure edge for a Boolean vector not represented by MODE_VECTOR_INT. Reusable-accumulator analysis rejects that representation at 5069-5071, and reduction epilogue construction converts scalar-mode truth vectors to integer data vectors at 5649-5661 before splitting.
gcc/tree-vect-loop.cc:5181#1 — Non-VECTOR_TYPE fallback in TYPE_MODE(vectype). vectype is a selected vector reduction type supplied by get_related_vectype_for_scalar_type or build_vector_type in the two callers; TYPE_VECTOR_SUBPARTS(vectype) is already used at 5175.
gcc/tree-vect-loop.cc:5191#1 — Non-VECTOR_TYPE fallback in TYPE_MODE(TREE_TYPE(new_temp)). new_temp starts as the vector accumulator, and each iteration replaces it with gimple_build using the selected vector type.
gcc/tree-vect-loop.cc:5192#1 — Non-VECTOR_TYPE fallback in TYPE_MODE(vectype1). get_related_vectype_for_scalar_type at 5181 constructs the vector type for this extraction; it does not return a scalar type.
gcc/tree-vect-loop.cc:5218#0 — The first TYPE_MODE expansion evaluates the last call argument, TYPE_MODE(eltype). Its VECTOR_TYPE arm cannot hold: eltype is created by build_nonstandard_integer_type(bitsize,1) at 5216. The exercised fallback takes branch 1 here.
gcc/tree-vect-loop.cc:5218#3 — The second TYPE_MODE expansion is TYPE_MODE(etype). Its non-VECTOR_TYPE fallback cannot hold because etype is explicitly build_vector_type(eltype,2) at 5217. The exercised fallback takes branch 2 here.
gcc/tree-vect-loop.cc:5218#4 — Assertion-failure edge requiring a missing integer extraction handler. The x86 reduction split/accumulator types provide the low/high extraction required at 5185-5187; cascaded byte reductions exercise the punning fallback with supported integer extraction, taking branch 5.
gcc/tree-vect-loop.cc:4666#0 — Requires a variable-length vector mode, but this x86 build defines NUM_POLY_INT_COEFFS=1 (_build/gcc/insn-modes.h:979). GET_MODE_NUNITS(mode).is_constant therefore always succeeds.
gcc/tree-vect-loop.cc:944#1 — vect_analyze_loop_2 explicitly sets CAN_USE_PARTIAL_VECTORS_P=false for uncounted loops at 2174-2175. Both callers of this precision helper are inside partial-mask/length verification, gated by that flag at 2393.
gcc/tree-vect-loop.cc:906#1 — The loop cannot finish successfully on this x86 backend. vect_verify_full_masking builds a nonempty rgc_vec containing populated mask groups (1010-1032), and the first populated group returns false because no WHILE_ULT optab exists. AVX512 masking is checked separately.
gcc/tree-vect-loop.cc:908#3 — Requires direct_internal_fn_supported_p(IFN_WHILE_ULT,...) to succeed. No WHILE_ULT pattern is present in this x86 build; _build/gcc/insn-opinit.cc:3550 also reports no while/length optabs. AVX512 mask generation uses its separate verification and construction paths.


## r0 CLI loop-analysis branches (2026-10-20)

Validated test_r0_temp.py: 24 passed; 17 of the 40 requested branches taken. Remaining branches follow. Entries marked unable describe unsuccessful input searches, not impossibility claims.

gcc/tree-vect-loop.cc:558#0 — vect_analyze_loop_form first calls vec_init_loop_exit_info and returns when no exit exists; vect_get_loop_niters is only called after a non-null exit has been selected.

gcc/tree-vect-loop.cc:581#2 — number_of_iterations_exit_assumptions returns true only after constructing a concrete niter from analyzable affine IVs or a recognized bit-count recurrence; unsupported/undetermined IVs return false before this operand.

gcc/tree-vect-loop.cc:588#1 — successful number_of_iterations_exit_assumptions always initializes may_be_zero to boolean_false_node or a constructed boolean expression; it does not return a null may_be_zero.

gcc/tree-vect-loop.cc:597#1 — successful number_of_iterations_exit_assumptions always supplies a non-null assumptions tree; its affine analysis initializes boolean_true_node and the bit-count handlers also assign a boolean node.

gcc/tree-vect-loop.cc:628#1 — niter was copied from the successful iteration descriptor at line 586; that descriptor has a non-null iteration tree, and the intervening conditional rewrite also constructs a non-null tree.

gcc/tree-vect-loop.cc:628#3 — line 581 already rejects chrec_contains_undetermined(niter_desc.niter); the intervening rewrite uses that known tree and ordinary boolean/integer expressions, so it cannot introduce an undetermined CHREC.

gcc/tree-vect-loop.cc:628#5 — the final false arm requires either null niter or an undetermined CHREC, both excluded by the successful iteration descriptor and line 581 before reaching this repeated check.

gcc/tree-vect-loop.cc:634#0 — unable: tried 700 modular do-while loops across signed/unsigned narrow and ordinary integer types, varying steps/comparisons and related endpoints, plus preserved SSA counts, boolean bounds, and guarded one-iteration loops. Constant counts folded before this check; none first became constant only when adding one here.

gcc/tree-vect-loop.cc:682#3 — the successful number_of_iterations_exit_assumptions path constructs a concrete iteration expression; simple_iv_with_niters rejects undetermined evolutions and the bit-count alternatives only succeed after constructing their count.

gcc/tree-vect-loop.cc:791#0 — this is the assertion-failure edge: loop->num_nodes is maintained by loop discovery/fixup, and dfs_enumerate_from uses the same loop-membership predicate to enumerate that loop. A valid initialized loop has matching counts.

gcc/tree-vect-loop.cc:830#0 — the matching compiler-generated GOMP_SIMD_LANE call carries the OpenMP if condition as a boolean. Zero and SSA conditions take line 827; the remaining constant is nonzero, so integer_nonzerop holds.

gcc/tree-vect-loop.cc:370#1 — new_stmt_vec_info initializes header PHIs to vect_unknown_def_type. Classification as vect_reduction_def occurs in the second scan, after this first scan; an inner PHI preclassified by outer double-reduction analysis is vect_nested_cycle instead.

gcc/tree-vect-loop.cc:370#3 — new_stmt_vec_info initializes header PHIs to vect_unknown_def_type. vect_double_reduction_def is assigned in the second scan to the outer reduction; the inner PHI that can be visited afterward is assigned vect_nested_cycle, not vect_double_reduction_def.

gcc/tree-vect-loop.cc:384#1 — analyze_scalar_evolution on a valid PHI result returns a tree: unknown analysis is replaced by the original SSA name in analyze_scalar_evolution_1, rather than returning null.

gcc/tree-vect-loop.cc:393#1 — this short-circuit edge requires the null access_fn case of the enclosing condition. analyze_scalar_evolution preserves the PHI SSA name when its evolution is unknown, so the earlier access_fn check cannot be false.

gcc/tree-vect-loop.cc:400#0 — this assertion fails only if an accepted induction has no base. vect_is_simple_iv_evolution assigns the initial-condition tree, and vect_is_nonlinear_iv_evolution assigns the valid preheader PHI argument before either returns true.

gcc/tree-vect-loop.cc:402#0 — this assertion fails only if an accepted induction has no step. The simple-IV helper first rejects null evolution_part; all successful simple and nonlinear-IV paths assign a non-null evolution part.

gcc/tree-vect-loop.cc:425#1 — virtual PHI results are skipped at line 366 before any worklist insertion; this assertion only receives the nonvirtual PHIs placed on that worklist.

gcc/tree-vect-loop.cc:425#2 — every worklist PHI is explicitly set to vect_unknown_def_type at line 377 before being queued. Reduction processing changes its own popped PHI and reduction statements (or PHIs in the separate inner loop), not another pending same-loop PHI.

gcc/tree-vect-loop.cc:862#1 — reduc_infos elements are inserted as freshly allocated new vect_reduc_info_s objects in tree-vect-slp.cc; there is no null insertion or clearing of an individual element before this destructor. Allocation failure does not return a null element.

gcc/tree-vect-loop.cc:237#0 — vect_analyze_loop_form rejects headers whose predecessor count is not two at line 1575; it also checks the inner loop recursively. Valid SSA PHIs have one argument per incoming edge, so the analyzed header PHI has exactly two arguments.

gcc/tree-vect-loop.cc:189#0 — unable: tried coupled polynomial inductions x+=y/y+=constant, signed and unsigned recurrences, and nested outer-loop inductions. SCEV left the changing step as an SSA name rather than supplying a polynomial CHREC as evolution_part; the input was rejected later as an unknown step.

gcc/tree-vect-loop.cc:208#1 — unable: tried runtime integer, float, double, long-double, pointer and complex induction steps, including complex GIMPLE starting at loop optimization. Complex/vector scalar evolutions remain symbolic, pointer steps are integral, and the nonintegral steps that reached this operand were real floating types.



## r0 CLI data-reference branches (2026-10-20)

Validated test_r0_temp.py with agent-target-check: 7 passed, 14/44 requested branches taken. The remaining 30 branches are recorded below; two entries marked unable describe unsuccessful searches rather than impossibility claims.

gcc/tree-vect-data-refs.cc:1396#1 — STMT_VINFO_GROUPED_ACCESS first tests stmt_info->dr_aux.dr. Both callers supply a real data reference: vect_analyze_data_refs_alignment iterates datarefs, and vect_slp_analyze_node_alignment obtains the first reference of a load/store group. The null-reference short circuit cannot hold.

gcc/tree-vect-data-refs.cc:1403#1 — The first vf.is_constant() test cannot fail: this x86 build defines NUM_POLY_INT_COEFFS=1 in _build/gcc/insn-modes.h:979, so every poly_uint64 VF is constant.

gcc/tree-vect-data-refs.cc:1403#2 — The second !vf.is_constant() test cannot hold with NUM_POLY_INT_COEFFS=1. Non-power-of-two early-break groups reach this operand but take its false short circuit.

gcc/tree-vect-data-refs.cc:1403#4 — The align_factor_c power-of-two operand is guarded by !vf.is_constant(). NUM_POLY_INT_COEFFS=1 makes that guard false on this backend.

gcc/tree-vect-data-refs.cc:1403#5 — This is the other arm of the align_factor_c power-of-two operand, also excluded by the preceding !vf.is_constant() guard in this fixed-size x86 build.

gcc/tree-vect-data-refs.cc:1431#0 — The x86 preferred alignment and any early-break VF product are poly_uint64<1> constants. vector_alignment.is_constant therefore always succeeds.

gcc/tree-vect-data-refs.cc:1437#0 — Assertion-failure edge. The !loop arm is basic-block reference analysis; dr_analyze_innermost represents these references with zero step. Loop references use the other arm.

gcc/tree-vect-data-refs.cc:1524#1 — unable: Tried private/public/external arrays with explicit low alignment, shifted array pointers with forward propagation disabled, ordinary and reverse loops, and vector epilogues with alignment peeling disabled. Successful and refused forced-alignment calls executed, but this specific short-circuit edge remained untaken.

gcc/tree-vect-data-refs.cc:1548#0 — known_misalignment cannot fail for poly_int<1>. Its can_align_p helper only checks coefficients with indices 1 through N-1; with NUM_POLY_INT_COEFFS=1 that loop is empty and returns true.

gcc/tree-vect-data-refs.cc:1550#0 — The enclosing failure of known_misalignment at 1548 is excluded by can_align_p for N=1; the diagnostic body cannot be entered.

gcc/tree-vect-data-refs.cc:1550#1 — The enclosing failure of known_misalignment at 1548 is excluded by can_align_p for N=1, regardless of whether dumps are requested.

gcc/tree-vect-data-refs.cc:1247#1 — Null dr_aux.dr short circuit inside STMT_VINFO_GROUPED_ACCESS. dr_misalignment receives a real dr_vec_info from data-reference analysis; its statement retains that data reference.

gcc/tree-vect-data-refs.cc:1256#0 — Assertion-failure edge. vect_analyze_data_ref_accesses sorts group members by constant DR_INIT and makes the lowest-addressed member the group first element, so diff cannot be negative.

gcc/tree-vect-data-refs.cc:1261#0 — Assertion-failure edge. Loop alignment analysis initializes the first reference of every group; BB instance alignment initializes or re-analyzes that reference before access alignment is queried. Group members are redirected to that initialized first reference at 1249-1257.

gcc/tree-vect-data-refs.cc:1283#1 — Requires target_alignment.is_constant() to fail. This build has NUM_POLY_INT_COEFFS=1, so every stored target alignment is constant.

gcc/tree-vect-data-refs.cc:1283#2 — Requires known_misalignment to fail. For poly_int<1>, can_align_p has no nonconstant coefficients to check and always returns true.

gcc/tree-vect-data-refs.cc:1283#4 — The whole rejection condition requires a nonconstant target alignment or failed known_misalignment. Both are excluded for N=1 on this backend.

gcc/tree-vect-data-refs.cc:1623#1 — Requires nonconstant target_alignment; NUM_POLY_INT_COEFFS=1 excludes it in this x86 build.

gcc/tree-vect-data-refs.cc:1623#2 — Requires failed known_misalignment. The negative-stride offset and target alignment have only one coefficient; can_align_p always succeeds for N=1.

gcc/tree-vect-data-refs.cc:1623#4 — The whole rejection condition requires nonconstant alignment or unknown constant-offset misalignment, both excluded by the fixed-size poly_int<1> representation.

gcc/tree-vect-data-refs.cc:1160#1 — Null data-reference short circuit. vect_gather_slp_loads only collects nodes whose representative has a read reference. BB load construction requires grouped references, and vect_slp_analyze_node_alignment already dereferences their first group reference before this function is called.

gcc/tree-vect-data-refs.cc:1160#2 — Requires an ungrouped BB load node. vect_build_slp_tree matches mark ungrouped ordinary BB loads as external/unvectorizable at tree-vect-slp.cc:1304-1327; instance alignment at tree-vect-data-refs.cc:3023-3025 also requires the first group element before dependence analysis.

gcc/tree-vect-data-refs.cc:1160#4 — Whole !STMT_VINFO_GROUPED_ACCESS true arm is excluded by BB load construction and the preceding instance-alignment pass, which requires and uses the first group reference.

gcc/tree-vect-data-refs.cc:1656#1 — The first short-circuit pair on this line tests DR_TARGET_ALIGNMENT(dr_info).is_constant(). NUM_POLY_INT_COEFFS=1 makes it true for every x86 target alignment.

gcc/tree-vect-data-refs.cc:1683#1 — Null-reference short circuit in STMT_VINFO_GROUPED_ACCESS. vect_relevant_for_alignment_p is passed the dr_vec_info of an actual reference from the loop datarefs vector.

gcc/tree-vect-data-refs.cc:1696#1 — Null-reference short circuit in the repeated STMT_VINFO_GROUPED_ACCESS macro. The same real reference was already supplied to this function and checked at 1683; neither its dr pointer nor statement changes between these checks.

gcc/tree-vect-data-refs.cc:1708#0 — Vector data-reference analysis only reaches these alignment queries after obtaining a supported scalar vector element type. Such x86 integer, pointer, and floating element types have a constant TYPE_SIZE fitting unsigned HOST_WIDE_INT; variable-sized aggregate references fail vector-type selection first.

gcc/tree-vect-data-refs.cc:977#0 — Assertion-failure edge. vect_gather_slp_loads only inserts nodes with DR_IS_READ on their representative; the scalar statements of an accepted load node are matched loads, so its first scalar access is also a read.

gcc/tree-vect-data-refs.cc:981#0 — unable: Tried permuted, repeated, gapped and mixed-width loads, cyclic PHI graphs, and structured/global array references. Load-node scalar statement vectors remained non-null; the explicit null slots found in the source belong to synthesized reduction/conversion nodes, and the load-layout optimizer describes null load lanes as future work at tree-vect-slp.cc:8098-8105.

gcc/tree-vect-data-refs.cc:1019#0 — All callers here use BB references. dr_analyze_indices returns an empty access_fns vector when nest is null (tree-data-ref.cc:1326-1333). initialize_data_dependence_relation then returns chrec_known for disproved aliasing or chrec_dont_know for zero dimensions (3193-3217), never NULL_TREE. The preceding 1017 test removes chrec_known, so dep must equal chrec_dont_know here.


gcc/tree-vect-data-refs.cc:3631#1 — Requires a scalar byte size that is not an unsigned HOST_WIDE_INT constant. vect_analyze_data_refs obtains a supported vector element type first; unsupported or variable-sized aggregate references fail there or are marked unvectorizable before grouping.

gcc/tree-vect-data-refs.cc:3632#1 — Requires the other scalar byte size not to fit unsigned HOST_WIDE_INT. Both references passed vector-type selection and the vectorizable-statement checks; supported x86 scalar element sizes are small positive integer constants.

gcc/tree-vect-data-refs.cc:3646#1 — dr_analyze_innermost constructs DR_INIT from ssize_int(pbytepos) and constant ssizetype offsets returned by split_constant_offset (tree-data-ref.cc:1228-1237). On this x86 build these are signed constants no wider than HOST_WIDE_INT, so tree_fits_shwi_p succeeds.

gcc/tree-vect-data-refs.cc:3647#1 — The second DR_INIT has the same construction as the first: a sum of constant ssizetype byte offsets. With this build's 64-bit HOST_WIDE_INT and fixed-size poly_int<1>, that constant fits signed HOST_WIDE_INT.

gcc/tree-vect-data-refs.cc:3653#1 — unable: Tried SIMD private scalars and arrays, linear SIMD clone calls, and constant-offset accesses to a private scalar. Matching lane references retained the lane flag on both statements; ordinary references did not produce a pair with the same base, offset, type and step and only the first lane flag set.

gcc/tree-vect-data-refs.cc:3662#1 — Assertion-failure edge. dr_group_sort_cmp orders references with matching group/base/offset/readness/size/step by DR_INIT; the grouping loop therefore cannot have init_a greater than init_b.

gcc/tree-vect-data-refs.cc:3662#3 — Assertion-failure edge. The previous reference lies between the first and current reference in the sorted datarefs_copy array, so init_a cannot exceed init_prev.

gcc/tree-vect-data-refs.cc:3662#4 — Assertion-failure edge. Within this sorted run init_prev cannot exceed init_b; the comparator sorts DR_INIT before using statement UIDs to break ties.

gcc/tree-vect-data-refs.cc:3669#0 — Assertion-failure edge. For equal DR_INIT, dr_group_sort_cmp sorts by increasing gimple_uid. Distinct data references come from distinct statements, so a duplicate access cannot have a UID no greater than its predecessor.

gcc/tree-vect-data-refs.cc:3678#1 — Requires a zero-byte scalar access. References must already have a supported scalar vector element type from vect_analyze_data_refs; empty aggregates and zero-length arrays have no such type and are rejected before this check.

gcc/tree-vect-data-refs.cc:3509#1 — A valid scalar memory assignment has GIMPLE_SINGLE_RHS and returns at 3505-3506. The remaining data-reference statements are calls: vect_find_stmt_data_reference rejects calls other than internal MASK_LOAD/MASK_STORE at 5088-5101. Thus call1 cannot be null here.

gcc/tree-vect-data-refs.cc:3509#3 — vect_find_stmt_data_reference rejects every non-internal call that has a data reference before the statement enters the grouping vector (5088-5101). Any call1 reaching this point is internal.

gcc/tree-vect-data-refs.cc:3509#5 — The whole call1/internal-call condition cannot be false: scalar memory assignments returned at 3505, and the data-reference collector admits only internal MASK_LOAD/MASK_STORE calls.

gcc/tree-vect-data-refs.cc:3513#2 — Requires a non-internal call2. vect_find_stmt_data_reference rejects non-internal calls with data references at 5088-5101, before can_group_stmts_p is called.

gcc/tree-vect-data-refs.cc:3516#2 — Requires an internal function other than MASK_LOAD or MASK_STORE. vect_find_stmt_data_reference explicitly rejects such calls at 5088-5101.

gcc/tree-vect-data-refs.cc:3518#0 — Both calls must be MASK_LOAD or MASK_STORE, and the caller at 3620 rejects differing DR_IS_READ values before can_group_stmts_p. A masked load and masked store therefore cannot reach this comparison together.

gcc/tree-vect-data-refs.cc:3442#0 — The datarefs vector contains distinct data_reference allocations, one per accepted statement. datarefs_copy inserts each once, and GCC's sorting networks and mergesort compare distinct entries, so the comparator is not called with identical data references.

gcc/tree-vect-data-refs.cc:3350#2 — Failed loop-reference analysis with null DR_STEP is rejected by vect_analyze_data_refs at 5249-5291 unless it can become a gather/scatter. Accepted gather/scatter references return at 3344 before this check.

gcc/tree-vect-data-refs.cc:3352#0 — The enclosing loop_vinfo && !step condition cannot hold: failed references are rejected during vect_analyze_data_refs, while successful gather/scatter fallbacks return at 3344.

gcc/tree-vect-data-refs.cc:3352#1 — The enclosing null-step failure path is excluded by earlier data-reference analysis and the gather/scatter early return at 3344, regardless of whether diagnostics are requested.

gcc/tree-vect-data-refs.cc:3422#1 — vect_analyze_data_refs sets STMT_VINFO_STRIDED_P for every nonconstant loop DR_STEP at 5335-5343; basic-block references have constant zero step. Gather/scatter references return earlier, so this nonconstant-step path cannot have an unset strided flag.

gcc/tree-vect-data-refs.cc:3422#3 — Null dr_aux.dr edge inside STMT_VINFO_GROUPED_ACCESS. This function is called with a real dr_vec_info from the datarefs vector and already reads that same data reference at entry; its statement retains dr_aux.dr.

gcc/tree-vect-data-refs.cc:3862#0 — Assertion-failure edge. vect_prune_runtime_alias_test_list redirects each grouped reference to DR_GROUP_FIRST_ELEMENT at 4224-4240 before calling vect_vfa_access_size at 4255-4256.

gcc/tree-vect-data-refs.cc:3868#0 — Requires dr_explicit_realign_optimized from vect_supportable_dr_alignment. That result requires can_implement_p(vec_realign_load_optab, mode); the x86 machine descriptions provide no vec_realign_load pattern.

gcc/tree-vect-data-refs.cc:3868#2 — The whole explicit-realignment condition cannot succeed on this x86 backend: there is no vec_realign_load optab implementation, so vect_supportable_dr_alignment cannot return dr_explicit_realign_optimized.

gcc/tree-vect-data-refs.cc:3958#1 — unable: Tried conditional struct-array dependences and nested sum/difference, permuted and shifted matrix subscripts, including zero-distance/self-distance cases. Outer-loop cases were rejected with runtime alias check not supported for outer loop; pruning saw only nonzero distances in the accepted inner-loop cases.

gcc/tree-vect-data-refs.cc:3958#3 — unable: Tried forward/backward object accesses and nested matrices with positive and negative offsets in each dimension. Negative inner components occurred in outer-loop distance vectors, but those loops failed the outer-loop runtime-alias check before reaching dependence_distance_ge_vf.

gcc/tree-vect-data-refs.cc:3959#1 — unable: Tried reversed object-array dependences, reverse accesses and nested matrices with opposite dependence directions. Single-loop reversed dependences were handled without adding a runtime check; outer-loop candidates were rejected before alias pruning, leaving this reversed-distance short circuit untaken.

gcc/tree-vect-data-refs.cc:3133#1 — A signed constant step with a non-element-sized remainder already returns at 3110-3117. Nonconstant steps can call group analysis only with STMT_VINFO_GROUPED_ACCESS set (3421-3423), which bypasses the enclosing !DR_GROUP_FIRST_ELEMENT block. Thus this second remainder test cannot fail.

gcc/tree-vect-data-refs.cc:3182#0 — Assertion-failure edge. Group construction sorts constant offsets, and the duplicate-access fixup at 3749-3796 splits duplicate DR_INIT entries into separate groups before vect_analyze_group_access_1 walks their members.

gcc/tree-vect-data-refs.cc:3194#1 — unable: Tried signed-boundary and UINT_MAX-exceeding byte/element offsets, runtime strides, and duplicate-store group splitting. The earlier grouping checks split distant references before this guard; remaining group gaps were positive, so diff < 1 was not reached.

gcc/tree-vect-data-refs.cc:3194#2 — unable: Tried offsets of 2^32, 2^32+1, signed HOST_WIDE_INT boundaries and near-ULONG_MAX values. Group construction rejects adjacent gaps above MAX_BITSIZE_MODE_ANY_MODE/BITS_PER_UNIT (128 bytes here), so these inputs split into small groups before diff > UINT_MAX could hold.

gcc/tree-vect-data-refs.cc:3201#0 — unable: Tried extreme constant offsets and duplicate group fixups with detailed dumps. The invalid-gap condition at 3194 remained false because distant accesses split during group construction, so the diagnostic body was never entered.

gcc/tree-vect-data-refs.cc:3201#1 — unable: Repeated the extreme-offset and duplicate-store cases without dump flags. Their groups still had representable positive gaps, preventing entry to the invalid-gap diagnostic block at 3201.

gcc/tree-vect-data-refs.cc:3294#3 — Requires a write group with slp_impossible set. Only a gap sets that flag (3207-3210), and a write group immediately returns false at 3211-3216. Group construction forbids mixing read and write references, so no such write group reaches 3294.

Requested SLP dependence and alignment edges (test_r0_temp.py):

gcc/tree-vect-data-refs.cc:875#2 — Every call to vect_slp_analyze_data_ref_dependence has a write reference: store analysis supplies a store as dra; load analysis compares its load only against statements with a VDEF or the instance's stores (969-1092). Thus both DR_IS_READ operands cannot be true.

gcc/tree-vect-data-refs.cc:880#1 — This is the null dr_aux.dr operand of STMT_VINFO_GROUPED_ACCESS (tree-vectorizer.h:1755). dr_info_a comes from lookup_dr(dra), where dra is the real data reference of an SLP memory statement; vect_analyze_data_refs attached that reference before SLP discovery.

gcc/tree-vect-data-refs.cc:880#3 — The first reference is an SLP store or load. Store roots are built from grouped_stores; BB SLP discovery rejects ungrouped loads at tree-vect-slp.cc:1304-1328 (they become external operands). Pattern store fixup preserves the original store's group. Hence dra retains DR_GROUP_FIRST_ELEMENT.

gcc/tree-vect-data-refs.cc:882#0 — A same-group pair here would have to be two stores: grouping refuses mixed read/write references, and all callers include a write. Group construction requires matching bases, offsets and element sizes, adjacent store offsets, and splits duplicate offsets (3552-3796). Distinct members are disjoint, so dr_may_alias_p rejects them and the chrec_known return at 868 precedes this test; identical references return at 871.

gcc/tree-vect-data-refs.cc:886#1 — vect_slp_analyze_instance_dependence is called only from BB analysis (tree-vect-slp.cc:10486). dr_analyze_indices returns immediately with zero access functions when nest is null (tree-data-ref.cc:1330-1338). initialize_data_dependence_relation therefore returns chrec_known for disjoint references or chrec_dont_know for potentially overlapping references (3193-3219, 3547-3572). chrec_known already returned at 868, so this condition cannot be false. Tried preserved pointer and global-array store/load dependencies with -fgimple and startwith("slp"); both confirmed the unknown-dependence path.

gcc/tree-vect-data-refs.cc:893#0 — The definite-dependence diagnostic requires the false arm at 886. BB references have zero access functions (tree-data-ref.cc:1330-1338), forcing potentially overlapping initialized relations to chrec_dont_know; independent relations return at 868. Preserved GIMPLE store/load dependencies with detailed dumps still take 888 instead.

gcc/tree-vect-data-refs.cc:893#1 — The same zero-access-function guard prevents the else block at 893 regardless of dump settings. Tried the preserved GIMPLE dependencies with no dump flags as well as detailed dumps.

gcc/tree-vect-data-refs.cc:911#0 — Assertion-failure edge: vect_slp_analyze_instance_dependence calls this function only for slp_inst_kind_store, whose scalar root statements are stores. vect_find_last_scalar_stmt_in_slp selects a member of that store group, so its data reference is a write.

gcc/tree-vect-data-refs.cc:936#0 — Assertion-failure edge: pass_slp_vectorize::execute clears statement visited flags (tree-vectorizer.cc:1552-1568). The dependence checker sets a store instance's flags only after store dependence analysis succeeds (1122) and clears them before returning (1142), including when load analysis fails. Thus a visited store cannot enter this walk.

gcc/tree-vect-data-refs.cc:944#0 — The only relations this BB analysis can initialize are chrec_known or chrec_dont_know: dr_analyze_indices leaves BB references with zero access functions, and initialize_data_dependence_relation checks for zero dimensions before constructing a definite relation. chrec_known continues at 942; all remaining relations equal chrec_dont_know.

gcc/tree-vect-data-refs.cc:819#0 — Assertion-failure edge: compute_all_dependences returns false only when the reference count exceeds param_loop_max_datarefs_for_datadeps (tree-data-ref.cc:5825-5835). Loop reference collection rejects that same excess before analysis, at tree-vect-loop.cc:2048-2054.

gcc/tree-vect-data-refs.cc:3004#1 — All assignments that clear STMT_VINFO_VECTORIZABLE in data-reference analysis are guarded by is_a<bb_vec_info> (3156-3161, 3809-3814, 5279-5285, 5315-5321, 5410-5416). The corresponding loop cases fail analysis instead. This function accepts loop_vec_info and runs only after successful reference/access analysis.

gcc/tree-vect-data-refs.cc:3006#1 — Null dr_aux.dr operand of STMT_VINFO_GROUPED_ACCESS. This loop iterates actual LOOP_VINFO_DATAREFS, obtains their dr_vec_info through lookup_dr, and those references were attached to their statements during successful vect_analyze_data_refs (5244-5246). They cannot be null here.

gcc/tree-vect-data-refs.cc:3066#0 — vect_slp_analyze_node_alignment (3020-3049) has exactly one return, return true. Its negation can never enter this failure arm.

gcc/tree-vect-data-refs.cc:3070#2 — Requires !vect_slp_analyze_node_alignment to be true. The callee unconditionally returns true at 3049, so this operand cannot hold even for store instances.

gcc/tree-vect-data-refs.cc:3070#4 — The complete condition cannot be true: its second operand negates vect_slp_analyze_node_alignment, whose only return is true (3049).


Store vectorization, lines 8175-8539 (test_r0_temp.py):

tests run: test_r0_temp.py -> 57 passed, 0 failed, 0 errors; target branches taken: 32/100. Coverage measured with TESTGEN_GCOV=/usr/bin/gcov-11. Rejection tests deliberately assert the GIMPLE frontend's specific RTL expansion error and, with reports enabled, the preceding vectorizer rejection diagnostic.

gcc/tree-vect-stmts.cc:8175#0 — vect_slp_analyze_bb_1 marks every internal SLP statement relevant before operation analysis (tree-vect-slp.cc:10499-10500); loop stores are marked relevant by the loop relevance pass. Store transformation uses the same analyzed statement, so the irrelevant operand cannot hold.

gcc/tree-vect-stmts.cc:8175#2 — vect_slp_analyze_bb_1 marks every internal SLP statement relevant before operation analysis (tree-vect-slp.cc:10499-10500); loop stores are marked relevant by the loop relevance pass. Store transformation uses the same analyzed statement, so the irrelevant operand cannot hold.

gcc/tree-vect-stmts.cc:8175#3 — vect_slp_analyze_bb_1 marks every internal SLP statement relevant before operation analysis (tree-vect-slp.cc:10499-10500); loop stores are marked relevant by the loop relevance pass. Store transformation uses the same analyzed statement, so the irrelevant operand cannot hold.

gcc/tree-vect-stmts.cc:8179#1 — Analysis supplies a non-null cost_vec. Transformation calls this routine only for store_vec_info_type (13251-13253), assigned after successful analysis of an internal store definition. Thus a non-internal definition cannot reach this test with cost_vec null.

gcc/tree-vect-stmts.cc:8194#1 — GIMPLE represents pointer dereferences with MEM_REF. The GIMPLE frontend unary-* parser also calls build_simple_mem_ref_loc (gimple-parser.cc:1235); accepted store assignments cannot retain INDIRECT_REF.

gcc/tree-vect-stmts.cc:8212#1 — vect_find_stmt_data_reference (tree-vect-data-refs.cc:5085-5096) admits only MASK_LOAD/MASK_STORE internal memory calls. Of these only MASK_STORE is an internal store, and it has mask argument 2; unmasked store-lanes/scatter IFNs are rejected earlier.

gcc/tree-vect-stmts.cc:8215#1 — MASK_STORE has mask argument 2. The arg3_arg2_map/off_arg3_arg2_map mappings include that operand, and vect_slp_child_index_for_operand returns its nonnegative child index (tree-vect-slp.cc:600-647). Thus the second mask_index >= 0 test cannot be false.

gcc/tree-vect-stmts.cc:8250#1 — SLP_TREE_VECTYPE is a VECTOR_TYPE constructed by get_related_vectype_for_scalar_type using build_vector_type_for_mode (13468). This edge is the non-vector-type arm of TYPE_MODE, not the scalar-machine-mode fallback, and cannot hold.

gcc/tree-vect-stmts.cc:8252#0 — Accepted scalar memory stores have their data reference attached during vect_analyze_data_refs before SLP discovery; pattern stores transfer the original reference with move_dr. Non-memory SSA assignments return at 8199, before this null-reference test.

gcc/tree-vect-stmts.cc:8269#0 — Store-lanes SLP nodes are created only after vect_store_lanes_supported succeeds (tree-vect-slp.cc:5333-5433). The x86 backend has no vec_store_lanes, vec_mask_store_lanes or vec_mask_len_store_lanes optab patterns, so that helper returns IFN_LAST.

gcc/tree-vect-stmts.cc:8270#0 — Requires a store SLP node marked ldst_lanes. Its creation is gated by vect_store_lanes_supported; this x86 backend provides none of the three store-lanes optabs, so no such store node reaches this line.

gcc/tree-vect-stmts.cc:8270#1 — Requires a store SLP node marked ldst_lanes. Its creation is gated by vect_store_lanes_supported; this x86 backend provides none of the three store-lanes optabs, so no such store node reaches this line.

gcc/tree-vect-stmts.cc:8272#0 — The enclosing discovered-store-lane failure requires ldst_lanes on a store node. Store-lanes discovery is gated by unsupported x86 store-lanes optabs, independently of whether dumps are enabled.

gcc/tree-vect-stmts.cc:8272#1 — The enclosing discovered-store-lane failure requires ldst_lanes on a store node. Store-lanes discovery is gated by unsupported x86 store-lanes optabs, independently of whether dumps are enabled.

gcc/tree-vect-stmts.cc:8282#5 — unable: exercised masked integer and floating stores and explicit byte MASK_STORE with SIMD disabled. Coverage traversed the scalar-word fallback and integer/float vector cases, but these remaining expanded VECTOR_MODE_P edges stayed untaken; no supported fixed-point vector input was found.

gcc/tree-vect-stmts.cc:8282#7 — unable: exercised masked integer and floating stores and explicit byte MASK_STORE with SIMD disabled. Coverage traversed the scalar-word fallback and integer/float vector cases, but these remaining expanded VECTOR_MODE_P edges stayed untaken; no supported fixed-point vector input was found.

gcc/tree-vect-stmts.cc:8282#9 — unable: exercised masked integer and floating stores and explicit byte MASK_STORE with SIMD disabled. Coverage traversed the scalar-word fallback and integer/float vector cases, but these remaining expanded VECTOR_MODE_P edges stayed untaken; no supported fixed-point vector input was found.

gcc/tree-vect-stmts.cc:8282#10 — unable: exercised masked integer and floating stores and explicit byte MASK_STORE with SIMD disabled. Coverage traversed the scalar-word fallback and integer/float vector cases, but these remaining expanded VECTOR_MODE_P edges stayed untaken; no supported fixed-point vector input was found.

gcc/tree-vect-stmts.cc:8283#1 — unable: tried x86-64, Haswell and AVX-512 conditional stores, unsupported byte stores, and explicit scalar-word MASK_STORE. The checks either reached supported vector masking or returned through the non-vector-mode path; this remaining short circuit stayed untaken.

gcc/tree-vect-stmts.cc:8284#1 — vect_check_scalar_mask returns success only for VECTOR_BOOLEAN_TYPE_P(mask_vectype) (2799-2809). Therefore TYPE_MODE(mask_vectype) cannot use its non-VECTOR_TYPE arm.

gcc/tree-vect-stmts.cc:8288#1 — This short circuit requires VMAT_LOAD_STORE_LANES. The x86 backend provides no store-lanes optabs, so vect_store_lanes_supported cannot select that access type.

gcc/tree-vect-stmts.cc:8290#1 — vect_check_scalar_mask already rejects a mask type unless VECTOR_BOOLEAN_TYPE_P is true (2801). Thus the expanded VECTOR_BOOLEAN_TYPE_P check cannot see either a non-vector type or a non-boolean vector element type here.

gcc/tree-vect-stmts.cc:8290#2 — vect_check_scalar_mask already rejects a mask type unless VECTOR_BOOLEAN_TYPE_P is true (2801). Thus the expanded VECTOR_BOOLEAN_TYPE_P check cannot see either a non-vector type or a non-boolean vector element type here.

gcc/tree-vect-stmts.cc:8309#0 — unable: tried byte/short/int/long/float/double/half stores and 32/64-bit scalar word modes with SIMD disabled. Chosen store modes always had a mov optab; unsupported types were rejected earlier.

gcc/tree-vect-stmts.cc:8315#1 — unable: tried grouped runtime and constant strides, scalar/constant/uniform RHS values, AVX-512 widths 256/512, and explicit -mscatter. Accepted grouped stores continued to use contiguous/strided access; no grouped gather/scatter store reached these short circuits.

gcc/tree-vect-stmts.cc:8315#3 — unable: tried grouped runtime and constant strides, scalar/constant/uniform RHS values, AVX-512 widths 256/512, and explicit -mscatter. Accepted grouped stores continued to use contiguous/strided access; no grouped gather/scatter store reached these short circuits.

gcc/tree-vect-stmts.cc:8346#1 — unable: tried shared uniform and distinct external masks and constant/uniform store values, including explicit GIMPLE. The mask operand update failed and covered 8347/8350, but the RHS operand update itself never failed.

gcc/tree-vect-stmts.cc:8357#1 — unable: tried runtime, negative and sparse constant store strides. Accepted noncontiguous stores used VMAT_STRIDED_SLP; no VMAT_ELEMENTWISE store survived the earlier access-type restrictions.

gcc/tree-vect-stmts.cc:8359#1 — VMAT_INVARIANT is selected only for loop-invariant loads: get_load_store_type asserts vls_type == VLS_LOAD at 2244 before assigning it. Store RHS checking selects VLS_STORE or VLS_STORE_INVARIANT, so a store cannot have this memory access type.

gcc/tree-vect-stmts.cc:8372#0 — Assertion-failure arm. check_scan_store rejects memory_access_type != VMAT_CONTIGUOUS at 7490 before the analyzed scan store can reach this assertion.

gcc/tree-vect-stmts.cc:8373#0 — Assertion-failure arm. check_scan_store rejects SLP_TREE_LANES > 1 at 7488; SLP nodes have at least one lane, so an accepted scan store has exactly one.

gcc/tree-vect-stmts.cc:8377#0 — check_scan_store rejects rhs_dt != vect_internal_def for SIMD lane kinds >=3 (7603-7611). vect_check_store_rhs selects VLS_STORE_INVARIANT only for constant/external definitions, so this invariant-store branch cannot follow successful scan analysis.

gcc/tree-vect-stmts.cc:8399#4 — unable: tried grouped/runtime/negative strides and store decomposition. Accepted groups were not nested in a vectorized outer loop; the grouped/nested assertion-failure arm was not reached.

gcc/tree-vect-stmts.cc:8405#1 — SLP store roots begin at the first statement of their grouped access; grouping/splitting preserves that first-element representative. The data reference is non-null after data-reference analysis, so neither the null-reference operand nor the failed group-first assertion can hold.

gcc/tree-vect-stmts.cc:8405#4 — SLP store roots begin at the first statement of their grouped access; grouping/splitting preserves that first-element representative. The data reference is non-null after data-reference analysis, so neither the null-reference operand nor the failed group-first assertion can hold.

gcc/tree-vect-stmts.cc:8414#1 — unable: tried sparse strides 3/5/17/65, reverse and runtime strides, and partially populated groups. Store data-reference analysis selected strided SLP instead of elementwise access.

gcc/tree-vect-stmts.cc:8429#0 — unable: tried AVX-512 masked stores and noncontiguous store groups. Strided/elementwise access disables partial vectors during load/store analysis; all successful decomposition cases had LOOP_VINFO_USING_PARTIAL_VECTORS_P false, leaving these expanded assertion edges untaken.

gcc/tree-vect-stmts.cc:8429#2 — unable: tried AVX-512 masked stores and noncontiguous store groups. Strided/elementwise access disables partial vectors during load/store analysis; all successful decomposition cases had LOOP_VINFO_USING_PARTIAL_VECTORS_P false, leaving these expanded assertion edges untaken.

gcc/tree-vect-stmts.cc:8429#3 — unable: tried AVX-512 masked stores and noncontiguous store groups. Strided/elementwise access disables partial vectors during load/store analysis; all successful decomposition cases had LOOP_VINFO_USING_PARTIAL_VECTORS_P false, leaving these expanded assertion edges untaken.

gcc/tree-vect-stmts.cc:8430#0 — Assertion-failure arm. Nested-loop strided/interleaved stores are rejected in data-reference access analysis before store transformation; valid elementwise/strided stores therefore cannot be nested in the vectorized outer loop.

gcc/tree-vect-stmts.cc:8506#1 — unable: tried group widths 1/2/3/4/6/8/10/12/14/16, constant and runtime strides, and aligned destinations. Every accepted n>1 decomposition still had VF>1; the remaining short circuit was not reached.

gcc/tree-vect-stmts.cc:8519#1 — unable: tried byte/short/int/long/float/double/half groups with SIMD modes and 32/64-bit scalar-word fallbacks. Integer and floating vector modes plus scalar fallbacks were exercised, but these expanded TYPE_MODE/VECTOR_MODE_P edges remained untaken; no input producing another supported store mode was found.

gcc/tree-vect-stmts.cc:8519#3 — unable: tried byte/short/int/long/float/double/half groups with SIMD modes and 32/64-bit scalar-word fallbacks. Integer and floating vector modes plus scalar fallbacks were exercised, but these expanded TYPE_MODE/VECTOR_MODE_P edges remained untaken; no input producing another supported store mode was found.

gcc/tree-vect-stmts.cc:8519#7 — unable: tried byte/short/int/long/float/double/half groups with SIMD modes and 32/64-bit scalar-word fallbacks. Integer and floating vector modes plus scalar fallbacks were exercised, but these expanded TYPE_MODE/VECTOR_MODE_P edges remained untaken; no input producing another supported store mode was found.

gcc/tree-vect-stmts.cc:8519#11 — unable: tried byte/short/int/long/float/double/half groups with SIMD modes and 32/64-bit scalar-word fallbacks. Integer and floating vector modes plus scalar fallbacks were exercised, but these expanded TYPE_MODE/VECTOR_MODE_P edges remained untaken; no input producing another supported store mode was found.

gcc/tree-vect-stmts.cc:8519#13 — unable: tried byte/short/int/long/float/double/half groups with SIMD modes and 32/64-bit scalar-word fallbacks. Integer and floating vector modes plus scalar fallbacks were exercised, but these expanded TYPE_MODE/VECTOR_MODE_P edges remained untaken; no input producing another supported store mode was found.

gcc/tree-vect-stmts.cc:8519#15 — unable: tried byte/short/int/long/float/double/half groups with SIMD modes and 32/64-bit scalar-word fallbacks. Integer and floating vector modes plus scalar fallbacks were exercised, but these expanded TYPE_MODE/VECTOR_MODE_P edges remained untaken; no input producing another supported store mode was found.

gcc/tree-vect-stmts.cc:8519#17 — unable: tried byte/short/int/long/float/double/half groups with SIMD modes and 32/64-bit scalar-word fallbacks. Integer and floating vector modes plus scalar fallbacks were exercised, but these expanded TYPE_MODE/VECTOR_MODE_P edges remained untaken; no input producing another supported store mode was found.

gcc/tree-vect-stmts.cc:8519#19 — unable: tried byte/short/int/long/float/double/half groups with SIMD modes and 32/64-bit scalar-word fallbacks. Integer and floating vector modes plus scalar fallbacks were exercised, but these expanded TYPE_MODE/VECTOR_MODE_P edges remained untaken; no input producing another supported store mode was found.

gcc/tree-vect-stmts.cc:8519#21 — unable: tried byte/short/int/long/float/double/half groups with SIMD modes and 32/64-bit scalar-word fallbacks. Integer and floating vector modes plus scalar fallbacks were exercised, but these expanded TYPE_MODE/VECTOR_MODE_P edges remained untaken; no input producing another supported store mode was found.

gcc/tree-vect-stmts.cc:8519#23 — unable: tried byte/short/int/long/float/double/half groups with SIMD modes and 32/64-bit scalar-word fallbacks. Integer and floating vector modes plus scalar fallbacks were exercised, but these expanded TYPE_MODE/VECTOR_MODE_P edges remained untaken; no input producing another supported store mode was found.

gcc/tree-vect-stmts.cc:8519#24 — unable: tried byte/short/int/long/float/double/half groups with SIMD modes and 32/64-bit scalar-word fallbacks. Integer and floating vector modes plus scalar fallbacks were exercised, but these expanded TYPE_MODE/VECTOR_MODE_P edges remained untaken; no input producing another supported store mode was found.

gcc/tree-vect-stmts.cc:8520#1 — The vectype was built by build_vector_type_for_mode and is still VECTOR_TYPE. This target is the non-vector-type arm inside TYPE_MODE, which cannot hold even when the vector uses a scalar integer machine mode.

gcc/tree-vect-stmts.cc:8523#1 — The stored vectype is VECTOR_TYPE, so TYPE_MODE always calls vector_type_mode; its non-vector-type alternative cannot hold.

gcc/tree-vect-stmts.cc:8525#1 — unable: tried aligned and unknown-alignment groups and widths requiring vector extraction. These remaining expanded alignment-condition edges were not reached in accepted decompositions.

gcc/tree-vect-stmts.cc:8525#4 — unable: tried aligned and unknown-alignment groups and widths requiring vector extraction. These remaining expanded alignment-condition edges were not reached in accepted decompositions.

gcc/tree-vect-stmts.cc:8539#1 — unable: tried integer/floating/half decompositions and scalar word modes without SIMD, including non-power-of-two groups. These expanded TYPE_MODE/VECTOR_MODE_P edges remained untaken; no additional supported store mode was found.

gcc/tree-vect-stmts.cc:8539#3 — unable: tried integer/floating/half decompositions and scalar word modes without SIMD, including non-power-of-two groups. These expanded TYPE_MODE/VECTOR_MODE_P edges remained untaken; no additional supported store mode was found.

gcc/tree-vect-stmts.cc:8539#5 — unable: tried integer/floating/half decompositions and scalar word modes without SIMD, including non-power-of-two groups. These expanded TYPE_MODE/VECTOR_MODE_P edges remained untaken; no additional supported store mode was found.

gcc/tree-vect-stmts.cc:8539#9 — unable: tried integer/floating/half decompositions and scalar word modes without SIMD, including non-power-of-two groups. These expanded TYPE_MODE/VECTOR_MODE_P edges remained untaken; no additional supported store mode was found.

gcc/tree-vect-stmts.cc:8539#13 — unable: tried integer/floating/half decompositions and scalar word modes without SIMD, including non-power-of-two groups. These expanded TYPE_MODE/VECTOR_MODE_P edges remained untaken; no additional supported store mode was found.

gcc/tree-vect-stmts.cc:8539#15 — unable: tried integer/floating/half decompositions and scalar word modes without SIMD, including non-power-of-two groups. These expanded TYPE_MODE/VECTOR_MODE_P edges remained untaken; no additional supported store mode was found.

gcc/tree-vect-stmts.cc:8539#17 — unable: tried integer/floating/half decompositions and scalar word modes without SIMD, including non-power-of-two groups. These expanded TYPE_MODE/VECTOR_MODE_P edges remained untaken; no additional supported store mode was found.

gcc/tree-vect-stmts.cc:8539#19 — unable: tried integer/floating/half decompositions and scalar word modes without SIMD, including non-power-of-two groups. These expanded TYPE_MODE/VECTOR_MODE_P edges remained untaken; no additional supported store mode was found.

gcc/tree-vect-stmts.cc:8539#21 — unable: tried integer/floating/half decompositions and scalar word modes without SIMD, including non-power-of-two groups. These expanded TYPE_MODE/VECTOR_MODE_P edges remained untaken; no additional supported store mode was found.

gcc/tree-vect-stmts.cc:8539#23 — unable: tried integer/floating/half decompositions and scalar word modes without SIMD, including non-power-of-two groups. These expanded TYPE_MODE/VECTOR_MODE_P edges remained untaken; no additional supported store mode was found.

gcc/tree-vect-stmts.cc:8539#25 — unable: tried integer/floating/half decompositions and scalar word modes without SIMD, including non-power-of-two groups. These expanded TYPE_MODE/VECTOR_MODE_P edges remained untaken; no additional supported store mode was found.

gcc/tree-vect-stmts.cc:8539#26 — unable: tried integer/floating/half decompositions and scalar word modes without SIMD, including non-power-of-two groups. These expanded TYPE_MODE/VECTOR_MODE_P edges remained untaken; no additional supported store mode was found.


vectorizable_store, lines 8948-9588: 19 passing cc1 CLI cases; 1/92 requested arms taken (9390#3). The remaining 91 arms follow. Two unresolved SIMD-base arms are explicitly marked unable. Coverage verified with agent-target-check and gcov 11.4.

gcc/tree-vect-stmts.cc:8948#0 — The enclosing VMAT_LOAD_STORE_LANES path is gated by vect_store_lanes_supported (tree-vect-data-refs.cc:6208-6228). All three store-lanes optabs are absent on this x86 backend, so the helper returns IFN_LAST and the path cannot be selected, with or without dumps.

gcc/tree-vect-stmts.cc:8948#1 — The enclosing VMAT_LOAD_STORE_LANES path is gated by vect_store_lanes_supported (tree-vect-data-refs.cc:6208-6228). All three store-lanes optabs are absent on this x86 backend, so the helper returns IFN_LAST and the path cannot be selected, with or without dumps.

gcc/tree-vect-stmts.cc:8963#0 — grouped_store is explicitly set to false at 8403 and is never reassigned before this assertion. The first OR operand succeeds, skipping the ls.ls_type operand and the assertion-failure path.

gcc/tree-vect-stmts.cc:8963#2 — grouped_store is explicitly set to false at 8403 and is never reassigned before this assertion. The first OR operand succeeds, skipping the ls.ls_type operand and the assertion-failure path.

gcc/tree-vect-stmts.cc:8963#3 — grouped_store is explicitly set to false at 8403 and is never reassigned before this assertion. The first OR operand succeeds, skipping the ls.ls_type operand and the assertion-failure path.

gcc/tree-vect-stmts.cc:8964#0 — get_load_store_type initializes ls_type to null at 2106. The nonnull assignment relevant to gather/scatter at 2512 requires a supported grouped gather/scatter IFN, which x86 lacks. The other assignment at 8571 belongs to the strided/elementwise path, which returns before this line.

gcc/tree-vect-stmts.cc:8981#0 — This is the assertion-failure arm. At 8314, grouped_store excludes mat_gather_scatter_p(memory_access_type); the else arm then assigns group_size = 1 at 8326. No subsequent assignment changes group_size on the gather/scatter path.

gcc/tree-vect-stmts.cc:8986#1 — The false arm requires a non-indirect, strided/grouped scatter. get_load_store_type selects such scatters only through vect_use_strided_gather_scatters_p or vect_use_grouped_gather and supported scatter IFNs (2475-2512). x86 has no scatter IFN optabs; its legacy/emulated scatters here have STMT_VINFO_GATHER_SCATTER_P set.

gcc/tree-vect-stmts.cc:8999#0 — The assertion-failure arm requires LOOP_VINFO_USING_SELECT_VL_P. Its selection requires supported IFN_SELECT_VL in tree-vect-loop.cc:2493-2501 and length-based loop controls. This x86 backend implements neither SELECT_VL nor length-controlled stores.

gcc/tree-vect-stmts.cc:9000#0 — The true arm requires a non-indirect strided/grouped scatter. Such scatters need supported scatter IFNs (2475-2512), absent on x86. Every legacy/emulated scatter that reaches the later vector copy has STMT_VINFO_GATHER_SCATTER_P true.

gcc/tree-vect-stmts.cc:9012#1 — This OR short circuit requires nonnull ls.ls_type. On the gather/scatter path that requires a grouped scatter IFN (2512), absent on x86; the strided decomposition assignment at 8571 returns through a separate path.

gcc/tree-vect-stmts.cc:9012#2 — The assertion-failure arm requires incompatible store/RHS vector types with null ls.ls_type. vect_check_store_rhs rejects this mismatch at 2874-2881, and the invariant/external operand update at 8346 also must succeed before this transformation.

gcc/tree-vect-stmts.cc:9032#0 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9034#0 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9034#1 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9037#0 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9037#1 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9037#2 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9037#3 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9037#4 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9037#5 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9042#0 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9042#1 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9054#0 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9054#1 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9061#0 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9061#1 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9062#0 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9062#1 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9062#2 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9062#3 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9065#0 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9065#1 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9068#0 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9068#1 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9071#0 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9071#1 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9072#0 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9072#1 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9088#0 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9088#1 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9090#0 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9090#1 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9100#0 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9100#1 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9107#0 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9107#1 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9120#0 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9120#1 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9120#2 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9120#3 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9122#0 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9122#1 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9139#0 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9139#1 — The enclosing VMAT_GATHER_SCATTER_IFN path requires vect_gather_scatter_fn_p to find a supported scatter IFN (2169-2191, 2487-2510). This x86 backend has no scatter_store, mask_scatter_store or mask_len_scatter_store optab patterns: AVX-512 scatter uses ix86_vectorize_builtin_scatter and VMAT_GATHER_SCATTER_LEGACY instead. Thus the branch at 9032 is false.

gcc/tree-vect-stmts.cc:9157#1 — Requires nunits.is_constant() to be false. All vector modes of this x86 cc1 are fixed length, including AVX-512; TYPE_VECTOR_SUBPARTS is constant.

gcc/tree-vect-stmts.cc:9157#5 — This expanded TYPE_MODE arm requires the final mask type to be non-vector. Accepted scalar masks must have VECTOR_BOOLEAN_TYPE_P mask_vectype (2801-2809), and generated loop masks are also boolean vectors.

gcc/tree-vect-stmts.cc:9157#6 — The expanded SCALAR_INT_MODE_P first accepts MODE_INT. Legacy AVX-512 scatter masks use fixed scalar integer mask modes (QI/HI/etc.), so it cannot proceed into its second TYPE_MODE/MODE_PARTIAL_INT test or its assertion-failure arm. Explicit masks are checked at 8289-8291; the x86 mask modes have no partial-integer alternative.

gcc/tree-vect-stmts.cc:9157#8 — The expanded SCALAR_INT_MODE_P first accepts MODE_INT. Legacy AVX-512 scatter masks use fixed scalar integer mask modes (QI/HI/etc.), so it cannot proceed into its second TYPE_MODE/MODE_PARTIAL_INT test or its assertion-failure arm. Explicit masks are checked at 8289-8291; the x86 mask modes have no partial-integer alternative.

gcc/tree-vect-stmts.cc:9157#9 — The expanded SCALAR_INT_MODE_P first accepts MODE_INT. Legacy AVX-512 scatter masks use fixed scalar integer mask modes (QI/HI/etc.), so it cannot proceed into its second TYPE_MODE/MODE_PARTIAL_INT test or its assertion-failure arm. Explicit masks are checked at 8289-8291; the x86 mask modes have no partial-integer alternative.

gcc/tree-vect-stmts.cc:9157#10 — The expanded SCALAR_INT_MODE_P first accepts MODE_INT. Legacy AVX-512 scatter masks use fixed scalar integer mask modes (QI/HI/etc.), so it cannot proceed into its second TYPE_MODE/MODE_PARTIAL_INT test or its assertion-failure arm. Explicit masks are checked at 8289-8291; the x86 mask modes have no partial-integer alternative.

gcc/tree-vect-stmts.cc:9157#11 — The expanded SCALAR_INT_MODE_P first accepts MODE_INT. Legacy AVX-512 scatter masks use fixed scalar integer mask modes (QI/HI/etc.), so it cannot proceed into its second TYPE_MODE/MODE_PARTIAL_INT test or its assertion-failure arm. Explicit masks are checked at 8289-8291; the x86 mask modes have no partial-integer alternative.

gcc/tree-vect-stmts.cc:9227#1 — The false arm reaches gcc_unreachable at 9261, requiring an offset/data lane ratio other than 1, 2 or 1/2. ix86_vectorize_builtin_scatter (i386.cc:20788 onward) only accepts 32/64-bit data and index types with compatible 128/256/512-bit scatter forms; earlier vector-size matching yields precisely those three ratios.

gcc/tree-vect-stmts.cc:9266#0 — This is the assertion-failure arm for an emulated scatter with a mask. Explicit masked emulated stores return false at 8297-8302. Partial-vector checking at 1498-1519 disables partial vectors when there is no supported masked scatter IFN or legacy builtin, so no loop mask is supplied either.

gcc/tree-vect-stmts.cc:9355#4 — This is the assertion-failure edge for an access type outside CONTIGUOUS, CONTIGUOUS_DOWN and CONTIGUOUS_REVERSE. Earlier dispatches return for ELEMENTWISE/STRIDED_SLP, INVARIANT, LOAD_STORE_LANES and every gather/scatter flavor; get_load_store_type does not return a successful uninitialized access type.

gcc/tree-vect-stmts.cc:9379#2 — The assertion-failure edge requires incompatible store and RHS vector types. vect_check_store_rhs rejects a non-useless conversion at 2874-2881; invariant/external RHS types are checked/updated at 8346 before transformation. Thus the retrieved vector RHS has the analyzed compatible type.

gcc/tree-vect-stmts.cc:9386#1 — unable: Tried fixed and variable-size OpenMP private arrays, private scalar clone arguments, private union fields, conditional selection between two private addresses, and disabled forwarding/copy/constant propagation. Recognized SIMD lane stores retained ADDR_EXPR bases; dynamic-size accesses did not retain the SIMD-lane marker and turned away at 9384.

gcc/tree-vect-stmts.cc:9387#1 — unable: Tried private scalar and aggregate objects, field addresses, union aliasing, dynamic private arrays, and conditional private-pointer selection. Every recognized lane store with an ADDR_EXPR base addressed a compiler-created VAR_DECL; no non-VAR base survived into this check.

gcc/tree-vect-stmts.cc:9388#1 — SIMD lane reference recognition resets DR_OFFSET to zero at tree-vect-data-refs.cc:5181. The only later adjustment, vect_update_init_of_dr, is explicitly skipped for SIMD lane accesses by tree-vect-loop-manip.cc:2953-2955. get_dr_vinfo_offset therefore still returns zero here.

gcc/tree-vect-stmts.cc:9403#0 — This is the assertion-failure arm, but grouped_store was unconditionally set to false at 8403 and is not reassigned.

gcc/tree-vect-stmts.cc:9471#1 — The requested TYPE_MODE macro arm requires a non-VECTOR_TYPE. vectype is SLP_TREE_VECTYPE, already used by TYPE_VECTOR_SUBPARTS at 8219. TYPE_MODE must take its vector_type_mode arm, even for vectors represented using scalar machine modes.

gcc/tree-vect-stmts.cc:9474#0 — Requires length-controlled vector stores. check_load_store_for_partial_vectors records lengths only after get_len_load_store_mode succeeds (1561-1569); x86 supplies neither len_store nor mask_len_store optabs. It records masks instead. Consequently loop_lens is null, partial_ifn cannot be IFN_MASK_LEN_STORE, and final_len stays null at 9437.

gcc/tree-vect-stmts.cc:9480#0 — Requires length-controlled vector stores. check_load_store_for_partial_vectors records lengths only after get_len_load_store_mode succeeds (1561-1569); x86 supplies neither len_store nor mask_len_store optabs. It records masks instead. Consequently loop_lens is null, partial_ifn cannot be IFN_MASK_LEN_STORE, and final_len stays null at 9437.

gcc/tree-vect-stmts.cc:9480#1 — Requires length-controlled vector stores. check_load_store_for_partial_vectors records lengths only after get_len_load_store_mode succeeds (1561-1569); x86 supplies neither len_store nor mask_len_store optabs. It records masks instead. Consequently loop_lens is null, partial_ifn cannot be IFN_MASK_LEN_STORE, and final_len stays null at 9437.

gcc/tree-vect-stmts.cc:9486#0 — The true arm reaches gcc_unreachable. Explicit masked contiguous stores already require can_vec_mask_load_store_p for these vector/mask modes at 8282-8285. Loop masks are recorded only after the corresponding target mask-store support check (1571-1575); transformation uses those supported modes.

gcc/tree-vect-stmts.cc:9487#1 — This TYPE_MODE macro arm requires TREE_TYPE(final_mask) to be non-vector. vect_check_scalar_mask rejects non-VECTOR_BOOLEAN_TYPE_P mask types (2801-2809), and loop-mask generation also produces boolean vector types. A scalar machine mode for a vector mask still has VECTOR_TYPE.

gcc/tree-vect-stmts.cc:9492#0 — Requires length-controlled vector stores. check_load_store_for_partial_vectors records lengths only after get_len_load_store_mode succeeds (1561-1569); x86 supplies neither len_store nor mask_len_store optabs. It records masks instead. Consequently loop_lens is null, partial_ifn cannot be IFN_MASK_LEN_STORE, and final_len stays null at 9437.

gcc/tree-vect-stmts.cc:9494#0 — Requires length-controlled vector stores. check_load_store_for_partial_vectors records lengths only after get_len_load_store_mode succeeds (1561-1569); x86 supplies neither len_store nor mask_len_store optabs. It records masks instead. Consequently loop_lens is null, partial_ifn cannot be IFN_MASK_LEN_STORE, and final_len stays null at 9437.

gcc/tree-vect-stmts.cc:9494#1 — Requires length-controlled vector stores. check_load_store_for_partial_vectors records lengths only after get_len_load_store_mode succeeds (1561-1569); x86 supplies neither len_store nor mask_len_store optabs. It records masks instead. Consequently loop_lens is null, partial_ifn cannot be IFN_MASK_LEN_STORE, and final_len stays null at 9437.

gcc/tree-vect-stmts.cc:9500#0 — Requires length-controlled vector stores. check_load_store_for_partial_vectors records lengths only after get_len_load_store_mode succeeds (1561-1569); x86 supplies neither len_store nor mask_len_store optabs. It records masks instead. Consequently loop_lens is null, partial_ifn cannot be IFN_MASK_LEN_STORE, and final_len stays null at 9437.

gcc/tree-vect-stmts.cc:9500#1 — Requires length-controlled vector stores. check_load_store_for_partial_vectors records lengths only after get_len_load_store_mode succeeds (1561-1569); x86 supplies neither len_store nor mask_len_store optabs. It records masks instead. Consequently loop_lens is null, partial_ifn cannot be IFN_MASK_LEN_STORE, and final_len stays null at 9437.

gcc/tree-vect-stmts.cc:9508#0 — Requires length-controlled vector stores. check_load_store_for_partial_vectors records lengths only after get_len_load_store_mode succeeds (1561-1569); x86 supplies neither len_store nor mask_len_store optabs. It records masks instead. Consequently loop_lens is null, partial_ifn cannot be IFN_MASK_LEN_STORE, and final_len stays null at 9437.

gcc/tree-vect-stmts.cc:9515#0 — Requires length-controlled vector stores. check_load_store_for_partial_vectors records lengths only after get_len_load_store_mode succeeds (1561-1569); x86 supplies neither len_store nor mask_len_store optabs. It records masks instead. Consequently loop_lens is null, partial_ifn cannot be IFN_MASK_LEN_STORE, and final_len stays null at 9437.

gcc/tree-vect-stmts.cc:9520#0 — Requires length-controlled vector stores. check_load_store_for_partial_vectors records lengths only after get_len_load_store_mode succeeds (1561-1569); x86 supplies neither len_store nor mask_len_store optabs. It records masks instead. Consequently loop_lens is null, partial_ifn cannot be IFN_MASK_LEN_STORE, and final_len stays null at 9437.

gcc/tree-vect-stmts.cc:9520#1 — Requires length-controlled vector stores. check_load_store_for_partial_vectors records lengths only after get_len_load_store_mode succeeds (1561-1569); x86 supplies neither len_store nor mask_len_store optabs. It records masks instead. Consequently loop_lens is null, partial_ifn cannot be IFN_MASK_LEN_STORE, and final_len stays null at 9437.

gcc/tree-vect-stmts.cc:9533#0 — Requires length-controlled vector stores. check_load_store_for_partial_vectors records lengths only after get_len_load_store_mode succeeds (1561-1569); x86 supplies neither len_store nor mask_len_store optabs. It records masks instead. Consequently loop_lens is null, partial_ifn cannot be IFN_MASK_LEN_STORE, and final_len stays null at 9437.

gcc/tree-vect-stmts.cc:9533#1 — Requires length-controlled vector stores. check_load_store_for_partial_vectors records lengths only after get_len_load_store_mode succeeds (1561-1569); x86 supplies neither len_store nor mask_len_store optabs. It records masks instead. Consequently loop_lens is null, partial_ifn cannot be IFN_MASK_LEN_STORE, and final_len stays null at 9437.

gcc/tree-vect-stmts.cc:9561#1 — This is the zero TYPE_ALIGN_RAW arm of the TYPE_ALIGN_UNIT macro. The accepted store vectype is a complete vector type with a valid machine mode and nonzero alignment; no zero-aligned vector type reaches this transformation.

gcc/tree-vect-stmts.cc:9561#3 — Requires dr_aligned but align below TYPE_ALIGN_UNIT(vectype). x86 uses default_preferred_vector_alignment, which returns TYPE_ALIGN(vectype) (targhooks.cc:1554). DR_TARGET_ALIGNMENT is initialized from that hook (tree-vect-data-refs.cc:1386-1416), and the dr_aligned arm sets misalign=0, retaining at least that alignment at 9455-9468.

gcc/tree-vect-stmts.cc:9575#1 — n_adjacent_stores starts at zero and is incremented on every costing iteration at 9432. vec_num comes from vect_get_num_copies, the exact positive number of vectors required for the selected SLP lanes and VF (tree-vectorizer.h:2352-2374). A successful store node cannot require zero vectors.

gcc/tree-vect-stmts.cc:9588#1 — The first edge pair on this line tests base != NULL. get_base_address (tree.cc:13283) only strips components/MEM_REF wrappers from its nonnull input and returns the remaining tree; it has no null return path. STMT_VINFO_DATA_REF was checked at 8252, so the accepted memory reference yields a nonnull base.


vectorizable_load, requested lines 9795-10391: 4 passing CLI tests; agent-target-check with TESTGEN_GCOV=/usr/bin/gcov-11 reports 10/76 targets taken. Remaining 66 targets follow. Entries prefixed unable describe unsuccessful attempts, not impossibility. Backend restrictions refer to this x86 cc1 build.

gcc/tree-vect-stmts.cc:9795#0 — vect_mark_slp_stmts_relevant (tree-vect-slp.cc:3737) marks every internal SLP statement relevant before vect_analyze_stmt; loop analysis also gates this call on relevance or reduction, and successful load transformation preserves relevance.
gcc/tree-vect-stmts.cc:9795#2 — vect_mark_slp_stmts_relevant (tree-vect-slp.cc:3737) marks every internal SLP statement relevant before vect_analyze_stmt; loop analysis also gates this call on relevance or reduction, and successful load transformation preserves relevance.
gcc/tree-vect-stmts.cc:9795#3 — vect_mark_slp_stmts_relevant (tree-vect-slp.cc:3737) marks every internal SLP statement relevant before vect_analyze_stmt; loop analysis also gates this call on relevance or reduction, and successful load transformation preserves relevance.
gcc/tree-vect-stmts.cc:9799#1 — analysis supplies non-null cost_vec; transformation dispatches only successfully analyzed load_vec_info_type nodes, whose definitions passed the vect_internal_def check during analysis.
gcc/tree-vect-stmts.cc:9821#1 — GIMPLE lowering canonicalizes pointer dereferences to MEM_REF; an INDIRECT_REF RHS does not survive to the vectorizer.
gcc/tree-vect-stmts.cc:9832#1 — the DATA_REF guard at 9802 rejects PHIs and other non-assignment/non-call statements before this test.
gcc/tree-vect-stmts.cc:9832#2 — vect_find_stmt_data_reference (tree-vect-data-refs.cc:5086) rejects calls with a data reference unless they are internal MASK_LOAD/MASK_STORE; pattern-generated gather calls are also internal.
gcc/tree-vect-stmts.cc:9832#4 — vect_find_stmt_data_reference (tree-vect-data-refs.cc:5086) rejects calls with a data reference unless they are internal MASK_LOAD/MASK_STORE; pattern-generated gather calls are also internal.
gcc/tree-vect-stmts.cc:9840#0 — get_references_in_stmt (tree-data-ref.cc:5964) does not create a MASK_LOAD data reference without a call LHS, so 9802 returns first; gather pattern construction always supplies a result.
gcc/tree-vect-stmts.cc:9844#1 — unable: compiled unmasked gathers on x86-64/Haswell/AVX-512 and supplied LEN_LOAD through -fgimple. The x86 gather patterns observed have explicit masks/else operands; scalar LEN_LOAD is simplified or rejected by data-reference analysis, so a negative operand index was not observed here.
gcc/tree-vect-stmts.cc:9847#1 — unable: compiled unmasked gathers on x86-64/Haswell/AVX-512 and supplied LEN_LOAD through -fgimple. The x86 gather patterns observed have explicit masks/else operands; scalar LEN_LOAD is simplified or rejected by data-reference analysis, so a negative operand index was not observed here.
gcc/tree-vect-stmts.cc:9847#2 — unable: tried raw GIMPLE MASK_LOADs with wide, narrowed, converted, constant and distinct masks, both in loops and basic blocks. Mask-conversion patterns either failed analysis before the load or supplied a valid mask; did not reach vect_check_scalar_mask returning false.
gcc/tree-vect-stmts.cc:9847#4 — unable: tried raw GIMPLE MASK_LOADs with wide, narrowed, converted, constant and distinct masks, both in loops and basic blocks. Mask-conversion patterns either failed analysis before the load or supplied a valid mask; did not reach vect_check_scalar_mask returning false.
gcc/tree-vect-stmts.cc:9852#1 — unable: compiled unmasked gathers on x86-64/Haswell/AVX-512 and supplied LEN_LOAD through -fgimple. The x86 gather patterns observed have explicit masks/else operands; scalar LEN_LOAD is simplified or rejected by data-reference analysis, so a negative operand index was not observed here.
gcc/tree-vect-stmts.cc:9855#1 — unable: compiled unmasked gathers on x86-64/Haswell/AVX-512 and supplied LEN_LOAD through -fgimple. The x86 gather patterns observed have explicit masks/else operands; scalar LEN_LOAD is simplified or rejected by data-reference analysis, so a negative operand index was not observed here.
gcc/tree-vect-stmts.cc:9855#2 — unable: normal conditional loads and raw GIMPLE MASK_LOADs supplied simple constant else values. Attempts with unusual mask operands failed earlier; did not construct an SLP else operand for which vect_is_simple_use returns false.
gcc/tree-vect-stmts.cc:9855#4 — unable: normal conditional loads and raw GIMPLE MASK_LOADs supplied simple constant else values. Attempts with unusual mask operands failed earlier; did not construct an SLP else operand for which vect_is_simple_use returns false.
gcc/tree-vect-stmts.cc:9884#1 — TYPE_MODE expands a VECTOR_TYPE_P test (tree.h:2455); SLP_TREE_VECTYPE is a vector type, including when its machine mode is a scalar word mode. The non-vector-type arm is unavailable.
gcc/tree-vect-stmts.cc:9888#0 — unable: tested integer, floating, padded BitInt and scalar-word vector loads on x86-64, Haswell and AVX-512, with SIMD enabled/disabled and 32/64-bit ABIs. All selected modes had a mov_optab implementation; unsupported vector types were rejected earlier, so the unsupported-move diagnostic was not reached.
gcc/tree-vect-stmts.cc:9890#0 — unable: tested integer, floating, padded BitInt and scalar-word vector loads on x86-64, Haswell and AVX-512, with SIMD enabled/disabled and 32/64-bit ABIs. All selected modes had a mov_optab implementation; unsupported vector types were rejected earlier, so the unsupported-move diagnostic was not reached.
gcc/tree-vect-stmts.cc:9890#1 — unable: tested integer, floating, padded BitInt and scalar-word vector loads on x86-64, Haswell and AVX-512, with SIMD enabled/disabled and 32/64-bit ABIs. All selected modes had a mov_optab implementation; unsupported vector types were rejected earlier, so the unsupported-move diagnostic was not reached.
gcc/tree-vect-stmts.cc:9897#1 — STMT_VINFO_GROUPED_ACCESS first tests dr_aux.dr (tree-vectorizer.h:1755); 9802 already returned for a null data reference, so this first-operand null arm cannot occur.
gcc/tree-vect-stmts.cc:9901#0 — vect_analyze_data_ref_access clears groups for nested references and rejects nonconsecutive nested accesses (tree-vect-data-refs.cc:3377-3416); nonconstant nested strides are rejected at 5332. These assertion-failure edges require the rejected nested grouped/strided state.
gcc/tree-vect-stmts.cc:9902#0 — gather/scatter access analysis bypasses grouping in vect_analyze_data_ref_access; grouped load and gather/scatter states are mutually exclusive, so this assertion-failure edge requires inconsistent vectorizer metadata.
gcc/tree-vect-stmts.cc:9948#0 — the x86 cc1 backend has no vec_load_lanes/mask_load_lanes optab. SLP discovery sets ldst_lanes only after vect_load_lanes_supported succeeds; it cannot mark a load-lane node or select VMAT_LOAD_STORE_LANES on this backend.
gcc/tree-vect-stmts.cc:9949#0 — the x86 cc1 backend has no vec_load_lanes/mask_load_lanes optab. SLP discovery sets ldst_lanes only after vect_load_lanes_supported succeeds; it cannot mark a load-lane node or select VMAT_LOAD_STORE_LANES on this backend.
gcc/tree-vect-stmts.cc:9949#1 — the x86 cc1 backend has no vec_load_lanes/mask_load_lanes optab. SLP discovery sets ldst_lanes only after vect_load_lanes_supported succeeds; it cannot mark a load-lane node or select VMAT_LOAD_STORE_LANES on this backend.
gcc/tree-vect-stmts.cc:9951#0 — the x86 cc1 backend has no vec_load_lanes/mask_load_lanes optab. SLP discovery sets ldst_lanes only after vect_load_lanes_supported succeeds; it cannot mark a load-lane node or select VMAT_LOAD_STORE_LANES on this backend.
gcc/tree-vect-stmts.cc:9951#1 — the x86 cc1 backend has no vec_load_lanes/mask_load_lanes optab. SLP discovery sets ldst_lanes only after vect_load_lanes_supported succeeds; it cannot mark a load-lane node or select VMAT_LOAD_STORE_LANES on this backend.
gcc/tree-vect-stmts.cc:9961#1 — TYPE_MODE expands a VECTOR_TYPE_P test (tree.h:2455); SLP_TREE_VECTYPE is a vector type, including when its machine mode is a scalar word mode. The non-vector-type arm is unavailable.
gcc/tree-vect-stmts.cc:9962#2 — get_related_vectype_for_scalar_type accepts integer/pointer/real-float scalar elements only (tree-vect-stmts.cc:13387); pointer and padded Boolean elements are canonicalized to integers. Thus supported masked data modes are VECTOR_INT or VECTOR_FLOAT, and the later fixed-point mode-class tests cannot be reached. Scalar-word modes lack the vector mask required by vect_check_scalar_mask, which returns earlier.
gcc/tree-vect-stmts.cc:9962#4 — get_related_vectype_for_scalar_type accepts integer/pointer/real-float scalar elements only (tree-vect-stmts.cc:13387); pointer and padded Boolean elements are canonicalized to integers. Thus supported masked data modes are VECTOR_INT or VECTOR_FLOAT, and the later fixed-point mode-class tests cannot be reached. Scalar-word modes lack the vector mask required by vect_check_scalar_mask, which returns earlier.
gcc/tree-vect-stmts.cc:9962#5 — get_related_vectype_for_scalar_type accepts integer/pointer/real-float scalar elements only (tree-vect-stmts.cc:13387); pointer and padded Boolean elements are canonicalized to integers. Thus supported masked data modes are VECTOR_INT or VECTOR_FLOAT, and the later fixed-point mode-class tests cannot be reached. Scalar-word modes lack the vector mask required by vect_check_scalar_mask, which returns earlier.
gcc/tree-vect-stmts.cc:9962#6 — get_related_vectype_for_scalar_type accepts integer/pointer/real-float scalar elements only (tree-vect-stmts.cc:13387); pointer and padded Boolean elements are canonicalized to integers. Thus supported masked data modes are VECTOR_INT or VECTOR_FLOAT, and the later fixed-point mode-class tests cannot be reached. Scalar-word modes lack the vector mask required by vect_check_scalar_mask, which returns earlier.
gcc/tree-vect-stmts.cc:9962#7 — get_related_vectype_for_scalar_type accepts integer/pointer/real-float scalar elements only (tree-vect-stmts.cc:13387); pointer and padded Boolean elements are canonicalized to integers. Thus supported masked data modes are VECTOR_INT or VECTOR_FLOAT, and the later fixed-point mode-class tests cannot be reached. Scalar-word modes lack the vector mask required by vect_check_scalar_mask, which returns earlier.
gcc/tree-vect-stmts.cc:9962#8 — get_related_vectype_for_scalar_type accepts integer/pointer/real-float scalar elements only (tree-vect-stmts.cc:13387); pointer and padded Boolean elements are canonicalized to integers. Thus supported masked data modes are VECTOR_INT or VECTOR_FLOAT, and the later fixed-point mode-class tests cannot be reached. Scalar-word modes lack the vector mask required by vect_check_scalar_mask, which returns earlier.
gcc/tree-vect-stmts.cc:9962#9 — get_related_vectype_for_scalar_type accepts integer/pointer/real-float scalar elements only (tree-vect-stmts.cc:13387); pointer and padded Boolean elements are canonicalized to integers. Thus supported masked data modes are VECTOR_INT or VECTOR_FLOAT, and the later fixed-point mode-class tests cannot be reached. Scalar-word modes lack the vector mask required by vect_check_scalar_mask, which returns earlier.
gcc/tree-vect-stmts.cc:9962#10 — get_related_vectype_for_scalar_type accepts integer/pointer/real-float scalar elements only (tree-vect-stmts.cc:13387); pointer and padded Boolean elements are canonicalized to integers. Thus supported masked data modes are VECTOR_INT or VECTOR_FLOAT, and the later fixed-point mode-class tests cannot be reached. Scalar-word modes lack the vector mask required by vect_check_scalar_mask, which returns earlier.
gcc/tree-vect-stmts.cc:9962#11 — get_related_vectype_for_scalar_type accepts integer/pointer/real-float scalar elements only (tree-vect-stmts.cc:13387); pointer and padded Boolean elements are canonicalized to integers. Thus supported masked data modes are VECTOR_INT or VECTOR_FLOAT, and the later fixed-point mode-class tests cannot be reached. Scalar-word modes lack the vector mask required by vect_check_scalar_mask, which returns earlier.
gcc/tree-vect-stmts.cc:9963#1 — get_related_vectype_for_scalar_type accepts integer/pointer/real-float scalar elements only (tree-vect-stmts.cc:13387); pointer and padded Boolean elements are canonicalized to integers. Thus supported masked data modes are VECTOR_INT or VECTOR_FLOAT, and the later fixed-point mode-class tests cannot be reached. Scalar-word modes lack the vector mask required by vect_check_scalar_mask, which returns earlier.
gcc/tree-vect-stmts.cc:9964#1 — vect_check_scalar_mask requires VECTOR_BOOLEAN_TYPE_P(mask_vectype) before returning true (tree-vect-stmts.cc:2810); TYPE_MODE cannot take its non-vector-type arm for that mask.
gcc/tree-vect-stmts.cc:9968#1 — unable: tried conditional loads with runtime, reversed and constant strides, grouped widths 1-4, and gathers disabled. These were promoted to gather/emulated-gather forms or rejected for gaps before this point; did not retain a masked VMAT_ELEMENTWISE access here.
gcc/tree-vect-stmts.cc:9977#1 — the x86 cc1 backend has no vec_load_lanes/mask_load_lanes optab. SLP discovery sets ldst_lanes only after vect_load_lanes_supported succeeds; it cannot mark a load-lane node or select VMAT_LOAD_STORE_LANES on this backend.
gcc/tree-vect-stmts.cc:10008#0 — unable: tried masked _Bool and unsigned _BitInt(15) loads and padded invariant loads on Haswell/AVX-512. Selected masked-load else sets contained MASK_LOAD_ELSE_ZERO (or no padded masked vector was accepted), so the explicit zeroing/unsupported-vector-select path was not reached.
gcc/tree-vect-stmts.cc:10009#2 — unable: tried masked _Bool and unsigned _BitInt(15) loads and padded invariant loads on Haswell/AVX-512. Selected masked-load else sets contained MASK_LOAD_ELSE_ZERO (or no padded masked vector was accepted), so the explicit zeroing/unsupported-vector-select path was not reached.
gcc/tree-vect-stmts.cc:10009#3 — unable: tried masked _Bool and unsigned _BitInt(15) loads and padded invariant loads on Haswell/AVX-512. Selected masked-load else sets contained MASK_LOAD_ELSE_ZERO (or no padded masked vector was accepted), so the explicit zeroing/unsupported-vector-select path was not reached.
gcc/tree-vect-stmts.cc:10009#4 — unable: tried masked _Bool and unsigned _BitInt(15) loads and padded invariant loads on Haswell/AVX-512. Selected masked-load else sets contained MASK_LOAD_ELSE_ZERO (or no padded masked vector was accepted), so the explicit zeroing/unsupported-vector-select path was not reached.
gcc/tree-vect-stmts.cc:10011#0 — unable: tried masked _Bool and unsigned _BitInt(15) loads and padded invariant loads on Haswell/AVX-512. Selected masked-load else sets contained MASK_LOAD_ELSE_ZERO (or no padded masked vector was accepted), so the explicit zeroing/unsupported-vector-select path was not reached.
gcc/tree-vect-stmts.cc:10011#1 — unable: tried masked _Bool and unsigned _BitInt(15) loads and padded invariant loads on Haswell/AVX-512. Selected masked-load else sets contained MASK_LOAD_ELSE_ZERO (or no padded masked vector was accepted), so the explicit zeroing/unsupported-vector-select path was not reached.
gcc/tree-vect-stmts.cc:10018#2 — unable: tried distinct external masks and mixed converted masks in raw GIMPLE loop/basic-block MASK_LOADs. Conversion analysis or scalar expansion failed before a load mask type conflict; internal masks that reached this check were accepted by vect_maybe_update_slp_op_vectype.
gcc/tree-vect-stmts.cc:10018#4 — unable: tried distinct external masks and mixed converted masks in raw GIMPLE loop/basic-block MASK_LOADs. Conversion analysis or scalar expansion failed before a load mask type conflict; internal masks that reached this check were accepted by vect_maybe_update_slp_op_vectype.
gcc/tree-vect-stmts.cc:10021#0 — unable: tried distinct external masks and mixed converted masks in raw GIMPLE loop/basic-block MASK_LOADs. Conversion analysis or scalar expansion failed before a load mask type conflict; internal masks that reached this check were accepted by vect_maybe_update_slp_op_vectype.
gcc/tree-vect-stmts.cc:10021#1 — unable: tried distinct external masks and mixed converted masks in raw GIMPLE loop/basic-block MASK_LOADs. Conversion analysis or scalar expansion failed before a load mask type conflict; internal masks that reached this check were accepted by vect_maybe_update_slp_op_vectype.
gcc/tree-vect-stmts.cc:10036#0 — the x86 cc1 backend has no vec_load_lanes/mask_load_lanes optab. SLP discovery sets ldst_lanes only after vect_load_lanes_supported succeeds; it cannot mark a load-lane node or select VMAT_LOAD_STORE_LANES on this backend.
gcc/tree-vect-stmts.cc:10057#1 — zero-step loop-load analysis clears DR_GROUP_FIRST_ELEMENT/DR_GROUP_NEXT_ELEMENT (tree-vect-data-refs.cc:3357), preventing a grouped VMAT_INVARIANT load from reaching this assertion.
gcc/tree-vect-stmts.cc:10057#3 — a masked VMAT_INVARIANT load is rejected by the unsupported masked access-type test at 9976-9982, before this assertion.
gcc/tree-vect-stmts.cc:10057#4 — get_load_store_type selects VMAT_INVARIANT only for cmp == 0 && loop_vinfo (2241); bb_vinfo is null for this case. This target is the failing final assertion arm.
gcc/tree-vect-stmts.cc:10081#1 — unable: tried known-size global arrays, initialized non-common arrays, loads before one/two early breaks, and disabled sinking/loop-invariant motion. The invariant load was analyzed, but DR_SCALAR_KNOWN_BOUNDS remained false; did not reach the known-bounds short circuit.
gcc/tree-vect-stmts.cc:10103#4 — this arm requires !vf.is_constant(); the x86 backend supplies fixed-size vector and scalar-word modes, so its vectorization factor is constant.
gcc/tree-vect-stmts.cc:10197#0 — analysis at 10103 rejects non-uniform invariant loads whenever hoist_p is false. Transformation with hoist_p false therefore reaches this assertion only with uniform_p true.
gcc/tree-vect-stmts.cc:10224#0 — check_load_store_for_partial_vectors disallows partial vectors for VMAT_ELEMENTWISE/VMAT_STRIDED_SLP before transformation; this edge is an assertion failure requiring partial-vector use despite that rejection.
gcc/tree-vect-stmts.cc:10225#0 — vect_analyze_data_ref_access clears groups for nested references and rejects nonconsecutive nested accesses (tree-vect-data-refs.cc:3377-3416); nonconstant nested strides are rejected at 5332. These assertion-failure edges require the rejected nested grouped/strided state.
gcc/tree-vect-stmts.cc:10297#1 — LOOP_VINFO_IV_INCREMENT_INVARIANT_P is !LOOP_VINFO_USING_SELECT_VL_P (tree-vectorizer.h:1328); the x86 backend has no variable-length/select-VL vector-loop implementation.
gcc/tree-vect-stmts.cc:10344#1 — unable: tried runtime strides, negative constant strides, assumed alignment and speculative early-break loads on x86-64/Haswell/AVX-512. Accesses reaching these tests had aligned or supported-unaligned moves; speculative strided cases were rejected earlier by get_load_store_type, before an unsupported alignment could reach these arms.
gcc/tree-vect-stmts.cc:10378#1 — unable: tried assumed-aligned runtime strides multiplied by 16 and constant reverse grouped loads. Runtime-step alignment analysis remained unknown; reverse partial groups forced mis_align to -1 or selected the whole-vector path. Did not obtain dr_aligned in the partial-vector composition path.
gcc/tree-vect-stmts.cc:10379#1 — unable: tried runtime strides, negative constant strides, assumed alignment and speculative early-break loads on x86-64/Haswell/AVX-512. Accesses reaching these tests had aligned or supported-unaligned moves; speculative strided cases were rejected earlier by get_load_store_type, before an unsupported alignment could reach these arms.


<!-- vectorizable_load, requested edges in lines 10930-11428; x86 cc1 CLI probes -->
gcc/tree-vect-stmts.cc:10930#0 — The x86 backend supplies no vec_load_lanes, vec_mask_load_lanes or vec_mask_len_load_lanes optab. vect_load_lanes_supported must succeed before get_load_store_type can select VMAT_LOAD_STORE_LANES; the enclosing load-lanes block at 10786 is never entered on this cc1.
gcc/tree-vect-stmts.cc:10930#1 — The x86 backend supplies no vec_load_lanes, vec_mask_load_lanes or vec_mask_len_load_lanes optab. vect_load_lanes_supported must succeed before get_load_store_type can select VMAT_LOAD_STORE_LANES; the enclosing load-lanes block at 10786 is never entered on this cc1.
gcc/tree-vect-stmts.cc:10942#0 — The x86 backend supplies no vec_load_lanes, vec_mask_load_lanes or vec_mask_len_load_lanes optab. vect_load_lanes_supported must succeed before get_load_store_type can select VMAT_LOAD_STORE_LANES; the enclosing load-lanes block at 10786 is never entered on this cc1.
gcc/tree-vect-stmts.cc:10942#1 — The x86 backend supplies no vec_load_lanes, vec_mask_load_lanes or vec_mask_len_load_lanes optab. vect_load_lanes_supported must succeed before get_load_store_type can select VMAT_LOAD_STORE_LANES; the enclosing load-lanes block at 10786 is never entered on this cc1.
gcc/tree-vect-stmts.cc:10944#0 — The x86 backend supplies no vec_load_lanes, vec_mask_load_lanes or vec_mask_len_load_lanes optab. vect_load_lanes_supported must succeed before get_load_store_type can select VMAT_LOAD_STORE_LANES; the enclosing load-lanes block at 10786 is never entered on this cc1.
gcc/tree-vect-stmts.cc:10944#1 — The x86 backend supplies no vec_load_lanes, vec_mask_load_lanes or vec_mask_len_load_lanes optab. vect_load_lanes_supported must succeed before get_load_store_type can select VMAT_LOAD_STORE_LANES; the enclosing load-lanes block at 10786 is never entered on this cc1.
gcc/tree-vect-stmts.cc:10949#0 — The x86 backend supplies no vec_load_lanes, vec_mask_load_lanes or vec_mask_len_load_lanes optab. vect_load_lanes_supported must succeed before get_load_store_type can select VMAT_LOAD_STORE_LANES; the enclosing load-lanes block at 10786 is never entered on this cc1.
gcc/tree-vect-stmts.cc:10949#1 — The x86 backend supplies no vec_load_lanes, vec_mask_load_lanes or vec_mask_len_load_lanes optab. vect_load_lanes_supported must succeed before get_load_store_type can select VMAT_LOAD_STORE_LANES; the enclosing load-lanes block at 10786 is never entered on this cc1.
gcc/tree-vect-stmts.cc:10963#1 — Grouped/strided gathers, ls.ls_type punning and gather load permutations require the IFN path selected by vect_use_grouped_gather or vect_use_strided_gather_scatters_p (tree-vect-stmts.cc:2472-2513). Both require gather/strided-load optabs absent from x86. The available legacy/emulated paths have STMT_VINFO_GATHER_SCATTER_P true, grouped_load false, ls.ls_type null and ls.slp_perm false; they cannot reach this edge.
gcc/tree-vect-stmts.cc:10963#2 — Grouped/strided gathers, ls.ls_type punning and gather load permutations require the IFN path selected by vect_use_grouped_gather or vect_use_strided_gather_scatters_p (tree-vect-stmts.cc:2472-2513). Both require gather/strided-load optabs absent from x86. The available legacy/emulated paths have STMT_VINFO_GATHER_SCATTER_P true, grouped_load false, ls.ls_type null and ls.slp_perm false; they cannot reach this edge.
gcc/tree-vect-stmts.cc:10963#4 — This is the assertion-failure edge: grouped_load or ls.slp_perm would be true while ls.ls_type is null. The only grouped gather selection assigns ls.ls_type at 2512; x86 cannot select that path because it lacks gather IFN/strided-load optabs.
gcc/tree-vect-stmts.cc:10963#5 — Grouped/strided gathers, ls.ls_type punning and gather load permutations require the IFN path selected by vect_use_grouped_gather or vect_use_strided_gather_scatters_p (tree-vect-stmts.cc:2472-2513). Both require gather/strided-load optabs absent from x86. The available legacy/emulated paths have STMT_VINFO_GATHER_SCATTER_P true, grouped_load false, ls.ls_type null and ls.slp_perm false; they cannot reach this edge.
gcc/tree-vect-stmts.cc:10971#0 — Grouped/strided gathers, ls.ls_type punning and gather load permutations require the IFN path selected by vect_use_grouped_gather or vect_use_strided_gather_scatters_p (tree-vect-stmts.cc:2472-2513). Both require gather/strided-load optabs absent from x86. The available legacy/emulated paths have STMT_VINFO_GATHER_SCATTER_P true, grouped_load false, ls.ls_type null and ls.slp_perm false; they cannot reach this edge.
gcc/tree-vect-stmts.cc:10975#1 — Grouped/strided gathers, ls.ls_type punning and gather load permutations require the IFN path selected by vect_use_grouped_gather or vect_use_strided_gather_scatters_p (tree-vect-stmts.cc:2472-2513). Both require gather/strided-load optabs absent from x86. The available legacy/emulated paths have STMT_VINFO_GATHER_SCATTER_P true, grouped_load false, ls.ls_type null and ls.slp_perm false; they cannot reach this edge.
gcc/tree-vect-stmts.cc:10986#0 — Grouped/strided gathers, ls.ls_type punning and gather load permutations require the IFN path selected by vect_use_grouped_gather or vect_use_strided_gather_scatters_p (tree-vect-stmts.cc:2472-2513). Both require gather/strided-load optabs absent from x86. The available legacy/emulated paths have STMT_VINFO_GATHER_SCATTER_P true, grouped_load false, ls.ls_type null and ls.slp_perm false; they cannot reach this edge.
gcc/tree-vect-stmts.cc:10986#1 — Grouped/strided gathers, ls.ls_type punning and gather load permutations require the IFN path selected by vect_use_grouped_gather or vect_use_strided_gather_scatters_p (tree-vect-stmts.cc:2472-2513). Both require gather/strided-load optabs absent from x86. The available legacy/emulated paths have STMT_VINFO_GATHER_SCATTER_P true, grouped_load false, ls.ls_type null and ls.slp_perm false; they cannot reach this edge.
gcc/tree-vect-stmts.cc:11019#2 — Grouped/strided gathers, ls.ls_type punning and gather load permutations require the IFN path selected by vect_use_grouped_gather or vect_use_strided_gather_scatters_p (tree-vect-stmts.cc:2472-2513). Both require gather/strided-load optabs absent from x86. The available legacy/emulated paths have STMT_VINFO_GATHER_SCATTER_P true, grouped_load false, ls.ls_type null and ls.slp_perm false; they cannot reach this edge.
gcc/tree-vect-stmts.cc:11027#0 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11029#0 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11029#1 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11032#0 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11032#1 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11032#2 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11032#3 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11032#4 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11032#5 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11037#0 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11037#1 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11048#0 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11048#1 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11055#0 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11055#1 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11056#0 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11056#1 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11056#2 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11056#3 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11059#0 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11059#1 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11062#0 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11062#1 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11065#0 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11065#1 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11066#0 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11066#1 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11082#0 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11082#1 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11084#0 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11084#1 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11093#0 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11093#1 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11100#0 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11100#1 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11103#0 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11103#1 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11104#0 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11104#1 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11109#0 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11109#1 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11109#2 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11109#3 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11111#0 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11111#1 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11127#0 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11127#1 — The x86 backend supplies no gather_load, mask_gather_load, mask_len_gather_load or mask_len_strided_load optab. vect_gather_scatter_fn_p returns false when its supported configuration list is empty (tree-vect-data-refs.cc:4566-4569), preventing VMAT_GATHER_SCATTER_IFN. x86 hardware gathers are selected through ix86_vectorize_builtin_gather as VMAT_GATHER_SCATTER_LEGACY instead.
gcc/tree-vect-stmts.cc:11145#1 — This assertion-failure edge requires final_len nonnull in VMAT_GATHER_SCATTER_LEGACY. final_len is initialized null at 11006 and assigned only in the mutually exclusive VMAT_GATHER_SCATTER_IFN block (11085-11088).
gcc/tree-vect-stmts.cc:11145#2 — This assertion-failure edge requires nunits.is_constant() false. x86 legacy gather builtins accept only fixed-size V2/V4/V8/V16 SI/DI/SF/DF modes (i386-builtins.cc:1763-1832).
gcc/tree-vect-stmts.cc:11179#3 — This is the non-VECTOR_TYPE arm of the first TYPE_MODE macro expansion. final_mask is produced by vect_get_loop_mask/prepare_vec_mask from vector Boolean types; vect_check_scalar_mask requires VECTOR_BOOLEAN_TYPE_P before accepting a statement mask.
gcc/tree-vect-stmts.cc:11179#7 — This is the non-VECTOR_TYPE arm of the second TYPE_MODE macro expansion in SCALAR_INT_MODE_P. Accepted loop/statement masks have vector Boolean tree types even when AVX-512 represents them in scalar integer machine modes.
gcc/tree-vect-stmts.cc:11179#9 — This edge requires the mask machine mode to have class MODE_PARTIAL_INT. ix86_get_mask_mode (i386.cc:26439) chooses ordinary integer modes for AVX-512 masks or vector modes for SSE/AVX2 masks, never partial integer modes.
gcc/tree-vect-stmts.cc:11230#1 — After excluding equal lane counts and data lanes equal to twice the offset lanes, this edge requires a fourth lane-count ratio. ix86_vectorize_builtin_gather accepts only 32/64-bit data and 32/64-bit indices, so valid ratios are 1, 2 and 1/2; the remaining valid case must satisfy nunits*2 == offset_nunits.
gcc/tree-vect-stmts.cc:11265#0 — This assertion-failure edge requires final_mask for an emulated gather. vectorizable_load rejects masked VMAT_GATHER_SCATTER_EMULATED at 9987-9993, and check_load_store_for_partial_vectors disallows partial-vector emulated gathers before transformation.
gcc/tree-vect-stmts.cc:11328#0 — data_ref is initialized NULL_TREE at function entry. Every IFN, legacy and emulated gather construction path explicitly sets it to NULL_TREE (11140, 11162, 11228, 11257, 11323); none assigns a nonnull reference before this check.
gcc/tree-vect-stmts.cc:11334#0 — need_zeroing is initialized false at 9939 and can only become true before this point in the load-lanes block or the IFN gather block at 11105. x86 supports neither optab path; legacy/emulated gathers leave it false.
gcc/tree-vect-stmts.cc:11341#0 — need_zeroing is initialized false at 9939 and can only become true before this point in the load-lanes block or the IFN gather block at 11105. x86 supports neither optab path; legacy/emulated gathers leave it false.
gcc/tree-vect-stmts.cc:11353#0 — Grouped/strided gathers, ls.ls_type punning and gather load permutations require the IFN path selected by vect_use_grouped_gather or vect_use_strided_gather_scatters_p (tree-vect-stmts.cc:2472-2513). Both require gather/strided-load optabs absent from x86. The available legacy/emulated paths have STMT_VINFO_GATHER_SCATTER_P true, grouped_load false, ls.ls_type null and ls.slp_perm false; they cannot reach this edge.
gcc/tree-vect-stmts.cc:11365#1 — All three gather implementations continue the enclosing loop during costing (11046, 11152 and 11281). Execution reaching this check necessarily has costing_p false, so the !costing_p false edge cannot run.
gcc/tree-vect-stmts.cc:11367#0 — Grouped/strided gathers, ls.ls_type punning and gather load permutations require the IFN path selected by vect_use_grouped_gather or vect_use_strided_gather_scatters_p (tree-vect-stmts.cc:2472-2513). Both require gather/strided-load optabs absent from x86. The available legacy/emulated paths have STMT_VINFO_GATHER_SCATTER_P true, grouped_load false, ls.ls_type null and ls.slp_perm false; they cannot reach this edge.
gcc/tree-vect-stmts.cc:11374#0 — Grouped/strided gathers, ls.ls_type punning and gather load permutations require the IFN path selected by vect_use_grouped_gather or vect_use_strided_gather_scatters_p (tree-vect-stmts.cc:2472-2513). Both require gather/strided-load optabs absent from x86. The available legacy/emulated paths have STMT_VINFO_GATHER_SCATTER_P true, grouped_load false, ls.ls_type null and ls.slp_perm false; they cannot reach this edge.
gcc/tree-vect-stmts.cc:11376#0 — Grouped/strided gathers, ls.ls_type punning and gather load permutations require the IFN path selected by vect_use_grouped_gather or vect_use_strided_gather_scatters_p (tree-vect-stmts.cc:2472-2513). Both require gather/strided-load optabs absent from x86. The available legacy/emulated paths have STMT_VINFO_GATHER_SCATTER_P true, grouped_load false, ls.ls_type null and ls.slp_perm false; they cannot reach this edge.
gcc/tree-vect-stmts.cc:11376#1 — Grouped/strided gathers, ls.ls_type punning and gather load permutations require the IFN path selected by vect_use_grouped_gather or vect_use_strided_gather_scatters_p (tree-vect-stmts.cc:2472-2513). Both require gather/strided-load optabs absent from x86. The available legacy/emulated paths have STMT_VINFO_GATHER_SCATTER_P true, grouped_load false, ls.ls_type null and ls.slp_perm false; they cannot reach this edge.
gcc/tree-vect-stmts.cc:11378#0 — Grouped/strided gathers, ls.ls_type punning and gather load permutations require the IFN path selected by vect_use_grouped_gather or vect_use_strided_gather_scatters_p (tree-vect-stmts.cc:2472-2513). Both require gather/strided-load optabs absent from x86. The available legacy/emulated paths have STMT_VINFO_GATHER_SCATTER_P true, grouped_load false, ls.ls_type null and ls.slp_perm false; they cannot reach this edge.
gcc/tree-vect-stmts.cc:11378#1 — Grouped/strided gathers, ls.ls_type punning and gather load permutations require the IFN path selected by vect_use_grouped_gather or vect_use_strided_gather_scatters_p (tree-vect-stmts.cc:2472-2513). Both require gather/strided-load optabs absent from x86. The available legacy/emulated paths have STMT_VINFO_GATHER_SCATTER_P true, grouped_load false, ls.ls_type null and ls.slp_perm false; they cannot reach this edge.
gcc/tree-vect-stmts.cc:11387#0 — Grouped/strided gathers, ls.ls_type punning and gather load permutations require the IFN path selected by vect_use_grouped_gather or vect_use_strided_gather_scatters_p (tree-vect-stmts.cc:2472-2513). Both require gather/strided-load optabs absent from x86. The available legacy/emulated paths have STMT_VINFO_GATHER_SCATTER_P true, grouped_load false, ls.ls_type null and ls.slp_perm false; they cannot reach this edge.
gcc/tree-vect-stmts.cc:11387#1 — Grouped/strided gathers, ls.ls_type punning and gather load permutations require the IFN path selected by vect_use_grouped_gather or vect_use_strided_gather_scatters_p (tree-vect-stmts.cc:2472-2513). Both require gather/strided-load optabs absent from x86. The available legacy/emulated paths have STMT_VINFO_GATHER_SCATTER_P true, grouped_load false, ls.ls_type null and ls.slp_perm false; they cannot reach this edge.
gcc/tree-vect-stmts.cc:11404#2 — This is the assertion-failure edge requiring an access type other than VMAT_CONTIGUOUS or VMAT_CONTIGUOUS_REVERSE after invariant, elementwise/strided, load-lanes and all gather cases have already returned. get_load_store_type and the preceding access-type dispatch exhaust the other supported load forms.
gcc/tree-vect-stmts.cc:11428#1 — unable: tried addressable OpenMP SIMD private scalars/arrays, selected private-object pointers, runtime element/byte/integer offsets, assumed-aligned pointers, XOR-derived pointers and disabled propagation/PRE/FRE passes on Haswell/AVX-512. References recognized as SIMD-lane loads retained ADDR_EXPR bases; pointer-derived references were handled as gathers or lost SIMD-lane recognition before this check.

gcc/tree-vect-stmts.cc:11429#1 — unable: tried addressable OpenMP SIMD private scalars and arrays, private-array offsets, and typed GIMPLE loads inlined into SIMD loops on Haswell/AVX-512. SIMD-lane references reaching this check always had ADDR_EXPR of a generated VAR_DECL; no non-VAR address operand reached it.
gcc/tree-vect-stmts.cc:11430#1 — SIMD-lane recognition explicitly sets DR_OFFSET(newdr)=0 (tree-vect-data-refs.cc:5181). vect_update_inits_of_drs (tree-vect-loop-manip.cc:2954) excludes SIMD-lane accesses from offset updates; the get_dr_vinfo_offset result stays zero. Nested SIMD-lane references are rejected at tree-vect-data-refs.cc:5300.
gcc/tree-vect-stmts.cc:11434#2 — unable: tried OpenMP SIMD private scalars/arrays and private offsets on Haswell/AVX-512, with SRA, sinking, dominator optimization and loop invariant motion disabled. Every zero-offset, zero-init private load that passed the alias check had dr_aligned; forcing the generated private array alignment prevented testing the other OR operand.
gcc/tree-vect-stmts.cc:11435#0 — unable: tried OpenMP SIMD private scalars/arrays and private offsets on Haswell/AVX-512, with SRA, sinking, dominator optimization and loop invariant motion disabled. Every zero-offset, zero-init private load that passed the alias check had dr_aligned; forcing the generated private array alignment prevented testing the other OR operand.
gcc/tree-vect-stmts.cc:11435#1 — get_load_store_type rejects dr_unaligned_unsupported at tree-vect-stmts.cc:2680; explicit realignment requires vec_realign_load_optab, which x86 does not provide. The only surviving schemes are dr_aligned and dr_unaligned_supported, so both OR operands cannot be false.
gcc/tree-vect-stmts.cc:11456#0 — vect_supportable_dr_alignment (tree-vect-data-refs.cc:6780-6802) selects explicit realignment only when can_implement_p(vec_realign_load_optab, mode) holds. The x86 backend defines no vec_realign_load pattern; this cc1 cannot select dr_explicit_realign or dr_explicit_realign_optimized for any -march setting.
gcc/tree-vect-stmts.cc:11463#0 — vect_supportable_dr_alignment (tree-vect-data-refs.cc:6780-6802) selects explicit realignment only when can_implement_p(vec_realign_load_optab, mode) holds. The x86 backend defines no vec_realign_load pattern; this cc1 cannot select dr_explicit_realign or dr_explicit_realign_optimized for any -march setting.
gcc/tree-vect-stmts.cc:11463#1 — vect_supportable_dr_alignment (tree-vect-data-refs.cc:6780-6802) selects explicit realignment only when can_implement_p(vec_realign_load_optab, mode) holds. The x86 backend defines no vec_realign_load pattern; this cc1 cannot select dr_explicit_realign or dr_explicit_realign_optimized for any -march setting.
gcc/tree-vect-stmts.cc:11475#1 — The grouped_load=true edge is bypassed by construction in this contiguous-load path. The grouped/permuted setup unconditionally resets grouped_load=false at tree-vect-stmts.cc:10596; the ungrouped setup already has it false. Load-lanes and gather/elementwise paths return before this region.
gcc/tree-vect-stmts.cc:11502#1 — Only dr_aligned/dr_unaligned_supported can reach this switch on x86, and those share case edge #0. Explicit realignment requires the absent vec_realign_load_optab (tree-vect-data-refs.cc:6780); dr_unaligned_unsupported is rejected by get_load_store_type at tree-vect-stmts.cc:2680, excluding the default edge as well.
gcc/tree-vect-stmts.cc:11502#2 — Only dr_aligned/dr_unaligned_supported can reach this switch on x86, and those share case edge #0. Explicit realignment requires the absent vec_realign_load_optab (tree-vect-data-refs.cc:6780); dr_unaligned_unsupported is rejected by get_load_store_type at tree-vect-stmts.cc:2680, excluding the default edge as well.
gcc/tree-vect-stmts.cc:11502#3 — Only dr_aligned/dr_unaligned_supported can reach this switch on x86, and those share case edge #0. Explicit realignment requires the absent vec_realign_load_optab (tree-vect-data-refs.cc:6780); dr_unaligned_unsupported is rejected by get_load_store_type at tree-vect-stmts.cc:2680, excluding the default edge as well.
gcc/tree-vect-stmts.cc:11529#1 — This is TYPE_MODE's non-VECTOR_TYPE arm (tree.h:2455-2457), not a choice of vector machine mode. vectype is a vector tree type obtained from SLP_TREE_VECTYPE even when its machine mode is a scalar word mode.
gcc/tree-vect-stmts.cc:11532#0 — The x86 backend has neither len_load nor mask_len_load patterns. get_len_load_store_mode (optabs-tree.cc:600-670) returns no mode, and vect_verify_loop_lens (tree-vect-loop.cc:1265-1270) rejects length-controlled loops. partial_ifn can only be IFN_LAST or IFN_MASK_LOAD here, so final_len stays null.
gcc/tree-vect-stmts.cc:11538#0 — The x86 backend has neither len_load nor mask_len_load patterns. get_len_load_store_mode (optabs-tree.cc:600-670) returns no mode, and vect_verify_loop_lens (tree-vect-loop.cc:1265-1270) rejects length-controlled loops. partial_ifn can only be IFN_LAST or IFN_MASK_LOAD here, so final_len stays null.
gcc/tree-vect-stmts.cc:11538#1 — The x86 backend has neither len_load nor mask_len_load patterns. get_len_load_store_mode (optabs-tree.cc:600-670) returns no mode, and vect_verify_loop_lens (tree-vect-loop.cc:1265-1270) rejects length-controlled loops. partial_ifn can only be IFN_LAST or IFN_MASK_LOAD here, so final_len stays null.
gcc/tree-vect-stmts.cc:11544#0 — The failure arm requires backend masked-load support to disappear between analysis and transformation. Explicitly masked contiguous loads are checked with can_vec_mask_load_store_p at tree-vect-stmts.cc:9962-9966; partial-loop masks are checked by check_load_store_for_partial_vectors before transformation. The target options/modes do not change between these checks.
gcc/tree-vect-stmts.cc:11545#1 — This is TYPE_MODE's non-VECTOR_TYPE arm. vect_check_scalar_mask requires VECTOR_BOOLEAN_TYPE_P for statement masks, and vect_get_loop_mask/prepare_vec_mask produce vector-Boolean tree types. AVX-512 masks still have vector tree types despite scalar integer machine modes.
gcc/tree-vect-stmts.cc:11551#0 — The x86 backend has neither len_load nor mask_len_load patterns. get_len_load_store_mode (optabs-tree.cc:600-670) returns no mode, and vect_verify_loop_lens (tree-vect-loop.cc:1265-1270) rejects length-controlled loops. partial_ifn can only be IFN_LAST or IFN_MASK_LOAD here, so final_len stays null.
gcc/tree-vect-stmts.cc:11553#0 — The x86 backend has neither len_load nor mask_len_load patterns. get_len_load_store_mode (optabs-tree.cc:600-670) returns no mode, and vect_verify_loop_lens (tree-vect-loop.cc:1265-1270) rejects length-controlled loops. partial_ifn can only be IFN_LAST or IFN_MASK_LOAD here, so final_len stays null.
gcc/tree-vect-stmts.cc:11553#1 — The x86 backend has neither len_load nor mask_len_load patterns. get_len_load_store_mode (optabs-tree.cc:600-670) returns no mode, and vect_verify_loop_lens (tree-vect-loop.cc:1265-1270) rejects length-controlled loops. partial_ifn can only be IFN_LAST or IFN_MASK_LOAD here, so final_len stays null.
gcc/tree-vect-stmts.cc:11559#0 — The x86 backend has neither len_load nor mask_len_load patterns. get_len_load_store_mode (optabs-tree.cc:600-670) returns no mode, and vect_verify_loop_lens (tree-vect-loop.cc:1265-1270) rejects length-controlled loops. partial_ifn can only be IFN_LAST or IFN_MASK_LOAD here, so final_len stays null.
gcc/tree-vect-stmts.cc:11559#1 — The x86 backend has neither len_load nor mask_len_load patterns. get_len_load_store_mode (optabs-tree.cc:600-670) returns no mode, and vect_verify_loop_lens (tree-vect-loop.cc:1265-1270) rejects length-controlled loops. partial_ifn can only be IFN_LAST or IFN_MASK_LOAD here, so final_len stays null.
gcc/tree-vect-stmts.cc:11567#0 — The x86 backend has neither len_load nor mask_len_load patterns. get_len_load_store_mode (optabs-tree.cc:600-670) returns no mode, and vect_verify_loop_lens (tree-vect-loop.cc:1265-1270) rejects length-controlled loops. partial_ifn can only be IFN_LAST or IFN_MASK_LOAD here, so final_len stays null.
gcc/tree-vect-stmts.cc:11576#0 — The x86 backend has neither len_load nor mask_len_load patterns. get_len_load_store_mode (optabs-tree.cc:600-670) returns no mode, and vect_verify_loop_lens (tree-vect-loop.cc:1265-1270) rejects length-controlled loops. partial_ifn can only be IFN_LAST or IFN_MASK_LOAD here, so final_len stays null.
gcc/tree-vect-stmts.cc:11583#0 — The x86 backend has neither len_load nor mask_len_load patterns. get_len_load_store_mode (optabs-tree.cc:600-670) returns no mode, and vect_verify_loop_lens (tree-vect-loop.cc:1265-1270) rejects length-controlled loops. partial_ifn can only be IFN_LAST or IFN_MASK_LOAD here, so final_len stays null.
gcc/tree-vect-stmts.cc:11583#1 — The x86 backend has neither len_load nor mask_len_load patterns. get_len_load_store_mode (optabs-tree.cc:600-670) returns no mode, and vect_verify_loop_lens (tree-vect-loop.cc:1265-1270) rejects length-controlled loops. partial_ifn can only be IFN_LAST or IFN_MASK_LOAD here, so final_len stays null.
gcc/tree-vect-stmts.cc:11590#0 — The x86 backend has neither len_load nor mask_len_load patterns. get_len_load_store_mode (optabs-tree.cc:600-670) returns no mode, and vect_verify_loop_lens (tree-vect-loop.cc:1265-1270) rejects length-controlled loops. partial_ifn can only be IFN_LAST or IFN_MASK_LOAD here, so final_len stays null.
gcc/tree-vect-stmts.cc:11590#1 — The x86 backend has neither len_load nor mask_len_load patterns. get_len_load_store_mode (optabs-tree.cc:600-670) returns no mode, and vect_verify_loop_lens (tree-vect-loop.cc:1265-1270) rejects length-controlled loops. partial_ifn can only be IFN_LAST or IFN_MASK_LOAD here, so final_len stays null.
gcc/tree-vect-stmts.cc:11592#0 — The x86 backend has neither len_load nor mask_len_load patterns. get_len_load_store_mode (optabs-tree.cc:600-670) returns no mode, and vect_verify_loop_lens (tree-vect-loop.cc:1265-1270) rejects length-controlled loops. partial_ifn can only be IFN_LAST or IFN_MASK_LOAD here, so final_len stays null.
gcc/tree-vect-stmts.cc:11592#1 — The x86 backend has neither len_load nor mask_len_load patterns. get_len_load_store_mode (optabs-tree.cc:600-670) returns no mode, and vect_verify_loop_lens (tree-vect-loop.cc:1265-1270) rejects length-controlled loops. partial_ifn can only be IFN_LAST or IFN_MASK_LOAD here, so final_len stays null.
gcc/tree-vect-stmts.cc:11593#0 — The x86 backend has neither len_load nor mask_len_load patterns. get_len_load_store_mode (optabs-tree.cc:600-670) returns no mode, and vect_verify_loop_lens (tree-vect-loop.cc:1265-1270) rejects length-controlled loops. partial_ifn can only be IFN_LAST or IFN_MASK_LOAD here, so final_len stays null.
gcc/tree-vect-stmts.cc:11593#1 — The x86 backend has neither len_load nor mask_len_load patterns. get_len_load_store_mode (optabs-tree.cc:600-670) returns no mode, and vect_verify_loop_lens (tree-vect-loop.cc:1265-1270) rejects length-controlled loops. partial_ifn can only be IFN_LAST or IFN_MASK_LOAD here, so final_len stays null.
gcc/tree-vect-stmts.cc:11610#0 — The x86 backend has neither len_load nor mask_len_load patterns. get_len_load_store_mode (optabs-tree.cc:600-670) returns no mode, and vect_verify_loop_lens (tree-vect-loop.cc:1265-1270) rejects length-controlled loops. partial_ifn can only be IFN_LAST or IFN_MASK_LOAD here, so final_len stays null.
gcc/tree-vect-stmts.cc:11610#1 — The x86 backend has neither len_load nor mask_len_load patterns. get_len_load_store_mode (optabs-tree.cc:600-670) returns no mode, and vect_verify_loop_lens (tree-vect-loop.cc:1265-1270) rejects length-controlled loops. partial_ifn can only be IFN_LAST or IFN_MASK_LOAD here, so final_len stays null.
gcc/tree-vect-stmts.cc:11630#0 — All x86 maskload expanders accept a const0_operand as their else operand (sse.md:30367-30401). get_supported_else_vals (internal-fn.cc:5447-5448) puts zero first, and vectorizable_load chooses the first supported value at tree-vect-stmts.cc:10042-10047. Thus maskload_elsval is MASK_LOAD_ELSE_ZERO; need_zeroing is never set in the contiguous masked-load path.
gcc/tree-vect-stmts.cc:11681#1 — This edge would require remain==0. The preceding known_ge check at tree-vect-stmts.cc:11660 diverts any completely unused load, including zero remaining elements, to ltype=NULL_TREE. Reaching 11680 implies 0 < remain < nunits for fixed-size x86 vectors.
gcc/tree-vect-stmts.cc:11695#2 — This is the assertion-failure edge requiring both new_vtype null and LOOP_VINFO_PEELING_FOR_GAPS false. get_load_store_type (tree-vect-stmts.cc:2351-2459) validates excess loads, requires a supported smaller composition or enables scalar peeling for gaps, and rejects unsupported cases before transformation.
gcc/tree-vect-stmts.cc:11702#1 — remain is computed from group_size, vf, gap, i and nunits. All are constants for the x86 backend, which has only fixed-size vector modes; remain.is_constant cannot be false.
gcc/tree-vect-stmts.cc:11707#3 — This edge requires constant_multiple_p(nunits,cpart_size) false after known_gt(nunits,cpart_size) held. On x86 nunits is a constant power of two, and cpart_size is 1 << ceil_log2(cremain), also a power of two. A smaller positive power of two always divides nunits.
gcc/tree-vect-stmts.cc:11739#1 — This edge is the zero arm of TYPE_ALIGN_RAW(ltype) inside TYPE_ALIGN_UNIT (tree.h:2528-2540). ltype is either the established vector type or a scalar/vector piece built by vector_vector_composition_type; those laid-out types have nonzero alignment.
gcc/tree-vect-stmts.cc:11739#3 — unable: tried known and unknown alignment, packed references, partial SLP tails, and assumed-aligned pointers with nonzero offsets using x86-64, AVX2, AVX-512, SSE1 and word modes. Unaligned schemes took the earlier arm; dr_aligned loads always had align >= TYPE_ALIGN_UNIT(ltype).
gcc/tree-vect-stmts.cc:11781#0 — This is the assertion-failure edge. ltype differs from vectype only when a nonnull vector_vector_composition_type result assigns both new_vtype and its piece type (11685-11688 or 11712-11716). Null ltype takes the separate zero-constructor path before this assertion.
gcc/tree-vect-stmts.cc:11806#0 — vect_supportable_dr_alignment (tree-vect-data-refs.cc:6780-6802) selects explicit realignment only when can_implement_p(vec_realign_load_optab, mode) holds. The x86 backend defines no vec_realign_load pattern; this cc1 cannot select dr_explicit_realign or dr_explicit_realign_optimized for any -march setting.
gcc/tree-vect-stmts.cc:11806#1 — vect_supportable_dr_alignment (tree-vect-data-refs.cc:6780-6802) selects explicit realignment only when can_implement_p(vec_realign_load_optab, mode) holds. The x86 backend defines no vec_realign_load pattern; this cc1 cannot select dr_explicit_realign or dr_explicit_realign_optimized for any -march setting.
gcc/tree-vect-stmts.cc:11812#0 — vect_supportable_dr_alignment (tree-vect-data-refs.cc:6780-6802) selects explicit realignment only when can_implement_p(vec_realign_load_optab, mode) holds. The x86 backend defines no vec_realign_load pattern; this cc1 cannot select dr_explicit_realign or dr_explicit_realign_optimized for any -march setting.
gcc/tree-vect-stmts.cc:11812#1 — vect_supportable_dr_alignment (tree-vect-data-refs.cc:6780-6802) selects explicit realignment only when can_implement_p(vec_realign_load_optab, mode) holds. The x86 backend defines no vec_realign_load pattern; this cc1 cannot select dr_explicit_realign or dr_explicit_realign_optimized for any -march setting.
gcc/tree-vect-stmts.cc:11818#0 — vect_supportable_dr_alignment (tree-vect-data-refs.cc:6780-6802) selects explicit realignment only when can_implement_p(vec_realign_load_optab, mode) holds. The x86 backend defines no vec_realign_load pattern; this cc1 cannot select dr_explicit_realign or dr_explicit_realign_optimized for any -march setting.
gcc/tree-vect-stmts.cc:11818#1 — vect_supportable_dr_alignment (tree-vect-data-refs.cc:6780-6802) selects explicit realignment only when can_implement_p(vec_realign_load_optab, mode) holds. The x86 backend defines no vec_realign_load pattern; this cc1 cannot select dr_explicit_realign or dr_explicit_realign_optimized for any -march setting.
gcc/tree-vect-stmts.cc:11848#0 — vect_supportable_dr_alignment (tree-vect-data-refs.cc:6780-6802) selects explicit realignment only when can_implement_p(vec_realign_load_optab, mode) holds. The x86 backend defines no vec_realign_load pattern; this cc1 cannot select dr_explicit_realign or dr_explicit_realign_optimized for any -march setting.
gcc/tree-vect-stmts.cc:11848#1 — vect_supportable_dr_alignment (tree-vect-data-refs.cc:6780-6802) selects explicit realignment only when can_implement_p(vec_realign_load_optab, mode) holds. The x86 backend defines no vec_realign_load pattern; this cc1 cannot select dr_explicit_realign or dr_explicit_realign_optimized for any -march setting.
gcc/tree-vect-stmts.cc:11860#0 — vect_supportable_dr_alignment (tree-vect-data-refs.cc:6780-6802) selects explicit realignment only when can_implement_p(vec_realign_load_optab, mode) holds. The x86 backend defines no vec_realign_load pattern; this cc1 cannot select dr_explicit_realign or dr_explicit_realign_optimized for any -march setting.
gcc/tree-vect-stmts.cc:11860#1 — vect_supportable_dr_alignment (tree-vect-data-refs.cc:6780-6802) selects explicit realignment only when can_implement_p(vec_realign_load_optab, mode) holds. The x86 backend defines no vec_realign_load pattern; this cc1 cannot select dr_explicit_realign or dr_explicit_realign_optimized for any -march setting.
gcc/tree-vect-stmts.cc:11862#0 — vect_supportable_dr_alignment (tree-vect-data-refs.cc:6780-6802) selects explicit realignment only when can_implement_p(vec_realign_load_optab, mode) holds. The x86 backend defines no vec_realign_load pattern; this cc1 cannot select dr_explicit_realign or dr_explicit_realign_optimized for any -march setting.
gcc/tree-vect-stmts.cc:11862#1 — vect_supportable_dr_alignment (tree-vect-data-refs.cc:6780-6802) selects explicit realignment only when can_implement_p(vec_realign_load_optab, mode) holds. The x86 backend defines no vec_realign_load pattern; this cc1 cannot select dr_explicit_realign or dr_explicit_realign_optimized for any -march setting.
gcc/tree-vect-stmts.cc:11891#1 — At tree-vect-stmts.cc:11404 the access type is asserted to be VMAT_CONTIGUOUS or VMAT_CONTIGUOUS_REVERSE after every other access-type implementation returned. The access type is const at 9930 and is never changed in the region; this edge would violate that established invariant.
gcc/tree-vect-stmts.cc:11894#1 — vect_supportable_dr_alignment (tree-vect-data-refs.cc:6780-6802) selects explicit realignment only when can_implement_p(vec_realign_load_optab, mode) holds. The x86 backend defines no vec_realign_load pattern; this cc1 cannot select dr_explicit_realign or dr_explicit_realign_optimized for any -march setting.
gcc/tree-vect-stmts.cc:11895#0 — vect_supportable_dr_alignment (tree-vect-data-refs.cc:6780-6802) selects explicit realignment only when can_implement_p(vec_realign_load_optab, mode) holds. The x86 backend defines no vec_realign_load pattern; this cc1 cannot select dr_explicit_realign or dr_explicit_realign_optimized for any -march setting.
gcc/tree-vect-stmts.cc:11916#0 — All x86 maskload expanders accept a const0_operand as their else operand (sse.md:30367-30401). get_supported_else_vals (internal-fn.cc:5447-5448) puts zero first, and vectorizable_load chooses the first supported value at tree-vect-stmts.cc:10042-10047. Thus maskload_elsval is MASK_LOAD_ELSE_ZERO; need_zeroing is never set in the contiguous masked-load path.
gcc/tree-vect-stmts.cc:11923#0 — All x86 maskload expanders accept a const0_operand as their else operand (sse.md:30367-30401). get_supported_else_vals (internal-fn.cc:5447-5448) puts zero first, and vectorizable_load chooses the first supported value at tree-vect-stmts.cc:10042-10047. Thus maskload_elsval is MASK_LOAD_ELSE_ZERO; need_zeroing is never set in the contiguous masked-load path.
gcc/tree-vect-stmts.cc:11941#1 — vect_supportable_dr_alignment (tree-vect-data-refs.cc:6780-6802) selects explicit realignment only when can_implement_p(vec_realign_load_optab, mode) holds. The x86 backend defines no vec_realign_load pattern; this cc1 cannot select dr_explicit_realign or dr_explicit_realign_optimized for any -march setting.
gcc/tree-vect-stmts.cc:11942#0 — vect_supportable_dr_alignment (tree-vect-data-refs.cc:6780-6802) selects explicit realignment only when can_implement_p(vec_realign_load_optab, mode) holds. The x86 backend defines no vec_realign_load pattern; this cc1 cannot select dr_explicit_realign or dr_explicit_realign_optimized for any -march setting.
gcc/tree-vect-stmts.cc:11945#0 — vect_supportable_dr_alignment (tree-vect-data-refs.cc:6780-6802) selects explicit realignment only when can_implement_p(vec_realign_load_optab, mode) holds. The x86 backend defines no vec_realign_load pattern; this cc1 cannot select dr_explicit_realign or dr_explicit_realign_optimized for any -march setting.
gcc/tree-vect-stmts.cc:11945#1 — vect_supportable_dr_alignment (tree-vect-data-refs.cc:6780-6802) selects explicit realignment only when can_implement_p(vec_realign_load_optab, mode) holds. The x86 backend defines no vec_realign_load pattern; this cc1 cannot select dr_explicit_realign or dr_explicit_realign_optimized for any -march setting.
gcc/tree-vect-stmts.cc:11954#0 — vect_supportable_dr_alignment (tree-vect-data-refs.cc:6780-6802) selects explicit realignment only when can_implement_p(vec_realign_load_optab, mode) holds. The x86 backend defines no vec_realign_load pattern; this cc1 cannot select dr_explicit_realign or dr_explicit_realign_optimized for any -march setting.
gcc/tree-vect-stmts.cc:11954#1 — vect_supportable_dr_alignment (tree-vect-data-refs.cc:6780-6802) selects explicit realignment only when can_implement_p(vec_realign_load_optab, mode) holds. The x86 backend defines no vec_realign_load pattern; this cc1 cannot select dr_explicit_realign or dr_explicit_realign_optimized for any -march setting.
gcc/tree-vect-stmts.cc:11956#0 — vect_supportable_dr_alignment (tree-vect-data-refs.cc:6780-6802) selects explicit realignment only when can_implement_p(vec_realign_load_optab, mode) holds. The x86 backend defines no vec_realign_load pattern; this cc1 cannot select dr_explicit_realign or dr_explicit_realign_optimized for any -march setting.
gcc/tree-vect-stmts.cc:11956#1 — vect_supportable_dr_alignment (tree-vect-data-refs.cc:6780-6802) selects explicit realignment only when can_implement_p(vec_realign_load_optab, mode) holds. The x86 backend defines no vec_realign_load pattern; this cc1 cannot select dr_explicit_realign or dr_explicit_realign_optimized for any -march setting.
gcc/tree-vect-stmts.cc:11957#0 — vect_supportable_dr_alignment (tree-vect-data-refs.cc:6780-6802) selects explicit realignment only when can_implement_p(vec_realign_load_optab, mode) holds. The x86 backend defines no vec_realign_load pattern; this cc1 cannot select dr_explicit_realign or dr_explicit_realign_optimized for any -march setting.
gcc/tree-vect-stmts.cc:11957#1 — vect_supportable_dr_alignment (tree-vect-data-refs.cc:6780-6802) selects explicit realignment only when can_implement_p(vec_realign_load_optab, mode) holds. The x86 backend defines no vec_realign_load pattern; this cc1 cannot select dr_explicit_realign or dr_explicit_realign_optimized for any -march setting.
gcc/tree-vect-stmts.cc:11980#3 — The grouped_load=true edge is bypassed by construction in this contiguous-load path. The grouped/permuted setup unconditionally resets grouped_load=false at tree-vect-stmts.cc:10596; the ungrouped setup already has it false. Load-lanes and gather/elementwise paths return before this region.
gcc/tree-vect-stmts.cc:11998#0 — unable: tried decreasing contiguous loads, negative strides -1/-3, reversed interleaving groups, and negative-stride groups with trailing gaps on x86-64, Core2, AVX2 and AVX-512. Multi-element negative groups selected VMAT_STRIDED_SLP and returned earlier; contiguous reverse loads reaching the pointer-bump region had no nonzero group_gap_adj.
gcc/tree-vect-stmts.cc:12014#0 — unable: tried decreasing contiguous loads, negative strides -1/-3, reversed interleaving groups, and negative-stride groups with trailing gaps on x86-64, Core2, AVX2 and AVX-512. Multi-element negative groups selected VMAT_STRIDED_SLP and returned earlier; contiguous reverse loads reaching the pointer-bump region had no nonzero group_gap_adj.
gcc/tree-vect-stmts.cc:12028#1 — These are assertion-failure edges requiring ls.n_perms or ls.n_loads to retain the -1U initialization. get_load_store_type calls vect_transform_slp_perm_load to fill both values and rejects !perm_ok before setting ls.slp_perm=true (tree-vect-stmts.cc:2113-2116 and 2746-2757).
gcc/tree-vect-stmts.cc:12028#2 — These are assertion-failure edges requiring ls.n_perms or ls.n_loads to retain the -1U initialization. get_load_store_type calls vect_transform_slp_perm_load to fill both values and rejects !perm_ok before setting ls.slp_perm=true (tree-vect-stmts.cc:2113-2116 and 2746-2757).
gcc/tree-vect-stmts.cc:12032#1 — For costing in this region, vec_num is positive for a nonempty accepted SLP load, and memory_access_type is contiguous or contiguous-reverse. Each iteration increments n_adjacent_loads at 11902 unless explicit realignment is selected. x86 has no vec_realign_load optab, so n_adjacent_loads cannot be zero at this check.
gcc/tree-vect-stmts.cc:12041#1 — These are assertion-failure edges requiring transformation to fail or produce permutation/load counts different from analysis. get_load_store_type requires a successful vect_transform_slp_perm_load analysis and caches both counts before accepting ls.slp_perm; transformation uses the same accepted SLP permutation, VF and vector type.
gcc/tree-vect-stmts.cc:12041#3 — These are assertion-failure edges requiring transformation to fail or produce permutation/load counts different from analysis. get_load_store_type requires a successful vect_transform_slp_perm_load analysis and caches both counts before accepting ls.slp_perm; transformation uses the same accepted SLP permutation, VF and vector type.
gcc/tree-vect-stmts.cc:12041#4 — These are assertion-failure edges requiring transformation to fail or produce permutation/load counts different from analysis. get_load_store_type requires a successful vect_transform_slp_perm_load analysis and caches both counts before accepting ls.slp_perm; transformation uses the same accepted SLP permutation, VF and vector type.
gcc/tree-vect-stmts.cc:12047#2 — At tree-vect-stmts.cc:11404 the access type is asserted to be VMAT_CONTIGUOUS or VMAT_CONTIGUOUS_REVERSE after every other access-type implementation returned. The access type is const at 9930 and is never changed in the region; this edge would violate that established invariant.
gcc/tree-vect-stmts.cc:12049#1 — For costing in this region, vec_num is positive for a nonempty accepted SLP load, and memory_access_type is contiguous or contiguous-reverse. Each iteration increments n_adjacent_loads at 11902 unless explicit realignment is selected. x86 has no vec_realign_load optab, so n_adjacent_loads cannot be zero at this check.

## vectorizable_load, lines 10397-10912 (x86 cc1 CLI)

gcc/tree-vect-stmts.cc:10408#1 — Assertion-failure edge requiring ls.ls_type != lvectype. Costing caches lvectype/ltype at 10404-10405; transformation recomputes the same composition from the accepted SLP node, VF, group size and alignment. The CLI cannot supply a different cached type.
gcc/tree-vect-stmts.cc:10408#2 — Assertion-failure edge requiring ls.ls_eltype != ltype. Costing caches both composition types at 10404-10405, and transformation uses the same accepted load layout and build_aligned_type inputs; the cached data is internal, not a CLI input.
gcc/tree-vect-stmts.cc:10416#0 — Assertion-failure edge requiring ls.slp_perm with VMAT_ELEMENTWISE. get_load_store_type excludes VMAT_ELEMENTWISE from the path setting slp_perm=true (2720-2757), since elementwise loads apply permutations directly.
gcc/tree-vect-stmts.cc:10445#1 — Requires vector ltype with VMAT_ELEMENTWISE. ltype starts as TREE_TYPE(vectype) at 10313; only the memory_access_type==VMAT_STRIDED_SLP block (10323-10398) changes it to a vector composition type. Elementwise loads retain scalar ltype and short-circuit at 10444.
gcc/tree-vect-stmts.cc:10455#3 — unable: tried single-element constant strides including 17, runtime strides, reversed/repeated interleaving groups, and a VF=1 loop broadcasting a[17*i] into eight output lanes. Accepted VMAT_ELEMENTWISE loads retained a load permutation (including {0,0,0,0,0,0,0,0}); runtime strides selected VMAT_STRIDED_SLP and bypassed this operand. Could not produce an accepted elementwise load with no permutation.
gcc/tree-vect-stmts.cc:10532#0 — Assertion-failure edge requiring n_perms==-1U. get_load_store_type obtains permutation counts from vect_transform_slp_perm_load (2113-2116) and rejects !perm_ok before setting slp_perm=true (2746-2757).
gcc/tree-vect-stmts.cc:10541#0 — Assertion-failure edge requiring the transformation permutation count to disagree with analysis. The accepted SLP permutation, vector type, and VF are the same in both calls; get_load_store_type rejects unsupported permutations before caching ls.n_perms.
gcc/tree-vect-stmts.cc:10565#3 — Requires a gather/scatter access with nonnull ls.ls_type. The relevant assignment at 2512 is guarded by successful vect_use_grouped_gather, which requires generic gather or strided-load IFN optabs. x86 defines neither; its avx2/avx512 legacy gather builtins leave ls_type null. The strided composition assignment at 10404 returns before this line.
gcc/tree-vect-stmts.cc:10636#3 — This is the empty-mask arm inside LOOP_VINFO_FULLY_MASKED_P after using_partial_vectors_p held (tree-vectorizer.h:1386-1388). Accepted partial-vector loops use masks or lengths; this x86 backend has no length-load/store optabs, and vect_verify_loop_lens (tree-vect-loop.cc:1256-1270) rejects length controls. Thus a partial-vector loop here always has masks.
gcc/tree-vect-stmts.cc:10640#2 — Requires nonempty length controls inside LOOP_VINFO_FULLY_WITH_LENGTH_P. x86 has no len_load/mask_len_load or length-store optabs; get_len_load_store_mode returns no mode and vect_verify_loop_lens (tree-vect-loop.cc:1256-1270) rejects length-controlled loops.
gcc/tree-vect-stmts.cc:10650#0 — Requires loop_lens nonnull before testing loop_masks. x86 has no length-load/store optabs, so vect_verify_loop_lens (tree-vect-loop.cc:1256-1270) rejects length-controlled loops and LOOP_VINFO_FULLY_WITH_LENGTH_P is false.
gcc/tree-vect-stmts.cc:10650#2 — Assertion-failure edge requiring both loop_lens and loop_masks nonnull during transformation. Mixed partial-vector approaches are rejected at tree-vect-loop.cc:2379-2390; additionally x86 has no length-load/store optabs to establish loop_lens.
gcc/tree-vect-stmts.cc:10650#3 — Reaching the second assertion operand requires loop_lens nonnull. x86 lacks length-load/store optabs; get_len_load_store_mode and vect_verify_loop_lens reject length-controlled loops, so the first operand short-circuits.
gcc/tree-vect-stmts.cc:10656#1 — Requires memory_access_type==VMAT_LOAD_STORE_LANES. get_load_store_type selects that type only after vect_load_lanes_supported succeeds (2246-2256); x86 defines none of vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes.
gcc/tree-vect-stmts.cc:10656#10 — Assertion-failure edge requiring the preceding disjunction to fail and alignment_support_scheme!=dr_unaligned_supported. Masked operations are checked by vect_supportable_dr_alignment and accepted only as dr_aligned/dr_unaligned_supported; gather/scatter already satisfies the earlier disjunct. x86 also has no load-lane or explicit realignment optabs.
gcc/tree-vect-stmts.cc:10732#1 — This is the non-VECTOR_TYPE arm of TYPE_MODE(vectype), expanded from tree.h:2455-2457 inside GET_MODE_SIZE. vectype is SLP_TREE_VECTYPE, an established vector type; a scalar type cannot reach this arm.
gcc/tree-vect-stmts.cc:10734#0 — Assertion-failure edge requiring dr_explicit_realign_optimized. vect_supportable_dr_alignment selects explicit realignment only if vec_realign_load_optab is implemented (tree-vect-data-refs.cc:6779-6801). The x86 backend has no such pattern.
gcc/tree-vect-stmts.cc:10742#1 — vect_supportable_dr_alignment selects dr_explicit_realign/dr_explicit_realign_optimized only after can_implement_p(vec_realign_load_optab, mode) succeeds (tree-vect-data-refs.cc:6779-6801). The x86 backend defines no vec_realign_load pattern, so the explicit-realignment guard at 10742-10744 cannot hold.
gcc/tree-vect-stmts.cc:10743#0 — vect_supportable_dr_alignment selects dr_explicit_realign/dr_explicit_realign_optimized only after can_implement_p(vec_realign_load_optab, mode) succeeds (tree-vect-data-refs.cc:6779-6801). The x86 backend defines no vec_realign_load pattern, so the explicit-realignment guard at 10742-10744 cannot hold.
gcc/tree-vect-stmts.cc:10744#0 — vect_supportable_dr_alignment selects dr_explicit_realign/dr_explicit_realign_optimized only after can_implement_p(vec_realign_load_optab, mode) succeeds (tree-vect-data-refs.cc:6779-6801). The x86 backend defines no vec_realign_load pattern, so the explicit-realignment guard at 10742-10744 cannot hold.
gcc/tree-vect-stmts.cc:10744#1 — vect_supportable_dr_alignment selects dr_explicit_realign/dr_explicit_realign_optimized only after can_implement_p(vec_realign_load_optab, mode) succeeds (tree-vect-data-refs.cc:6779-6801). The x86 backend defines no vec_realign_load pattern, so the explicit-realignment guard at 10742-10744 cannot hold.
gcc/tree-vect-stmts.cc:10750#0 — vect_supportable_dr_alignment selects dr_explicit_realign/dr_explicit_realign_optimized only after can_implement_p(vec_realign_load_optab, mode) succeeds (tree-vect-data-refs.cc:6779-6801). The x86 backend defines no vec_realign_load pattern, so the explicit-realignment guard at 10742-10744 cannot hold.
gcc/tree-vect-stmts.cc:10750#1 — vect_supportable_dr_alignment selects dr_explicit_realign/dr_explicit_realign_optimized only after can_implement_p(vec_realign_load_optab, mode) succeeds (tree-vect-data-refs.cc:6779-6801). The x86 backend defines no vec_realign_load pattern, so the explicit-realignment guard at 10742-10744 cannot hold.
gcc/tree-vect-stmts.cc:10752#0 — vect_supportable_dr_alignment selects dr_explicit_realign/dr_explicit_realign_optimized only after can_implement_p(vec_realign_load_optab, mode) succeeds (tree-vect-data-refs.cc:6779-6801). The x86 backend defines no vec_realign_load pattern, so the explicit-realignment guard at 10742-10744 cannot hold.
gcc/tree-vect-stmts.cc:10752#1 — vect_supportable_dr_alignment selects dr_explicit_realign/dr_explicit_realign_optimized only after can_implement_p(vec_realign_load_optab, mode) succeeds (tree-vect-data-refs.cc:6779-6801). The x86 backend defines no vec_realign_load pattern, so the explicit-realignment guard at 10742-10744 cannot hold.
gcc/tree-vect-stmts.cc:10757#0 — vect_supportable_dr_alignment selects dr_explicit_realign/dr_explicit_realign_optimized only after can_implement_p(vec_realign_load_optab, mode) succeeds (tree-vect-data-refs.cc:6779-6801). The x86 backend defines no vec_realign_load pattern, so the explicit-realignment guard at 10742-10744 cannot hold.
gcc/tree-vect-stmts.cc:10757#1 — vect_supportable_dr_alignment selects dr_explicit_realign/dr_explicit_realign_optimized only after can_implement_p(vec_realign_load_optab, mode) succeeds (tree-vect-data-refs.cc:6779-6801). The x86 backend defines no vec_realign_load pattern, so the explicit-realignment guard at 10742-10744 cannot hold.
gcc/tree-vect-stmts.cc:10762#0 — vect_supportable_dr_alignment selects dr_explicit_realign/dr_explicit_realign_optimized only after can_implement_p(vec_realign_load_optab, mode) succeeds (tree-vect-data-refs.cc:6779-6801). The x86 backend defines no vec_realign_load pattern, so the explicit-realignment guard at 10742-10744 cannot hold.
gcc/tree-vect-stmts.cc:10762#1 — vect_supportable_dr_alignment selects dr_explicit_realign/dr_explicit_realign_optimized only after can_implement_p(vec_realign_load_optab, mode) succeeds (tree-vect-data-refs.cc:6779-6801). The x86 backend defines no vec_realign_load pattern, so the explicit-realignment guard at 10742-10744 cannot hold.
gcc/tree-vect-stmts.cc:10771#0 — Requires offset nonnull before adding poffset. offset is initialized to null at 10741 and only assigned in the dr_explicit_realign_optimized block at 10757-10761. x86 has no vec_realign_load optab and cannot enter that block.
gcc/tree-vect-stmts.cc:10786#0 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10790#0 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10790#1 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10790#2 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10790#3 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10794#0 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10794#1 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10807#0 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10807#1 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10809#0 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10809#1 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10814#0 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10814#1 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10823#0 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10823#1 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10824#0 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10824#1 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10826#0 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10826#1 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10843#0 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10843#1 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10850#0 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10850#1 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10854#0 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10854#1 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10862#0 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10862#1 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10865#0 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10865#1 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10869#0 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10869#1 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10871#0 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10871#1 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10879#0 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10879#1 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10886#0 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10886#1 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10889#0 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10889#1 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10890#0 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10890#1 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10895#0 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10895#1 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10895#2 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10895#3 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10900#0 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10900#1 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10907#0 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10907#1 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10912#0 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.
gcc/tree-vect-stmts.cc:10912#1 — The x86 backend defines no vec_load_lanes, vec_mask_load_lanes, or vec_mask_len_load_lanes optab. vect_load_lanes_supported (tree-vect-data-refs.cc:6638-6659) returns IFN_LAST; get_load_store_type (tree-vect-stmts.cc:2246-2256) therefore cannot select VMAT_LOAD_STORE_LANES, so the block at 10786 is not entered.


## vectorizable_store CLI targets, lines 8540–8944

Validation: 13 passing cc1 CLI cases; agent-target-check measured 3/83 requested arms (8557#1, 8557#2, 8690#3), using TESTGEN_GCOV=/usr/bin/gcov-11. Restrictions below apply to this x86 compiler build. The optab-failure attempt is explicitly marked unable.

gcc/tree-vect-stmts.cc:8540#1 — TYPE_MODE(vectype) expands to a VECTOR_TYPE_P test; this edge requires a non-vector tree type, but vectype is the SLP vector type throughout vectorizable_store.

gcc/tree-vect-stmts.cc:8542#1 — The int_mode_for_size(lsize, 0).exists check cannot fail here on x86: n is a proper divisor of a fixed SIMD lane count, so lsize is a power-of-two piece of at most 256 bits; the backend supplies integer modes through OI (256) and XI (512).

gcc/tree-vect-stmts.cc:8542#3 — unable: tried scalar word modes, SSE without SSE2, SSE2, AVX2/AVX-512, and copies of 128-bit elements. When the related integer vector mode existed its scalar extraction optab was supported; wider pieces failed the related-mode check before this optab test.

gcc/tree-vect-stmts.cc:8575#1 — Assertion failure requires ls.ls_type to differ from lvectype; costing records the same deterministic decomposition used during transformation, and these tests preserve that invariant.

gcc/tree-vect-stmts.cc:8575#2 — Assertion failure requires ls.ls_eltype to differ from ltype after ls.ls_type matched; costing records both decomposition types before transformation.

gcc/tree-vect-stmts.cc:8601#1 — LOOP_VINFO_IV_INCREMENT_INVARIANT_P is the negation of USING_SELECT_VL_P. x86 has no SELECT_VL optab, so vect_analyze_loop_2 clears USING_SELECT_VL_P after its IFN_SELECT_VL support check.

gcc/tree-vect-stmts.cc:8685#1 — With costing_p true, positive vec_num and positive nstores make the nested loops increment n_adjacent_stores at least once; vect_get_num_copies and the decomposition of a nonempty vector cannot produce zero stores.

gcc/tree-vect-stmts.cc:8718#0 — Assertion failure requires dr_unaligned_unsupported (zero); get_load_store_type rejects an unsupported alignment scheme before vectorizable_store reaches this assertion.

gcc/tree-vect-stmts.cc:8720#3 — This edge requires USING_PARTIAL_VECTORS with an empty MASKS vector. x86 has no length-control load/store optabs: accepted partial-vector loops use masks, and partial-vector verification does not accept an empty set of controls.

gcc/tree-vect-stmts.cc:8724#2 — Requires a nonempty LOOP_VINFO_LENS vector while using partial vectors. The x86 backend has no len_load/len_store or mask_len_load/mask_len_store optabs to record such controls.

gcc/tree-vect-stmts.cc:8734#0 — Requires nonnull loop_lens. x86 has no length-control load/store optabs, so LOOP_VINFO_FULLY_WITH_LENGTH_P cannot supply loop_lens.

gcc/tree-vect-stmts.cc:8734#2 — Would fail the assertion with both loop_lens and loop_masks nonnull during transformation. vect_analyze_loop_2 disables partial vectors when both sets of controls are recorded; x86 also lacks the length optabs.

gcc/tree-vect-stmts.cc:8734#3 — Requires nonnull loop_lens before testing loop_masks. x86 has no length-control load/store optabs to make loop_lens nonnull.

gcc/tree-vect-stmts.cc:8739#1 — Requires VMAT_LOAD_STORE_LANES. vect_store_lanes_supported returns IFN_LAST because x86 has none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes optabs; get_load_store_type cannot select this access kind.

gcc/tree-vect-stmts.cc:8739#8 — Assertion failure requires a masked/lane store with alignment neither dr_aligned nor dr_unaligned_supported. vect_supportable_dr_alignment and the alignment rejection in get_load_store_type prevent this state.

gcc/tree-vect-stmts.cc:8759#0 — Requires a gather/scatter access without STMT_VINFO_GATHER_SCATTER_P. The strided fallback accepts only gs_info.ifn != IFN_LAST, and the grouped fallback also requires a gather/scatter or strided optab. x86 implements scatter through builtin_scatter and has no scatter_store/mask_scatter_store/mask_len_scatter_store or mask_len_strided_store optabs, so neither fallback can select this store path.

gcc/tree-vect-stmts.cc:8762#0 — Requires a gather/scatter access without STMT_VINFO_GATHER_SCATTER_P. The strided fallback accepts only gs_info.ifn != IFN_LAST, and the grouped fallback also requires a gather/scatter or strided optab. x86 implements scatter through builtin_scatter and has no scatter_store/mask_scatter_store/mask_len_scatter_store or mask_len_strided_store optabs, so neither fallback can select this store path.

gcc/tree-vect-stmts.cc:8762#1 — Requires a gather/scatter access without STMT_VINFO_GATHER_SCATTER_P. The strided fallback accepts only gs_info.ifn != IFN_LAST, and the grouped fallback also requires a gather/scatter or strided optab. x86 implements scatter through builtin_scatter and has no scatter_store/mask_scatter_store/mask_len_scatter_store or mask_len_strided_store optabs, so neither fallback can select this store path.

gcc/tree-vect-stmts.cc:8764#0 — Requires a gather/scatter access without STMT_VINFO_GATHER_SCATTER_P. The strided fallback accepts only gs_info.ifn != IFN_LAST, and the grouped fallback also requires a gather/scatter or strided optab. x86 implements scatter through builtin_scatter and has no scatter_store/mask_scatter_store/mask_len_scatter_store or mask_len_strided_store optabs, so neither fallback can select this store path.

gcc/tree-vect-stmts.cc:8764#1 — Requires a gather/scatter access without STMT_VINFO_GATHER_SCATTER_P. The strided fallback accepts only gs_info.ifn != IFN_LAST, and the grouped fallback also requires a gather/scatter or strided optab. x86 implements scatter through builtin_scatter and has no scatter_store/mask_scatter_store/mask_len_scatter_store or mask_len_strided_store optabs, so neither fallback can select this store path.

gcc/tree-vect-stmts.cc:8774#0 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8802#0 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8806#0 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8806#1 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8809#0 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8809#1 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8811#0 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8811#1 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8811#2 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8811#3 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8811#4 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8811#5 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8813#0 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8813#1 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8823#0 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8823#1 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8825#0 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8825#1 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8827#0 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8827#1 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8829#0 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8829#1 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8840#0 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8840#1 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8842#0 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8842#1 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8843#0 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8843#1 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8849#0 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8849#1 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8864#0 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8864#1 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8867#0 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8867#1 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8867#2 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8867#3 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8879#0 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8879#1 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8882#0 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8882#1 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8886#0 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8886#1 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8888#0 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8888#1 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8896#0 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8896#1 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8904#0 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8904#1 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8904#2 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8904#3 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8909#0 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8909#1 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8916#0 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8916#1 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8921#0 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8921#1 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8942#0 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8942#1 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8944#0 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.

gcc/tree-vect-stmts.cc:8944#1 — Requires VMAT_LOAD_STORE_LANES. get_load_store_type selects it only when vect_store_lanes_supported returns a real IFN; x86 supplies none of vec_store_lanes, vec_mask_store_lanes, or vec_mask_len_store_lanes, so vect_store_lanes_supported returns IFN_LAST before this path.



Reduction analysis targets at lines 6996-7395 (cc1 CLI tests in test_r0_temp.py).

gcc/tree-vect-loop.cc:6996#0 — Assertion-failure edge: vect_analyze_scalar_cycles_1 assigns vect_nested_cycle to loop-header PHIs; the nested-cycle case cannot receive a non-PHI statement.

gcc/tree-vect-loop.cc:7033#0 — Assertion-failure edge: nested cycles return above this point, and vect_double_reduction_def is assigned only to the outer and loop-closed PHIs. A remaining non-PHI reduction has vect_reduction_def.

gcc/tree-vect-loop.cc:7046#0 — unable: Tried the imported fixed/dynamic int, float and boolean double reductions, plus rectangular outer-loop kernels. Double reductions and nested cycles were detected, but calls with vect_double_reduction_def always used the outer header PHI; no loop-closed PHI took this rejection.

gcc/tree-vect-loop.cc:7054#0 — Assertion-failure edge: vect_is_simple_reduction counts uses of the outer PHI, rejects multiple uses and requires its unique use to be the inner PHI before assigning vect_double_reduction_def.

gcc/tree-vect-loop.cc:7067#0 — Assertion-failure edge: reduction PHIs do not participate in pattern replacement; pattern recognition creates related statements for assignments/calls, leaving STMT_VINFO_RELATED_STMT on the PHI null.

gcc/tree-vect-loop.cc:7095#0 — check_reduction_path already requires gimple_extract_op to succeed on every non-PHI statement before accepting the reduction. The tested widening, dot, SAD and boolean pattern replacements also have extractable assignment/call operations.

gcc/tree-vect-loop.cc:7097#0 — The enclosing gimple_extract_op failure is screened by check_reduction_path before reduction classification; accepted pattern replacements are extractable assignments/calls, so this diagnostic is not entered.

gcc/tree-vect-loop.cc:7097#1 — The enclosing gimple_extract_op failure is screened by check_reduction_path before reduction classification; accepted pattern replacements are extractable assignments/calls, so this diagnostic is not entered.

gcc/tree-vect-loop.cc:7103#2 — unable: Preserved signed/unsigned no-op conversions and integer/pointer round trips using GIMPLE startwith("loop") with forwprop, FRE, PRE and dominator optimizations disabled. They reached 7105 through NOP_EXPR; the CONVERT_EXPR-specific edge stayed untaken. GIMPLE unary plus instead failed frontend operand validation.

gcc/tree-vect-loop.cc:7105#0 — unable: Tried preserved sign-conversion and pointer/integer conditional cycles, narrowing updates in mixed_source, and widening/dot/SAD chains. Accepted cycle conversions were no-ops at 7105; narrowing cycles failed earlier reduction recognition.

gcc/tree-vect-loop.cc:7107#0 — unable: The sign and pointer round-trip cycles reached 7105 only with tree_nop_conversion_p true. Narrowing updates failed earlier recognition, so neither dump setting reached this diagnostic.

gcc/tree-vect-loop.cc:7107#1 — unable: The sign and pointer round-trip cycles reached 7105 only with tree_nop_conversion_p true. Narrowing updates failed earlier recognition, so neither dump setting reached this diagnostic.

gcc/tree-vect-loop.cc:7124#1 — Assertion-failure edge: lane-reducing patterns put the accumulator in the final operand, and SLP records that operand as reduc_idx. Accepted WIDEN_SUM, DOT_PROD and SAD operations satisfy both checks.

gcc/tree-vect-loop.cc:7124#2 — Assertion-failure edge: lane-reducing patterns put the accumulator in the final operand, and SLP records that operand as reduc_idx. Accepted WIDEN_SUM, DOT_PROD and SAD operations satisfy both checks.

gcc/tree-vect-loop.cc:7129#0 — unable: Tried constant-first/constant-last short and byte products, imported mixed widening/dot/SAD chains, and a preserved invariant-short widening sum. Lane-reducing cases reaching this line already had a vector type on child zero; the invariant case did not produce a lane-reducing operation here.

gcc/tree-vect-loop.cc:7134#0 — unable: Constant and invariant operand experiments, mixed widening/dot/SAD reductions and both dump settings never entered the enclosing !vectype_op block at 7129. All lane-reducing first children reaching reduction-PHI analysis already had vector types.

gcc/tree-vect-loop.cc:7134#1 — unable: Constant and invariant operand experiments, mixed widening/dot/SAD reductions and both dump settings never entered the enclosing !vectype_op block at 7129. All lane-reducing first children reaching reduction-PHI analysis already had vector types.

gcc/tree-vect-loop.cc:7134#2 — unable: Constant and invariant operand experiments, mixed widening/dot/SAD reductions and both dump settings never entered the enclosing !vectype_op block at 7129. All lane-reducing first children reaching reduction-PHI analysis already had vector types.

gcc/tree-vect-loop.cc:7134#3 — unable: Constant and invariant operand experiments, mixed widening/dot/SAD reductions and both dump settings never entered the enclosing !vectype_op block at 7129. All lane-reducing first children reaching reduction-PHI analysis already had vector types.

gcc/tree-vect-loop.cc:7134#4 — unable: Constant and invariant operand experiments, mixed widening/dot/SAD reductions and both dump settings never entered the enclosing !vectype_op block at 7129. All lane-reducing first children reaching reduction-PHI analysis already had vector types.

gcc/tree-vect-loop.cc:7134#5 — unable: Constant and invariant operand experiments, mixed widening/dot/SAD reductions and both dump settings never entered the enclosing !vectype_op block at 7129. All lane-reducing first children reaching reduction-PHI analysis already had vector types.

gcc/tree-vect-loop.cc:7154#0 — check_reduction_path returns false if its reduction code remains ERROR_MARK. A path consisting solely of no-op conversions leaves that code unchanged and therefore cannot be classified as a reduction reaching this empty-operation guard.

gcc/tree-vect-loop.cc:7156#0 — The enclosing only-noop-conversions case is excluded by check_reduction_path requiring a non-ERROR_MARK reduction code. Pure conversion cycles do not receive reduction classification.

gcc/tree-vect-loop.cc:7156#1 — The enclosing only-noop-conversions case is excluded by check_reduction_path requiring a non-ERROR_MARK reduction code. Pure conversion cycles do not receive reduction classification.

gcc/tree-vect-loop.cc:7164#0 — Assertion-failure edge: phi_info is the accepted reduction PHI, and PHIs are not pattern-replacement statements. The same invariant was checked at 7067 and no intervening operation modifies it.

gcc/tree-vect-loop.cc:7169#0 — unable: Tried ordinary/grouped sums, conditional sign-conversion chains, mixed widening/dot/SAD chains and fixed/dynamic double reductions. The selected operation never had relevance greater than vect_used_in_outer; ordinary loop uses are rejected earlier as reduction used in loop.

gcc/tree-vect-loop.cc:7170#0 — unable: Ordinary/grouped reductions, conditional conversion cycles, mixed lane-reducing chains and double reductions never passed the first relevance operand at 7169, so neither reduc_chain outcome was reached.

gcc/tree-vect-loop.cc:7170#1 — unable: Ordinary/grouped reductions, conditional conversion cycles, mixed lane-reducing chains and double reductions never passed the first relevance operand at 7169, so neither reduc_chain outcome was reached.

gcc/tree-vect-loop.cc:7175#0 — unable: Ordinary, grouped, converted conditional and mixed reduction chains, plus outer/double reductions, always selected an operation with nonzero relevance. I did not reach the unused-in-scope operand here.

gcc/tree-vect-loop.cc:7176#0 — unable: The tested ordinary/grouped, converted conditional, mixed lane-reducing and double reductions never selected a vect_unused_in_scope operation at 7175. Neither liveness outcome was reached.

gcc/tree-vect-loop.cc:7176#1 — unable: The tested ordinary/grouped, converted conditional, mixed lane-reducing and double reductions never selected a vect_unused_in_scope operation at 7175. Neither liveness outcome was reached.

gcc/tree-vect-loop.cc:7189#0 — Assertion-failure edge: vect_pattern_recog establishes the paired original/pattern metadata when setting STMT_VINFO_RELATED_STMT. A non-null original at this point is marked STMT_VINFO_IN_PATTERN_P.

gcc/tree-vect-loop.cc:7190#0 — Assertion-failure edge: the current statement is the replacement pattern statement; pattern registration marks the paired original, rather than this replacement, as STMT_VINFO_IN_PATTERN_P.

gcc/tree-vect-loop.cc:7201#0 — The selected statement is slp_for_stmt_info from the earlier cycle walk. That walk successfully extracted this same non-conversion operation at 7095; it is not modified before this second extraction.

gcc/tree-vect-loop.cc:7205#3 — This macro shortcut requires REFERENCE_TYPE, the second alternative of POINTER_TYPE_P. cc1 is the C frontend and creates C pointers, not C++ reference types. Pointer last-value and pointer/integer cycle inputs took the ordinary pointer alternative.

gcc/tree-vect-loop.cc:7206#0 — Complex arithmetic is lowered to scalar real/imaginary components before vectorization, and unsupported complex/fixed-point scalar vector types fail vector-type discovery before this analysis. Accepted operations here have pointer, integral or scalar REAL_TYPE results.

gcc/tree-vect-loop.cc:7222#0 — vect_analyze_slp_reductions at tree-vect-slp.cc:5058-5068 explicitly excludes lane_reducing_stmt_p operations from reduction groups and analyzes them as single-lane reductions. Multi-lane lane-reducing chains have reduc_chain true and bypass this guard.

gcc/tree-vect-loop.cc:7224#0 — The enclosing lane-reducing reduction-group rejection is prevented by vect_analyze_slp_reductions excluding lane-reducing operations from groups; reduction chains bypass the !reduc_chain operand.

gcc/tree-vect-loop.cc:7224#1 — The enclosing lane-reducing reduction-group rejection is prevented by vect_analyze_slp_reductions excluding lane-reducing operations from groups; reduction chains bypass the !reduc_chain operand.

gcc/tree-vect-loop.cc:7232#0 — unable: Tried ordinary and grouped reductions, conditional selections, mixed dot/SAD/widening patterns and preserved GIMPLE conversion cycles. Every selected operation had the same operand count as its SLP children; I did not obtain an accepted reduction with a mismatching SLP arity.

gcc/tree-vect-loop.cc:7234#0 — unable: No arity mismatch reached 7232 in the grouped, conditional, conversion and mixed lane-reducing experiments, so this diagnostic remained unentered with either dump setting.

gcc/tree-vect-loop.cc:7234#1 — unable: No arity mismatch reached 7232 in the grouped, conditional, conversion and mixed lane-reducing experiments, so this diagnostic remained unentered with either dump setting.

gcc/tree-vect-loop.cc:7246#2 — Assertion-failure edge: GIMPLE COND_EXPR conditions are scalar SSA boolean values. SLP/if-conversion separate comparisons into their own statements; they cannot leave a nested comparison tree as op.ops[0].

gcc/tree-vect-loop.cc:7255#0 — The SLP builder validates operand definitions before analysis. vect_is_simple_use on an SLP child returns true for constants/externals; internal representative definitions have already been classified. Unknown definitions fail SLP discovery before this call.

gcc/tree-vect-loop.cc:7259#0 — The enclosing simple-use failure is screened by SLP operand discovery/classification. Constants and external children return true directly, and accepted internal representatives have classified definitions.

gcc/tree-vect-loop.cc:7259#1 — The enclosing simple-use failure is screened by SLP operand discovery/classification. Constants and external children return true directly, and accepted internal representatives have classified definitions.

gcc/tree-vect-loop.cc:7274#0 — unable: Tried imported mixed reduction chains, grouped conditional reductions and nested/double reductions. Non-accumulator children reaching this check always had cycle_info.id == -1; other cycle uses were rejected earlier during reduction/SLP recognition.

gcc/tree-vect-loop.cc:7292#1 — vect_is_simple_use sets def_stmt_info when an internal representative has vect_induction_def. External/constant children clear that pointer but return their external/constant def type, so dt == vect_induction_def cannot accompany a null definition.

gcc/tree-vect-loop.cc:7309#0 — Reduction PHIs get their cycle id in vect_build_slp_tree_2 while retaining the initial reduc_idx of -1. The reduc_idx assignment above that code is for statements continuing a reduction path; a normal multi-argument reduction PHI is explicitly excluded. This PHI cannot have reduc_idx zero.

gcc/tree-vect-loop.cc:7311#0 — The enclosing condition requires reduc_idx zero on the reduction PHI. vect_build_slp_tree_2 explicitly avoids assigning a path operand index to that PHI, leaving it -1.

gcc/tree-vect-loop.cc:7311#1 — The enclosing condition requires reduc_idx zero on the reduction PHI. vect_build_slp_tree_2 explicitly avoids assigning a path operand index to that PHI, leaving it -1.

gcc/tree-vect-loop.cc:7318#3 — IFN_FOLD_EXTRACT_LAST and IFN_LEN_FOLD_EXTRACT_LAST require target optabs absent from gcc/config/i386. The available cc1 is the x86 compiler; target-feature options cannot enable either operation.

gcc/tree-vect-loop.cc:7318#4 — IFN_FOLD_EXTRACT_LAST and IFN_LEN_FOLD_EXTRACT_LAST require target optabs absent from gcc/config/i386. The available cc1 is the x86 compiler; target-feature options cannot enable either operation.

gcc/tree-vect-loop.cc:7320#0 — The x86 backend has no len_fold_extract_last optab pattern, so direct_internal_fn_supported_p(IFN_LEN_FOLD_EXTRACT_LAST, ...) cannot return true.

gcc/tree-vect-loop.cc:7324#0 — The enclosing EXTRACT_LAST optimization requires FOLD_EXTRACT_LAST or LEN_FOLD_EXTRACT_LAST support; neither optab is implemented by the available x86 backend.

gcc/tree-vect-loop.cc:7324#1 — The enclosing EXTRACT_LAST optimization requires FOLD_EXTRACT_LAST or LEN_FOLD_EXTRACT_LAST support; neither optab is implemented by the available x86 backend.

gcc/tree-vect-loop.cc:7336#1 — Assertion-failure edge: the immediately preceding is_nonwrapping_integer_induction call rejects any base or step whose TREE_CODE is not INTEGER_CST. The same unchanged base/step metadata is asserted here.

gcc/tree-vect-loop.cc:7336#2 — Assertion-failure edge: the immediately preceding is_nonwrapping_integer_induction call rejects any base or step whose TREE_CODE is not INTEGER_CST. The same unchanged base/step metadata is asserted here.

gcc/tree-vect-loop.cc:7341#1 — unable: Tried signed/unsigned/narrow, enum and 16-bit _BitInt conditional induction results, decreasing/extremal inductions, and an explicit SSA PHI with unsigned zero. Accepted SCEVs retained compatible base/result types. A long-typed zero in an int PHI instead failed later RTL out-of-SSA expansion without taking this edge.

gcc/tree-vect-loop.cc:7384#3 — The missing type-compatibility shortcut requires differently typed initial and selected constants on the same reduction. Valid SSA PHI and COND_EXPR operands preserve compatible types. Explicit GIMPLE selected 7u/7L with an int accumulator was rejected by frontend validation with type mismatch in cond_expr before vectorization.


vectorizable_reduction, lines 7397-7894: 24 passing CLI cases; 10/66 requested branches taken. The following 56 remaining branches are recorded individually; entries marked unable describe unsuccessful attempts rather than impossibility.

gcc/tree-vect-loop.cc:7411#0 — vect_is_simple_reduction rejects every out-of-loop use of the reduction PHI result ("intermediate value used outside loop"); double-reduction PHIs must have a single use. Such a PHI cannot be live here.

gcc/tree-vect-loop.cc:7416#0 — Assertion-failure edge. vect_get_num_copies divides VF * SLP_TREE_LANES by the established vector lane count; SLP/VF analysis establishes a positive multiple before reduction analysis.

gcc/tree-vect-loop.cc:7522#0 — EXTRACT_LAST_REDUCTION is assigned only if IFN_FOLD_EXTRACT_LAST or IFN_LEN_FOLD_EXTRACT_LAST is supported. This x86 cc1 backend has neither operation.

gcc/tree-vect-loop.cc:7534#1 — This is the first test in VECTOR_BOOLEAN_TYPE_P: TREE_CODE(vectype_out) != VECTOR_TYPE. vectype_out is the SLP operation vector type established before this check, including when its machine mode is an integer.

gcc/tree-vect-loop.cc:7542#1 — get_related_vectype_for_scalar_type is passed the exact required TYPE_VECTOR_SUBPARTS. related_vector_mode/mode_for_vector either supply that lane count or fail; a nonnull result with different lanes cannot reach maybe_ne here.

gcc/tree-vect-loop.cc:7544#1 — unable: Tried ordinary/grouped boolean reductions and comparison masks on x86-64, Haswell, and AVX-512, plus legacy/restricted SIMD compilations. The first condition (!alt_vectype_out) never held; I did not find a mask vector lacking its related byte-data vector type.

gcc/tree-vect-loop.cc:7562#1 — TYPE_MODE macro scalar-type arm. The enclosing VECTOR_BOOLEAN_TYPE_P check has already established TREE_CODE(vectype_out) == VECTOR_TYPE, so TYPE_MODE takes its vector_type_mode arm.

gcc/tree-vect-loop.cc:7562#2 — Requires GET_MODE_CLASS(TYPE_MODE(vectype_out)) == MODE_VECTOR_BOOL. x86 uses integer modes for AVX-512 predicates and ordinary vector-integer modes for SIMD boolean vectors; this backend has no MODE_VECTOR_BOOL mode.

gcc/tree-vect-loop.cc:7564#1 — The first pair on this line is the TREE_CODE test from VECTOR_BOOLEAN_TYPE_P. Its jump requires a non-VECTOR_TYPE vectype_out, but vectype_out is the established SLP vector type.

gcc/tree-vect-loop.cc:7568#1 — The unsupported sbool mapping requires a boolean-mask reduction other than AND/IOR/XOR. The type_has_mode_precision_p gate at 7219-7223 rejects non-bitwise scalar _Bool reductions; the surviving bitwise operations all have sbool mappings.

gcc/tree-vect-loop.cc:7569#1 — The first pair on this line is the TREE_CODE test from VECTOR_BOOLEAN_TYPE_P. Its jump requires a non-VECTOR_TYPE vectype_out; reduction analysis obtains vectype_out from the typed SLP operation.

gcc/tree-vect-loop.cc:7595#1 — The first pair in VECTOR_BOOLEAN_TYPE_P would require TREE_CODE(vectype_out) != VECTOR_TYPE. The SLP operation vector type is always VECTOR_TYPE, even for emulated integer machine modes.

gcc/tree-vect-loop.cc:7608#1 — After the preceding TREE_CODE/FOLD_LEFT/INTEGER_INDUC/CONST cases, the false COND_REDUCTION arm requires EXTRACT_LAST_REDUCTION. x86 supports neither FOLD_EXTRACT_LAST nor LEN_FOLD_EXTRACT_LAST, the operations required to select it.

gcc/tree-vect-loop.cc:7624#1 — The first pair on this line checks reduction_type != EXTRACT_LAST_REDUCTION. Its jump requires EXTRACT_LAST_REDUCTION, which the x86 backend cannot select without FOLD_EXTRACT_LAST/LEN_FOLD_EXTRACT_LAST support.

gcc/tree-vect-loop.cc:7624#2 — The x86 build uses poly_int<1> vector lane counts, so nunits_out.is_constant() is always true. The variable-length condition at 7624 cannot hold.

gcc/tree-vect-loop.cc:7624#4 — The x86 build uses poly_int<1> vector lane counts, so nunits_out.is_constant() is always true. The variable-length condition at 7624 cannot hold.

gcc/tree-vect-loop.cc:7626#0 — The x86 build uses poly_int<1> vector lane counts, so nunits_out.is_constant() is always true. The variable-length condition at 7624 cannot hold.

gcc/tree-vect-loop.cc:7626#1 — The x86 build uses poly_int<1> vector lane counts, so nunits_out.is_constant() is always true. The variable-length condition at 7624 cannot hold.

gcc/tree-vect-loop.cc:7685#0 — The !nunits_out.is_constant() gate at 7685 is false for every x86 vector type (poly_int<1>). It prevents entry to the later reduction-kind, initialization, shift-and-insert and diagnostic checks.

gcc/tree-vect-loop.cc:7686#0 — The !nunits_out.is_constant() gate at 7685 is false for every x86 vector type (poly_int<1>). It prevents entry to the later reduction-kind, initialization, shift-and-insert and diagnostic checks.

gcc/tree-vect-loop.cc:7686#1 — The !nunits_out.is_constant() gate at 7685 is false for every x86 vector type (poly_int<1>). It prevents entry to the later reduction-kind, initialization, shift-and-insert and diagnostic checks.

gcc/tree-vect-loop.cc:7687#0 — The !nunits_out.is_constant() gate at 7685 is false for every x86 vector type (poly_int<1>). It prevents entry to the later reduction-kind, initialization, shift-and-insert and diagnostic checks.

gcc/tree-vect-loop.cc:7687#1 — The !nunits_out.is_constant() gate at 7685 is false for every x86 vector type (poly_int<1>). It prevents entry to the later reduction-kind, initialization, shift-and-insert and diagnostic checks.

gcc/tree-vect-loop.cc:7687#2 — The !nunits_out.is_constant() gate at 7685 is false for every x86 vector type (poly_int<1>). It prevents entry to the later reduction-kind, initialization, shift-and-insert and diagnostic checks.

gcc/tree-vect-loop.cc:7687#3 — The !nunits_out.is_constant() gate at 7685 is false for every x86 vector type (poly_int<1>). It prevents entry to the later reduction-kind, initialization, shift-and-insert and diagnostic checks.

gcc/tree-vect-loop.cc:7687#4 — The !nunits_out.is_constant() gate at 7685 is false for every x86 vector type (poly_int<1>). It prevents entry to the later reduction-kind, initialization, shift-and-insert and diagnostic checks.

gcc/tree-vect-loop.cc:7687#5 — The !nunits_out.is_constant() gate at 7685 is false for every x86 vector type (poly_int<1>). It prevents entry to the later reduction-kind, initialization, shift-and-insert and diagnostic checks.

gcc/tree-vect-loop.cc:7688#0 — The !nunits_out.is_constant() gate at 7685 is false for every x86 vector type (poly_int<1>). It prevents entry to the later reduction-kind, initialization, shift-and-insert and diagnostic checks.

gcc/tree-vect-loop.cc:7688#1 — The !nunits_out.is_constant() gate at 7685 is false for every x86 vector type (poly_int<1>). It prevents entry to the later reduction-kind, initialization, shift-and-insert and diagnostic checks.

gcc/tree-vect-loop.cc:7690#0 — The !nunits_out.is_constant() gate at 7685 is false for every x86 vector type (poly_int<1>). It prevents entry to the later reduction-kind, initialization, shift-and-insert and diagnostic checks.

gcc/tree-vect-loop.cc:7690#1 — The !nunits_out.is_constant() gate at 7685 is false for every x86 vector type (poly_int<1>). It prevents entry to the later reduction-kind, initialization, shift-and-insert and diagnostic checks.

gcc/tree-vect-loop.cc:7692#2 — The !nunits_out.is_constant() gate at 7685 is false for every x86 vector type (poly_int<1>). It prevents entry to the later reduction-kind, initialization, shift-and-insert and diagnostic checks.

gcc/tree-vect-loop.cc:7692#3 — The !nunits_out.is_constant() gate at 7685 is false for every x86 vector type (poly_int<1>). It prevents entry to the later reduction-kind, initialization, shift-and-insert and diagnostic checks.

gcc/tree-vect-loop.cc:7692#4 — The !nunits_out.is_constant() gate at 7685 is false for every x86 vector type (poly_int<1>). It prevents entry to the later reduction-kind, initialization, shift-and-insert and diagnostic checks.

gcc/tree-vect-loop.cc:7695#0 — The !nunits_out.is_constant() gate at 7685 is false for every x86 vector type (poly_int<1>). It prevents entry to the later reduction-kind, initialization, shift-and-insert and diagnostic checks.

gcc/tree-vect-loop.cc:7695#1 — The !nunits_out.is_constant() gate at 7685 is false for every x86 vector type (poly_int<1>). It prevents entry to the later reduction-kind, initialization, shift-and-insert and diagnostic checks.

gcc/tree-vect-loop.cc:7705#2 — The enclosing !nunits_out.is_constant() gate at 7705 is false for every x86 vector type (poly_int<1>), preventing entry to variable-length SLP initialization and group-size checks.

gcc/tree-vect-loop.cc:7705#4 — The enclosing !nunits_out.is_constant() gate at 7705 is false for every x86 vector type (poly_int<1>), preventing entry to variable-length SLP initialization and group-size checks.

gcc/tree-vect-loop.cc:7714#0 — The enclosing !nunits_out.is_constant() gate at 7705 is false for every x86 vector type (poly_int<1>), preventing entry to variable-length SLP initialization and group-size checks.

gcc/tree-vect-loop.cc:7714#1 — The enclosing !nunits_out.is_constant() gate at 7705 is false for every x86 vector type (poly_int<1>), preventing entry to variable-length SLP initialization and group-size checks.

gcc/tree-vect-loop.cc:7714#2 — The enclosing !nunits_out.is_constant() gate at 7705 is false for every x86 vector type (poly_int<1>), preventing entry to variable-length SLP initialization and group-size checks.

gcc/tree-vect-loop.cc:7714#3 — The enclosing !nunits_out.is_constant() gate at 7705 is false for every x86 vector type (poly_int<1>), preventing entry to variable-length SLP initialization and group-size checks.

gcc/tree-vect-loop.cc:7714#4 — The enclosing !nunits_out.is_constant() gate at 7705 is false for every x86 vector type (poly_int<1>), preventing entry to variable-length SLP initialization and group-size checks.

gcc/tree-vect-loop.cc:7714#5 — The enclosing !nunits_out.is_constant() gate at 7705 is false for every x86 vector type (poly_int<1>), preventing entry to variable-length SLP initialization and group-size checks.

gcc/tree-vect-loop.cc:7717#0 — The enclosing !nunits_out.is_constant() gate at 7705 is false for every x86 vector type (poly_int<1>), preventing entry to variable-length SLP initialization and group-size checks.

gcc/tree-vect-loop.cc:7717#1 — The enclosing !nunits_out.is_constant() gate at 7705 is false for every x86 vector type (poly_int<1>), preventing entry to variable-length SLP initialization and group-size checks.

gcc/tree-vect-loop.cc:7727#0 — The enclosing !nunits_out.is_constant() gate at 7705 is false for every x86 vector type (poly_int<1>), preventing entry to variable-length SLP initialization and group-size checks.

gcc/tree-vect-loop.cc:7727#1 — The enclosing !nunits_out.is_constant() gate at 7705 is false for every x86 vector type (poly_int<1>), preventing entry to variable-length SLP initialization and group-size checks.

gcc/tree-vect-loop.cc:7729#0 — The enclosing !nunits_out.is_constant() gate at 7705 is false for every x86 vector type (poly_int<1>), preventing entry to variable-length SLP initialization and group-size checks.

gcc/tree-vect-loop.cc:7729#1 — The enclosing !nunits_out.is_constant() gate at 7705 is false for every x86 vector type (poly_int<1>), preventing entry to variable-length SLP initialization and group-size checks.

gcc/tree-vect-loop.cc:7807#0 — Assertion-failure edge requires COND_EXPR with single_defuse_cycle. That cycle requires ncopies > 1, but the conditional-reduction check at 7519-7528 rejects ncopies > 1 before this point.

gcc/tree-vect-loop.cc:7817#1 — TYPE_MODE macro scalar-type arm requires TREE_CODE(vectype_in) != VECTOR_TYPE. vectype_in is initialized from the SLP vector type or a lane-reducing operand vector type; lane-reducing operations are excluded by the enclosing condition anyway.

gcc/tree-vect-loop.cc:7852#0 — unable: Tried ordinary and grouped reductions, ordered floating-point chains, mixed lane reductions, and external-mask conditional float chains with loop unswitching/LICM/forward propagation disabled. Operands reaching this loop had compatible types; mask-conversion patterns made external masks internal before this check.

gcc/tree-vect-loop.cc:7854#0 — unable: The invariant-update failure at 7852 was not reached by grouped/in-order reductions or external-mask float chains; all accepted operand vector types remained compatible, so the reporting arm was not entered.

gcc/tree-vect-loop.cc:7854#1 — unable: The invariant-update failure at 7852 was not reached by grouped/in-order reductions or external-mask float chains, with either reporting setting; all accepted operand vector types remained compatible.

gcc/tree-vect-loop.cc:7894#0 — Requires IFN_MASK_LEN_FOLD_LEFT_PLUS from get_masked_reduction_fn, which returns it only after direct_internal_fn_supported_p succeeds. This x86 backend defines no mask_len_fold_left_plus implementation.



vect_transform_reduction and five companion functions, CLI audit: 9 passing tests; 7/34 requested arms measured with TESTGEN_GCOV=/usr/bin/gcov-11. The seven taken arms are 8188#1, 8925#3, 6834#0, 6838#1, 11833#1, 2538#0 and 244#1. The remaining 27 arms follow; three entries marked unable describe unsuccessful attempts rather than impossibility.

gcc/tree-vect-loop.cc:8000#0 — unable: Tried ordinary nested sums/minima and fixed-128-row double reductions with int/short accumulators plus a byte XOR reduction to increase VF. The fixed-row inputs were recognized as double reductions, but vectorizable_load rejected the extra copies with "multiple types in nested loop" (tree-vect-stmts.cc:9875-9880). Ordinary reductions did not dispatch their nested updates to vect_transform_reduction.

gcc/tree-vect-loop.cc:8003#0 — Assertion-failure edge requiring a nested update whose reduction metadata is not vect_double_reduction_def. Scalar-cycle analysis records that def type when it accepts a double reduction (448-449); ordinary nested cycles use the cycle-PHI/operation routes. Lane-reducing analysis excludes nested statements at 6815 and fold-left double reductions are rejected at 7643.

gcc/tree-vect-loop.cc:8003#1 — unable: This successful assertion arm depends on entering the nested branch at 8000. Tried nested sums/minima and fixed-row double reductions, including byte operands to force multiple copies; the latter were rejected by the nested-load multiple-copies check before transformation, while ordinary nested updates used other vectorization routines.

gcc/tree-vect-loop.cc:8008#0 — The reduction operation must already pass gimple_extract_op in reduction-path analysis (3531 onwards), reduction-chain analysis (7095), and vectorizable_reduction (7212). Lane-reducing patterns are GIMPLE assignments built by the pattern recognizer. No intervening input operation changes the accepted statement into an unextractable statement before transformation.

gcc/tree-vect-loop.cc:8047#2 — Assertion-failure edge for a conditional reduction whose else value differs from its accumulator. check_reduction_path explicitly compares the else argument with the reduction operand at 3625-3631 and rejects a mismatch. The accepted conditional binary internal functions have four arguments.

gcc/tree-vect-loop.cc:8052#3 — LOOP_VINFO_FULLY_MASKED_P expands to USING_PARTIAL_VECTORS && !MASKS.is_empty(). This edge requires partial vectors with an empty mask collection, i.e. length-based partial-vector handling. The x86 backend has no length-based reduction operations; accepted partial reductions record masks at 6889-6892 or 7897-7898.

gcc/tree-vect-loop.cc:8058#2 — Assertion-failure edge requiring both a non-tree code and !cond_fn_p for a fold-left reduction. vectorizable_reduction rejects every fold-left function call other than a recognized conditional internal function at 7495-7504, before assigning FOLD_LEFT_REDUCTION.

gcc/tree-vect-loop.cc:8067#2 — Assertion-failure edge requiring neither FORCE_SINGLE_CYCLE nor a lane-reducing operation. vectorizable_reduction routes ordinary reductions through their normal operation routines unless single_defuse_cycle is true (7879-7883); fold-left reductions return at 8059, and vectorizable_lane_reducing routes only lane-reducing statements here.

gcc/tree-vect-loop.cc:8072#0 — Assertion-failure edge requiring a lane reducer to accumulate in an operand other than its last operand. The dot-product, SAD and widening-sum pattern builders put the accumulator last; reduction-chain analysis checks reduc_idx > 0 && reduc_idx == op.num_ops - 1 at 7124 before accepting the operation.

gcc/tree-vect-loop.cc:8083#1 — Requires a negative reduction operand index. Reduction-chain analysis returns false for reduc_idx == -1 at 7080-7086, and valid cycle paths record an actual operand index in the SLP graph before transformation.

gcc/tree-vect-loop.cc:8083#2 — Assertion-failure edge requiring reduc_index > 2 after the nonnegative check. This block excludes conditional internal functions. Its accepted binary reductions have indices 0/1 and its ternary dot/SAD/FMA-style reductions have at most indices 0/1/2.

gcc/tree-vect-loop.cc:8090#2 — unable: Tried mixed dot/SAD/widening chains, fully invariant dot/SAD reductions, and single conditional reductions with both accumulator operand orders, using byte operands to force multiple copies. Nonconditional ternary reducers that reached this code accumulated in operand 2; conditional operations used the separate cond_fn_p block. Did not obtain the requested single-cycle ternary operand combination.

gcc/tree-vect-loop.cc:8097#1 — Requires !single_defuse_cycle for a non-fold-left conditional internal operation. Such operations are not lane reducers; vectorizable_reduction retains their reduction def type for this dispatch only when single_defuse_cycle is true (7879-7885), and fold-left cases return before this assertion.

gcc/tree-vect-loop.cc:8097#4 — Assertion-failure edge requiring a conditional reduction index other than 1 or 2. Its mask is operand 0 and its else accumulator is operand 3; check_reduction_path requires exactly one non-else use of the cycle operand and equality with the else operand (3621-3649), leaving precisely arithmetic operands 1 or 2.

gcc/tree-vect-loop.cc:8120#1 — The preceding single_defuse_cycle branch was false. The assertion at 8067 has already required single_defuse_cycle || lane_reducing, so lane_reducing must be true here; no code between those checks changes either boolean.

gcc/tree-vect-loop.cc:8186#0 — Assertion-failure edge requiring more input vectors than accumulator vectors. Reduction analysis selects the input vector type with the fewest lanes for the PHI at 7140-7150, and lane-reducing patterns widen their results. Invariant operands use the checked excess-lane copy calculation at 6868-6879. These checks establish effec_ncopies <= total_ncopies.

gcc/tree-vect-loop.cc:8192#0 — Assertion-failure edge requiring another lane-reducer input to have a different vector count from input 0. Dot and SAD patterns convert both inputs to their common input vector type before building the operation. For WIDEN_SUM there is only input 0, whose length defined effec_ncopies at 8183.

gcc/tree-vect-loop.cc:8198#0 — Assertion-failure edge for a null input vector type. vectype_in comes from the established SLP operation type or, for lane reducers, child 0 at 8016-8018. vectorizable_lane_reducing checks that same input child vector type at 6861-6862 before assigning the transformation route.

gcc/tree-vect-loop.cc:8209#2 — Requires nonnull vop[0] but null vop[1]. Dot/SAD inputs have equal counts and are padded together by the same safe_grow_cleared loop at 8190-8193, so their absent copies coincide. WIDEN_SUM operand 1 is the unpadded accumulator. Single-cycle ordinary reductions retrieve the initial accumulator and append each subsequent computed SSA result at 8292-8293.

gcc/tree-vect-loop.cc:8216#0 — Assertion-failure edge for a missing accumulator vector. Reduction PHIs are generated upfront in vect_transform_cycle_phi (8486-8502), and the reduction child supplies those actual definitions. Only non-accumulator inputs are padded with nulls at 8190-8193.

gcc/tree-vect-loop.cc:8218#1 — Requires the accumulator definition to be a constant/non-SSA tree. vect_transform_cycle_phi creates real vector PHIs and pushes their SSA results at 8486-8502; subsequent reduction or pass-through results are also SSA definitions. Constant initial values are PHI arguments, not the accumulator definitions retrieved here.

gcc/tree-vect-loop.cc:8219#1 — Requires an SSA default definition as the accumulator. The accumulator comes from a generated vector PHI (8486-8502) or a preceding generated reduction statement, each of which has a real defining statement and is not a default definition.

gcc/tree-vect-loop.cc:8233#0 — Assertion-failure edge for a lane reducer with masking but without mask_by_cond_expr. DOT_PROD and SAD select mask_by_cond_expr in use_mask_by_cond_expr_p (6654-6661). Other lane reducers have no conditional internal operation, so vect_reduction_update_partial_vector_usage disables partial vectors at 6726-6737.

gcc/tree-vect-loop.cc:8241#1 — Requires op.num_ops < 3 for a recognized conditional internal reduction. The conditional binary operations accepted at 8043-8046 all have four arguments, as verified by the GIMPLE internal-function signatures and the earlier assertion at 8047.

gcc/tree-vect-loop.cc:8241#2 — Assertion-failure edge requiring a nonzero mask-argument index. This block has cond_fn_p true and the operation has already been restricted at 8043-8046 to COND_ADD/SUB/MUL/AND/IOR/XOR/MIN/MAX, all of which have the mask at index 0.

gcc/tree-vect-loop.cc:8263#3 — Requires masked_loop_p true and mask_by_cond_expr false in the else arm of the earlier identical condition masked_loop_p && !mask_by_cond_expr at 8229. That earlier arm consumes exactly this combination; neither boolean changes between the tests.

gcc/tree-vect-loop.cc:8279#3 — Requires code.is_internal_fn() true and cond_fn_p false after the immediately preceding else-if code.is_internal_fn() && !cond_fn_p at 8275. The preceding arm consumes exactly that combination and neither value changes.


gcc/tree-vect-slp.cc:1409#1 — unable: tried mixed sum/product groups and explicit GIMPLE FMA reductions of distinct types. Reduction indices either agreed, were covered by the reduction-group exemption at 1404-1406, or discovery rejected mismatched types before a noncommutative operation with differing indices reached this check.

gcc/tree-vect-slp.cc:1432#0 — The earlier operation-class check at 1280-1299 rejects non-memory IMAGPART_EXPR: its class is tcc_reference and it is absent from the whitelist. Thus it cannot become first_stmt_code for this non-load comparison. Raw GIMPLE IMAGPART inputs also stop at that earlier check.

gcc/tree-vect-slp.cc:1433#0 — Reaching the second operand here requires first_stmt_code == IMAGPART_EXPR. The earlier operation-class check at 1280-1299 rejects that non-memory operation before it can be selected as first_match; memory operations bypass this comparison via !ldst_p.

gcc/tree-vect-slp.cc:4564#2 — unable: tried wrapping signed/unsigned reductions and explicit GIMPLE pointer-to-integer conversion leaves. They produced NOP_EXPR rather than CONVERT_EXPR. GIMPLE cast parsing selects NOP_EXPR at gcc/c/gimple-parser.cc:840; trying unary plus produced a NON_LVALUE_EXPR operand rejected by GIMPLE verification before vectorization.

gcc/tree-vect-slp.cc:5106#0 — unable: tried mixed sum/product reduction subgroups with distinct contribution trees, dynamic strides, and unsupported long-double, decimal, quad and wide-integer inputs. Valid subgroups succeeded; failures did not yield the required matches[0] == 0 subgroup followed by failing single-lane discovery.

gcc/tree-vect-slp.cc:5275#1 — unable: exercised BB store-group splitting with mixed operations, vectors, aggregates and short groups on x86-64, Haswell and AVX-512. The smaller power-of-two group requests still returned a vector type; unsupported element types were rejected before this splitting block.

gcc/tree-vect-slp.cc:5275#5 — unable: the tested split groups always had a nonnull vector type with constant lane count. This x86 build uses fixed vector lengths; obtaining a null type for the smaller request (the other way to make the combined condition false) remained blocked as described for branch #1.

gcc/tree-vect-slp.cc:8438#0 — unable: tried reversed/rotated reduction-group loads, both multiplication operand orders, repeated loads, ungrouped b[i] loads, and several group widths. The nonzero common layout either appeared first (deferred_up_to == 0) or a fixed zero/conflicting layout made legitimize return before the deferred loop.

gcc/tree-vect-slp.cc:8439#1 — unable: the same permutation/reduction attempts as 8438#0 did not arrange a compatible unconstrained partition before the first common nonzero layout. The deferred-layout compatibility loop was never entered.

gcc/tree-vect-slp.cc:9444#1 — The gcno block graph maps this first pair on line 9444 to the initial !vectype test (block 7), rather than the later needs_fold_left_reduction_p call. The caller at 9535-9551 requires successful node-operation analysis before this epilogue check. Discovery assigns the root vector type, and vect_slp_convert_to_external at 8987-8990 explicitly forbids clearing the instance root type by converting that root to external.

gcc/tree-vect-slp.cc:9787#1 — unable: compiled silent/debug variants with early indexed scalar uses, aggregate roots, live return values, and returns-twice loop boundaries. Uses were either extracted and marked live, made the feeding statement non-PURE_SLP, or did not leave a live unvectorized use at the scalar-cost dump check.


gcc/tree-vect-patterns.cc:865#5 — unable: tried ordinary signed absolute differences with and without -fwrapv, bit-precise signed absolute values with bitintlower1 disabled, and explicit unsigned __ABS through -fgimple. The unsigned absolute value reached the early GIMPLE dumps but became a copy before vector pattern recognition; signed operands exercised the wrapping flag paths but not the unsigned-operand edge. No interface-level impossibility established.

gcc/tree-vect-patterns.cc:4310#0 — unable: tried constant multiplications by 3, 5, 7, 11, 13, 23, 45, 63, 85 and 257 with integer types through unsigned __int128 on x86-64, Haswell and Ice Lake, plus SIMD-disabled narrow-integer patterns. Synthesis that reached the addition-step check had vector addition available; unsigned __int128 array loops failed data-reference analysis because no vector type was available. No interface-level impossibility established.

gcc/tree-vect-loop.cc:4675#0 — unable: tried reductions with SSE1 without SSE2, 3DNow, MMX without SSE, AVX without AVX2, and ordinary SSE/AVX-512 modes. Legacy cases either stopped before vector reduction generation or used scalar word modes; the shift-mask permutations that reached this check were supported. No interface-level impossibility established.

gcc/tree-vect-loop.cc:5107#1 — unable: tried independent reduction groups of 3, 5, 6, 7, 9, 10, 12, 16 and 17 accumulators, integer and floating types, fixed and runtime trip counts, and ordinary, masked and cascaded vector epilogues. When an accumulator lookup succeeded, the epilogue's number of scalar results matched the saved main-loop accumulator. No interface-level impossibility established.

gcc/tree-vect-loop.cc:5116#0 — unable: tried the same reduction-group matrix with Haswell and AVX-512, including forced masked and cascaded epilogues and explicit partial-vector usage. Reusable accumulators that reached this check had main-loop lane counts that were constant multiples of the epilogue lane counts; analysis rejected other candidates earlier. No interface-level impossibility established.
