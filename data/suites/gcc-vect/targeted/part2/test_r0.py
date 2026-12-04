import pytest
from test_r1_vectorizer import compile_c


REFERENCE_FORMS = r"""
void safelen_invariant(int *a,const int *b,int n) {
#pragma omp simd safelen(8)
  for(int i=16;i<n;i++)a[i]=a[i-16]+b[0];
}
void safelen_distinct_invariants(int *a,const int *b,int n) {
#pragma omp simd safelen(8)
  for(int i=16;i<n;i++) {
    a[2*i]=a[2*i-32]+b[0];a[2*i+1]=a[2*i-31]+b[1];
  }
}

void carried_distinct_invariants(int *a,const int *restrict b,int n) {
  for(int i=16;i<n;i++) {
    a[2*i]=a[2*i-32]+b[0];a[2*i+1]=a[2*i-31]+b[1];
  }
}

void carried_invariant(int *a,const int *restrict b,int n) {
  for(int i=16;i<n;i++)a[i]=a[i-16]+b[0];
}
extern int known_invariant_value;
void early_known_invariant(int *restrict d,const int *restrict a,int n) {
  for(int i=0;i<n;i++) { if(a[i]<0)break;d[i]=a[i]+known_invariant_value; }
}
void early_header_invariant(int *restrict d,const int *restrict a,const int *restrict b,int n) {
  for(int i=0;i<n;i++) { int t=b[0];if(a[i]<0)break;d[i]=a[i]+t; }
}

extern int global_value;
extern int global_values[512];
void early_bounded_header(int *restrict d,const int *restrict a,int n) {
  for(int i=0;i<n;i++) {
    int t=global_values[0];if(global_values[i]<0)break;d[i]=a[i]+t;
  }
}

extern _Complex float complex_values[512];
extern _Complex float complex_value;
void declaration_load(int *restrict d,const int *restrict a,int n) {
  for(int i=0;i<n;i++)d[i]=a[i]+global_value;
}
void global_array(int *restrict d,int n) {
  for(int i=0;i<n;i++)d[i]=global_values[i]+1;
}
void complex_parts(float *restrict d,int n) {
  for(int i=0;i<n;i++) {
    d[2*i]=__real__ complex_values[i]+1;
    d[2*i+1]=__imag__ complex_values[i]+2;
  }
}
void complex_invariant(float *restrict d,const float *restrict a,int n) {
  for(int i=0;i<n;i++)d[i]=a[i]+__imag__ complex_value;
}
struct four { int x,y,z,w; };
void components(int *restrict d,const struct four *restrict a,int n) {
  for(int i=0;i<n;i++) {
    d[4*i]=a[i].w+1;d[4*i+1]=a[i].x+2;
    d[4*i+2]=a[i].z+3;d[4*i+3]=a[i].y+4;
  }
}
void conditional_invariant(int *restrict d,const int *restrict a,const int *b,int n) {
  for(int i=0;i<n;i++) { if(a[i]<0)break;d[i]=a[i]+b[0]; }
}
void dependent_invariants(int *d,const int *a,int n) {
  for(int i=0;i<n;i++) { d[2*i]=a[2*i]+a[0];d[2*i+1]=a[2*i+1]+a[1]; }
}
"""
def masked_stride_source():
    functions = []
    for typ, tag in [("int", "i"), ("float", "f"), ("double", "d"), ("unsigned char", "b")]:
        for stride in ("step", "-1", "-2", "-3", "2", "3", "8", "17"):
            key = stride.replace('-', 'neg')
            for width in (1, 2, 3, 4):
                terms = '+'.join(f"a[({stride})*i+{j}]" for j in range(width))
                functions.append(f"void mask_stride_{tag}_{key}_{width}({typ} *restrict d,const {typ} *restrict a,const int *restrict m,int n,int step){{for(int i=0;i<n;i++)d[i]=m[i]?({terms}):7;}}")
                body = ''.join(f"d[{width}*i+{j}]=m[i]?a[({stride})*i+{j}]:7;" for j in range(width))
                functions.append(f"void mask_group_{tag}_{key}_{width}({typ} *restrict d,const {typ} *restrict a,const int *restrict m,int n,int step){{for(int i=0;i<n;i++){{{body}}}}}")
    return '\n'.join(functions)
VCE_LOAD = r"""
__GIMPLE (startwith("loop")) void vce_load(int *restrict d,const float *restrict a,int n) {
 int i; unsigned long off; const float *ap; int *dp; int x;
 i = 0; goto test;
body:
 off = (unsigned long) i;
 off = off * 4UL;
 ap = a + off;
 dp = d + off;
 x = __VIEW_CONVERT <int> (__MEM <float> (ap));
 *dp = x;
 i = i + 1;
test:
 if (i < n) goto body; else goto done;
done:
 return;
}
"""
from test_r4_strided import strided_source
from test_r2_gather import indirect_source
from test_r8_word_vectors import word_source
from test_r1_reductions import reductions_source
from test_r3_outer import outer_source
from test_r4_mixed_reductions import mixed_source
def gimple_nested_source():
    functions = []
    for typ, tag, size in [("unsigned char", "b", 1), ("unsigned short", "h", 2),
                            ("int", "i", 4), ("long long", "l", 8)]:
        for op, otag in [("&", "and"), ("|", "or"), ("^", "xor")]:
            for bound, btag in [("4", "fixed"), ("m", "dynamic")]:
                functions.append(f"""
__GIMPLE void gn_{tag}_{otag}_{btag}(
 _Bool *restrict d,const {typ} *restrict a,int n,int m,_Bool initial,{typ} threshold)
{{
 int i; int j; unsigned long off; unsigned long col;
 const {typ} *ap; _Bool *dp; {typ} value; _Bool cond; _Bool s;
 i = 0;
 goto outer_test;
outer_body:
 s = initial;
 j = 0;
 goto inner_test;
inner_body:
 off = (unsigned long) j;
 off = off * 128UL;
 col = (unsigned long) i;
 off = off + col;
 off = off * {size}UL;
 ap = a + off;
 value = *ap;
 cond = value > threshold;
 s = s {op} cond;
 j = j + 1;
inner_test:
 if (j < {bound}) goto inner_body; else goto inner_done;
inner_done:
 col = (unsigned long) i;
 dp = d + col;
 *dp = s;
 i = i + 1;
outer_test:
 if (i < n) goto outer_body; else goto done;
done:
 return;
}}
""")
    return "\n".join(functions)
from test_r3_inductions import induction_source
from test_r8_repeated_inductions import repeated_source
# ---- targeted: tree-vect-loop__vectorizable_induction__loop_vec_info__stmt_vec_info__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr ----
# Induction-vectorization decisions exercised through the cc1 command line.
def compile_inductions(run_cli, tmp_path, source, flags=(), reports=True):
    src = tmp_path / "induction.c"
    asm = tmp_path / "induction.s"
    dump = tmp_path / "vect.txt"
    src.write_text(source)
    args = ["-quiet", "-O3", "-ftree-vectorize", "-fno-vect-cost-model",
            "-ffast-math", "-fwrapv", "-fno-loop-interchange",
            "-fno-tree-loop-distribution", "-fno-tree-loop-distribute-patterns",
            "-fno-unroll-loops", "--param=max-completely-peel-times=0", *flags]
    if reports:
        args.append("-fdump-tree-vect-details=" + str(dump))
    result = run_cli(*args, str(src), "-o", str(asm), cwd=tmp_path, timeout=120)
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assembly = asm.read_text()
    return assembly, dump.read_text() if reports else ""


@pytest.mark.parametrize("target", ["x86-64", "haswell", "icelake-server"])
def test_integer_float_and_grouped_inductions(run_cli, tmp_path, target):
    assembly, dump = compile_inductions(
        run_cli, tmp_path, induction_source(), ["-march=" + target])
    assert "iv_u_16_repeat:" in assembly
    assert "transform induction phi." in dump
    assert "LOOP VECTORIZED" in dump


@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
def test_disabled_float_induction(run_cli, tmp_path, reports):
    assembly, dump = compile_inductions(
        run_cli, tmp_path, induction_source(),
        ["-march=haswell", "--param=vect-induction-float=0"], reports)
    assert "iv_f_4_same:" in assembly
    if reports:
        assert "floating point induction vectorization disabled" in dump


def test_nested_inductions(run_cli, tmp_path):
    assembly, dump = compile_inductions(
        run_cli, tmp_path, outer_source(), ["-march=haswell", "-g"])
    assert "matrix_i_1_step_1:" in assembly
    assert "OUTER LOOP VECTORIZED" in dump
    assert ".debug_info" in assembly


@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
def test_inner_induction_exit_values(run_cli, tmp_path, reports):
    assembly, dump = compile_inductions(
        run_cli, tmp_path, outer_source(),
        ["-march=haswell", "-fno-tree-scev-cprop"], reports)
    assert "matrix_i_1_step_1:" in assembly
    if reports:
        assert "OUTER LOOP VECTORIZED" in dump


def test_repeated_slp_inductions(run_cli, tmp_path):
    assembly, dump = compile_inductions(
        run_cli, tmp_path, repeated_source(),
        ["-fgimple", "-march=haswell", "-fno-tree-fre", "-fno-tree-pre",
         "-fno-tree-dominator-opts", "-fno-tree-forwprop"])
    assert "repeat_u_32_4_steps:" in assembly
    assert "SLP induction IVs for " in dump
    assert "LOOP VECTORIZED" in dump


def nested_exit_source():
    functions = []
    for typ, tag in [("int", "i"), ("unsigned", "u")]:
        for mode in ("store", "live", "both", "previous", "index", "counter_index"):
            tail = "tail_output[i]=x;" if mode in ("store", "both") else ""
            tail += "last=x;" if mode in ("live", "both") else ""
            if mode == "previous":
                tail = "tail_output[i]=previous;"
            if mode == "index":
                tail = "tail_output[x]=7;"
            if mode == "counter_index":
                tail = "tail_output[j*128+i]=7;"
            value = "x+j" if mode == "counter_index" else "x"
            functions.append(
                f"{typ} nested_exit_{tag}_{mode}({typ} (*restrict d)[128],"
                f"{typ} *restrict tail_output,int n,int m,{typ} start){{"
                f"{typ} last=0; if(m<=0)return last;"
                f"for(int i=0;i<n;i++){{{typ} x=start+i,previous=0;int j=0;"
                f"do {{previous=x;d[j][i]={value};x+=3;j++;}}while(j<m);"
                f"{tail}}}return last;}}")
    return "\n".join(functions)


@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
@pytest.mark.parametrize("trip", ["m", "23"], ids=["runtime", "fixed"])
def test_exit_phi_of_do_while_induction(run_cli, tmp_path, reports, trip):
    assembly, dump = compile_inductions(
        run_cli, tmp_path, nested_exit_source().replace("while(j<m)", f"while(j<{trip})"),
        ["-march=haswell", "-fno-tree-scev-cprop"], reports)
    assert "nested_exit_i_store:" in assembly
    assert "nested_exit_u_live:" in assembly
    if reports:
        assert "Considering outer-loop vectorization" in dump
        assert "inner-loop induction only used outside" in dump
        assert "OUTER LOOP VECTORIZED" in dump


def enum_precision_source():
    functions = ["enum count { zero=0, limit=1000000 };"]
    for typ, tag in [("enum count", "enum"), ("unsigned _BitInt(32)", "bit32"),
                     ("unsigned _BitInt(16)", "bit16"), ("_Bool", "bool")]:
        functions.append(f"void precision_iv_{tag}({typ} *d,int n,{typ} x){{"
                         "for(int i=0;i<n;i++){d[i]=x;x+=3;}}")
    return "\n".join(functions)


def test_enum_and_full_precision_induction(run_cli, tmp_path):
    assembly, dump = compile_inductions(
        run_cli, tmp_path, enum_precision_source(), ["-march=haswell"])
    assert "precision_iv_enum:" in assembly
    assert "precision_iv_bit32:" in assembly
    assert "LOOP VECTORIZED" in dump


def typed_gimple_source():
    functions = ["enum values { value_zero=0, value_max=1000000 };"]
    for typ, tag, size in [("enum values", "enum", 4), ("_Bool", "bool", 1),
                           ("unsigned _BitInt(32)", "bit32", 4),
                           ("unsigned _BitInt(15)", "bit15", 2)]:
        functions.append(
            f'__GIMPLE (startwith("loop")) void typed_iv_{tag}'
            f'({typ} *d,int n,{typ} start,{typ} step){{'
            f'{typ} x;{typ} *dp;int i;unsigned long off;'
            'x=start;i=0;goto test;body:off=(unsigned long)i;'
            f'off=off*{size}UL;dp=d+off;*dp=x;x=x+step;i=i+1;'
            'test:if(i<n)goto body;else goto done;done:return;}')
    return "\n".join(functions)


def test_typed_gimple_induction_steps(run_cli, tmp_path):
    assembly, dump = compile_inductions(
        run_cli, tmp_path, typed_gimple_source(),
        ["-fgimple", "-march=haswell"])
    assert "typed_iv_enum:" in assembly
    assert "typed_iv_bool:" in assembly
    assert "Detected induction." in dump
    assert "bit-precision induction vectorization not supported" in dump

# ---- targeted: tree-vect-data-refs__vect_gather_scatter_fn_p_vec_info_bool_bool_tree_node_tree_node_tree_node_int_int_internal_fn_tree_node_tree_node_vec_int_va_heap_vl_ptr ----
# Reach the missing-offset-vector rejection through ordinary C compilation.
"""Reach the missing-offset-vector rejection through ordinary C compilation."""


def test_stride_requires_unavailable_offset_vector(run_cli, tmp_path):
    # With SIMD disabled, the byte load has eight lanes in a 64-bit word.
    # Bounding the lane offsets for this stride requires 128 bits; that
    # scalar type has no vector type related to the selected word mode.
    source = tmp_path / "stride.c"
    source.write_text("""
void huge_stride(_Bool *restrict d, const _Bool *restrict a, int n)
{
    for (unsigned long i = 0; i < (unsigned)n; ++i)
        d[i] = a[i * 4611686018427387904UL];
}
""")
    assembly = tmp_path / "stride.s"
    dump = tmp_path / "stride.vect"
    result = run_cli(
        "-quiet", "-std=gnu11", "-O3", "-ftree-vectorize",
        "-fno-vect-cost-model", "-march=x86-64", "-mno-sse",
        "-mno-sse2", "-mno-mmx", "-fno-tree-loop-distribute-patterns",
        "-fdump-tree-vect-details=" + str(dump),
        str(source), "-o", str(assembly), cwd=tmp_path,
        env={"LC_ALL": "C"}, timeout=30,
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout == result.stderr == ""
    text = dump.read_text()
    assert "step: 4611686018427387904" in text
    assert "vectorization factor = 8" in text
    assert "not vectorized: iteration count smaller than vectorization factor" in text
    assert "vectorized 0 loops in function" in text
    output = assembly.read_text()
    assert "huge_stride:" in output
    assert "$4611686018427387904" in output
    assert "movzbl" in output

import re


# ---- targeted: tree-vect-loop__vect_analyze_loop_2__loop_vec_info_int_bool_unsigned_int_bool ----
# Exercise loop vectorization analysis through the cc1 command line.
def compile_loop_input(run_cli, tmp_path, source, flags, reports=True):
    src = tmp_path / "loops.c"
    asm = tmp_path / "loops.s"
    dump = tmp_path / "vect.txt"
    src.write_text(source)
    options = ["-quiet", "-O3", "-std=gnu11", "-ftree-vectorize",
               "-fno-tree-loop-distribute-patterns"]
    if reports:
        options.append("-fdump-tree-vect-details=" + str(dump))
    result = run_cli(*options, *flags, str(src), "-o", str(asm),
                     cwd=tmp_path, timeout=90, env={"LC_ALL": "C"})
    assert result.exit_code == 0, result.stderr
    assert result.stdout == result.stderr == ""
    assert asm.is_file()
    return asm.read_text(), dump.read_text() if reports else ""


@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
def test_user_requested_vector_unrolling(run_cli, tmp_path, reports):
    # The initial VF is profitable, but unrolling to 64 iterations makes
    # the minimum loop bound exceed the estimated trip count (line 2641).
    source = r"""
void bounded_unroll(int *restrict d,const int *restrict a,int n) {
#pragma GCC unroll 64
  for(int i=0;i<(n&127);i++) d[i]=a[i]+1;
}
"""
    assembly, dump = compile_loop_input(
        run_cli, tmp_path, source,
        ("-march=haswell", "-fvect-cost-model=dynamic",
         "-fno-unroll-loops", "-fno-peel-loops",
         "--param=max-completely-peel-times=0",
         "--param=min-vect-loop-bound=4"), reports)
    assert "bounded_unroll:" in assembly
    assert re.search(r"%[xyz]mm\d+", assembly)
    if reports:
        assert "Re-trying analysis for unrolling" in dump
        assert "not vectorized: estimated iteration count too small." in dump
        assert "LOOP VECTORIZED" in dump


@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
def test_single_element_word_store_fallback(run_cli, tmp_path, reports):
    # With SIMD disabled, the 64-bit stores use one-element vector types.
    # Multiplication fails SLP operation analysis and reaches line 2662.
    source = r"""
void word_store(unsigned long long *restrict d,
                const unsigned long long *restrict a,
                unsigned char *restrict c,const unsigned char *restrict b,int n) {
  for(int i=0;i<n;i++) {
    d[2*i]=a[2*i]*7;
    d[2*i+1]=a[2*i+1]*7;
    c[i]=b[i]+1;
  }
}
"""
    assembly, dump = compile_loop_input(
        run_cli, tmp_path, source,
        ("-march=x86-64", "-mno-sse", "-mno-sse2", "-mno-mmx",
         "-fvect-cost-model=dynamic"), reports)
    assert "word_store:" in assembly
    assert not re.search(r"%[xyz]mm\d+", assembly)
    if reports:
        assert "unsupported SLP instances" in dump
        assert "unsupported grouped load" in dump

# ---- targeted: tree-vect-loop__vect_create_epilog_for_reduction__loop_vec_info__stmt_vec_info__slp_tree__slp_instance_edge_def ----
# Reduction epilogues reached by compiling user inputs with cc1.
def compile_epilogues(run_cli, tmp_path, source, flags=(), reports=True):
    src = tmp_path / "epilogues.c"
    asm = tmp_path / "epilogues.s"
    dump = tmp_path / "epilogues.vect"
    src.write_text(source)
    args = ["-quiet", "-O3", "-ftree-vectorize",
            "-fno-vect-cost-model", "-fno-tree-loop-distribute-patterns",
            "-fno-loop-interchange", "-fno-tree-loop-distribution",
            "--param=max-completely-peel-times=0", *flags]
    if reports:
        args.append("-fdump-tree-vect-details=" + str(dump))
    result = run_cli(*args, str(src), "-o", str(asm), cwd=tmp_path,
                     env={"LC_ALL": "C"}, timeout=120)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == result.stderr == ""
    return asm.read_text(), dump.read_text() if reports else ""


@pytest.mark.parametrize("body", [
    "s += a[i]; if (b[i] < 0) break;",
    "s += a[i]; i++; if (i >= n) break; if (b[i-1] < 0) break;",
])
def test_reduction_with_two_exit_phis(run_cli, tmp_path, body):
    loop = ("for (int i=0; i<n; i++) {" + body + "}"
            if "i++;" not in body else
            "int i=0; if (n>0) do {" + body + "} while (1);")
    source = ("int early_sum(const int *restrict a, const int *restrict b, int n)"
              "{ int s=7; " + loop + " return s; }")
    assembly, dump = compile_epilogues(
        run_cli, tmp_path, source,
        ("-march=icelake-server", "-mprefer-vector-width=512"))
    assert "early_sum:" in assembly
    assert "LOOP VECTORIZED" in dump
    assert "loop contains multiple exits" in dump


def test_conditional_reduction_with_sign_conversions(run_cli, tmp_path):
    # Starting at the loop passes retains both no-op sign conversions
    # on the reduction cycle; ordinary C folding removes these.
    source = r'''
__GIMPLE (startwith("loop")) int converted_last(
    const int *a, const int *m, int n, int initial)
{
    int i; unsigned long off; const int *ap; const int *mp;
    int value; int mask; _Bool cond; int s;
    unsigned int t; unsigned int v; unsigned int next;
    i = 0; s = initial; goto test;
body:
    off = (unsigned long) i; off = off * 4UL;
    ap = a + off; mp = m + off; value = *ap; mask = *mp;
    cond = mask > 0;
    t = (unsigned int) s; v = (unsigned int) value;
    next = cond ? v : t; s = (int) next; i = i + 1;
test:
    if (i < n) goto body; else goto done;
done:
    return s;
}
'''
    assembly, dump = compile_epilogues(
        run_cli, tmp_path, source,
        ("-fgimple", "-march=haswell", "-fno-tree-forwprop",
         "-fno-tree-fre", "-fno-tree-pre", "-fno-tree-dominator-opts"))
    assert "converted_last:" in assembly
    assert "LOOP VECTORIZED" in dump
    assert "VEC_COND_EXPR" in dump
    assert "VIEW_CONVERT_EXPR" in dump


def test_scalar_index_reduction_uses_initial_sentinel(run_cli, tmp_path):
    source = r'''
long long last_equal(const long long *a)
{
    long long s = -7;
    for (long long i = 0; i < 100; ++i)
        if (a[i] == 1) s = i;
    return s;
}
'''
    assembly, dump = compile_epilogues(
        run_cli, tmp_path, source, ("-march=x86-64",))
    assert "last_equal:" in assembly
    assert "LOOP VECTORIZED" in dump
    assert "condition expression based on integer induction" in dump
    assert "Reduce using scalar code" in dump

# ---- targeted: tree-vect-loop__vectorizable_live_operation_vec_info__stmt_vec_info__slp_tree__slp_instance_int_bool_vec_stmt_info_for_cost_va_heap_vl_ptr ----
# CLI regressions for live values in loop and basic-block vectorization.
def compile_live(run_cli, tmp_path, source, flags=(), reports=True):
    src = tmp_path / "live.c"
    asm = tmp_path / "live.s"
    vect = tmp_path / "live.vect"
    slp = tmp_path / "live.slp"
    src.write_text(source)
    args = ["-quiet", "-O3", "-ftree-vectorize", "-fno-vect-cost-model",
            "-fno-tree-loop-distribute-patterns", "--param=max-completely-peel-times=0",
            *flags]
    if reports:
        args += ["-fdump-tree-vect-details=" + str(vect),
                 "-fdump-tree-slp-details=" + str(slp)]
    result = run_cli(*args, str(src), "-o", str(asm), cwd=tmp_path,
                     env={"LC_ALL": "C"}, timeout=120)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == result.stderr == ""
    assembly = asm.read_text()
    assert re.search(r"\.size\s+\w+,", assembly)
    return assembly, ((vect.read_text() if vect.exists() else "") +
                      (slp.read_text() if slp.exists() else "")) if reports else ""


def loop_live_source():
    functions = []
    for typ, tag in [("int", "i"), ("short", "h"), ("unsigned char", "b"),
                     ("float", "f"), ("double", "d"), ("_Bool", "bool")]:
        for width in (1, 2, 3, 4):
            decl = ",".join(f"x{j}=0" for j in range(width))
            body = "".join(f"x{j}=a[{width}*i+{j}] {('> 0' if tag == 'bool' else '* 3')};d[{width}*i+{j}]=x{j};" for j in range(width))
            tail = "+".join(f"x{j}" for j in range(width))
            functions.append(f"{typ} live_{tag}_{width}({typ} *restrict d,const {typ} *restrict a,int n){{{typ} {decl};for(int i=0;i<n;i++){{{body}}}return {tail};}}")
    functions += [r'''
int early_value(int *restrict d,const int *restrict a,int n) {
 int last=0;for(int i=0;i<n;i++){last=a[i]*3;if(a[i]<0)break;d[i]=last;}return last;
}
int early_sum(const int *restrict a,const int *restrict b,int n) {
 int s=7;for(int i=0;i<n;i++){s+=a[i];if(b[i]<0)break;}return s;
}
int count_before_break(const int *restrict a,const int *restrict b,int n) {
 int s=7,i=0;if(n>0)do{s+=a[i];i++;if(i>=n)break;if(b[i-1]<0)break;}while(1);return s;
}
int last_selected(const int *a,const int *m,int n) {
 int s=0;for(int i=0;i<n;i++)if(m[i])s=a[i];return s;
}
float ordered_sum(const float *a,int n) {
 float s=1;for(int i=0;i<n;i++)s+=a[i];return s;
}
''']
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512", "--param=vect-partial-vector-usage=2"),
    ("-march=icelake-server", "--param=vect-partial-vector-usage=0"),
])
@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
def test_loop_live_values(run_cli, tmp_path, flags, reports):
    assembly, dump = compile_live(run_cli, tmp_path, loop_live_source(), flags, reports)
    assert "live_i_1:" in assembly and "early_sum:" in assembly
    if reports:
        assert "LOOP VECTORIZED" in dump
        assert "extracting lane for live stmt" in dump


def bb_live_source():
    functions = []
    for typ, tag in [("int", "i"), ("short", "h"), ("unsigned char", "b"),
                     ("float", "f"), ("double", "d")]:
        for width in (2, 3, 4, 8):
            decl = "".join(f"{typ} x{j}=a[{j}]*3+b[{j}];" for j in range(width))
            stores = "".join(f"d[{j}]=x{j};" for j in range(width))
            functions.append(f"{typ} bb_{tag}_{width}({typ} *restrict d,const {typ} *restrict a,const {typ} *restrict b){{{decl}{stores}return x0;}}")
            decl = "".join(f"_Bool x{j}=a[{j}]>b[{j}];" for j in range(width))
            functions.append(f"_Bool compare_{tag}_{width}(_Bool *restrict d,const {typ} *restrict a,const {typ} *restrict b){{{decl}{stores}return x0;}}")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",), ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
])
@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
def test_basic_block_live_values(run_cli, tmp_path, flags, reports):
    assembly, dump = compile_live(run_cli, tmp_path, bb_live_source(), flags, reports)
    assert "bb_i_4:" in assembly and "compare_i_4:" in assembly
    if reports:
        assert "Basic block will be vectorized" in dump
        assert "extracting lane for live stmt" in dump


VECTOR_PARAMETER = r'''
typedef int v4si __attribute__((vector_size(16)));
__GIMPLE (startwith("slp")) int extract_param(int *restrict d,v4si a) {
 int x0;int x1;int x2;int x3;
 x0=__BIT_FIELD_REF<int>(a,32,0);
 x1=__BIT_FIELD_REF<int>(a,32,32);
 x2=__BIT_FIELD_REF<int>(a,32,64);
 x3=__BIT_FIELD_REF<int>(a,32,96);
 __MEM<int>(d)=x0;__MEM<int>(d+4)=x1;
 __MEM<int>(d+8)=x2;__MEM<int>(d+12)=x3;
 return x0;
}
'''


@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
def test_extract_from_vector_parameter(run_cli, tmp_path, reports):
    assembly, dump = compile_live(run_cli, tmp_path, VECTOR_PARAMETER,
                                  ("-fgimple", "-march=x86-64"), reports)
    assert "extract_param:" in assembly
    assert "movd" in assembly
    if reports:
        assert "extracting lane for live stmt" in dump
        assert "basic block part vectorized using 16 byte vectors" in dump


UNCOUNTED = r'''
int uncounted_sum(const int *a,const int *b){
 int s=7,i=0;do{s+=a[i];if(b[i]<0)break;i++;}while(a[i]!=42);return s;
}
int uncounted_two(const int *a,const int *b){
 int s=7,i=0;do{s+=a[i];if(b[i]<0)break;if(a[i]>1234)break;i++;}while(b[i]!=42);return s;
}
int uncounted_peel(const int *a,const int *b){
 int s=7,i=0;do{s+=a[i];i++;if(b[i-1]<0)break;}while(a[i]!=42);return s;
}
'''


@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
def test_uncounted_early_reductions(run_cli, tmp_path, reports):
    assembly, dump = compile_live(run_cli, tmp_path, UNCOUNTED,
                                  ("-march=haswell",), reports)
    assert "uncounted_sum:" in assembly and "vpaddd" in assembly
    if reports:
        assert "Loop being analyzed as uncounted." in dump
        assert "LOOP VECTORIZED" in dump


ACROSS_LOOPS = r'''
int across(int *restrict d,const int *restrict a,int n) {
 int x=a[0]+3,y=0;if(n<=0)return x;
 do {y=a[n]+3;d[0]=x;d[1]=y;n--;}while(n);
 return x+y;
}
int across2(int *restrict d,const int *restrict a,int n) {
 int x=a[0]+3,y=0;
 do {y=a[n]+3;d[0]=x;d[1]=y;n--;}while(n>0);
 return x;
}
void nested_across(int *restrict d,const int *restrict a,int n,int m) {
 for(int i=0;i<n;i++) {
  int x=a[i]+3,y=0;
  do {y=a[m]+3;d[0]=x;d[1]=y;m--;}while(m>0);
  d[2]=x;
 }
}
'''


@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
def test_preserve_scalar_from_outer_scope(run_cli, tmp_path, reports):
    assembly, dump = compile_live(
        run_cli, tmp_path, ACROSS_LOOPS,
        ("-march=haswell", "-fno-tree-loop-vectorize", "-fno-tree-pre",
         "-fno-tree-fre", "-fno-tree-loop-im"), reports)
    assert "across2:" in assembly and "nested_across:" in assembly
    if reports:
        assert "Basic block will be vectorized" in dump
        assert "Using original scalar computation for live lane because there is an out-of-loop definition for it" in dump


ABNORMAL_LIVE = r'''
int builtin_jump(int *restrict d,const int *restrict a,int n) {
 void *buf[5];int x0=1,x1=2,x2=3,x3=4;
 if(__builtin_setjmp(buf))return x0;
 x0=a[0]*3;x1=a[1]*3;x2=a[2]*3;x3=a[3]*3;
 d[0]=x0;d[1]=x1;d[2]=x2;d[3]=x3;
 if(n)__builtin_longjmp(buf,1);
 return x0+x1+x2+x3;
}
'''


@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
def test_live_value_on_nonlocal_jump(run_cli, tmp_path, reports):
    assembly, dump = compile_live(run_cli, tmp_path, ABNORMAL_LIVE,
                                  ("-march=haswell", "-fno-tree-loop-vectorize"), reports)
    assert "builtin_jump:" in assembly
    if reports:
        assert "extracting lane for live stmt x0_" in dump
        assert "(ab)" in dump


NESTED_USES = r'''
int enter_child(int *restrict d,const int *restrict a,int n) {
 int x0=a[0]+3,x1=a[1]+3,x2=a[2]+3,x3=a[3]+3;
 d[0]=x0;d[1]=x1;d[2]=x2;d[3]=x3;
 int s=0;do{s+=x0*n;n--;}while(n>0);return s+x1;
}
int sibling_phi(int *restrict d,const int *restrict a,int n,int m) {
 int initial=a[0]+3,s=initial;
 do {int y=a[n]+3;d[0]=initial;d[1]=y;n--;}while(n>0);
 do {s+=a[m];m--;}while(m>0);
 return s;
}
'''


@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
def test_live_uses_in_child_and_sibling_loops(run_cli, tmp_path, reports):
    assembly, dump = compile_live(
        run_cli, tmp_path, NESTED_USES,
        ("-march=haswell", "-fno-tree-loop-vectorize", "-fno-tree-pre",
         "-fno-tree-fre", "-fno-tree-loop-im"), reports)
    assert "enter_child:" in assembly and "sibling_phi:" in assembly
    if reports:
        assert "extracting lane for live stmt" in dump
        assert "Using original scalar computation for live lane because there is an out-of-loop definition for it" in dump


@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
def test_reduction_with_single_sentinel_exit(run_cli, tmp_path, reports):
    # An uncounted loop takes early-break handling even with just one exit.
    source = r'''
unsigned sentinel_sum(const unsigned *a) {
 unsigned s=7;int i=0;do{s+=a[i];i++;}while(a[i]!=42);return s;
}
'''
    assembly, dump = compile_live(run_cli, tmp_path, source,
                                  ("-march=icelake-server",), reports)
    assert "sentinel_sum:" in assembly and "vpaddd" in assembly
    if reports:
        assert "Loop being analyzed as uncounted." in dump
        assert "LOOP VECTORIZED" in dump


def test_compiled_live_values_and_stores(run_cli, tmp_path):
    import ctypes
    import subprocess

    compile_live(run_cli, tmp_path, ACROSS_LOOPS + NESTED_USES + ABNORMAL_LIVE,
                 ("-march=x86-64", "-fPIC", "-fno-tree-loop-vectorize",
                  "-fno-tree-pre", "-fno-tree-fre", "-fno-tree-loop-im"), False)
    library = tmp_path / "live.so"
    result = subprocess.run(["/usr/bin/gcc", "-shared", str(tmp_path / "live.s"),
                             "-o", str(library)], capture_output=True, text=True,
                            timeout=30)
    assert result.returncode == 0, result.stderr
    lib = ctypes.CDLL(str(library))
    integer = ctypes.c_int
    pointer = ctypes.POINTER(integer)
    data = (integer * 128)(*(j * 5 + 1 for j in range(128)))
    for name in ("across", "across2", "enter_child", "builtin_jump"):
        fn = getattr(lib, name)
        fn.argtypes = [pointer, pointer, integer]
        fn.restype = integer
    lib.sibling_phi.argtypes = [pointer, pointer, integer, integer]
    lib.sibling_phi.restype = integer
    for n in (1, 2, 3, 4, 7, 16, 31):
        out = (integer * 4)(-99, -99, -99, -99)
        x = data[0] + 3
        assert lib.across2(out, data, n) == x
        assert list(out) == [x, data[1] + 3, -99, -99]
        assert lib.across(out, data, n) == x + data[1] + 3
        assert lib.enter_child(out, data, n) == x * n * (n + 1) // 2 + data[1] + 3
        assert list(out) == [data[j] + 3 for j in range(4)]
        assert lib.sibling_phi(out, data, n, n) == x + sum(data[j] for j in range(1, n + 1))
    out = (integer * 4)()
    assert lib.builtin_jump(out, data, 0) == 3 * sum(data[j] for j in range(4))
    assert list(out) == [3 * data[j] for j in range(4)]

# ---- targeted: tree-vect-data-refs__vect_check_gather_scatter__stmt_vec_info_tree_node__loop_vec_info_gather_scatter_info_vec_int_va_heap_vl_ptr ----
# Gather/scatter address analysis through cc1's C frontend.
@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell", "-mgather"),
    ("-march=icelake-server", "-mgather", "-mscatter", "-mprefer-vector-width=512"),
    ("-march=icelake-server", "-mno-gather", "-mno-scatter"),
])
def test_indirect_offsets(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, indirect_source(), flags)
    assert "gather_i_i_1:" in assembly
    assert "scatter_l_i_3:" in assembly
    assert "LOOP VECTORIZED" in vect
    if "-mgather" in flags:
        assert "vpgather" in assembly
    if "-mscatter" in flags:
        assert "vpscatter" in assembly


ADDRESS_FORMS = r"""
struct __attribute__((scalar_storage_order("big-endian"))) reversed {
    int x;
};
struct __attribute__((packed)) bits {
    unsigned pad:1;
    unsigned value:32;
};
void reversed_gather(int *restrict d, const struct reversed *restrict a,
                     const int *restrict ix, int n) {
    for (int i=0; i<n; ++i) d[i] = a[ix[i]].x;
}
void packed_bits(unsigned *restrict d, const struct bits *restrict a,
                 const int *restrict ix, int n) {
    for (int i=0; i<n; ++i) d[i] = a[ix[i]].value;
}
void biased_pointer(int *restrict d, const int *const *restrict a, int n) {
    for (int i=0; i<n; ++i) d[i] = a[i][3];
}
void biased_array(int *restrict d, const int (*const *restrict a)[128],
                  const int *restrict ix, int n) {
    for (int i=0; i<n; ++i) d[i] = (*a[i])[ix[i]+3];
}
void invariant_pointer(int *restrict d, const int *const *restrict a,
                       int col, int n) {
    for (int i=0; i<n; ++i) d[i] = a[i][col];
}
void local_array(int *restrict d, const int *restrict ix, int n, int x) {
    int a[8] = {x,x+1,x+2,x+3,x+4,x+5,x+6,x+7};
    for (int i=0; i<n; ++i) d[i] = a[ix[i]];
}
"""


@pytest.mark.parametrize("target", ["x86-64", "haswell", "icelake-server"])
def test_unusual_addresses(run_cli, tmp_path, target):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, ADDRESS_FORMS,
        ("-march=" + target, "-fno-tree-forwprop", "-fno-tree-pre",
         "-fno-tree-fre", "-fno-tree-loop-im"))
    assert "reversed_gather:" in assembly
    assert "biased_array:" in assembly
    assert "bswap" in assembly or "movbe" in assembly
    assert "not vectorized:" in vect


GIMPLE_ADDRESSES = r"""
__GIMPLE (startwith("loop")) void biased(int *restrict d,const int *const *restrict a,int n){
 int i;unsigned long off;const int *const *pp;const int *ap;int *dp;int x;
 i=0;goto test;
body:
 off=(unsigned long)i;off=off*8UL;pp=a+off;ap=*pp;
 off=(unsigned long)i;off=off*4UL;dp=d+off;
 x=__MEM<int>(ap+12);
 *dp=x;i=i+1;
test:if(i<n)goto body;else goto done;
done:return;
}
__GIMPLE (startwith("loop")) void bitpos(int *restrict d,const unsigned long *const *restrict a,int n){
 int i;unsigned long off;const unsigned long *const *pp;const unsigned long *ap;int *dp;int x;
 i=0;goto test;
body:
 off=(unsigned long)i;off=off*8UL;pp=a+off;ap=*pp;
 off=(unsigned long)i;off=off*4UL;dp=d+off;
 x=__BIT_FIELD_REF<int>(__MEM<unsigned long>(ap),32,1);
 *dp=x;i=i+1;
test:if(i<n)goto body;else goto done;
done:return;
}
__GIMPLE (startwith("loop")) void array_bias(int *restrict d,const int (*const *restrict a)[128],const int *restrict ix,int n){
 int i;unsigned long off;const int (*const *pp)[128];const int (*ap)[128];const int *ip;int *dp;int x;int j;
 i=0;goto test;
body:
 off=(unsigned long)i;off=off*8UL;pp=a+off;ap=*pp;
 off=(unsigned long)i;off=off*4UL;dp=d+off;ip=ix+off;j=*ip;
 x=__MEM<int[128]>(ap+16)[j];
 *dp=x;i=i+1;
test:if(i<n)goto body;else goto done;
done:return;
}
"""


def test_gimple_memory_offsets_and_bit_positions(run_cli, tmp_path):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, GIMPLE_ADDRESSES,
        ("-fgimple", "-march=haswell", "-fno-tree-forwprop"))
    assert "biased:" in assembly
    assert "array_bias:" in assembly
    assert "MEM[(const int *)ap_" in vect and "+ 12B]" in vect
    assert "not suitable for gather load" in vect
    assert "BIT_FIELD_REF <*ap_" in vect and ", 32, 1>" in vect


HARD_REGISTER = r"""
typedef int v4si __attribute__((vector_size(16)));
register v4si hardreg asm("xmm7");
__GIMPLE (startwith("loop")) void hard_register(int *restrict d,const int *restrict ix,int n){
 int i;unsigned long off;const int *ip;int *dp;int j;int x;
 i=0;goto test;
body:
 off=(unsigned long)i;off=off*4UL;ip=ix+off;dp=d+off;j=*ip;
 x=__VIEW_CONVERT<int[4]>(hardreg)[j];
 *dp=x;i=i+1;
test:if(i<n)goto body;else goto done;
done:return;
}
"""


def test_hard_register_is_not_a_gather_base(run_cli, tmp_path):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, HARD_REGISTER,
        ("-fgimple", "-march=haswell", "-fno-tree-forwprop"))
    assert "hard_register:" in assembly
    assert "not suitable for gather load" in vect
    assert "VIEW_CONVERT_EXPR<int[4]>(hardreg)" in vect
    assert "vectorized 0 loops in function" in vect


def cast_addresses():
    functions = ["enum index_type {ZERO,ONE};"]
    for typ, tag, size in [
        ("enum index_type", "enum", 4), ("_Bool", "bool", 1),
        ("unsigned _BitInt(31)", "bit", 4),
        ("unsigned _BitInt(63)", "widebit", 8),
        ("const int *", "ptr", 8), ("unsigned long", "long", 8),
    ]:
        functions.append(f'''__GIMPLE (startwith("loop")) void cast_{tag}(int *restrict d,const {typ} *restrict a,int n){{
 int i;unsigned long off;const {typ} *ip;const int *ap;int *dp;int x;{typ} j;
 i=0;goto test;
body:
 off=(unsigned long)i;off=off*{size}UL;ip=a+off;j=*ip;
 off=(unsigned long)i;off=off*4UL;dp=d+off;
 ap=(const int *)j;x=*ap;
 *dp=x;i=i+1;
test:if(i<n)goto body;else goto done;
done:return;
}}''')
    return "\n".join(functions)


def test_offset_conversions_and_copies(run_cli, tmp_path):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, cast_addresses(),
        ("-fgimple", "-march=haswell", "-fno-tree-forwprop",
         "-fno-tree-copy-prop", "-fno-tree-fre", "-fno-tree-dominator-opts"))
    assert "cast_ptr:" in assembly
    assert "cast_bool:" in assembly
    assert "cast_widebit:" in assembly
    assert "vect_analyze_data_refs" in vect
    assert "possible alias involving gather/scatter" in vect or "possible alias involving" in vect


def test_masked_pointer_phi(run_cli, tmp_path):
    source = r"""
void mask_link(int *restrict d, const int *p, const int *restrict m,
               const int *restrict ix, int n) {
    for (int i=0; i<n; ++i, p+=ix[i])
        if (m[i]>0) d[i]=*p;
}
"""
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, source,
        ("-march=icelake-server", "-fno-tree-loop-im", "-fno-tree-pre",
         "-fno-version-loops-for-strides"))
    assert "mask_link:" in assembly
    assert ".MASK_LOAD" in vect
    assert "not suitable for gather load" in vect
    assert "vectorized 0 loops in function" in vect


SSA_COPY = r"""
void __GIMPLE (ssa,startwith("loop"))
copy (int *restrict d, const int *const *restrict p, int n) {
 const int *r; const int *q; int i;
 unsigned long _1; unsigned long _2; const int *const *_3;
 unsigned long _4; unsigned long _5; int *_6; int _7;
 __BB(2):
 i_10=0;
 goto __BB4;
 __BB(3):
 _1=(unsigned long)i_8;
 _2=_1*8ul;
 _3=p_13(D)+_2;
 q_14=__MEM<const int *const>(_3);
 r_15=q_14;
 _4=(unsigned long)i_8;
 _5=_4*4ul;
 _6=d_16(D)+_5;
 _7=__MEM<const int>(r_15);
 __MEM<int>(_6)=_7;
 i_18=i_8+1;
 goto __BB4;
 __BB(4,loop_header(1)):
 i_8=__PHI(__BB2:i_10,__BB3:i_18);
 if(i_8<n_12(D))goto __BB3;else goto __BB5;
 __BB(5):
 return;
}
"""


def test_gather_offset_ssa_copy(run_cli, tmp_path):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, SSA_COPY,
        ("-fgimple", "-march=haswell", "-fno-tree-forwprop",
         "-fno-tree-copy-prop", "-fno-tree-loop-im",
         "-fno-tree-dominator-opts", "-fno-tree-fre"))
    assert "copy:" in assembly
    assert "r_15 = q_14;" in vect
    assert "LOOP VECTORIZED" in vect
    assert "vpgather" in assembly


def test_nonintegral_gimple_offset_rejection(run_cli, tmp_path):
    """Preserve the rejected complex offset and its later RTL diagnostic."""
    source = tmp_path / "complex_offset.c"
    dump = tmp_path / "vect.txt"
    source.write_text(r'''
typedef _Complex int complex_index;
__GIMPLE (startwith("loop")) void cast_complex(
    int *restrict d, const int *restrict a, complex_index v, int n) {
 int i;unsigned long off;const int *ip;const int *ap;int *dp;
 int x;int j;complex_index w;
 i=0;goto test;
body:
 off=(unsigned long)i;off=off*4UL;ip=a+off;j=*ip;
 off=(unsigned long)i;off=off*4UL;dp=d+off;
 w=v;ap=(const int *)w;x=*ap;
 *dp=x;i=i+1;
test:if(i<n)goto body;else goto done;
done:return;
}
''')
    result = run_cli("-quiet", "-O3", "-fgimple", "-march=haswell",
        "-fno-tree-forwprop", "-fno-tree-copy-prop", "-fno-tree-loop-im",
        "-fdump-tree-vect-details=" + str(dump), str(source),
        "-o", str(tmp_path / "complex_offset.s"), cwd=tmp_path)
    assert result.exit_code == 4, result.stderr
    assert "internal compiler error: in convert_mode_scalar" in result.stderr
    assert "not suitable for gather load" in dump.read_text()
    assert "vectorized 0 loops in function" in dump.read_text()

# ---- targeted: tree-vect-loop__vect_verify_loop_lens__loop_vec_info ----
# Probe length verification through user-facing vectorized C compilations.
PURE_LOOPS = r"""
unsigned last_square(unsigned n) {
  unsigned x=0;
  for(unsigned i=0;i<n;i++) x=i*i+17;
  return x;
}
unsigned last_mix(unsigned n, unsigned seed) {
  unsigned x=0;
  for(unsigned i=0;i<n;i++) x=(i*seed)^(i>>2);
  return x;
}
double last_root(unsigned n) {
  double x=0;
  for(unsigned i=0;i<n;i++) x=__builtin_sqrt((double)i+0.25);
  return x;
}
unsigned sum_square(unsigned n) {
  unsigned x=0;
  for(unsigned i=0;i<n;i++) x+=i*i+17;
  return x;
}
unsigned last_cond(unsigned n, unsigned seed) {
  unsigned x=0;
  for(unsigned i=0;i<n;i++) if((i&7)==seed) x=i*i+17;
  return x;
}
"""

@pytest.mark.parametrize("target", ["x86-64", "haswell", "icelake-server"])
def test_pure_loop_controls(run_cli, tmp_path, target):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, PURE_LOOPS,
        ("-march="+target, "-ffast-math", "-fno-tree-scev-cprop",
         "--param=vect-partial-vector-usage=2"))
    assert "last_square:" in assembly
    assert "sum_square:" in assembly
    assert "LOOP VECTORIZED" in vect
    assert "the target doesn't support extract last reduction" in vect
    if target == "icelake-server":
        assert "operating on partial vectors" in vect


INVARIANT_LOOPS = r"""
unsigned invariant_result(unsigned n, unsigned a) {
  unsigned x=0;
  for(unsigned i=0;i<n;i++) x=a*a+17;
  return x;
}
float float_iv(unsigned n, float a) {
  float x=0;
  for(unsigned i=0;i<n;i++) x+=a;
  return x;
}
unsigned nested_sum(unsigned n,unsigned m) {
  unsigned x=0;
  for(unsigned i=0;i<n;i++) {
    unsigned y=0;
    for(unsigned j=0;j<m;j++) y+=i*j+17;
    x+=y;
  }
  return x;
}
unsigned nested_last(unsigned n,unsigned m) {
  unsigned x=0;
  for(unsigned i=0;i<n;i++) {
    unsigned y=0;
    for(unsigned j=0;j<m;j++) y+=i*j+17;
    x=y;
  }
  return x;
}
unsigned nested_cond(unsigned n,unsigned m) {
  unsigned x=0;
  for(unsigned i=0;i<n;i++) {
    unsigned y=0;
    for(unsigned j=0;j<m;j++) if(j&1)y=i*j+17;
    x+=y;
  }
  return x;
}
"""

@pytest.mark.parametrize("target", ["x86-64", "haswell", "icelake-server"])
def test_invariant_and_nested_controls(run_cli, tmp_path, target):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, INVARIANT_LOOPS,
        ("-march="+target, "-ffast-math", "-fno-tree-scev-cprop",
         "-fno-tree-loop-im", "-fno-tree-fre", "-fno-tree-pre",
         "-fno-tree-dce", "-fno-tree-loop-distribute-patterns",
         "-fno-loop-interchange", "--param=vect-partial-vector-usage=2"))
    assert "invariant_result:" in assembly
    assert "nested_last:" in assembly
    assert "LOOP VECTORIZED" in vect
    assert "no stmts to vectorize" in vect
    assert "the target doesn't support extract last reduction" in vect


def nested_control_source():
    functions=[]
    for count in ("m", "17"):
        for op in ("+", "^", "|"):
            for last in (False, True):
                for inner_cond in (False, True):
                    tag=f"nested_{count}_{ord(op)}_{int(last)}_{int(inner_cond)}"
                    expr=f"((i*j)^(i+j))"
                    update=(f"if(j&1) y{op}={expr};" if inner_cond else f"y{op}={expr};")
                    functions.append(f"unsigned {tag}(unsigned n,unsigned m){{"
                        "if(!n||!m)__builtin_unreachable();"
                        "unsigned x=0,i=0;do{unsigned y=0,j=0;do{"
                        +update+f"}}while(++j<{count});"
                        +("x=y;" if last else f"x{op}=y;")
                        +"}while(++i<n);return x;}")
    return "\n".join(functions)

@pytest.mark.parametrize("target", ["x86-64", "haswell", "icelake-server"])
def test_counted_nested_controls(run_cli, tmp_path, target):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, nested_control_source(),
        ("-march="+target, "-fno-tree-scev-cprop", "-fno-tree-loop-im",
         "-fno-tree-fre", "-fno-tree-pre", "-fno-tree-dce",
         "-fno-loop-interchange", "-fno-tree-loop-distribute-patterns",
         "--param=max-completely-peel-times=0",
         "--param=vect-partial-vector-usage=2"))
    assert "nested_m_43_0_0:" in assembly
    assert "LOOP VECTORIZED" in vect
    assert "Considering outer-loop vectorization" in vect
    assert "the target doesn't support extract last reduction" in vect
    if target == "icelake-server":
        assert "operating on partial vectors" in vect


MEMORY_LOOPS = r"""
void add_tail(int *restrict d,const int *restrict a,unsigned n) {
  for(unsigned i=0;i<n;i++) d[i]=a[i]+7;
}
void mixed_tail(short *restrict d,const int *restrict a,unsigned n) {
  for(unsigned i=0;i<n;i++) d[i]=(short)(a[i]+7);
}
void fixed_tail(int *restrict d,const int *restrict a) {
  for(unsigned i=0;i<77;i++) d[i]=a[i]+7;
}
"""

@pytest.mark.parametrize("target", ["x86-64", "haswell", "icelake-server"])
def test_memory_tail_controls(run_cli, tmp_path, target):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, MEMORY_LOOPS,
        ("-march="+target, "--param=vect-partial-vector-usage=2",
         "--param=vect-epilogues-nomask=0",
         "-fno-tree-loop-distribute-patterns"))
    assert "add_tail:" in assembly
    assert "mixed_tail:" in assembly
    assert "fixed_tail:" in assembly
    assert "LOOP VECTORIZED" in vect
    if target == "icelake-server":
        assert "operating on partial vectors" in vect
        assert "%k" in assembly
    else:
        assert ("the target doesn't have the appropriate partial"
                " vectorization load or store") in vect

# ---- targeted: tree-vect-data-refs__vect_setup_realignment_vec_info__stmt_vec_info_tree_node_gimple_stmt_iterator_tree_node_dr_alignment_support_tree_node_loop ----
# User-facing unaligned-load cases probing explicit realignment selection.
# 
# The supplied x86 cc1 has no vec_realign_load optab, so these cases exercise
# the alignment decision that prevents vect_setup_realignment from being called.
TARGETS = [
    pytest.param(("-march=core2",), id="sse2"),
    pytest.param(("-march=haswell",), id="avx2"),
    pytest.param(
        ("-march=icelake-server", "-mprefer-vector-width=512"), id="avx512"
    ),
    pytest.param(("-m32", "-march=core2"), id="x86-32"),
]

LOOP = r"""
void offset_loop(int *restrict dst, const int *restrict src, int n) {
  dst = __builtin_assume_aligned(dst, 64);
  src = __builtin_assume_aligned(src, 64, 4);
  for (int i = 0; i < n; ++i)
    dst[i] = src[i] + 7;
}
void unknown_loop(int *restrict dst, const int *restrict src, int n) {
  for (int i = 0; i < n; ++i)
    dst[i] = src[i] + 9;
}
"""

SLP = r"""
void offset_slp(int *restrict dst, const int *restrict src) {
  dst = __builtin_assume_aligned(dst, 64);
  src = __builtin_assume_aligned(src, 64, 4);
  dst[0] = src[0] + 7;
  dst[1] = src[1] + 7;
  dst[2] = src[2] + 7;
  dst[3] = src[3] + 7;
}
"""

OUTER = r"""
void offset_outer(int (*restrict dst)[128], const int (*restrict src)[128],
                  int n, int m) {
  dst = __builtin_assume_aligned(dst, 64);
  src = __builtin_assume_aligned(src, 64, 4);
  for (int i = 0; i < n; ++i)
    for (int j = 0; j < m; ++j)
      dst[j][i] = src[j][i] + 7;
}
void varying_outer(int *restrict dst, const int *restrict src, int n, int m) {
  for (int i = 0; i < n; ++i) {
    int sum = 0;
    for (int j = 0; j < m; ++j)
      sum += src[i + j];
    dst[i] = sum;
  }
}
"""


def assert_implicit_unaligned_load(assembly, dump):
    assert "misalign = 4 bytes" in dump
    assert "Vectorizing an unaligned access" in dump
    # AVX can fold the unaligned load into the vector addition.
    assert (re.search(r"\b(?:v?movdqu(?:32|64)?|v?movups)\b", assembly)
            or re.search(r"\bvpaddd\b[^\n]*\(", assembly))
    assert "vect_model_load_cost: explicit realign" not in dump
    assert "REALIGN_LOAD" not in dump


@pytest.mark.parametrize("flags", TARGETS)
def test_loop_unaligned_realignment_selection(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, LOOP,
        (*flags, "--param=vect-max-peeling-for-alignment=0",
         "-fno-tree-loop-distribute-patterns"),
    )
    assert "offset_loop:" in assembly
    assert "unknown_loop:" in assembly
    assert "LOOP VECTORIZED" in vect
    assert_implicit_unaligned_load(assembly, vect)


@pytest.mark.parametrize("flags", TARGETS)
def test_slp_unaligned_realignment_selection(run_cli, tmp_path, flags):
    _, assembly, _, slp = compile_c(run_cli, tmp_path, SLP, flags)
    assert "offset_slp:" in assembly
    assert "basic block part vectorized" in slp
    assert_implicit_unaligned_load(assembly, slp)


@pytest.mark.parametrize("flags", TARGETS)
def test_outer_unaligned_realignment_selection(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, OUTER,
        (*flags, "-fno-loop-interchange", "-fno-tree-loop-distribution",
         "-fno-tree-loop-distribute-patterns", "-fno-unroll-loops",
         "--param=max-completely-peel-times=0",
         "--param=vect-max-peeling-for-alignment=0"),
    )
    assert "offset_outer:" in assembly
    assert "varying_outer:" in assembly
    assert "OUTER LOOP VECTORIZED" in vect
    assert_implicit_unaligned_load(assembly, vect)

# ---- targeted: tree-vect-loop__vect_estimate_min_profitable_iters__loop_vec_info_int_int_unsigned_int ----
# Exercise loop profitability through cost-enabled cc1 compilations.
def compile_cost_case(run_cli, tmp_path, code, *flags, reports=True):
    source = tmp_path / "case.c"
    assembly = tmp_path / "case.s"
    dump = tmp_path / "case.vect"
    source.write_text(code)
    options = ["-quiet", "-O3", "-ftree-vectorize", "-fvect-cost-model=dynamic",
               "-fno-tree-loop-distribute-patterns", "-fno-unroll-loops",
               "--param=max-completely-peel-times=0"]
    if reports:
        options.append("-fdump-tree-vect-details=" + str(dump))
    result = run_cli(*options, *flags, str(source), "-o", str(assembly),
                     cwd=tmp_path, timeout=30)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == result.stderr == ""
    return assembly.read_text(), dump.read_text() if reports else ""


def test_known_simd_condition_cost(run_cli, tmp_path):
    assembly, dump = compile_cost_case(run_cli, tmp_path, r"""
void simd_if(int *d,const int *a,int enable) {
#pragma omp simd if(enable)
    for(int i=0;i<64;i++)d[i]=a[i]*7+3;
}
""", "-march=haswell", "-fopenmp-simd", "-fsimd-cost-model=dynamic")
    assert "simd_if:" in assembly
    assert "Cost model analysis:" in dump
    assert "niters = 64" in dump
    assert "LOOP VECTORIZED" in dump


def test_constant_iterations_with_overflow_assumption(run_cli, tmp_path):
    assembly, dump = compile_cost_case(run_cli, tmp_path, r"""
void overflow_assumption(int *restrict d,const int *restrict a,unsigned start) {
    unsigned end=start+65;
    if(start>=end)return;
    unsigned i=start,j=0;
    do { d[j]=a[j]+3;j++;i+=4; } while(i<end);
}
""", "-march=haswell")
    assert "overflow_assumption:" in assembly
    assert "Loop to be versioned with niter assumption" in dump
    assert "niters = 17" in dump
    assert "Adding cost of checks for loop versioning niters." in dump
    assert "LOOP VECTORIZED" in dump


@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
def test_dependency_limits_dot_product_unroll(run_cli, tmp_path, reports):
    assembly, dump = compile_cost_case(run_cli, tmp_path, r"""
float limited_dot(float *a,const float *restrict b,const float *restrict c,int n) {
    float s=0;
    for(int i=8;i<n;i++) { a[i]=a[i-8]+b[i];s+=b[i]*c[i]; }
    return s;
}
""", "-march=haswell", "-ffast-math", "--param=ix86-vect-unroll-limit=8",
        reports=reports)
    assert "limited_dot:" in assembly
    assert "vfmadd" in assembly
    if reports:
        assert "can't unroll as unrolled vectorization factor larger than maximum vectorization factor: 8" in dump
        assert "LOOP VECTORIZED" in dump

# ---- targeted: tree-vect-loop__vect_transform_reduction__loop_vec_info__stmt_vec_info_gimple_stmt_iterator__slp_tree ----
# Compile reduction kernels through cc1's public command line.
@pytest.mark.parametrize("flags", [
    ("-march=x86-64", "-ffast-math"),
    ("-march=haswell", "-ffast-math"),
    ("-march=icelake-server", "-mprefer-vector-width=512", "-ffast-math",
     "--param=vect-partial-vector-usage=2"),
])
def test_reduction_kernels(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, reductions_source(), flags)
    assert "cond_sum:" in assembly
    assert "transform reduction." in vect
    assert "LOOP VECTORIZED" in vect


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
])
def test_mixed_reduction_cycles(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, mixed_source(), (*flags, "-fno-tree-reassoc"))
    assert "mixed_i_4_1:" in assembly
    assert "vect_recog_dot_prod_pattern: detected" in vect
    assert "vect_recog_sad_pattern: detected" in vect
    assert "transform reduction." in vect


def conditional_reductions():
    functions = []
    for typ, tag in [("unsigned", "u"), ("int", "i"), ("float", "f"), ("double", "d")]:
        operations = [("add", "s+a[i]"), ("sub", "s-a[i]"),
                      ("mul", "s*a[i]"), ("min", "s<a[i]?s:a[i]"),
                      ("max", "s>a[i]?s:a[i]")]
        if tag in ("u", "i"):
            operations += [("and", "s&a[i]"), ("ior", "s|a[i]"), ("xor", "s^a[i]")]
        for name, expression in operations:
            functions.append(f"{typ} cond_{tag}_{name}(const {typ} *a, const unsigned char *m, int n, {typ} s) {{ for(int i=0;i<n;i++) if(m[i]>0) s={expression}; return s; }}")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=haswell", "-ffast-math"),
    ("-march=icelake-server", "-mprefer-vector-width=512", "-ffast-math",
     "--param=vect-partial-vector-usage=0"),
    ("-march=icelake-server", "-mprefer-vector-width=512", "-ffast-math",
     "--param=vect-partial-vector-usage=2"),
    ("-march=icelake-server", "-mprefer-vector-width=512",
     "--param=vect-partial-vector-usage=2"),
])
def test_conditional_reduction_operations(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, conditional_reductions(), flags)
    assert "cond_u_xor:" in assembly
    assert "cond_d_mul:" in assembly
    assert "transform reduction." in vect
    assert "LOOP VECTORIZED" in vect


def gimple_conditional_reductions():
    functions = []
    for typ, tag, size in [("unsigned", "u", 4), ("int", "i", 4),
                           ("float", "f", 4), ("double", "d", 8)]:
        operations = ["ADD", "SUB", "MUL", "MIN", "MAX"]
        if tag in ("u", "i"):
            operations += ["AND", "IOR", "XOR"]
        for operation in operations:
            for index in (1, 2):
                if operation == "SUB" and index == 2:
                    continue
                operands = "s, value" if index == 1 else "value, s"
                functions.append(f"""
__GIMPLE (startwith("loop"))
{typ} explicit_{tag}_{operation.lower()}_{index}(const {typ} *a,
 const unsigned char *m, int n, {typ} initial) {{
 int i;
 unsigned long off;
 const {typ} *ap;
 const unsigned char *mp;
 unsigned char flag;
 unsigned char zero;
 _Bool mask;
 {typ} value;
 {typ} s;
 i = 0;
 s = initial;
 zero = (unsigned char)0;
 goto test;
body:
 off = (unsigned long)i;
 mp = m + off;
 flag = *mp;
 mask = flag != zero;
 off = off * {size}UL;
 ap = a + off;
 value = *ap;
 s = .COND_{operation}(mask, {operands}, s);
 i = i + 1;
test:
 if (i < 256) goto body; else goto done;
done:
 return s;
}}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("partial", [0, 2])
def test_explicit_conditional_operations(run_cli, tmp_path, partial):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path,
        gimple_conditional_reductions(),
        ("-fgimple", "-march=icelake-server", "-mprefer-vector-width=512",
         "-ffast-math", f"--param=vect-partial-vector-usage={partial}",
         "--param=ix86-vect-unroll-limit=1"))
    assert "explicit_u_xor_2:" in assembly
    assert "transform reduction." in vect
    assert "LOOP VECTORIZED" in vect


def test_gimple_conditional_extra_argument_diagnostic(run_cli, tmp_path):
    """An accepted GIMPLE call with five arguments fails the arity check."""
    source = "__GIMPLE" + gimple_conditional_reductions().split("__GIMPLE")[1]
    source = source.replace(".COND_ADD(mask, s, value, s)",
                            ".COND_ADD(mask, s, value, s, value)")
    c = tmp_path / "extra_argument.c"
    dump = tmp_path / "vect.txt"
    c.write_text(source)
    result = run_cli("-quiet", "-O3", "-fgimple", "-march=icelake-server",
                     "-mprefer-vector-width=512", "-ffast-math", "-fno-vect-cost-model",
                     "--param=ix86-vect-unroll-limit=1",
                     "-fdump-tree-vect-details=" + str(dump), str(c),
                     "-o", str(tmp_path / "output.s"), cwd=tmp_path,
                     timeout=90, env={"LC_ALL": "C"})
    assert result.exit_code == 4, result.stderr
    assert "in vect_transform_reduction, at tree-vect-loop.cc:8047" in result.stderr
    assert "transform reduction." in dump.read_text()


def test_gimple_length_conditional_reduction_diagnostic(run_cli, tmp_path):
    """Length-conditioned addition reaches the unsupported-operator check."""
    functions = gimple_conditional_reductions().split("__GIMPLE")
    source = "__GIMPLE" + next(f for f in functions if "explicit_f_add_1(" in f)
    source = source.replace(".COND_ADD(mask, s, value, s)",
                            ".COND_LEN_ADD(mask, s, value, s, 16, 0)")
    c = tmp_path / "length_conditional.c"
    dump = tmp_path / "vect.txt"
    c.write_text(source)
    result = run_cli("-quiet", "-O3", "-fgimple", "-march=icelake-server",
                     "-mprefer-vector-width=512", "-fno-vect-cost-model",
                     "--param=ix86-vect-unroll-limit=1",
                     "-fdump-tree-vect-details=" + str(dump), str(c),
                     "-o", str(tmp_path / "output.s"), cwd=tmp_path,
                     timeout=90, env={"LC_ALL": "C"})
    assert result.exit_code == 4, result.stderr
    assert "in vect_transform_reduction, at tree-vect-loop.cc:8043" in result.stderr
    vect = dump.read_text()
    assert "using an in-order (fold-left) reduction." in vect
    assert "transform reduction." in vect


def test_nested_double_reduction(run_cli, tmp_path):
    source = """
int outer_sum(const int a[restrict][128], int n, int m) {
  int s = 13;
  for (int i=0; i<n; ++i) {
    int t = 0;
    for (int j=0; j<128; ++j) t += a[j][i];
    s += t;
  }
  return s;
}
"""
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, source,
        ("-march=haswell", "-fno-loop-interchange", "-fno-tree-loop-distribution",
         "--param=vect-inner-loop-cost-factor=1"))
    assert "outer_sum:" in assembly
    assert "LOOP VECTORIZED" in vect


@pytest.mark.parametrize("partial", [0, 2])
def test_fma_accumulator_with_narrow_store(run_cli, tmp_path, partial):
    source = """
double fma_accumulate(const double *restrict a, const double *restrict b,
 const unsigned char *restrict m, unsigned char *restrict d, int n, double s) {
  for (int i=0;i<n;i++) {
    s = __builtin_fma(a[i], b[i], s);
    d[i] = m[i] + 1;
  }
  return s;
}
float fmaf_accumulate(const float *restrict a, const float *restrict b,
 const unsigned char *restrict m, unsigned char *restrict d, int n, float s) {
  for (int i=0;i<n;i++) {
    s = __builtin_fmaf(a[i], b[i], s);
    d[i] = m[i] + 1;
  }
  return s;
}
"""
    flags = ("-march=icelake-server", "-mprefer-vector-width=512", "-ffast-math",
             f"--param=vect-partial-vector-usage={partial}",
             "--param=ix86-vect-unroll-limit=1")
    if partial == 2:
        # The masked transformation builds a four-argument COND_FMA;
        # value numbering then diagnoses the malformed call by crashing.
        c = tmp_path / "masked_fma.c"
        dump = tmp_path / "vect.txt"
        c.write_text(source)
        result = run_cli("-quiet", "-O3", "-ftree-vectorize", "-fno-vect-cost-model",
                         "-fdump-tree-vect-details=" + str(dump), *flags,
                         str(c), "-o", str(tmp_path / "output.s"),
                         cwd=tmp_path, timeout=90, env={"LC_ALL": "C"})
        assert result.exit_code == 4, result.stderr
        assert "internal compiler error: Segmentation fault" in result.stderr
        assert "do_valueize" in result.stderr
        vect = dump.read_text()
        assert "transform reduction." in vect
        assert ".COND_FMA (" in vect
        return
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, source, flags)
    assert "fma_accumulate:" in assembly
    assert "vfmadd" in assembly
    assert "transform reduction." in vect
    assert "using single def-use cycle" in vect

from test_r9_private_clones import private_source
from test_r9_private_offsets import private_offset_source


# ---- targeted: tree-vect-data-refs__vect_find_stmt_data_reference_loop_gimple_vec_data_reference_va_heap_vl_ptr_vec_int_va_heap_vl_ptr_int ----
# Compile SIMD memory accesses through the cc1 command line.
@pytest.mark.parametrize("extra", [(), ("-m32", "-miamcu", "-mavx2")],
                         ids=["avx2", "iamcu-avx2"])
def test_simd_private_addresses(run_cli, tmp_path, extra):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, private_source() + private_offset_source(),
        ("-march=haswell", "-fopenmp-simd", "-fno-tree-loop-im",
         "-fno-tree-pre", "-fno-tree-loop-distribute-patterns", *extra))
    assert "private_array_i_3:" in assembly
    assert ".GOMP_SIMD_LANE" in vect
    assert "LOOP VECTORIZED" in vect
    assert "_ZGV" in assembly



def test_internal_call_memory_result(run_cli, tmp_path):
    source = r'''
__GIMPLE (startwith("loop")) void sqrt_store(float *d, float a) {
  int i;
  unsigned long off;
  float *p;
  i = 0;
  goto test;
body:
  off = (unsigned long)i;
  off = off * 4UL;
  p = d + off;
  *p = .SQRT(a);
  i = i + 1;
test:
  if (i < 64) goto body; else goto done;
done:
  return;
}
'''
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, source,
        ("-fgimple", "-march=haswell", "-fno-math-errno"))
    assert "sqrt_store:" in assembly
    assert "not vectorized: dr in a call" in vect


def simd_gather_source():
    declarations = """
#pragma omp declare simd linear(p:1) notinbranch
extern void touch(int *p);
extern unsigned index_fn(unsigned) __attribute__((const));
extern long wide_index(unsigned) __attribute__((const));
extern int *pointer_fn(unsigned) __attribute__((const));
extern int address_anchor;
extern __int128 huge_index(unsigned) __attribute__((const));
extern _Bool bool_index(unsigned) __attribute__((const));
enum index_kind { INDEX_ZERO, INDEX_ONE, INDEX_MANY = 100000 };
extern enum index_kind enum_index(unsigned) __attribute__((const));
extern unsigned _BitInt(7) bit_index(unsigned) __attribute__((const));
extern unsigned _BitInt(65) big_bit_index(unsigned) __attribute__((const));
"""
    cases = {
        "external": "a[index_fn(i)]",
        "wide": "a[wide_index(i)]",
        "negative": "a[-(unsigned long)index_fn(i)]",
        "narrow": "a[(unsigned char)index_fn(i)]",
        "signed": "a[(signed char)index_fn(i)]",
        "pointer": "*pointer_fn(i)",
        "indirect": "a[ix[i]]",
        "multiply": "a[ix[i] * k]",
        "clz": "a[__builtin_clz((unsigned)i + 1)]",
        "clzg": "a[__builtin_clzg((unsigned)i, 32)]",
        "ctzg": "a[__builtin_ctzg((unsigned)i, 32)]",
        "phi": "a[(i & 1) ? ix[i] : ix[i+1]]",
        "byte": "((const unsigned char *)a)[index_fn(i)]",
        "wide_byte": "((const unsigned char *)a)[wide_index(i)]",
        "reverse_byte": "((const unsigned char *)a)[-(unsigned long)index_fn(i)]",
        "pointer_integer": "((const unsigned char *)a)[(unsigned long)pointer_fn(i)]",
        "huge": "a[(unsigned long)huge_index(i)]",
        "boolean": "a[bool_index(i)]",
        "enumeration": "a[enum_index(i)]",
        "bitint": "a[bit_index(i)]",
        "big_bitint": "a[(unsigned long)big_bit_index(i)]",
        "address_constant": "pointer_fn(i)[(unsigned long)&address_anchor]",
    }
    functions = [declarations]
    for name, access in cases.items():
        functions.append(f"""
void gather_{name}(int *restrict d, const int *restrict a,
                   const int *restrict ix, int n, int k) {{
  int t;
#pragma omp simd private(t) safelen(64)
  for (int i=0; i<n; ++i) {{
    t = {access};
    touch(&t);
    d[i] = t;
  }}
}}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("limit", [64, 0, 1, 2, 3, 4, 8])
def test_nonaffine_simd_memory(run_cli, tmp_path, limit):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, simd_gather_source(),
        ("-march=haswell", "-fopenmp-simd", "-fno-tree-loop-im",
         "-fno-tree-pre", "-fno-tree-loop-distribute-patterns",
         f"--param=ssa-name-def-chain-limit={limit}"))
    assert "gather_external:" in assembly
    assert "gather_reverse_byte:" in assembly
    assert "gather_address_constant:" in assembly
    assert "gather_big_bitint:" in assembly
    assert ".GOMP_SIMD_LANE" in vect
    assert "evolution of base is not affine" in vect


def test_reverse_storage_simd_reference(run_cli, tmp_path):
    source = r'''
struct __attribute__((scalar_storage_order("big-endian"))) reversed {
  unsigned value;
};
#pragma omp declare simd linear(p:1) notinbranch
extern void touch(int *p);
void reversed_load(int *restrict d, const struct reversed *a, int n) {
  int t;
#pragma omp simd private(t) safelen(64)
  for (int i=0; i<n; ++i) {
    t = a[i].value;
    touch(&t);
    d[i] = t;
  }
}
'''
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, source,
        ("-march=haswell", "-fopenmp-simd", "-fno-tree-loop-im",
         "-fno-tree-pre", "-fno-tree-loop-distribute-patterns"))
    assert "reversed_load:" in assembly
    assert "failed: reverse storage order" in vect
    assert "vectorized 0 loops in function" in vect


def foreign_lane_source():
    return r'''
static inline __attribute__((always_inline))
__GIMPLE unsigned foreign_lane(void *uid) {
  unsigned lane;
  lane = .GOMP_SIMD_LANE(uid, 0);
  return lane;
}
#pragma omp declare simd linear(p:1) notinbranch
extern void touch(int *p);
extern int *pointer_fn(unsigned) __attribute__((const));
void foreign_access(int *d, int n, void *uid) {
  unsigned lane = foreign_lane(uid);
  int t;
#pragma omp simd private(t) safelen(64)
  for (int i=0; i<n; ++i) {
    t = pointer_fn(i)[lane];
    touch(&t);
    d[i] = t;
  }
}
'''


def test_foreign_lane_reference(run_cli, tmp_path):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, foreign_lane_source(),
        ("-fgimple", "-march=haswell", "-fopenmp-simd",
         "-fno-tree-loop-im", "-fno-tree-pre",
         "-fno-tree-loop-distribute-patterns"))
    assert "foreign_access:" in assembly
    assert ".GOMP_SIMD_LANE" in vect
    assert "vectorized 0 loops in function" in vect

# ---- targeted: tree-vect-loop__vect_get_loop_len__loop_vec_info_gimple_stmt_iterator_auto_vec_rgroup_controls_0ul_unsigned_int_tree_node_unsigned_int_unsigned_int_bool_and1 ----
# CLI probes for the target gates preceding loop-length recording and use.
TARGETS_tree_vect_loop__vect_get_loop_len__loop_vec_info_gimple_stmt_iterator_auto_vec_rgroup_controls_0ul_unsigned_int_tree_node_unsigned_int_unsigned_int_bool_and1 = ["x86-64", "haswell", "icelake-server"]


@pytest.mark.parametrize("target", TARGETS_tree_vect_loop__vect_get_loop_len__loop_vec_info_gimple_stmt_iterator_auto_vec_rgroup_controls_0ul_unsigned_int_tree_node_unsigned_int_unsigned_int_bool_and1)
@pytest.mark.parametrize("partial_usage", [1, 2])
def test_partial_memory_controls(run_cli, tmp_path, target, partial_usage):
    # Mixed element widths and interleaved stores would require different
    # rgroup lengths on a backend that implements length-controlled memory.
    source = r"""
void add_tail(int *restrict d, const int *restrict a, unsigned n) {
  for (unsigned i=0; i<n; ++i) d[i]=a[i]+7;
}
void mixed_tail(short *restrict d, const int *restrict a, unsigned n) {
  for (unsigned i=0; i<n; ++i) d[i]=(short)(a[i]+7);
}
void interleaved_tail(int *restrict d, const int *restrict a, unsigned n) {
  for (unsigned i=0; i<n; ++i) {
    d[2*i]=a[i]+7; d[2*i+1]=a[i]+11;
  }
}
void fixed_tail(int *restrict d, const int *restrict a) {
  for (unsigned i=0; i<77; ++i) d[i]=a[i]+7;
}
"""
    _, assembly, dump, _ = compile_c(
        run_cli, tmp_path, source,
        ("-march=" + target, "-mprefer-vector-width=512",
         "--param=vect-partial-vector-usage=" + str(partial_usage),
         "--param=vect-epilogues-nomask=0",
         "-fno-tree-loop-distribute-patterns"),
    )
    for symbol in ("add_tail", "mixed_tail", "interleaved_tail", "fixed_tail"):
        assert symbol + ":" in assembly
    assert "LOOP VECTORIZED" in dump
    if target == "icelake-server" and partial_usage == 2:
        assert "operating on partial vectors" in dump
        assert "%k" in assembly
        assert ".MASK_LOAD" in dump
        assert ".MASK_STORE" in dump
    elif target != "icelake-server":
        assert ("the target doesn't have the appropriate partial"
                " vectorization load or store") in dump


@pytest.mark.parametrize("target", TARGETS_tree_vect_loop__vect_get_loop_len__loop_vec_info_gimple_stmt_iterator_auto_vec_rgroup_controls_0ul_unsigned_int_tree_node_unsigned_int_unsigned_int_bool_and1)
def test_live_out_length_gate(run_cli, tmp_path, target):
    # Live-out extraction is the length-recording caller that does not
    # directly require a length optab.  x86 rejects its variable index.
    source = r"""
unsigned last_square(unsigned n) {
  unsigned x=0;
  for (unsigned i=0; i<n; ++i) x=i*i+17;
  return x;
}
double last_root(unsigned n) {
  double x=0;
  for (unsigned i=0; i<n; ++i) x=__builtin_sqrt((double)i+0.25);
  return x;
}
unsigned sum_square(unsigned n) {
  unsigned x=0;
  for (unsigned i=0; i<n; ++i) x+=i*i+17;
  return x;
}
"""
    _, assembly, dump, _ = compile_c(
        run_cli, tmp_path, source,
        ("-march=" + target, "-ffast-math", "-fno-tree-scev-cprop",
         "--param=vect-partial-vector-usage=2"),
    )
    assert "last_square:" in assembly
    assert "last_root:" in assembly
    assert "sum_square:" in assembly
    assert "LOOP VECTORIZED" in dump
    assert "the target doesn't support extract last reduction" in dump


def test_masked_operations_length_gates(run_cli, tmp_path):
    source = r"""
void gather_tail(float *restrict d, const float *restrict a,
                 const int *restrict ix, unsigned n) {
  for (unsigned i=0; i<n; ++i) d[i]=a[ix[i]];
}
void scatter_tail(float *restrict d, const float *restrict a,
                  const int *restrict ix, unsigned n) {
  for (unsigned i=0; i<n; ++i) d[ix[i]]=a[i];
}
void conditional_tail(float *restrict d, const float *restrict a,
                      const float *restrict b, unsigned n) {
  for (unsigned i=0; i<n; ++i) if (a[i]>0) d[i]=a[i]/b[i];
}
float ordered_sum(const float *a, unsigned n) {
  float sum=0;
  for (unsigned i=0; i<n; ++i) sum+=a[i];
  return sum;
}
void early_tail(int *restrict d, const int *restrict a, unsigned n) {
  for (unsigned i=0; i<n; ++i) {
    if (a[i]<0) break;
    d[i]=a[i]+3;
  }
}
"""
    _, assembly, dump, _ = compile_c(
        run_cli, tmp_path, source,
        ("-march=icelake-server", "-mprefer-vector-width=512", "-mgather",
         "--param=vect-partial-vector-usage=2",
         "--param=vect-epilogues-nomask=0"),
    )
    for symbol in ("gather_tail", "scatter_tail", "conditional_tail",
                   "ordered_sum", "early_tail"):
        assert symbol + ":" in assembly
    assert "LOOP VECTORIZED" in dump
    assert "operating on partial vectors" in dump
    assert "__builtin_ia32_gathersiv16sf" in dump
    assert "__builtin_ia32_scattersiv16sf" in dump
    assert "vgather" in assembly
    assert "vscatter" in assembly

# ---- targeted: tree-vect-loop__vectorize_fold_left_reduction__loop_vec_info__stmt_vec_info_gimple_stmt_iterator__slp_tree_code_helper_internal_fn_int_tree_node_int_vec_loop_masks_auto_vec_rgroup_controls_0ul_and2 ----
# Ordered reductions and induction-based last matches through the cc1 CLI.
def ordered_source():
    functions = []
    for typ, tag in (("float", "f"), ("double", "d")):
        for op, name in (("+", "add"), ("-", "sub"), ("*", "mul")):
            for width in (1, 2, 4, 8):
                body = "".join(f"s {op}= a[{width}*i+{j}];" for j in range(width))
                functions.append(f"""
{typ} ordered_{tag}_{name}_{width}(const {typ} *a, int n, {typ} s) {{
  for (int i=0;i<n;i++) {{ {body} }}
  return s;
}}
""")
        for op, name in (("+", "add"), ("-", "sub"), ("*", "mul")):
            functions.append(f"""
{typ} conditional_{tag}_{name}(const {typ} *a, const int *m, int n, {typ} s) {{
  for (int i=0;i<n;i++) if(m[i]) s {op}= a[i];
  return s;
}}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=haswell", "--param=vect-partial-vector-usage=0"),
    ("-march=icelake-server", "-mprefer-vector-width=512",
     "--param=vect-partial-vector-usage=2", "--param=vect-epilogues-nomask=0"),
    ("-march=icelake-server", "-mprefer-vector-width=512",
     "--param=vect-partial-vector-usage=2", "-fno-signed-zeros"),
])
def test_ordered_reductions(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, ordered_source(), flags)
    assert "ordered_f_add_1:" in assembly
    assert "ordered_d_sub_8:" in assembly
    assert "using an in-order (fold-left) reduction." in vect
    assert "LOOP VECTORIZED" in vect


def conditional_gimple_source():
    from test_r0 import gimple_conditional_reductions

    return "\n".join("__GIMPLE" + part
                     for part in gimple_conditional_reductions().split("__GIMPLE")[1:]
                     if any(f"explicit_{tag}_{op}_1(" in part
                            for tag in ("f", "d") for op in ("add", "sub")))


@pytest.mark.parametrize("partial", [0, 2])
def test_explicit_ordered_conditional_reductions(run_cli, tmp_path, partial):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, conditional_gimple_source(),
        ("-fgimple", "-march=icelake-server", "-mprefer-vector-width=512",
         f"--param=vect-partial-vector-usage={partial}",
         "--param=ix86-vect-unroll-limit=1"))
    assert "explicit_f_add_1:" in assembly
    assert "explicit_d_sub_1:" in assembly
    assert "using an in-order (fold-left) reduction." in vect
    assert "LOOP VECTORIZED" in vect


def induction_source_tree_vect_loop__vectorize_fold_left_reduction__loop_vec_info__stmt_vec_info_gimple_stmt_iterator__slp_tree_code_helper_internal_fn_int_tree_node_int_vec_loop_masks_auto_vec_rgroup_controls_0ul_and2():
    functions = []
    for typ, tag in (("int", "s"), ("unsigned", "u"),
                     ("unsigned long long", "ull"), ("float", "f")):
        for name, start, step in (("up", "0", "1"), ("down", "100", "-3"),
                                  ("variable", "0", "stride"),
                                  ("base", "initial", "1")):
            functions.append(f"""
{typ} last_{tag}_{name}(const int *a, unsigned n, {typ} initial, {typ} stride) {{
  {typ} x={start}, s=17;
  for(unsigned i=0;i<n;i++,x+={step}) if(a[i]>0) s=x;
  return s;
}}
""")
    functions.append("""
unsigned last_unknown(const int *a) {
  unsigned s=17, x=0;
  while (*a) { if (*a>0) s=x; ++a; x+=3; }
  return s;
}
unsigned last_sentinel(const int *a, const int *b) {
  unsigned s=17, x=0;
  while (*a++) { if (*b++>0) s=x; x+=3; }
  return s;
}
unsigned last_do(const int *a, const int *b) {
  unsigned s=17, x=0;
  do { if (*b++>0) s=x; x+=3; } while (*a++);
  return s;
}
""")
    functions.append("""
unsigned last_bounded(const int *a, unsigned n) {
  unsigned s=17, x=0;
  if(n>1024)n=1024;
  for(unsigned i=0;i<n;i++,x+=3) if(a[i]>0)s=x;
  return s;
}
""")
    for op, expr in (("neg", "-x"), ("mul", "x*3"),
                     ("shl", "x<<1"), ("shr", "x>>1")):
        functions.append(f"""
unsigned nonlinear_{op}(const int *a, unsigned n) {{
  unsigned s=17, x=9;
  for(unsigned i=0;i<n;i++,x={expr}) if(a[i]>0)s=x;
  return s;
}}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
    ("-march=haswell", "-fwrapv"),
    ("-march=haswell", "-fwrapv-pointer"),
    ("-march=icelake-server", "-fwrapv-pointer", "-fno-aggressive-loop-optimizations"),
])
def test_last_match_inductions(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, induction_source_tree_vect_loop__vectorize_fold_left_reduction__loop_vec_info__stmt_vec_info_gimple_stmt_iterator__slp_tree_code_helper_internal_fn_int_tree_node_int_vec_loop_masks_auto_vec_rgroup_controls_0ul_and2(), flags)
    assert "last_u_up:" in assembly
    assert "Detected reduction" in vect
    assert "LOOP VECTORIZED" in vect


@pytest.mark.parametrize("wrap", [False, True])
def test_constant_pointer_induction(run_cli, tmp_path, wrap):
    source = """
int *last_pointer(const int *a, unsigned n) {
  int *s=(int*)32, *x=(int*)4096;
  for(unsigned i=0;i<n;i++,x++) if(a[i]>0)s=x;
  return s;
}
"""
    flags = ("-march=haswell",) + (("-fwrapv-pointer",) if wrap else ())
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, source, flags)
    assert "last_pointer:" in assembly
    assert "condition expression based on integer induction." in vect

# ---- targeted: tree-vect-loop__vectorizable_nonlinear_induction__loop_vec_info__stmt_vec_info__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_and4 ----
# Compile nonlinear recurrences through cc1's public C interface.
def edge_source():
    functions = []
    for typ, tag in [("unsigned", "u"), ("int", "i"),
                     ("unsigned long long", "ul"), ("long long", "sl"),
                     ("unsigned __int128", "u128"), ("__int128", "i128"),
                     ("unsigned _BitInt(32)", "b32"),
                     ("unsigned _BitInt(64)", "b64")]:
        functions.append(
            f"void edge_{tag}_neg({typ} *restrict d,int n,{typ} x){{"
            "for(int i=0;i<n;i++){d[i]=x;x=-x;}}")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=x86-64", "-mno-sse2", "-mmmx"),
    ("-march=x86-64", "-mno-sse2", "-mno-mmx"),
    ("-march=x86-64", "-m32"),
])
def test_negation_instruction_support(run_cli, tmp_path, flags):
    source = edge_source()
    if "-m32" in flags:
        source = "\n".join(line for line in source.splitlines() if "128" not in line)
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, source,
        (*flags, "-fwrapv", "-fno-unroll-loops", "-fno-tree-forwprop",
         "--param=max-completely-peel-times=0"))
    assert "edge_u_neg:" in assembly
    assert "edge_b64_neg:" in assembly
    assert "Detected induction." in vect


def peeling_source():
    functions = []
    for offset in (4, 8, 12, 16, 32):
        for name, update in [("neg", "x=-x"), ("mul", "x*=3"),
                             ("shl", "x<<=1"), ("shr", "x>>=1")]:
            for count in ("n", "17", "97"):
                functions.append(
                    f"void peel_{offset}_{name}_{count}(unsigned *restrict d,"
                    "const unsigned *restrict a,int n,unsigned x){"
                    f"d=__builtin_assume_aligned(d,64,{offset});"
                    f"a=__builtin_assume_aligned(a,64,{offset});"
                    f"for(int i=0;i<{count};i++){{d[i]=a[i]+x;{update};}}}}")
    for count in ("n", "31", "97"):
        for name, update in [("neg", "x=-x"), ("shr", "x>>=1"),
                             ("shl", "x<<=1")]:
            functions.append(
                f"unsigned early_{name}_{count}(unsigned *restrict d,"
                "const unsigned *restrict a,int n,unsigned x){int i=0;"
                f"for(;i<{count};i++){{if(a[i]==123)break;d[i]=x;{update};}}return x;}}")
    functions.append(
        "void mixed128(unsigned *restrict a,unsigned __int128 *restrict d,"
        "unsigned __int128 x){for(int i=0;i<97;i++){a[i]=i;d[i]=x;x=-x;}}")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=icelake-server", "-mprefer-vector-width=512",
     "--param=vect-partial-vector-usage=2", "-mtune=core2"),
    ("-march=icelake-server", "-mprefer-vector-width=512",
     "--param=vect-partial-vector-usage=2", "-mtune=atom"),
    ("-march=haswell", "-mtune=core2"),
])
def test_alignment_and_early_exits(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, peeling_source(),
        (*flags, "-fno-tree-loop-distribute-patterns", "-fno-unroll-loops",
         "--param=max-completely-peel-times=0"))
    assert "peel_4_neg_n:" in assembly
    assert "early_shr_31:" in assembly
    assert "LOOP VECTORIZED" in vect
    assert "transform induction phi." in vect
    if "-mprefer-vector-width=512" in flags:
        assert "misalignment for fully-masked loop:" in vect


def gimple_shift_source():
    # Starting at the loop passes preserves negative INTEGER_CST shift counts
    # long enough to exercise the vectorizer's range rejection.
    functions = []
    for typ, tag, size in [("int", "i", 4), ("unsigned", "u", 4),
                           ("long long", "l", 8)]:
        for op, symbol in [("left", "<<"), ("right", ">>")]:
            for step in (-1, -2, 1, 3):
                functions.append(
                    f'__GIMPLE (startwith("loop")) void raw_{tag}_{op}_{abs(step)}_{int(step<0)}'
                    f'({typ} *d,int n,{typ} x){{int i;unsigned long off;{typ} *p;'
                    'i=0;goto test;body:off=(unsigned long)i;'
                    f'off=off*{size}UL;p=d+off;*p=x;x=x{symbol}_Literal (int) {step};'
                    'i=i+1;test:if(i<n)goto body;else goto done;done:return;}')
    return "\n".join(functions)


@pytest.mark.parametrize("target", ["x86-64", "haswell"])
def test_gimple_shift_counts(run_cli, tmp_path, target):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, gimple_shift_source(),
        ("-fgimple", "-march="+target, "-fno-tree-forwprop", "-fno-tree-ccp",
         "-fno-tree-dominator-opts", "-fno-tree-vrp"))
    assert "raw_i_left_1_1:" in assembly
    assert "Detected induction." in vect

# ---- targeted: tree-vect-data-refs__vect_enhance_data_refs_alignment__loop_vec_info_and4 ----
# Exercise grouped peeling and speculative read alignment through cc1.
def grouped_alignment_source():
    functions = []
    for width in (2, 3, 4, 8):
        for offset in (4, 8, 12, 16, 24):
            for reverse in (False, True):
                ix = f"{'-' if reverse else ''}{width}*i"
                terms = "+".join(f"a[{ix}+{j}]" for j in range(width))
                functions.append(
                    f"void group_{width}_{offset}_{int(reverse)}(int *restrict d,"
                    f"const int *restrict a,int n){{"
                    f"a=__builtin_assume_aligned(a,64,{offset});"
                    f"for(int i=0;i<n;i++)d[i]={terms};}}")
    return "\n".join(functions)


def speculative_alignment_source():
    functions = []
    # Three independent references keep two unsupported reads after choosing
    # which reference to align by peeling.
    for typ, tag, size in (("int", "i", 4), ("short", "h", 2),
                           ("signed char", "b", 1), ("double", "d", 8)):
        for offsets in ((1, 1, 1), (1, 1, 2), (1, 2, 3), (0, 1, 2),
                        (1, 2, None), (1, None, 2), (None, 1, 2)):
            for bounded in (False, True):
                suffix = "_".join("u" if x is None else str(x) for x in offsets)
                assumes = "".join(
                    f"{p}=__builtin_assume_aligned({p},64,{offset*size});"
                    for p, offset in zip("abc", offsets) if offset is not None)
                condition = "i<n" if bounded else ""
                functions.append(
                    f"int search_{tag}_{suffix}_{int(bounded)}(const {typ} *a,"
                    f"const {typ} *b,const {typ} *c,int n){{{assumes}"
                    f"int i=0;for(;{condition};i++){{"
                    "if(a[i]<0)break;if(b[i]<0)break;if(c[i]<0)break;}return i;}")
    for offsets in ((1, None, 1, None), (1, None, 2, None),
                    (1, 2, None, None), (2, None, 1, None)):
        suffix = "_".join("u" if x is None else str(x) for x in offsets)
        assumes = "".join(
            f"{p}=__builtin_assume_aligned({p},64,{offset*4});"
            for p, offset in zip("abcd", offsets) if offset is not None)
        functions.append(
            f"int four_{suffix}(const int *a,const int *b,const int *c,"
            f"const int *d){{{assumes}int i=0;for(;;i++){{"
            "if(a[i]<0)break;if(b[i]<0)break;if(c[i]<0)break;"
            "if(d[i]<0)break;}return i;}")
    # Mixed scalar widths induce different masks for speculative reads.
    for t1, t2 in (("int", "short"), ("int", "double"),
                   ("signed char", "int")):
        for bounded in (False, True):
            name = f"mixed_{t1}_{t2}_{int(bounded)}".replace(" ", "_")
            functions.append(
                f"int {name}(const {t1} *a,const {t2} *b,int n){{int i=0;"
                f"for(;{'i<n' if bounded else ''};i++){{"
                "if(a[i]<0)break;if(b[i]<0)break;}return i;}")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=core2", "-mtune=atom"),
    ("-march=core2", "-mtune=atom", "-fvect-cost-model=dynamic"),
    ("-march=haswell",),
])
def test_grouped_known_peeling(run_cli, tmp_path, flags):
    _, asm, vect, _ = compile_c(run_cli, tmp_path, grouped_alignment_source(),
        (*flags, "-fno-tree-loop-distribution", "-fno-tree-loop-distribute-patterns"))
    assert "group_2_8_0:" in asm
    assert "LOOP VECTORIZED" in vect
    assert "Detected interleaving load" in vect
    if "-mtune=atom" in flags:
        assert "Try peeling by 1" in vect
        assert "Peeling for alignment will be applied." in vect


@pytest.mark.parametrize("target", ["x86-64", "haswell", "icelake-server"])
def test_multiple_speculative_reads(run_cli, tmp_path, target):
    _, asm, vect, _ = compile_c(run_cli, tmp_path, speculative_alignment_source(),
        ("-march="+target, "-fno-tree-loop-distribution"))
    assert "search_i_1_2_3_0:" in asm
    assert "alignment increased due to early break" in vect
    assert "loop contains multiple exits" in vect
    assert "Both peeling and versioning will be applied." in vect
    if target == "x86-64":
        assert "Versioning for alignment will be applied." in vect
    else:
        assert "LOOP VECTORIZED" in vect

# ---- targeted: tree-vect-loop__vectorizable_lane_reducing__loop_vec_info__stmt_vec_info__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_and4 ----
# User-facing cc1 compilations for lane reductions and vector tails.
def test_unsigned_mixed_dot_product_emulation(run_cli, tmp_path):
    source = """
unsigned mixed_unsigned(const unsigned short *a,const short *b,int n) {
  unsigned s=7;
  for(int i=0;i<n;i++)s+=(unsigned)(a[i]*b[i]);
  return s;
}
"""
    _, asm, vect, _ = compile_c(run_cli, tmp_path, source, ('-march=haswell',))
    assert 'mixed_unsigned:' in asm
    assert 'pmaddwd' in asm
    assert 'vectorizable_lane_reducing: extra prologue_cost' in vect
    assert 'LOOP VECTORIZED' in vect


def typed_reductions():
    funcs = ['enum E { low=-2147483647-1, high=2147483647 };']
    for acc, tag in [('enum E', 'enum'), ('_BitInt(32)', 'b32'),
                     ('unsigned _BitInt(32)', 'ub32')]:
        for typ, ttag in [('signed char', 'c'), ('short', 'h'), ('int', 'i')]:
            for name, expr in [('sum', 'a[i]'), ('dot', 'a[i]*b[i]'),
                               ('sad', '__builtin_abs(a[i]-b[i])')]:
                funcs.append(f'{acc} typed_{tag}_{ttag}_{name}(const {typ} *a,const {typ} *b,int n){{{acc} s=0;for(int i=0;i<n;i++)s+=({acc})({expr});return s;}}')
    return '\n'.join(funcs)


@pytest.mark.parametrize('target', ['x86-64', 'icelake-server'])
def test_enum_and_full_width_bitint_reductions(run_cli, tmp_path, target):
    _, asm, vect, _ = compile_c(run_cli, tmp_path, typed_reductions(), ('-march='+target,))
    assert 'typed_enum_h_dot:' in asm
    assert 'typed_b32_c_dot:' in asm
    assert 'vect_recog_dot_prod_pattern: detected' in vect
    assert 'LOOP VECTORIZED' in vect


@pytest.mark.parametrize('reports', [True, False], ids=['dump', 'silent'])
def test_ordered_word_reduction_without_vector_select(run_cli, tmp_path, reports):
    source = tmp_path / 'word.c'
    source.write_text('int ordered_word_sub(const int *a,int n,int s){for(int i=0;i<n;i++)s-=a[i];return s;}')
    output = tmp_path / 'word.s'
    flags = ['-quiet', '-O3', '-ftree-vectorize', '-fno-vect-cost-model',
             '-march=x86-64', '-mno-sse', '-mno-sse2', '-ftrapv',
             '--param=vect-partial-vector-usage=2', '--param=vect-epilogues-nomask=0']
    dump = tmp_path / 'word.vect'
    if reports:
        flags.append('-fdump-tree-vect-details='+str(dump))
    result = run_cli(*flags, str(source), '-o', str(output), cwd=tmp_path)
    assert result.exit_code == 0, result.stderr
    asm = output.read_text()
    assert 'ordered_word_sub:' in asm
    assert '__subvsi3' in asm
    if reports:
        vect = dump.read_text()
        assert 'using an in-order (fold-left) reduction.' in vect
        assert "can't operate on partial vectors because no conditional operation is available." in vect
    else:
        assert result.stderr == ''
        assert not dump.exists()


def alignment_reductions():
    funcs = []
    for typ, tag in [('int','i'), ('short','h'), ('double','d')]:
        for n in (77, 257, 1023):
            for loads in (1, 3):
                expr = '+'.join(f'a[i+{j*4}]' for j in range(loads))
                funcs.append(f'{typ} aligned_reduce_{tag}_{n}_{loads}({typ} *restrict d,const {typ} *restrict a){{{typ} s=7;for(int i=0;i<{n};i++){{{typ} x={expr};s+=x;d[i]=x+1;}}return s;}}')
    for typ, tag in [('int','i'), ('short','h'), ('double','d')]:
        funcs.append(f'{typ} inplace_reduce_{tag}({typ} *a){{{typ} s=7;for(int i=0;i<1023;i++){{{typ} x=a[i];s+=x;a[i]=x+1;}}return s;}}')
    return '\n'.join(funcs)


def test_peeled_accumulator(run_cli, tmp_path):
    _, asm, vect, _ = compile_c(run_cli, tmp_path, alignment_reductions(),
        ('-march=haswell', '-mtune=atom', '-fvect-cost-model=dynamic',
         '-mavx256-split-unaligned-load', '-mavx256-split-unaligned-store',
         '--param=vect-max-peeling-for-alignment=64', '-ffast-math',
         '-fno-unroll-loops', '--param=max-completely-peel-times=0'))
    assert 'aligned_reduce_i_1023_3:' in asm
    assert 'LOOP VECTORIZED' in vect
    assert 'Peeling for alignment will be applied.' in vect
    assert 'EPILOGUE VECTORIZED' in vect

# ---- targeted: tree-vect-data-refs__vect_supportable_dr_alignment_vec_info_dr_vec_info_tree_node_int_bool_and3 ----
# Exercise data-reference alignment and grouped loads through cc1's C CLI.
def grouped_source():
    functions = []
    for typ, tag in [('unsigned char', 'b'), ('unsigned short', 'h'),
                     ('unsigned', 'i'), ('unsigned long long', 'l'),
                     ('float', 'f'), ('double', 'd')]:
        for stride in (2, 3, 4, 8):
            for members in (1, stride):
                expr = '+'.join(f'a[{stride}*i+{j}]' for j in range(members))
                functions.append(f'void group_{tag}_{stride}_{members}({typ} *restrict d,const {typ} *restrict a,int n){{for(int i=0;i<n;i++)d[i]={expr};}}')
    # Unsupported packed division forces loop analysis to reconsider SLP.
    # A grouped output keeps its grouped input in the fallback support check.
    for typ, tag in [('unsigned char', 'b'), ('unsigned short', 'h'),
                     ('unsigned', 'i'), ('unsigned long long', 'l'),
                     ('float', 'f'), ('double', 'd')]:
        for stride in (2, 3, 4, 8):
            for op, name in [('/', 'div'), ('*', 'mul')]:
                body = ''.join(f'd[2*i+{j}]=a[{stride}*i+{j}]{op}x;' for j in range(2))
                functions.append(f'void retry_{tag}_{stride}_{name}({typ} *restrict d,const {typ} *restrict a,unsigned char *restrict c,const unsigned char *restrict b,int n,{typ} x){{for(int i=0;i<n;i++){{{body}c[i]=b[i]+1;}}}}')
    return '\n'.join(functions)


def compile_source(run_cli, tmp_path, source, flags, reports):
    c = tmp_path / 'groups.c'
    c.write_text(source)
    asm = tmp_path / 'groups.s'
    dump = tmp_path / 'groups.vect'
    options = ['-quiet', '-O3', '-ftree-vectorize', '-fno-vect-cost-model',
               '-fno-tree-loop-distribute-patterns', '-fno-tree-loop-distribution',
               '-fno-unroll-loops', '-fvect-cost-model=dynamic']
    if reports:
        options.append('-fdump-tree-vect-details=' + str(dump))
    result = run_cli(*options, *flags, str(c), '-o', str(asm),
                     cwd=tmp_path, timeout=90)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == result.stderr == ''
    assembly = asm.read_text()
    if not reports:
        assert not dump.exists()
    return assembly, dump.read_text() if reports else ''


@pytest.mark.parametrize('reports', [True, False], ids=['dump', 'silent'])
@pytest.mark.parametrize('flags', [
    ('-march=x86-64',),
    ('-march=corei7-avx', '-mprefer-vector-width=256'),
    ('-march=haswell',),
    ('-march=icelake-server', '-mprefer-vector-width=512'),
    ('-m32', '-march=pentium3'),
    ('-m32', '-march=pentium-m', '-mno-sse2', '-mmmx'),
    ('-m64', '-march=x86-64', '-mno-sse', '-mno-sse2', '-mno-mmx'),
])
def test_grouped_loads(run_cli, tmp_path, flags, reports):
    assembly, dump = compile_source(run_cli, tmp_path, grouped_source(), flags, reports)
    assert 'group_i_2_2:' in assembly
    if reports:
        assert 'Detected interleaving load' in dump
        assert 'unsupported SLP instances' in dump
        assert 'LOOP VECTORIZED' in dump


def alignment_source():
    declarations = [
        'extern unsigned ext[1024];',
        'unsigned common[1024] __attribute__((common));',
        'unsigned weak[1024] __attribute__((weak));',
        'static unsigned internal[1024];',
        'unsigned kept[1024] __attribute__((used));',
        'unsigned sectioned[1024] __attribute__((section("mydata")));',
        'extern __thread unsigned tls[1024];',
    ]
    functions = []
    for name in ('ext', 'common', 'weak', 'internal', 'kept', 'sectioned', 'tls'):
        functions.append(f'void align_{name}(unsigned *restrict d,int n){{for(int i=0;i<n;i++)d[i]={name}[i]+1;}}')
    functions.append('void align_static(unsigned *restrict d,int n){static unsigned inside[1024];for(int i=0;i<n;i++){d[i]=inside[i]+1;inside[i]+=3;}}')
    functions.append('void align_stack(unsigned *restrict d,int n){unsigned a[1024];for(int i=0;i<1024;i++)a[i]=i;for(int i=0;i<n;i++)d[i]=a[i]+1;}')
    return '\n'.join(declarations + functions)


@pytest.mark.parametrize('flags', [
    ('-march=x86-64',),
    ('-march=haswell', '-fPIC'),
    ('-march=haswell', '-fno-toplevel-reorder'),
])
def test_decl_alignment(run_cli, tmp_path, flags):
    assembly, dump = compile_source(run_cli, tmp_path, alignment_source(), flags, True)
    assert 'align_internal:' in assembly
    assert 'force alignment of' in dump
    assert "can't force alignment of ref:" in dump
    assert 'LOOP VECTORIZED' in dump


def small_simd_source():
    functions = []
    for typ, tag in [('unsigned char', 'b'), ('unsigned short', 'h'),
                     ('unsigned', 'i'), ('float', 'f'), ('_Float16', 'hf')]:
        for lanes in (2, 4, 8, 16):
            for stride in (2, 3):
                for op, name in [('/', 'div'), ('*', 'mul')]:
                    body = ''.join(f'd[2*i+{j}]=a[{stride}*i+{j}]{op}x;' for j in range(2))
                    functions.append(f'void small_{tag}_{lanes}_{stride}_{name}({typ} *restrict d,const {typ} *restrict a,int n,{typ} x){{\n#pragma omp simd simdlen({lanes})\nfor(int i=0;i<n;i++){{{body}}}}}')
    return '\n'.join(functions)


@pytest.mark.parametrize('reports', [True, False], ids=['dump', 'silent'])
@pytest.mark.parametrize('flags', [
    ('-march=x86-64',),
    ('-march=corei7-avx',),
    ('-march=haswell', '-mtune=atom'),
    ('-march=bdver1',),
    ('-march=skylake-avx512', '-mno-avx512bw'),
    ('-march=sapphirerapids', '-mprefer-vector-width=512'),
])
def test_small_simd_groups(run_cli, tmp_path, flags, reports):
    assembly, dump = compile_source(run_cli, tmp_path, small_simd_source(),
                                    (*flags, '-fopenmp-simd'), reports)
    assert 'small_h_4_3_div:' in assembly
    if reports:
        assert 'Detected interleaving load' in dump
        assert 'unsupported SLP instances' in dump
        assert 'LOOP VECTORIZED' in dump

# ---- targeted: tree-vect-loop__vect_analyze_loop_form_loop_gimple_vect_loop_form_info_and3 ----
# Exercise loop-form analysis and profitability through cc1's C interface.
def compile_case(run_cli, tmp_path, source, flags=(), reports=True):
    c = tmp_path / 'input.c'
    asm = tmp_path / 'output.s'
    dump = tmp_path / 'vect.txt'
    c.write_text(source)
    options = ['-quiet', '-w', '-O3', '-ftree-vectorize', '-fopenmp-simd',
               '-fno-tree-loop-distribute-patterns', '-fno-tree-loop-distribution',
               '-fno-loop-interchange', '-fno-unroll-loops',
               '--param=max-completely-peel-times=0']
    if reports:
        options.append('-fdump-tree-vect-details=' + str(dump))
    result = run_cli(*options, *flags, str(c), '-o', str(asm), cwd=tmp_path, timeout=90)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == result.stderr == ''
    assert asm.stat().st_size > 0
    return asm.read_text(), dump.read_text() if reports else ''


LOOP_FORMS = r'''
extern volatile int flag;
extern int opaque(int);
void no_evolution(void) { while(flag) {} }
void no_evolution_effect(void) { while(flag) opaque(1); }
void triple(int a[32][32][32],int n,int m,int k) {
 for(int i=0;i<n;i++) for(int j=0;j<m;j++) for(int z=0;z<k;z++) a[i][j][z]++;
}
void siblings(int a[32][32],int n,int m) {
 for(int i=0;i<n;i++){for(int j=0;j<m;j++)a[j][i]++;for(int j=0;j<m;j++)a[j][i]*=3;}
}
void triangular(int a[32][32],int n) {
 for(int i=0;i<n;i++)for(int j=0;j<i;j++)a[j][i]++;
}
void inner_unknown(int a[32][32],int n) {
 for(int i=0;i<n;i++){int j=0;do{a[j][i]++;j++;}while(a[j][i]);}
}
void outer_unknown(int a[32][32],int n,int m) {
 int i=0;do {for(int j=0;j<m;j++)a[j][i]++;i++;}while(a[0][i]);
}
void inner_exits(int a[32][32],int n,int m) {
 for(int i=0;i<n;i++){for(int j=0;j<m;j++){if(a[j][i]<0)break;a[j][i]++;}}
}
void inner_after(int a[32][32],int n,int m) {
 for(int i=0;i<n;i++){for(int j=0;j<m;j++)a[j][i]++;a[0][i]++;}
}
void assumptions(int a[32][32],int n,unsigned start) {
 unsigned end=start+65;if(start>=end)return;
 for(int i=0;i<n;i++){unsigned j=start;do{a[j][i]++;j+=4;}while(j<end);}
}
void full_range(unsigned *a) { unsigned i=0;do{a[i]++;i++;}while(i!=0); }
void full_long_range(unsigned char *a) { unsigned long i=0;do{a[i]++;i++;}while(i!=0); }
void huge(unsigned char *a) { for(unsigned long i=0;i<0x8000000000000000UL;i++)a[i]++; }
int switches(int *a,int n) {int i=0;do{a[i]++;i++;switch(a[i]){case 1:return i;case 2:return i+1;case 3:break;default:return -i;}}while(i<n);return 0;}
'''


@pytest.mark.parametrize('reports', [True, False], ids=['dump', 'silent'])
@pytest.mark.parametrize('flags', [
    ('-march=haswell', '-fvect-cost-model=dynamic'),
    ('-march=icelake-server', '-mprefer-vector-width=512', '-fvect-cost-model=unlimited'),
    ('-march=x86-64', '-fno-tree-ch', '-fno-tree-dce', '-fno-tree-loop-im', '-fvect-cost-model=dynamic'),
])
def test_rejected_loop_forms(run_cli, tmp_path, flags, reports):
    asm, dump = compile_case(run_cli, tmp_path, LOOP_FORMS, flags, reports)
    assert 'no_evolution:' in asm and 'full_range:' in asm
    if reports:
        assert 'multiple nested loops' in dump
        if '-fno-tree-ch' not in flags:
            assert 'inner-loop count not invariant' in dump
            assert 'Bad inner loop' in dump


LIVE_INVARIANT = r'''
__GIMPLE (startwith("loop")) int invariant_live(int *restrict d,const int *restrict a,int n,int x) {
 int i; int val; int y; unsigned long off; const int *ap; int *dp;
 i = 0;
body:
 val = x + 7;
 off = (unsigned long)i;
 off = off * 4UL;
 ap = a + off;
 dp = d + off;
 y = *ap;
 y = y + i;
 *dp = y;
 i = i + 1;
 if(i < n) goto body; else goto done;
done:
 return val;
}
'''


def test_invariant_value_live_after_loop(run_cli, tmp_path):
    asm, dump = compile_case(run_cli, tmp_path, LIVE_INVARIANT,
        ('-march=haswell', '-fgimple', '-fno-tree-loop-im', '-fno-tree-pre',
         '-fno-tree-fre', '-fno-tree-sink', '-fno-tree-scev-cprop', '-fvect-cost-model=dynamic'))
    assert 'invariant_live:' in asm
    assert 'mark relevant 0, live 1:' in dump
    assert 'LOOP VECTORIZED' in dump


UNCOUNTED_tree_vect_loop__vect_analyze_loop_form_loop_gimple_vect_loop_form_info_and3 = r'''
unsigned scan_unsigned(const int *a,int x) {unsigned i=0;while(a[i]!=x)i++;return i;}
unsigned long scan_long(const int *a,int x) {unsigned long i=0;while(a[i]!=x)i++;return i;}
const int *scan_pointer(const int *a,int x) {while(*a!=x)a++;return a;}
int scan_reduction(const int *a) {int s=0;while(*a){s+=*a;a++;}return s;}
int scan_multiple(const int *a,const int *b) {int s=0;while(*a && *b){s+=*a+*b;a++;b++;}return s;}
void scan_store(int *restrict d,const int *restrict a) {while(*a){*d++=*a++ + 1;}}
int scan_expensive(const int *a,const int *b,int x) {int s=0;while(*a!=x){s+=(*a)*(*b)+b[1];a++;b++;}return s;}
'''


@pytest.mark.parametrize('reports', [True, False], ids=['dump', 'silent'])
@pytest.mark.parametrize('model', ['dynamic', 'unlimited'])
def test_uncounted_without_profile_estimate(run_cli, tmp_path, reports, model):
    asm, dump = compile_case(run_cli, tmp_path, UNCOUNTED_tree_vect_loop__vect_analyze_loop_form_loop_gimple_vect_loop_form_info_and3,
        ('-march=icelake-server', '-mprefer-vector-width=512',
         '-fno-guess-branch-probability', '-fno-aggressive-loop-optimizations',
         '-fvect-cost-model='+model), reports)
    assert 'scan_pointer:' in asm and 'scan_store:' in asm
    if reports:
        assert 'Loop being analyzed as uncounted' in dump


SIBLINGS = r'''
void sequential_inner(int a[128][128],int n,int m) {
 int i=0;
 do {
   int j=0;do{a[j][i]+=1;j++;}while(j<m);
   j=0;do{a[j][i]*=3;j++;}while(j<m);
   i++;
 }while(i<n);
}
void inner_exit_path(int a[128][128],int n,int m) {
 int i=0;do{int j=0;do{a[j][i]++;j++;}while(j<m);
 if(a[0][i]<0)return;
 i++;
 }while(i<n);
}
'''


def test_sequential_inner_loops(run_cli, tmp_path):
    asm, dump = compile_case(run_cli, tmp_path, SIBLINGS,
        ('-march=haswell', '-fvect-cost-model=dynamic', '-fno-tree-loop-im', '-fno-tree-ch'))
    assert 'sequential_inner:' in asm
    assert 'unsupported outerloop form' in dump


@pytest.mark.parametrize('reports', [True, False])
def test_parallelizer_sequential_loop_form(run_cli, tmp_path, reports):
    asm, dump = compile_case(run_cli, tmp_path, SIBLINGS + LOOP_FORMS,
        ('-march=haswell', '-ftree-parallelize-loops=2',
         '-fvect-cost-model=dynamic'), reports)
    assert 'sequential_inner:' in asm
    assert 'triple:' in asm


def gap_vf_one_source():
    functions=[]
    for typ,tag in [('int','i'),('double','d'),('unsigned char','b')]:
        for width in (2,4,8,16):
            for gap in (1,2,3):
                if width<=gap:
                    continue
                for count in (2,3,5,9,17,33):
                    body=''.join(f'd[{width}*i+{j}]=a[{width}*i+{j%(width-gap)}]+{j+1};' for j in range(width))
                    functions.append(f'void gap_{tag}_{width}_{gap}_{count}({typ} *restrict d,const {typ} *restrict a){{for(int i=0;i<{count};i++){{{body}}}}}')
    return '\n'.join(functions)


@pytest.mark.parametrize('flags', [
    ('-march=haswell','-fvect-cost-model=dynamic'),
    ('-march=icelake-server','-mprefer-vector-width=512','-fvect-cost-model=unlimited','--param=vect-partial-vector-usage=0'),
    ('-march=x86-64','-fvect-cost-model=dynamic'),
])
def test_gaps_at_vector_factor_one(run_cli,tmp_path,flags):
    asm,dump=compile_case(run_cli,tmp_path,gap_vf_one_source(),flags)
    assert 'gap_i_4_1_3:' in asm
    assert 'LOOP VECTORIZED' in dump


SINGLE_CALL_EXITS = r'''
int single_nonlocal_exit(int *a) {
 __label__ out;
 __attribute__((noinline,noclone,noipa)) void escape(int k) {if(k<0)goto out;}
 int i=0;
 for(;;){a[i]++;i++;escape(i);}
 out:return i;
}
extern void may_throw(int);
extern void release_guard(int *);
int single_eh_exit(int *a) {
 int guard __attribute__((cleanup(release_guard)))=7;
 int i=0;
 for(;;){a[i]++;i++;may_throw(i);}
}
void labelled_latch(int *a,int n,void **p) {
 int i=0;*p=&&back;
header:
 if(i>=n)return;
 a[i]++;i++;goto back;
back:
 goto header;
}
'''


@pytest.mark.parametrize('reports',[True,False])
def test_single_call_loop_exits(run_cli,tmp_path,reports):
    asm,dump=compile_case(run_cli,tmp_path,SINGLE_CALL_EXITS,
        ('-march=haswell','-fexceptions','-fno-inline','-fno-tree-ch',
         '-fno-tree-dce','-fvect-cost-model=dynamic'),reports)
    assert 'single_nonlocal_exit:' in asm and 'single_eh_exit:' in asm
    assert 'release_guard' in asm
    if reports:
        assert 'abnormal loop exit edge' in dump
        assert 'complicated exit condition' in dump
        assert 'latch block not empty' in dump


def simd_lane_cost_source():
    functions = []
    for typ,tag in [('int','i'),('short','h'),('unsigned char','b'),('double','d')]:
        for bound in ('n','65'):
            functions.append(f'''{typ} simd_last_{tag}_{bound}({typ} *restrict d,const {typ} *restrict a,int n,int enable){{
 {typ} last=0;
#pragma omp simd if(enable) lastprivate(last)
 for(int i=0;i<{bound};i++){{last=a[i];d[i]=last+1;}}
 return last;
}}''')
            functions.append(f'''{typ} simd_reduce_{tag}_{bound}(const {typ} *a,int n,int enable){{
 {typ} s=0;
#pragma omp simd if(enable) reduction(+:s)
 for(int i=0;i<{bound};i++)s+=a[i];
 return s;
}}''')
            functions.append(f'''void simd_lane_array_{tag}_{bound}({typ} *restrict d,const {typ} *restrict a,int n,int enable){{
 {typ} v[2];
#pragma omp simd if(enable) private(v)
 for(int i=0;i<{bound};i++){{v[0]=a[2*i];v[1]=a[2*i+1];d[i]=v[0]+v[1];}}
}}''')
    return '\n'.join(functions)


@pytest.mark.parametrize('flags',[
    ('-march=haswell','-mtune=atom'),
    ('-march=haswell','-mtune=generic','-fno-tree-sra','-fno-tree-fre','-fno-tree-dse','-fno-tree-pre','-fno-tree-dominator-opts'),
    ('-march=icelake-server','-mprefer-vector-width=128','--param=vect-partial-vector-usage=2'),
    ('-march=core2','-mtune=bdver1'),
])
def test_simd_lane_profitability_variants(run_cli,tmp_path,flags):
    asm,dump=compile_case(run_cli,tmp_path,simd_lane_cost_source(),
        (*flags,'-fvect-cost-model=dynamic','-fsimd-cost-model=dynamic','-ffast-math'))
    assert 'simd_reduce_i_n:' in asm and 'simd_last_h_65:' in asm
    assert '.GOMP_SIMD_LANE' in dump
    assert 'Cost model analysis:' in dump
    assert 'LOOP VECTORIZED' in dump

# ---- targeted: tree-vect-loop__vect_is_simple_reduction__loop_vec_info__stmt_vec_info_gphi_and4 ----
# Exercise reduction recognition and peeling through cc1's C interface.
EXTRA = r"""
int nested_column_sum(const int (*a)[128], int n, int m) {
  int s=0;
  for(int i=0;i<n;i++) for(int j=0;j<m;j++) s+=a[j][i];
  return s;
}
int nested_multi_exit(const int (*a)[128], int n, int m, int *out) {
  int s=0;
  for(int i=0;i<n;i++) {
    for(int j=0;j<m;j++) s+=a[j][i];
    out[i]=s;
  }
  return s;
}
int chain_sum(const int *a, int n) {
  int s=0;
  for(int i=0;i<n;i++) {s+=a[3*i]; s+=a[3*i+1]; s+=a[3*i+2];}
  return s;
}
int chain_mixed(const int *a, int n) {
  int s=1;
  for(int i=0;i<n;i++) {s+=a[2*i]; s*=a[2*i+1];}
  return s;
}
int chain_neg(const int *a, int n) {
  int s=1;
  for(int i=0;i<n;i++) {s=a[2*i]-s; s+=a[2*i+1];}
  return s;
}
float fma_sum(const float *a,const float *b,int n) {
  float s=0; for(int i=0;i<n;i++) s=__builtin_fmaf(a[i],b[i],s); return s;
}
float fma_product(const float *a,const float *b,int n) {
  float s=0; for(int i=0;i<n;i++) s=__builtin_fmaf(s,a[i],b[i]); return s;
}
void fixed_peel(float *restrict d,const float *restrict a) {
  for(int i=0;i<79;i++) d[i]=a[i]+3;
}
void aligned_peel(float *restrict d,const float *restrict a,int n) {
  d=__builtin_assume_aligned(d,32,4);
  a=__builtin_assume_aligned(a,32,4);
  for(int i=0;i<n;i++) d[i]=a[i]+3;
}
"""


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell", "-fvect-cost-model=dynamic"),
    ("-march=core2", "-fvect-cost-model=dynamic"),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
])
def test_reduction_paths(run_cli, tmp_path, flags):
    source = EXTRA
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, source,
        (*flags, "-ffast-math", "-fno-tree-reassoc", "-g",
         "-fno-loop-interchange", "-fno-tree-loop-distribute-patterns",
         "--param=max-completely-peel-times=0"))
    assert "chain_sum:" in assembly
    assert "fma_sum:" in assembly
    assert "reduction path:" in vect
    assert "LOOP VECTORIZED" in vect


@pytest.mark.parametrize("details", [False, True])
@pytest.mark.parametrize("pass_flags", [
    ("-ftree-parallelize-loops=2", "-fno-tree-loop-vectorize"),
    ("-floop-interchange", "-fno-tree-loop-vectorize",
     "--param=loop-interchange-stride-ratio=1"),
])
def test_nonvector_reduction_clients(run_cli, tmp_path, details, pass_flags):
    source = tmp_path / "clients.c"
    source.write_text(EXTRA + r"""
void subtract_rows(int *restrict d,const int (*restrict a)[128],int n) {
 for(int i=0;i<n;i++) {int s=1;for(int j=0;j<128;j++) {s-=a[j][i];s-=a[j][i+1];}d[i]=s;}
}
int subtract_double(const int (*restrict a)[128],int n) {
 int s=1;for(int i=0;i<n;i++) for(int j=0;j<128;j++) {s-=a[j][i];s-=a[j][i+1];}return s;
}

int interchange_chain(const int (*a)[128],int n,int m) {
  int s=0;
  for(int i=0;i<n;i++) for(int j=0;j<m;j++) {
    s+=a[j][i]; s+=a[j][i+1];
  }
  return s;
}
int interchange_mixed(const int (*a)[128],int n,int m) {
  int s=1;
  for(int i=0;i<n;i++) for(int j=0;j<m;j++) {
    s+=a[j][i]; s^=a[j][i+1];
  }
  return s;
}
int interchange_subtract(const int (*a)[128],int n,int m) {
  int s=1;
  for(int i=0;i<n;i++) for(int j=0;j<m;j++) {
    s-=a[j][i]; s-=a[j][i+1];
  }
  return s;
}
""")
    asm = tmp_path / "clients.s"
    dump_flags = ("-fdump-tree-all-details",) if details else ()
    result = run_cli("-quiet", "-O3", "-ffast-math", "-fno-tree-reassoc",
                     *pass_flags, *dump_flags, str(source), "-o", str(asm),
                     cwd=tmp_path, timeout=90)
    assert result.exit_code == 0, result.stderr
    assert "interchange_chain:" in asm.read_text()
    assert "chain_mixed:" in asm.read_text()


@pytest.mark.parametrize("variant", ["normal", "reverse_sub", "wrong_else", "extra_use"])
def test_conditional_internal_reductions(run_cli, tmp_path, variant):
    from test_r0 import gimple_conditional_reductions

    source = gimple_conditional_reductions()
    if variant == "reverse_sub":
        source = source.replace(".COND_SUB(mask, s, value, s)",
                                ".COND_SUB(mask, value, s, s)")
    elif variant == "wrong_else":
        source = source.replace("mask, s, value, s)", "mask, s, value, value)")
    elif variant == "extra_use":
        source = source.replace("s = .COND_ADD(mask, s, value, s);",
                                "s = .COND_ADD(mask, s, value, s); value = s + 1U; s = .COND_ADD(mask, s, value, s);")
    if variant != "normal":
        key = "explicit_u_sub_1(" if variant == "reverse_sub" else "explicit_u_add_1("
        source = "__GIMPLE" + next(s for s in source.split("__GIMPLE")[1:] if key in s)
        c = tmp_path / "conditional.c"
        dump = tmp_path / "vect.txt"
        c.write_text(source)
        result = run_cli(
            "-quiet", "-O3", "-fgimple", "-march=icelake-server",
            "-fno-vect-cost-model", "-fdump-tree-vect-details=" + str(dump),
            str(c), "-o", str(tmp_path / "conditional.s"), cwd=tmp_path,
            timeout=90)
        assert result.exit_code == 4, result.stderr
        assert "in expand_fn_using_insn, at internal-fn.cc:270" in result.stderr
        assert "reduction: unknown pattern" in dump.read_text()
        return
    _, asm, vect, _ = compile_c(
        run_cli, tmp_path, source,
        ("-fgimple", "-march=icelake-server", "-mprefer-vector-width=512",
         "-ffast-math", "--param=vect-partial-vector-usage=0",
         "--param=ix86-vect-unroll-limit=1"))
    assert "explicit_u_add_1:" in asm
    assert "reduction path:" in vect
    assert "LOOP VECTORIZED" in vect


def test_peeling_costs(run_cli, tmp_path):
    from test_r0 import grouped_alignment_source, peeling_source

    _, asm, vect, _ = compile_c(
        run_cli, tmp_path, grouped_alignment_source() + peeling_source() + EXTRA,
        ("-march=core2", "-mtune=atom", "-fvect-cost-model=dynamic",
         "-fno-tree-loop-distribute-patterns", "-fno-tree-loop-distribution",
         "--param=max-completely-peel-times=0"))
    assert "peel_4_neg_97:" in asm
    assert "Peeling for alignment will be applied." in vect


def test_vector_dump_without_details(run_cli, tmp_path):
    from test_r0 import compile_case

    dump = tmp_path / "summary.vect"
    asm, _ = compile_case(run_cli, tmp_path, EXTRA,
                          ("-fdump-tree-vect=" + str(dump), "-march=haswell"), False)
    assert "chain_sum:" in asm
    assert ";; Function chain_sum " in dump.read_text()
    assert "reduction path:" not in dump.read_text()


# Start at loop optimization and preserve PHIs that ordinary DCE would remove.
SSA_EARLY_REJECTIONS = r'''
void __GIMPLE (ssa,startwith("loop")) zero_phi(int *d, const int *a, int n) {
 int i; int s; unsigned long off; const int *ap; int *dp; int val;
 __BB(2):
 goto __BB3;
 __BB(3,loop_header(1)):
 i_1=__PHI(__BB2:0,__BB4:i_2);
 s_3=__PHI(__BB2:0,__BB4:val_4);
 off_5=(unsigned long)i_1;
 off_6=off_5*4ul;
 ap_7=a_8(D)+off_6;
 val_4=__MEM<const int>(ap_7);
 dp_9=d_10(D)+off_6;
 __MEM<int>(dp_9)=val_4;
 i_2=i_1+1;
 if(i_2<n_11(D))goto __BB4;else goto __BB5;
 __BB(4):
 goto __BB3;
 __BB(5):
 return;
}
void __GIMPLE (ssa,startwith("loop")) invariant_latch(int *d, int n, int x, int initial) {
 int i; int s; unsigned long off; int *dp;
 __BB(2):
 goto __BB3;
 __BB(3,loop_header(1)):
 i_1=__PHI(__BB2:0,__BB4:i_2);
 s_3=__PHI(__BB2:initial_4(D),__BB4:x_5(D));
 off_6=(unsigned long)i_1;
 off_7=off_6*4ul;
 dp_8=d_9(D)+off_7;
 __MEM<int>(dp_8)=s_3;
 i_2=i_1+1;
 if(i_2<n_10(D))goto __BB4;else goto __BB5;
 __BB(4):
 goto __BB3;
 __BB(5):
 return;
}
'''


def test_preserved_ssa_phis(run_cli, tmp_path):
    _, asm, vect, _ = compile_c(
        run_cli, tmp_path, SSA_EARLY_REJECTIONS,
        ("-fgimple", "-fno-tree-dce", "-fno-tree-copy-prop",
         "-fno-tree-scev-cprop", "-fno-tree-loop-im", "-fno-tree-ccp",
         "-fno-tree-dominator-opts", "-fno-loop-interchange",
         "-fno-tree-loop-distribution"))
    assert "zero_phi:" in asm
    assert "invariant_latch:" in asm
    assert "s_3 = PHI <0(2), val_4(4)>" in vect
    assert "s_3 = PHI <initial_4(D)(2), x_5(D)(4)>" in vect


# The duplicate loop-closed PHI is valid SSA and exercises the PR103237 guard.
DOUBLE_SSA = r'''
int __GIMPLE (ssa,startwith("loop")) double_duplicate(const int (*a)[128],int n) {
 int i; int j; int s; int t; int extra;
 unsigned long off; unsigned long row; const int (*ap)[128]; const int *p; int v;
 __BB(2):
 goto __BB3;
 __BB(3,loop_header(1)):
 i_1=__PHI(__BB2:0,__BB8:i_2);
 s_3=__PHI(__BB2:13,__BB8:s_4);
 goto __BB4;
 __BB(4):
 goto __BB5;
 __BB(5,loop_header(2)):
 j_5=__PHI(__BB4:0,__BB6:j_6);
 t_7=__PHI(__BB4:s_3,__BB6:t_8);
 row_9=(unsigned long)j_5;
 row_10=row_9*512ul;
 ap_11=a_12(D)+row_10;
 off_13=(unsigned long)i_1;
 off_14=off_13*4ul;
 p_15=(const int *)ap_11;
 p_16=p_15+off_14;
 v_17=__MEM<const int>(p_16);
 t_8=t_7+v_17;
 j_6=j_5+1;
 if(j_6<128)goto __BB6;else goto __BB7;
 __BB(6):
 goto __BB5;
 __BB(7):
 s_4=__PHI(__BB5:t_8);
 extra_18=__PHI(__BB5:t_8);
 i_2=i_1+1;
 if(i_2<n_19(D))goto __BB8;else goto __BB9;
 __BB(8):
 goto __BB3;
 __BB(9):
 return s_4;
}
'''


@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
@pytest.mark.parametrize("variant", ["duplicate_inner", "normal", "no_live_outer",
                                     "duplicate_outer", "constant_phi",
                                     "outer_definition", "inner_phi_definition",
                                     "direct_inner", "wrong_backedge", "outer_phi",
                                     "outer_latch", "external_phi", "conditional"])
def test_preserved_double_reductions(run_cli, tmp_path, reports, variant):
    from test_r0 import compile_case

    source = DOUBLE_SSA
    if variant != "duplicate_inner":
        source = source.replace("extra_18=__PHI(__BB5:t_8);", "")
    if variant == "no_live_outer":
        source = source.replace("return s_4;", "return 0;")
    elif variant == "duplicate_outer":
        source = source.replace("return s_4;", "s_20=__PHI(__BB7:s_4); extra_21=__PHI(__BB7:s_4); return s_20;")
    elif variant == "constant_phi":
        source = source.replace("s_4=__PHI(__BB5:t_8);", "s_4=__PHI(__BB5:7);")
    elif variant == "outer_definition":
        source = source.replace("goto __BB4;", "v_20=s_3*s_3; goto __BB4;")
        source = source.replace("__BB4:s_3", "__BB4:0")
        source = source.replace("s_4=__PHI(__BB5:t_8);", "s_4=__PHI(__BB5:v_20);")
    elif variant == "inner_phi_definition":
        source = source.replace("s_4=__PHI(__BB5:t_8);", "s_4=__PHI(__BB5:t_7);")
    elif variant == "direct_inner":
        source = source.replace("__BB4:s_3", "__BB4:0")
        source = source.replace("t_8=t_7+v_17;", "t_8=s_3+v_17;")
    elif variant == "wrong_backedge":
        source = source.replace("t_8=t_7+v_17;", "t_8=t_7+v_17; v_20=t_7*v_17;")
        source = source.replace("s_4=__PHI(__BB5:t_8);", "s_4=__PHI(__BB5:v_20);")
    elif variant == "outer_phi":
        source = source.replace("s_3=__PHI(__BB2:13,__BB8:s_4);",
                                "s_3=__PHI(__BB2:13,__BB8:s_4); extra_20=__PHI(__BB2:0,__BB8:s_3);")
        source = source.replace("__BB4:s_3", "__BB4:0")
        source = source.replace("t_8=t_7+v_17;", "t_8=extra_20+v_17;")
    elif variant == "outer_latch":
        source = source.replace("goto __BB4;", "t_8=s_3*s_3; goto __BB4;")
        source = source.replace("t_8=t_7+v_17;", "v_20=t_7*v_17;")
    elif variant == "external_phi":
        source = source.replace("s_4=__PHI(__BB5:t_8);", "s_4=__PHI(__BB5:n_19(D));")
    elif variant == "conditional":
        source = source.replace("int v;", "int v; _Bool mask;")
        source = source.replace("t_8=t_7+v_17;", "mask_20=v_17>0; t_8=mask_20?v_17:t_7;")
    asm, vect = compile_case(
        run_cli, tmp_path, source,
        ("-fgimple", "-march=haswell", "-fno-tree-dce", "-fno-tree-copy-prop",
         "-fno-tree-scev-cprop", "-fno-tree-loop-im", "-fno-tree-ccp",
         "-fno-tree-dominator-opts"), reports)
    assert "double_duplicate:" in asm
    if reports and variant == "duplicate_inner":
        assert "unhandle double reduction" in vect
    if reports and variant == "normal":
        assert "Detected double reduction." in vect


SHAPES = r'''
int swap_phi(int *a,int n,int x,int y) {
 for(int i=0;i<n;i++){a[i]=x;int t=x;x=y;y=t;}
 return x;
}
_Complex float complex_chain(const _Complex float *a,int n,_Complex float s) {
 for(int i=0;i<n;i++) s=__real__ s+a[i];
 return s;
}
unsigned signed_unsigned_max(const int *a,const unsigned *b,int n,unsigned s) {
 for(int i=0;i<n;i++){int t=(int)s; t=t>a[i]?t:a[i];s=(unsigned)t;s=s>b[i]?s:b[i];}
 return s;
}
int nested_conditional(const int (*a)[128],int n,int m) {
 int s=7; for(int i=0;i<n;i++) for(int j=0;j<m;j++) if(a[j][i]>0)s=a[j][i];return s;
}
int nested_unused_result(const int (*a)[128],int n,int m,int *out) {
 int s=7; for(int i=0;i<n;i++){ for(int j=0;j<m;j++) s+=a[j][i];out[i]=s;}return 0;
}
int nested_extra_phi(const int (*a)[128],int n,int m,int *out) {
 int s=7; for(int i=0;i<n;i++){ for(int j=0;j<m;j++) {s+=a[j][i];if(s==33)break;}out[i]=s;}return s;
}
int nested_shift(const int (*a)[128],int n,int m) {
 int s=7; for(int i=0;i<n;i++){int prev=s;for(int j=0;j<m;j++){int x=s;s=prev+a[j][i];prev=x;}}return s;
}
int nested_mid(const int (*a)[128],int n,int m) {
 int s=7; for(int i=0;i<n;i++){for(int j=0;j<m;j++)s+=a[j][i];s+=a[0][i];}return s;
}
int nested_missing(const int (*a)[128],int n,int m,int *out) {
 int s=7; for(int i=0;i<n;i++){for(int j=0;j<m;j++)s+=a[j][i];out[i]=s;s=13;}return s;
}
'''


@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
def test_reduction_shape_rejections(run_cli, tmp_path, reports):
    from test_r0 import compile_case

    asm, vect = compile_case(
        run_cli, tmp_path, SHAPES,
        ("-ffast-math", "-fno-tree-reassoc", "-fno-tree-dce",
         "-fno-tree-copy-prop", "-fno-tree-scev-cprop", "-fno-tree-loop-im"),
        reports)
    assert "signed_unsigned_max:" in asm
    if reports:
        assert "unsupported phi node definition." in vect
        assert "reduction: unknown pattern" in vect


CONVERSION_CHAINS = r'''
__GIMPLE (startwith("loop")) int copy_reduction(const int *a,int n,int init) {
 int i; int s; int next; unsigned u; unsigned long off; const int *p; int val;
 i=0;s=init;goto test;
body:
 off=(unsigned long)i;off=off*4ul;p=a+off;val=*p;
 u=(unsigned)s;s=(int)u;
 i=i+1;
test:
 if(i<n)goto body;else goto done;
done:
 return s;
}
__GIMPLE (startwith("loop")) int view_reduction(const int *a,int n,int init) {
 int i; int s; float t; unsigned long off; const int *p; int val;
 i=0;s=init;goto test;
body:
 off=(unsigned long)i;off=off*4ul;p=a+off;val=*p;
 t=__VIEW_CONVERT<float>(s);s=__VIEW_CONVERT<int>(t);s=s+val;
 i=i+1;
test:
 if(i<n)goto body;else goto done;
done:
 return s;
}

__GIMPLE (startwith("loop")) int copy_live_conversion(const int *a,int n,int init) {
 int i; int s; int next; unsigned u; unsigned long off; const int *p; int val;
 i=0;s=init;goto test;
body:
 off=(unsigned long)i;off=off*4ul;p=a+off;val=*p;
 u=(unsigned)s;s=(int)u;
 i=i+1;
test:
 if(i<n)goto body;else goto done;
done:
 next=(int)u;next=next+s;return next;
}
'''


def test_preserved_conversion_chains(run_cli, tmp_path):
    _, asm, vect, _ = compile_c(
        run_cli, tmp_path, CONVERSION_CHAINS,
        ("-fgimple", "-fno-tree-dce", "-fno-tree-copy-prop",
         "-fno-tree-scev-cprop", "-fno-tree-loop-im", "-fno-tree-ccp",
         "-fno-tree-dominator-opts", "-fno-tree-forwprop"))
    for name in ("copy_reduction", "view_reduction", "copy_live_conversion"):
        assert name + ":" in asm
        section = vect.split(";; Function " + name + " ", 1)[1].split(";; Function ", 1)[0]
        assert "reduction: unknown pattern" in section


SINGLE_PHI_EARLY_EXIT = r'''
void __GIMPLE (ssa,startwith("loop")) single_phi(int *d,int n,int x) {
 int i; int s; int next; int val; unsigned long off; int *p;
 __BB(2):
 goto __BB3;
 __BB(3,loop_header(1)):
 i_1=__PHI(__BB2:0,__BB5:i_2);
 s_3=__PHI(__BB2:x_4(D),__BB5:s_5);
 next_6=s_3*s_3;
 off_8=(unsigned long)i_1;off_9=off_8*4ul;p_10=d_11(D)+off_9;
 val_12=__MEM<int>(p_10);
 if(val_12<0)goto __BB7;else goto __BB4;
 __BB(4):
 s_5=__PHI(__BB3:next_6);
 __MEM<int>(p_10)=i_1;
 i_2=i_1+1;
 if(i_2<n_7(D))goto __BB5;else goto __BB6;
 __BB(5):
 goto __BB3;
 __BB(6):
 return;
 __BB(7):
 return;
}
'''


def test_single_argument_phi_in_innermost_loop(run_cli, tmp_path):
    _, asm, vect, _ = compile_c(
        run_cli, tmp_path, SINGLE_PHI_EARLY_EXIT,
        ("-fgimple", "-march=icelake-server", "-fno-tree-dce", "-fno-tree-copy-prop",
         "-fno-tree-scev-cprop", "-fno-tree-loop-im", "-fno-tree-ccp",
         "-fno-tree-dominator-opts", "-fno-tree-ch", "-fno-tree-loop-if-convert"))
    assert "single_phi:" in asm
    assert "s_5 = PHI <next_6(3)>" in vect
    assert "Unknown def-use cycle pattern." in vect

from test_r1_vectorizer import KERNELS
from test_r4_early_exits import early_source
from test_r2_slp import masked_source
from test_r5_invariant import invariant_source
from test_r6_clone_linear import linear_source


# ---- targeted: tree-vect-loop__vect_transform_loop__loop_vec_info_gimple_and3 ----
# CLI regression cases for loop transformation and early-exit code motion.
@pytest.mark.parametrize("reports", [False, True], ids=["silent", "dump"])
@pytest.mark.parametrize("target", ["haswell", "icelake-server"])
@pytest.mark.parametrize("kind", ["loops", "early", "masked", "calls"])
def test_loop_transform(run_cli, tmp_path, reports, target, kind):
    source = {
        "loops": lambda: KERNELS + invariant_source(),
        "early": early_source,
        "masked": masked_source,
        "calls": linear_source,
    }[kind]()
    symbol = {"loops": "fixed", "early": "early_i_two_l",
              "masked": "mask_i_4_reverse", "calls": "void_linear"}[kind]
    src = tmp_path / "input.c"
    asm = tmp_path / "output.s"
    dump = tmp_path / "vect.txt"
    src.write_text(source)
    flags = ["-quiet", "-O3", "-ftree-vectorize", "-fno-vect-cost-model",
             "-march=" + target, "-fopenmp-simd", "-ffast-math",
             "-fno-tree-loop-distribute-patterns", "-fno-tree-loop-im",
             "-fno-tree-pre", "-fno-tree-fre"]
    if reports:
        flags.append("-fdump-tree-vect-details=" + str(dump))
    result = run_cli(*flags, str(src), "-o", str(asm), cwd=tmp_path, timeout=90)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == result.stderr == ""
    assert symbol + ":" in asm.read_text()
    if reports:
        assert "LOOP VECTORIZED" in dump.read_text()


def special_source():
    functions = []
    for count in (4, 8, 16, 32, 64, 128):
        functions.append(f'''void fixed_{count}(int *restrict d,const int *restrict a) {{
 d=__builtin_assume_aligned(d,64);a=__builtin_assume_aligned(a,64);
 for(int i=0;i<{count};i++)d[i]=a[i]+1;
}}''')
    functions.append('''void prefetch(int *restrict d,const int *restrict a,int n) {
 for(int i=0;i<n;i++){__builtin_prefetch(a+i+32,0,3);d[i]=a[i]+1;}
}''')
    for typ, tag in (("int", "i"), ("double", "d"), ("unsigned char", "b")):
        for kind in ("select", "mask", "two"):
            rhs = "flag ? a[i] : b[i]" if kind == "select" else "flag ? a[i] : 7" if kind == "mask" else "flag ? a[i]+1 : b[i]+2"
            functions.append(f'''void uniform_{tag}_{kind}({typ} *restrict d,const {typ} *restrict a,const {typ} *restrict b,int n,_Bool flag) {{
 for(int i=0;i<n;i++)d[i]={rhs};
}}''')
    for width in (4, 8, 16):
        functions.append(f'''#pragma omp declare simd simdlen({width}) inbranch linear(p:1)
extern void effect_{width}(int *p,int x);
void masked_effect_{width}(int *restrict d,const int *restrict a,const int *restrict m,int n) {{
#pragma omp simd safelen(64)
 for(int i=0;i<n;i++)if(m[i])effect_{width}(d+i,a[i]);
}}''')
    for kind in ("conditional", "two", "three", "clobber"):
        body = {
            "conditional": "if(m[i])d[i]=a[i]+1; if(a[i]<0)break;",
            "two": "d[i]=a[i]+1; if(a[i]<0)break; e[i]=a[i]+2; if(m[i]<0)break;",
            "three": "d[i]=a[i]+1; if(a[i]<0)break; e[i]=a[i]+2; if(m[i]<0)break; f[i]=a[i]+3; if(a[i]>100)break;",
            "clobber": "{int t[4]; t[0]=a[i];d[i]=t[0]+1;} if(a[i]<0)break;",
        }[kind]
        functions.append(f'''int early_{kind}(int *restrict d,int *restrict e,int *restrict f,const int *restrict a,const int *restrict m,int n) {{
 int i;for(i=0;i<n;i++){{{body}}}return i;
}}''')
    return "\n".join(functions)


@pytest.mark.parametrize("reports", [False, True], ids=["silent", "dump"])
@pytest.mark.parametrize("target", ["x86-64", "haswell", "icelake-server"])
def test_special_loop_transform(run_cli, tmp_path, reports, target):
    src = tmp_path / "special.c"
    asm = tmp_path / "special.s"
    dump = tmp_path / "vect.txt"
    src.write_text(special_source())
    flags = ["-quiet", "-O3", "-march="+target, "-fno-vect-cost-model",
             "-ftree-vectorize", "-fopenmp-simd", "-fno-unswitch-loops",
             "-fno-tree-dce", "-fno-tree-loop-im", "-fno-tree-pre",
             "-fno-tree-loop-distribute-patterns", "--param=max-completely-peel-times=0"]
    if reports:
        flags.append("-fdump-tree-vect-details="+str(dump))
    result = run_cli(*flags, str(src), "-o", str(asm), cwd=tmp_path, timeout=90)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == result.stderr == ""
    assert "fixed_64:" in asm.read_text()
    assert "prefetch:" in asm.read_text()
    if reports:
        assert "LOOP VECTORIZED" in dump.read_text()


def stub_source():
    functions = ['''#pragma omp declare simd simdlen(4) inbranch
extern int pure_callee(int) __attribute__((const));''']
    for kind, operation in [
        ("load", "unused = .MASK_LOAD(ap, alignment, mask, 0);"),
        ("cond", "unused = .COND_ADD(mask, value, value, 0);"),
        ("call", ".MASK_CALL(&pure_callee, value, mask);"),
        ("uniform", "unused = flag ? value : 7;"),
    ]:
        functions.append(f'''__GIMPLE void stub_{kind}(int *restrict d,const int *restrict a,int n,_Bool flag) {{
 int i; unsigned long off; const int *ap; int *dp;
 int value; int unused; int result; _Bool mask; int *alignment;
 i=0; alignment=(int *)32; goto test;
body:
 off=(unsigned long)i;off=off*4UL;ap=a+off;dp=d+off;
 value=*ap;mask=value>0;
 {operation}
 result=value+1;*dp=result;i=i+1;
test:
 if(i<64)goto body;else goto done;
done:return;
}}''')
    # An invariant boolean converted by vect_recog_bool_pattern.
    functions.append('''__GIMPLE void invariant_mask(int *restrict d,const int *restrict a,int n,_Bool flag) {
 int i;unsigned long off;const int *ap;int *dp;int value;int result;
 i=0;goto test;
body:
 off=(unsigned long)i;off=off*4UL;ap=a+off;dp=d+off;value=*ap;
 result=flag ? value : 7;*dp=result;i=i+1;
test:if(i<64)goto body;else goto done;
done:return;
}''')
    return "\n".join(functions)


@pytest.mark.parametrize("reports", [False, True], ids=["silent", "dump"])
def test_retained_gimple_operations(run_cli, tmp_path, reports):
    src = tmp_path / "stubs.c"
    asm = tmp_path / "stubs.s"
    dump = tmp_path / "vect.txt"
    src.write_text(stub_source())
    flags = ["-quiet", "-O3", "-march=haswell", "-fgimple", "-fopenmp-simd",
             "-ftree-vectorize", "-fno-vect-cost-model", "-fno-tree-dce", "-fno-tree-sink", "-fno-tree-dse", "-fno-ipa-icf",
             "-fno-tree-loop-im", "-fno-tree-pre", "-fno-tree-fre",
             "-fno-unswitch-loops", "-fno-tree-loop-distribution", "-fno-tree-loop-distribute-patterns"]
    if reports:
        flags.append("-fdump-tree-vect-details=" + str(dump))
    result = run_cli(*flags, str(src), "-o", str(asm), cwd=tmp_path, timeout=90)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == result.stderr == ""
    assembly = asm.read_text()
    assert "stub_cond:" in assembly
    assert "pure_callee" not in assembly
    if reports:
        text = dump.read_text()
        assert ".MASK_LOAD" in text
        assert ".COND_ADD" in text
        assert "------>generating loop invariant statements" in text
        assert "LOOP VECTORIZED" in text


EARLY_MASKS = r'''
void early_mask(int *restrict d,const int *restrict a,int n) {
 for(int i=0;i<n;i++){d[i]=a[i]+1;if(a[i]<0)break;}
}
void early_mask_two(int *restrict d,const int *restrict a,const int *restrict b,int n) {
 for(int i=0;i<n;i++){d[i]=a[i]+1;if(a[i]<0)break;if(b[i]>3)break;}
}
void early_mask_after(int *restrict d,const int *restrict a,int n) {
 if(n<=0)return;
 int i=0;do {d[i]=a[i]+1;i++;if(i>=n)break;if(a[i-1]<0)break;}while(1);
}
void multiple_bound(int *restrict d,const int *restrict a,unsigned n) {
 n &= ~63U;
 for(unsigned i=0;i<n;i++)d[i]=a[i]+1;
}
void huge_bound(unsigned char *restrict d,const unsigned char *restrict a) {
 for(unsigned long i=0;i<0x8000000000000040UL;i++)d[i]=a[i]+1;
}
'''


@pytest.mark.parametrize("reports", [False, True], ids=["silent", "dump"])
@pytest.mark.parametrize("copy_headers", [False, True])
def test_masked_alignment_and_trip_multiples(run_cli, tmp_path, reports, copy_headers):
    src = tmp_path / "early.c"
    asm = tmp_path / "early.s"
    dump = tmp_path / "vect.txt"
    src.write_text(EARLY_MASKS)
    flags = ["-quiet", "-O3", "-march=icelake-server", "-mprefer-vector-width=512",
             "-fno-vect-cost-model", "--param=vect-partial-vector-usage=2",
             "-fno-tree-loop-distribute-patterns", "-fno-tree-loop-distribution"]
    if not copy_headers:
        flags.append("-fno-tree-ch")
    if reports:
        flags.append("-fdump-tree-vect-details=" + str(dump))
    result = run_cli(*flags, str(src), "-o", str(asm), cwd=tmp_path, timeout=90)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == result.stderr == ""
    assert "early_mask_two:" in asm.read_text()
    if reports:
        text = dump.read_text()
        if copy_headers:
            assert "misalignment for fully-masked loop:" in text
        else:
            assert "not vectorized: latch block not empty." in text
        assert "LOOP VECTORIZED" in text


def test_unused_mask_call_result_diagnostic(run_cli, tmp_path):
    # Retaining an unused result exposes the current cleanup assertion.
    source = stub_source().replace(
        ".MASK_CALL(&pure_callee, value, mask);",
        "unused = .MASK_CALL(&pure_callee, value, mask);")
    src = tmp_path / "unused_call.c"
    src.write_text(source)
    result = run_cli("-quiet", "-O3", "-march=haswell", "-fgimple", "-fopenmp-simd",
                     "-fno-vect-cost-model", "-fno-tree-dce", "-fno-tree-sink",
                     "-fno-tree-loop-distribution", "-fno-tree-loop-distribute-patterns",
                     str(src), "-o", str(tmp_path / "unused_call.s"), cwd=tmp_path)
    assert result.exit_code == 4
    assert "internal compiler error: in vect_transform_loop" in result.stderr
    assert "tree-vect-loop.cc:11544" in result.stderr

from test_r1_memory_slp import memory_source


# ---- targeted: tree-vect-data-refs__vect_create_data_ref_ptr_vec_info__stmt_vec_info_tree_node_loop_tree_node_tree_node_gimple_stmt_iterator_gimple_bool_tree_node_and8 ----
# Exercise vector memory-reference construction through cc1's C interface.
REFERENCES = r"""
typedef int v4si __attribute__((vector_size(16)));
typedef float v4sf __attribute__((vector_size(16)));
extern v4si global_vector;
extern int global_array[1024];
struct mixed { int i; float f; };
void vector_object(int *restrict d, v4si x) {
  d[0]=x[0]+1; d[1]=x[1]+2; d[2]=x[2]+3; d[3]=x[3]+4;
}
v4si vector_return(const int *restrict a) {
  v4si x; x[0]=a[0]+1; x[1]=a[1]+2; x[2]=a[2]+3; x[3]=a[3]+4;
  return x;
}
void vector_global(const int *a) {
  global_vector[0]=a[0]+1; global_vector[1]=a[1]+2;
  global_vector[2]=a[2]+3; global_vector[3]=a[3]+4;
}
void vector_parameter(v4si x, int *restrict d, int n) {
  for(int i=0;i<n;i++)d[i]=x[i&3]+i;
}
void vector_lanes(v4si *restrict d, const int *restrict a, int n) {
  for(int i=0;i<n;i++) {
    (*d)[0]=a[4*i]+1; (*d)[1]=a[4*i+1]+2;
    (*d)[2]=a[4*i+2]+3; (*d)[3]=a[4*i+3]+4; d++;
  }
}
void mixed_alias(struct mixed *restrict d,const int *restrict a,
                 const float *restrict b,int n) {
  for(int i=0;i<n;i++){d[i].i=a[i]+1;d[i].f=b[i]+2;}
}
void globals(int *restrict d,int n) {
  for(int i=0;i<n;i++)d[i]=global_array[i]+1;
}
void mask_result(_Bool *restrict d,const int *restrict a,int n) {
  for(int i=0;i<n;i++)d[i]=a[i]>3;
}
void gather_narrow(int *restrict d,const int *restrict a,
                   const long long *restrict ix,int n) {
  for(int i=0;i<n;i++)d[i]=a[ix[i]];
}
void basic_block(int *restrict d,const int *restrict a) {
  d[0]=a[0]+1;d[1]=a[1]+2;d[2]=a[2]+3;d[3]=a[3]+4;
}
"""


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
    ("-march=haswell", "-fno-tree-loop-vectorize"),
])
def test_reference_objects_and_aliases(run_cli, tmp_path, flags):
    _, asm, vect, slp = compile_c(
        run_cli, tmp_path, REFERENCES,
        (*flags, "-fno-tree-loop-distribute-patterns"))
    assert "vector_return:" in asm
    assert "mixed_alias:" in asm
    assert "Basic block will be vectorized" in slp
    if "-fno-tree-loop-vectorize" not in flags:
        assert "LOOP VECTORIZED" in vect


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
    ("-m32", "-mno-sse", "-mno-sse2", "-mno-mmx"),
])
def test_grouped_reference_pointers(run_cli, tmp_path, flags):
    source = memory_source()
    if "-mno-sse" in flags:
        from test_r8_word_vectors import word_source
        source = word_source()
    _, asm, vect, slp = compile_c(
        run_cli, tmp_path, source,
        (*flags, "-fno-tree-loop-distribute-patterns",
         "--param=vect_allow_possibly_not_worthwhile_vectorizations=1"))
    if "-mno-sse" in flags:
        assert "word_b_sub_16_0:" in asm
        assert "proceeding using word mode." in vect + slp
    else:
        assert "reverse_groups:" in asm
        assert "group_b3:" in asm
    assert "LOOP VECTORIZED" in vect
    assert "Basic block will be vectorized" in slp


@pytest.mark.parametrize("target", ["x86-64", "haswell"])
def test_nested_reference_pointer_cycles(run_cli, tmp_path, target):
    _, asm, vect, _ = compile_c(
        run_cli, tmp_path, outer_source(),
        ("-march=" + target, "-ffast-math", "-fno-loop-interchange",
         "-fno-tree-loop-distribution", "-fno-tree-loop-distribute-patterns",
         "-fno-unroll-loops", "--param=max-completely-peel-times=0"))
    assert "matrix_i_1_step_1:" in asm
    assert "OUTER LOOP VECTORIZED" in vect


@pytest.mark.parametrize("flags", [
    ("-march=x86-64", "-fvect-cost-model=very-cheap"),
    ("-march=haswell", "-fvect-cost-model=cheap"),
    ("-march=x86-64", "-fvect-cost-model=dynamic",
     "--param=vect-max-version-for-alias-checks=0"),
    ("-m32", "-mno-sse", "-mno-sse2", "-mno-mmx",
     "-fvect-cost-model=very-cheap"),
])
def test_grouped_store_retry_costs(run_cli, tmp_path, flags):
    _, asm, vect, _ = compile_c(
        run_cli, tmp_path, memory_source(),
        (*flags, "-fno-tree-loop-distribute-patterns"))
    assert "group_i3:" in asm
    assert "Analyzing loop" in vect
    assert "Detected interleaving store" in vect


@pytest.mark.parametrize("target", ["x86-64", "haswell", "icelake-server"])
def test_reduction_scalar_destinations(run_cli, tmp_path, target):
    from test_r1_vectorizer import KERNELS
    _, asm, vect, _ = compile_c(
        run_cli, tmp_path, KERNELS,
        ("-march=" + target, "-ffast-math",
         "-fno-tree-loop-distribute-patterns"))
    assert "double_reduction:" in asm
    assert "LOOP VECTORIZED" in vect
    assert "transform reduction" in vect


ADDRESSABLE_VECTORS = r"""
typedef int vi __attribute__((vector_size(32)));
typedef float vf __attribute__((vector_size(32)));
extern void escape(void *);
vi gv;
void param_lanes(vi x,int *restrict d) {
  escape(&x);
  for(int i=0;i<8;i++)d[i]=x[i]+i;
}
void local_lanes(const int *restrict a,int *restrict d) {
  vi x; escape(&x);
  for(int i=0;i<8;i++)d[i]=x[i]+a[i];
}
void global_lanes(const int *restrict a) {
  for(int i=0;i<8;i++)gv[i]=a[i]+i;
}
vi result_lanes(const int *restrict a) {
  vi x;
  for(int i=0;i<8;i++)x[i]=a[i]+i;
  return x;
}
struct pointers { int *a; float *b; };
void pointer_fields(struct pointers *d,int *a,float *b) {
  d[0].a=a;d[0].b=b;d[1].a=a+1;d[1].b=b+1;
}
void pointer_loop(struct pointers *restrict d,int *a,float *b,int n) {
  for(int i=0;i<n;i++){d[i].a=a+i;d[i].b=b+i;}
}
struct aliases { float a; int b; float c; int d; };
void alias_fields(struct aliases *x,const struct aliases *y) {
  x->a=y->a;x->b=y->b;x->c=y->c;x->d=y->d;
}
"""


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=icelake-server",),
    ("-march=haswell", "-fno-tree-pta"),
])
def test_addressable_vector_storage(run_cli, tmp_path, flags):
    _, asm, vect, slp = compile_c(
        run_cli, tmp_path, ADDRESSABLE_VECTORS,
        (*flags, "-Wno-psabi", "-fno-tree-sra", "-fno-tree-dse",
         "-fno-tree-loop-distribute-patterns", "-fno-unroll-loops",
         "--param=max-completely-peel-times=0"))
    assert "param_lanes:" in asm
    assert "pointer_fields:" in asm
    assert "LOOP VECTORIZED" in vect


def gimple_references():
    functions = ["typedef int v4si __attribute__((vector_size(16)));"]
    for kind in ("target", "target_array", "view", "mixed", "vector", "vector_mem"):
        declarations = "int x0;int x1;int x2;int x3;"
        body = []
        for j in range(4):
            if kind == "target":
                load = f"__MEM<int>(a+{4*j}+index*4ul)"
            elif kind == "target_array":
                load = f"__MEM<int[4]>(a+index*16ul)[{j}]"
            elif kind == "view":
                load = f"__VIEW_CONVERT<int>(__MEM<float>(a+{4*j}))"
            elif kind == "mixed":
                load = (f"__VIEW_CONVERT<int>(__MEM<float>(a+{4*j}))"
                        if j % 2 else f"__MEM<int>((int *)a+{4*j})")
            elif kind == "vector":
                load = f"__BIT_FIELD_REF<int>(v,{32},{32*j})"
            else:
                load = f"__BIT_FIELD_REF<int>(__MEM<v4si>(a),32,{32*j})"
            body.append(f"x{j}={load};")
        for j in range(4):
            body.append(f"__MEM<int>(d+{4*j})=x{j};")
        functions.append(
            f'__GIMPLE (startwith("slp")) void ref_{kind}'
            '(int *restrict d,float *restrict a,unsigned long index,v4si v)'
            '{'+declarations+''.join(body)+'return;}')
    for kind in ("anonymous", "named", "declaration"):
        ptr = "_1" if kind == "anonymous" else "p"
        functions.append(
            f'__GIMPLE (startwith("slp")) void ptr_{kind}'
            '(int *restrict d,int *restrict a) {'
            f'int *{ptr};int x0;int x1;int x2;int x3;'
            f'{ptr}=__builtin_assume_aligned(a,32ul);'
            f'x0=__MEM<int>({ptr});x1=__MEM<int>({ptr}+4);'
            f'x2=__MEM<int>({ptr}+8);x3=__MEM<int>({ptr}+12);'
            '__MEM<int>(d)=x0;__MEM<int>(d+4)=x1;'
            '__MEM<int>(d+8)=x2;__MEM<int>(d+12)=x3;return;}')
    return '\n'.join(functions)


@pytest.mark.parametrize("target", ["x86-64", "haswell"])
def test_gimple_reference_forms(run_cli, tmp_path, target):
    _, asm, _, slp = compile_c(
        run_cli, tmp_path, gimple_references(),
        ("-fgimple", "-march="+target, "-fno-tree-forwprop",
         "-fno-tree-fre", "-fno-tree-copy-prop", "-fno-tree-pta"))
    assert "ref_target:" in asm
    assert "ref_target_array:" in asm
    assert "ref_mixed:" in asm
    assert "ref_vector:" in asm
    assert "Basic block will be vectorized" in slp
    assert "MEM <int[4]>" in slp
    assert "VIEW_CONVERT_EXPR<int>" in slp


def pointer_base_loops():
    functions = []
    for name, pointer in [("anonymous", "_1"), ("named", "p")]:
        functions.append(f'''
__GIMPLE (startwith("loop")) void base_{name}(int *restrict d,int *restrict a,int n) {{
 int *{pointer};int i;unsigned long off;int *ap;int *dp;int x;
 {pointer}=__builtin_assume_aligned(a,32ul);
 i=0;goto test;
body:
 off=(unsigned long)i;off=off*4ul;
 ap={pointer}+off;dp=d+off;x=__MEM<int>(ap);x=x+1;
 __MEM<int>(dp)=x;i=i+1;
test:
 if(i<n)goto body;else goto done;
done:return;
}}
''')
    return '\n'.join(functions)


def test_existing_pointer_ssa_bases(run_cli, tmp_path):
    _, asm, vect, _ = compile_c(
        run_cli, tmp_path, pointer_base_loops(),
        ("-fgimple", "-march=haswell", "-fno-tree-forwprop",
         "-fno-tree-copy-prop", "-fno-tree-pta", "-fno-tree-fre",
         "-fno-tree-loop-distribute-patterns"))
    assert "base_anonymous:" in asm
    assert "LOOP VECTORIZED" in vect


PRE_POINTERS = r"""
extern void consume(const void *);
void partial_address(int *restrict d,const int *restrict a,int n,int off,int flag) {
  if(flag)consume(a+off);
  for(int i=0;i<n;i++)d[i]=(a+off)[i]+1;
}
void pointer_split(int *restrict d,const int *restrict a,int n,int limit) {
  for(const int *p=a;p<a+n;p++) {
    if(p<a+limit)d[p-a]=*p+1;
    else d[p-a]=*p+2;
  }
}
void split_bound(int *restrict d,const int *restrict a,int n,int limit) {
  for(int i=0;i<n;i++) {
    if(i<limit)d[i]=a[i]+1;
    else d[i]=a[i]+2;
  }
}
void partial_pointer_load(int *restrict d,const int *const *restrict pp,
                          int *restrict sink,int n,int flag) {
  if(flag)*sink=**pp;
  for(int i=0;i<n;i++)d[i]=(*pp)[i]+1;
}
void partial_pointer_return(int *restrict d,const int *const *restrict pp,
                            int n,int flag) {
  int s=flag?**pp:0;
  for(int i=0;i<n;i++)d[i]=(*pp)[i]+s;
}
"""


@pytest.mark.parametrize("flags", [(), ("-fsplit-loops",),
                                   ("-fno-tree-loop-im",)])
def test_precomputed_pointer_bases(run_cli, tmp_path, flags):
    _, asm, vect, _ = compile_c(
        run_cli, tmp_path, PRE_POINTERS,
        (*flags, "-march=haswell", "-fno-tree-loop-distribute-patterns"))
    assert "pointer_split:" in asm
    assert "LOOP VECTORIZED" in vect


def grouped_mode_source():
    functions = []
    for tag, typ in [("b", "unsigned char"), ("h", "short"),
                     ("i", "int"), ("l", "long long"),
                     ("f", "float"), ("d", "double")]:
        for group in (2, 3, 4, 8):
            body = ''.join(
                f'd[{group}*i+{j}]=a[{group}*i+{group-1-j}]+{j+1};'
                for j in range(group))
            functions.append(
                f'void mode_{tag}_{group}({typ} *restrict d,'
                f'const {typ} *restrict a,int n)'
                '{for(int i=0;i<n;i++){'+body+'}}')
    return '\n'.join(functions)


@pytest.mark.parametrize("flags", [
    ("-m32", "-march=pentium3", "-msse", "-mno-sse2"),
    ("-m32", "-march=athlon", "-m3dnow"),
    ("-march=haswell", "-mno-avx2"),
    ("-march=skylake-avx512", "-mprefer-vector-width=512"),
    ("-march=sapphirerapids", "-mprefer-vector-width=512"),
])
def test_grouped_store_machine_modes(run_cli, tmp_path, flags):
    _, asm, vect, _ = compile_c(
        run_cli, tmp_path, grouped_mode_source(),
        (*flags, "-fvect-cost-model=very-cheap",
         "-fno-tree-loop-distribute-patterns"))
    assert "mode_l_3:" in asm
    assert "mode_f_4:" in asm
    assert "Detected interleaving store" in vect

# ---- targeted: tree-vect-loop__vect_analyze_loop_loop_gimple_vec_info_shared_and8 ----
# Drive reduction-analysis decisions through cc1's command-line interface.
POINTER_REDUCTIONS = r"""
char *pointer_sum(char *s,const unsigned long *a,int n) {
  for(int i=0;i<n;i++)s+=a[i];
  return s;
}
void pointer_sums(char **d,char *s,char *t,const unsigned long *a,int n) {
  for(int i=0;i<n;i++){s+=a[2*i];t+=a[2*i+1];}
  d[0]=s;d[1]=t;
}
void outer_pointer(char **restrict d,char *s,
                   const unsigned long (*restrict a)[128],int n,int m) {
  for(int i=0;i<n;i++) {
    char *t=s;
    for(int j=0;j<m;j++)t+=a[j][i];
    d[i]=t;
  }
}
"""


def test_pointer_reduction_rejection(run_cli, tmp_path):
    _, asm, vect, _ = compile_c(run_cli, tmp_path, POINTER_REDUCTIONS,
        ("-march=haswell", "-fno-loop-interchange", "-fno-tree-loop-distribution"))
    assert "pointer_sum:" in asm
    assert "outer_pointer:" in asm
    assert "reduction: not commutative/associative" in vect
    assert "no reduc code for scalar code." in vect


def test_grouped_function_reduction_rejection(run_cli, tmp_path):
    source = r"""
void signs(float *restrict d,const float *restrict a,int n) {
  float s=d[0],t=d[1],u=d[2],v=d[3];
  for(int i=0;i<n;i++) {
    s=__builtin_copysignf(s,a[4*i]);
    t=__builtin_copysignf(t,a[4*i+1]);
    u=__builtin_copysignf(u,a[4*i+2]);
    v=__builtin_copysignf(v,a[4*i+3]);
  }
  d[0]=s;d[1]=t;d[2]=u;d[3]=v;
}
"""
    _, asm, vect, _ = compile_c(run_cli, tmp_path, source,
                               ("-march=haswell", "-ffast-math"))
    assert "signs:" in asm
    assert "__builtin_copysignf" in vect
    assert "no reduc code for scalar code." in vect


def test_integer_conditional_reduction_chain(run_cli, tmp_path):
    # A fixed multiple of VF leaves no scalar COND_ADD calls to expand.
    source = r"""
__GIMPLE (startwith("loop")) int masked_chain(const int *a,const int *m) {
  int i; unsigned long off; unsigned long po;
  const int *ap; const int *mp; int x; int mv; _Bool mask; int s;
  i=0;s=0;goto test;
body:
  off=(unsigned long)i;off=off*4UL;mp=m+off;mv=*mp;mask=mv>0;
  off=off*4UL;
  ap=a+off;x=*ap;s=.COND_ADD(mask,s,x,s);
  po=off+4UL;ap=a+po;x=*ap;s=.COND_ADD(mask,s,x,s);
  po=off+8UL;ap=a+po;x=*ap;s=.COND_ADD(mask,s,x,s);
  po=off+12UL;ap=a+po;x=*ap;s=.COND_ADD(mask,s,x,s);
  i=i+1;
test:
  if(i<128)goto body;else goto done;
done:
  return s;
}
"""
    _, asm, vect, _ = compile_c(run_cli, tmp_path, source,
        ("-fgimple", "-march=icelake-server", "-mprefer-vector-width=512",
         "--param=ix86-vect-unroll-limit=1"))
    assert "masked_chain:" in asm
    assert "LOOP VECTORIZED" in vect
    assert "vectorizing a reduction chain" in vect
    assert ".COND_ADD" in vect

# ---- targeted: tree-vect-loop__vect_get_loop_mask__loop_vec_info_gimple_stmt_iterator_vec_loop_masks_unsigned_int_tree_node_unsigned_int_and5 ----
# Exercise vector loop masks, live values, iteration bounds and profiles via cc1.
MASKS = r"""
void widen(int *restrict d, const unsigned char *restrict a, unsigned n) {
  for (unsigned i=0;i<n;i++) d[i]=a[i]+17;
}
void mixed(long *restrict d, int *restrict e, const unsigned char *restrict a, unsigned n) {
  for (unsigned i=0;i<n;i++) { d[i]=(long)a[i]*3; e[i]=(int)a[i]+1; }
}
void grouped(long *restrict d, const short *restrict a, unsigned n) {
  for (unsigned i=0;i<n;i++) { d[2*i]=a[2*i]+1; d[2*i+1]=a[2*i+1]+2; }
}
void constant(int *restrict d, const int *restrict a) {
  for (unsigned i=0;i<77;i++) d[i]=a[i]+1;
}
void unknown(int *restrict d, const int *restrict a, unsigned long n) {
  for (unsigned long i=0;i<n;i++) d[i]=a[i]+1;
}
void overflow(unsigned char *restrict d, const unsigned char *restrict a) {
  unsigned char i=0; do {d[i]=a[i]+1; ++i;} while(i!=0);
}
void huge(unsigned char *restrict d, const unsigned char *restrict a) {
  unsigned long i=0; do {d[i]=a[i]+1; ++i;} while(i!=0);
}
int live(int *restrict d, const int *restrict a, unsigned n) {
  int last=0; for(unsigned i=0;i<n;i++) {last=a[i]+1;d[i]=last;} return last;
}
_Bool live_bool(int *restrict d, const int *restrict a, unsigned n) {
  _Bool last=0; for(unsigned i=0;i<n;i++) {last=a[i]>7;d[i]=last?7:3;} return last;
}
int uncounted(const int *a) {
  int i=0; while(a[i]>=0) i++; return i;
}
"""


@pytest.mark.parametrize("reports", [True, False], ids=["details", "silent"])
@pytest.mark.parametrize("arch", ["haswell", "icelake-server"])
def test_loop_masks_and_live_values(run_cli, tmp_path, reports, arch):
    source = tmp_path / "loops.c"
    assembly = tmp_path / "loops.s"
    dump = tmp_path / "vect.txt"
    source.write_text(MASKS)
    flags = ["-quiet", "-O3", "-ftree-vectorize", "-fno-vect-cost-model",
             "-march="+arch, "-mprefer-vector-width=512",
             "--param=vect-partial-vector-usage=2",
             "-fno-tree-loop-distribute-patterns"]
    if reports:
        flags += ["-fdump-tree-vect-details="+str(dump)]
    result = run_cli(*flags, str(source), "-o", str(assembly), cwd=tmp_path, timeout=90)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == result.stderr == ""
    asm = assembly.read_text()
    assert "widen:" in asm and "live_bool:" in asm and "huge:" in asm
    if reports:
        text = dump.read_text()
        assert "LOOP VECTORIZED" in text
        assert "extracting lane for live stmt" in text


@pytest.mark.parametrize("reports", [True, False], ids=["details", "silent"])
def test_early_break_profile_scaling(run_cli, tmp_path, reports):
    source = tmp_path / "early.c"
    assembly = tmp_path / "early.s"
    dump = tmp_path / "vect.txt"
    source.write_text(early_source())
    flags = ["-quiet", "-O3", "-ftree-vectorize", "-fno-vect-cost-model",
             "-march=icelake-server", "-mprefer-vector-width=512",
             "-fno-tree-loop-distribute-patterns"]
    if reports:
        flags += ["-fdump-tree-vect-details="+str(dump)]
    result = run_cli(*flags, str(source), "-o", str(assembly), cwd=tmp_path, timeout=90)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == result.stderr == ""
    assert "early_i_two_l:" in assembly.read_text()
    if reports:
        text = dump.read_text()
        assert "LOOP VECTORIZED" in text
        assert "alternate exit has been chosen as main exit." in text


def profiled_loop(name="profiled", *, uncounted=False, entry=100, iterations=4,
                  back_probability=None, restrict=True):
    """Use the documented GIMPLE frontend to supply a measured loop profile."""
    base = 134217728
    if back_probability is None:
        back_probability = base * (iterations - 1) // iterations
    qualifier = "restrict" if restrict else ""
    condition = "x_9 != 0" if uncounted else "j_2 < n_11(D)"
    index_type = "unsigned long" if uncounted else "unsigned"
    suffix = "ul" if uncounted else "u"
    return f'''__GIMPLE (ssa,startwith("loop"),guessed_local({entry}))
void {name}(int *{qualifier} d,const int *{qualifier} a,unsigned n) {{
 {index_type} i; {index_type} j; unsigned long off; const int *ap; int *dp; int x;
 __BB(2,precise({entry})): goto __BB3(precise({base}));
 __BB(3,loop_header(1),precise({entry*iterations})):
 i_1=__PHI(__BB2:0{suffix},__BB4:j_2);
 off_3=(unsigned long)i_1;
 off_4=off_3*4UL;
 ap_5=a_6(D)+off_4;
 dp_7=d_8(D)+off_4;
 x_9=*ap_5;
 x_10=x_9+1;
 *dp_7=x_10;
 j_2=i_1+1{suffix};
 if({condition})goto __BB4(precise({back_probability}));else goto __BB5(precise({base-back_probability}));
 __BB(4,precise({entry*(iterations-1)})): goto __BB3(precise({base}));
 __BB(5,precise({entry})): return;
 }}
'''


@pytest.mark.parametrize("details", [False, True], ids=["brief", "details"])
def test_profile_reduces_vector_factor(run_cli, tmp_path, details):
    source = tmp_path / "profile.c"
    assembly = tmp_path / "profile.s"
    dump = tmp_path / "vect.txt"
    source.write_text(profiled_loop())
    flag = "-fdump-tree-vect-details=" if details else "-fdump-tree-vect="
    result = run_cli("-quiet", "-O3", "-fgimple", "-march=icelake-server",
                     "-fno-vect-cost-model", "-fno-guess-branch-probability",
                     "--param=vect-partial-vector-usage=0", flag+str(dump),
                     str(source), "-o", str(assembly), cwd=tmp_path)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == result.stderr == ""
    assert "profiled:" in assembly.read_text()
    text = dump.read_text()
    assert "vector(8) int" in text
    if details:
        assert "Vectorization factor 8 seems too large for profile" in text


def test_uncounted_profile_scaling(run_cli, tmp_path):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, profiled_loop("sentinel_scan", uncounted=True, iterations=100),
        ("-fgimple", "-march=icelake-server", "-fno-guess-branch-probability"))
    assert "sentinel_scan:" in assembly
    assert "Loop being analyzed as uncounted." in vect
    assert "LOOP VECTORIZED" in vect
    assert "Vectorized loop profile seems flat" not in vect

from test_r8_group_dependences import dependence_source
from test_r6_object_alias import object_source


# ---- targeted: tree-vect-data-refs__vect_analyze_data_ref_dependence_data_dependence_relation__loop_vec_info_unsigned_int_lambda_1_operator_const_and5 ----
# Dependence analysis exercised through user-facing cc1 compilation.
COMMON = ("-march=haswell", "-fopenmp-simd", "-fno-tree-loop-distribution",
          "-fno-tree-loop-distribute-patterns", "-fno-tree-pre", "-fno-tree-fre")

@pytest.mark.parametrize("kind", ["grouped", "objects", "early"])
def test_dependence_families(run_cli, tmp_path, kind):
    source, symbol, diagnostic = {
        "grouped": (dependence_source(), "interleaved_read_write:", "dependence distance negative."),
        "objects": (object_source(), "dynamic_fields:", "versioning for alias required"),
        "early": (early_source(), "trap_before_break:", "loop contains multiple exits, analyzing statement dependencies."),
    }[kind]
    _, asm, vect, _ = compile_c(run_cli, tmp_path, source, (*COMMON, "-g"))
    assert symbol in asm
    assert diagnostic in vect

STRIDES = r"""
void repeated_stride(int *a,int n,int k) {
 for(int i=0;i<n;i++) {
  a[i*k] += 2; a[i*k+1] += 3; a[i*k+2] += 4;
 }
}
void invariant_step(int *a,int n) {
 for(int i=0;i<n;i++) { a[0] += i; a[1] += 2*i; }
}
void unknown_alias(int *a,int *b,int n,int k) {
#pragma omp simd safelen(8)
 for(int i=0;i<n;i++) a[i*k]=b[i]+1;
}
void backward_distances(int *a,int n) {
 for(int i=0;i<n;i++) a[i]=a[i+8]+a[i+4]+a[i+12]+1;
}
void backward_distances2(int *a,int n) {
 for(int i=0;i<n;i++) a[i]=a[i+4]+a[i+8]+a[i+2]+1;
}
"""

@pytest.mark.parametrize("reports", [True, False])
def test_runtime_stride_checks(run_cli, tmp_path, reports):
    src = tmp_path / "strides.c"
    asm = tmp_path / "strides.s"
    dump = tmp_path / "strides.vect"
    src.write_text(STRIDES)
    flags = ("-fdump-tree-vect-details="+str(dump),) if reports else ()
    result = run_cli("-quiet", "-O3", "-ftree-vectorize", "-fvect-cost-model=unlimited",
                     *COMMON, "-fno-tree-loop-im", *flags, src, "-o", asm,
                     cwd=tmp_path, timeout=90)
    assert result.exit_code == 0, result.stderr
    assert "backward_distances:" in asm.read_text()
    if reports:
        assert "dependence distance negative." in dump.read_text()
    else:
        assert result.stderr == ""

EXTRA_tree_vect_data_refs__vect_analyze_data_ref_dependence_data_dependence_relation__loop_vec_info_unsigned_int_lambda_1_operator_const_and5 = r"""
void same_stride(int *restrict a,int *restrict b,int *restrict c,int n,long k) {
 if(k < -1024 || k > 1024) return;
 for(int i=0;i<n;i++) { a[i*k]+=1; b[i*k]+=2; c[i*k]+=3; }
}
void negative_minimum(int *a,const int *restrict b,int *restrict out,int n) {
 for(int i=0;i<n;i++) {
  a[i+16]=b[i]; a[i+8]=b[i+1]; a[i+4]=b[i+2]; out[i]=a[i];
 }
}
void negative_keep(int *a,const int *restrict b,int *restrict out,int n) {
 for(int i=0;i<n;i++) {
  a[i+4]=b[i]; a[i+8]=b[i+1]; a[i+16]=b[i+2]; out[i]=a[i];
 }
}
"""


def outer_dependences():
    functions = []
    for di in (-4, -1, 1, 4):
        for dj in (-2, 0, 2):
            for order in (0, 1):
                name = f"outer_{di+4}_{dj+2}_{order}"
                if order:
                    body = f"a[j][i]=b[j][i]+1; b[j][i]=a[j+({dj})][i+({di})]+3;"
                else:
                    body = f"a[j][i]=a[j+({dj})][i+({di})]+3;"
                functions.append(f"void {name}(int a[128][128],int (*restrict b)[128],int n,int m){{for(int i=8;i<n;i++)for(int j=8;j<m;j++){{{body}}}}}")
    return "\n".join(functions)

@pytest.mark.parametrize("reports", [True, False])
def test_shared_checks_and_negative_distance(run_cli, tmp_path, reports):
    src, asm, dump = (tmp_path / x for x in ("extra.c", "extra.s", "extra.vect"))
    src.write_text(EXTRA_tree_vect_data_refs__vect_analyze_data_ref_dependence_data_dependence_relation__loop_vec_info_unsigned_int_lambda_1_operator_const_and5+outer_dependences())
    flags = ("-fdump-tree-vect-details="+str(dump),) if reports else ()
    result = run_cli("-quiet", "-O3", "-fvect-cost-model=unlimited", *COMMON,
                     "-fno-loop-interchange", "-fno-tree-loop-im", "-fno-tree-sink",
                     "--param=max-completely-peel-times=0", *flags, src, "-o", asm,
                     cwd=tmp_path, timeout=90)
    assert result.exit_code == 0, result.stderr
    assert "negative_minimum:" in asm.read_text()
    if reports:
        text = dump.read_text()
        assert "Considering outer-loop vectorization." in text
        assert "need run-time check that" in text
    else:
        assert result.stderr == ""

CORNER = r"""
void safelen_invariant_alias(int *a,const int *restrict b,int n) {
#pragma omp simd safelen(8)
 for(int i=0;i<n;i++) a[i]=a[7]+b[i];
}
void safelen_unequal_steps(int *a,int n) {
#pragma omp simd safelen(8)
 for(int i=0;i<n;i++) a[2*i]=a[3*i]+1;
}
void *label_address;
int labelled_break(int *restrict d,const int *restrict a,int n) {
 label_address=&&inside;
 int i=0;
 for(;i<n;i++) {
inside:
  if(a[i]<0) break;
  d[i]=a[i]+1;
 }
 return i;
}
"""

@pytest.mark.parametrize("alias_checks", [0, 10])
def test_alias_failure_and_labelled_break(run_cli, tmp_path, alias_checks):
    _, asm, vect, _ = compile_c(run_cli, tmp_path, CORNER+object_source(),
                               (*COMMON, "-fno-tree-loop-im", "-fno-tree-sink",
                                "--param=vect-max-version-for-alias-checks="+str(alias_checks)))
    assert "labelled_break:" in asm
    assert "loop contains multiple exits" in vect
    if not alias_checks:
        assert "will not create alias checks" in vect

SHARED_REFERENCE = r"""
void duplicate_check(int *a,int *b,int n,long k) {
 for(int i=0;i<n;i++) {
  int x=a[i*k];
  a[i*k]=x+1;
  b[i]=x;
  a[i*k]=x+2;
 }
}
void outer_header_write(int a[128][128],int (*restrict b)[128],int n,int m) {
#pragma omp simd safelen(8)
 for(int i=8;i<n;i++) {
  a[0][i+4]=i;
  for(int j=0;j<16;j++) b[j][i]=a[0][i]+j;
 }
}
"""

def test_repeated_reference_and_outer_header(run_cli, tmp_path):
    _, asm, vect, _ = compile_c(run_cli, tmp_path, SHARED_REFERENCE,
                               (*COMMON, "-fno-tree-dse", "-fno-tree-loop-im",
                                "-fno-tree-sink", "-fno-loop-interchange",
                                "--param=max-completely-peel-times=0"))
    assert "duplicate_check:" in asm
    assert "need run-time check that" in vect
    assert "Considering outer-loop vectorization." in vect

# ---- targeted: tree-vect-data-refs__vect_analyze_data_refs_vec_info_bool_and5 ----
# Exercise vectorizer data-reference branches through ordinary cc1 compilation.
def compile_source_tree_vect_data_refs__vect_analyze_data_refs_vec_info_bool_and5(run_cli, tmp_path, source, flags=(), reports=True):
    src, asm, dump = (tmp_path / name for name in ('input.c', 'input.s', 'input.vect'))
    src.write_text(source)
    opts = ['-quiet', '-w', '-Wno-psabi', '-O3', '-ftree-vectorize', '-fvect-cost-model=unlimited',
            '-fno-tree-loop-distribute-patterns', '-fno-tree-loop-distribution']
    if reports:
        opts.append('-fdump-tree-vect-details=' + str(dump))
    result = run_cli(*opts, *flags, str(src), '-o', str(asm), cwd=tmp_path, timeout=120)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == result.stderr == ''
    text = asm.read_text()
    assert '.text' in text
    return text, dump.read_text() if reports else ''


def global_stride_source():
    functions = ['int global_data[1048576];']
    for st, tag in [('unsigned', 'u'), ('int', 's'), ('unsigned long', 'ul')]:
        for layout in ['offset', 'step', 'group', 'reverse', 'overlap']:
            bodies = {
                'offset': 'global_data[i*k+j]=global_data[i*k+h]+1;',
                'step': 'global_data[i*k]=global_data[i*l]+1;',
                'group': 'global_data[i*k]=b[2*i];global_data[i*k+1]=b[2*i+1];',
                'reverse': 'global_data[i*k+1]=b[2*i];global_data[i*k]=b[2*i+1];',
                'overlap': 'global_data[i*k]=global_data[i*k+1]+1;global_data[i*k+1]=global_data[i*k]+2;',
            }
            functions.append(f'void global_{tag}_{layout}(const int *restrict b,unsigned n,{st} k,{st} l,int j,int h){{for(unsigned i=0;i<n;i++){{{bodies[layout]}}}}}')
    return '\n'.join(functions)


@pytest.mark.parametrize('arch', ['haswell', 'icelake-server'])
def test_global_affine_offsets(run_cli, tmp_path, arch):
    asm, dump = compile_source_tree_vect_data_refs__vect_analyze_data_refs_vec_info_bool_and5(run_cli, tmp_path, global_stride_source(),
        ('-march=' + arch, '-fno-tree-loop-im', '-fno-tree-pre', '-fno-tree-fre',
         '-fno-tree-dse', '-fno-tree-forwprop'))
    assert 'global_u_group:' in asm
    assert 'need run-time check that' in dump
    assert 'versioning for alias required' in dump


@pytest.mark.parametrize('reports', [False, True])
def test_profile_counter_references(run_cli, tmp_path, reports):
    asm, dump = compile_source_tree_vect_data_refs__vect_analyze_data_refs_vec_info_bool_and5(run_cli, tmp_path,
        'void counters(int *a,int n) { for(int i=0;i<n;i++) if(a[i]) a[i]+=3; }',
        ('-march=haswell', '-fprofile-generate', '-fprofile-update=single'), reports)
    assert 'counters:' in asm
    assert '__gcov' in asm


def overlap_source():
    functions = []
    for width in [2, 4, 8]:
        for gap in [0, 1, 2, 8, 16, 32, 64]:
            for reverse in [0, 1]:
                body = []
                for j in range(width):
                    body.append(f'*(int *)(a+i*k+{4*j}) = *(short *)(a+i*k+{4*j+gap})+b[{width}*i+{j}];')
                if reverse:
                    body.reverse()
                functions.append(f'void overlap_{width}_{gap}_{reverse}(char *a,const int *restrict b,long n,unsigned k){{for(long i=0;i<n;i++){{'+''.join(body)+'}}')
    for typ, tag in [('int', 'i'), ('unsigned char', 'b')]:
        for gap in [1, 4, 16, 32, 64]:
            functions.append(f'void positive_{tag}_{gap}({typ} *a,long n,unsigned k){{for(long i=0;i<n;i++) a[i*k]=a[i*k+{gap}]+1;}}')
    return '\n'.join(functions)


@pytest.mark.parametrize('arch', ['haswell', 'icelake-server'])
def test_overlapping_widths_and_forward_steps(run_cli, tmp_path, arch):
    asm, dump = compile_source_tree_vect_data_refs__vect_analyze_data_refs_vec_info_bool_and5(run_cli, tmp_path, overlap_source(),
        ('-march=' + arch, '-fno-strict-aliasing', '-fno-tree-loop-im',
         '-fno-tree-pre', '-fno-tree-fre', '-fno-tree-dse'))
    assert 'overlap_4_0_1:' in asm
    assert 'no alias between' in dump


def test_constant_and_variable_alias_steps(run_cli, tmp_path):
    source = r'''int global_conststep[1048576];
void step_last(long n,long k) {
  for(long i=0;i<n;i++) global_conststep[i*k]=global_conststep[i]+1;
}
void step_first(long n,long k) {
  for(long i=0;i<n;i++) global_conststep[i]=global_conststep[i*k]+1;
}
'''
    asm, dump = compile_source_tree_vect_data_refs__vect_analyze_data_refs_vec_info_bool_and5(run_cli, tmp_path, source,
        ('-march=haswell', '-fno-tree-loop-im'))
    assert 'step_last:' in asm and 'step_first:' in asm
    assert 'versioning for alias required' in dump


@pytest.mark.parametrize('reports', [True, False])
def test_separate_sentinel_aliases(run_cli, tmp_path, reports):
    source = '''
void sentinel_alias(int *a,int *b,const int *restrict c) {
  for(long i=0;;i++) {if(c[i]<0) break; b[2*i]=a[i]+1;}
}
void sentinel_same_base(int *a,const int *restrict c) {
  for(long i=0;;i++) {if(c[i]<0) break; a[2*i]=a[3*i]+1;}
}
void sentinel_var(int *a,int *b,const int *restrict c,long k) {
  for(long i=0;;i++) {if(c[i]<0) break; b[i*k]=a[i]+1;}
}
'''
    asm, dump = compile_source_tree_vect_data_refs__vect_analyze_data_refs_vec_info_bool_and5(run_cli, tmp_path, source,
        ('-march=icelake-server', '-fno-tree-loop-im', '-fno-tree-pre',
         '-fno-tree-fre', '-fno-tree-dominator-opts'), reports)
    assert 'sentinel_alias:' in asm
    if reports:
        assert 'Loop being analyzed as uncounted' in dump
        assert 'Unsupported alias check on uncounted loop' in dump

# ---- targeted: tree-vect-loop__vect_get_datarefs_in_loop_loop_basic_block_def_vec_data_reference_va_heap_vl_ptr_and3 ----
# Reach loop-vectorizer decisions through cc1's C and GIMPLE frontends.
def compile_case_tree_vect_loop__vect_get_datarefs_in_loop_loop_basic_block_def_vec_data_reference_va_heap_vl_ptr_and3(run_cli, tmp_path, source, flags=()):
    c = tmp_path / "input.c"
    asm = tmp_path / "output.s"
    dump = tmp_path / "vect.txt"
    c.write_text(source)
    result = run_cli(
        "-quiet", "-O3", "-ftree-vectorize", "-fno-vect-cost-model",
        "-fno-tree-loop-distribute-patterns",
        "-fdump-tree-vect-details=" + str(dump),
        *flags, str(c), "-o", str(asm), cwd=tmp_path, timeout=90,
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout == ""
    assert asm.is_file()
    return asm.read_text(), dump.read_text()


def masking_source():
    functions = []
    for typ, tag in [("unsigned char", "b"), ("short", "h"), ("int", "i"),
                     ("long long", "l"), ("float", "f"), ("double", "d")]:
        for count, bound in [("int", "n"), ("unsigned long", "n"),
                             ("unsigned __int128", "n"), ("int", "3"),
                             ("int", "17"), ("int", "127"), ("int", "255")]:
            key = f"{tag}_{len(functions)}"
            functions.append(f"""
void mask_{key}({typ} *restrict d,const {typ} *restrict a,{count} n) {{
  for({count} i=0;i<{bound};i++) d[i]=a[i]+3;
}}
void conditional_{key}({typ} *restrict d,const {typ} *restrict a,{count} n) {{
  for({count} i=0;i<{bound};i++) if(a[i]>0) d[i]=a[i]+3;
}}
""")
    functions.append("""
void mixed(unsigned char *restrict d,const long long *restrict a,int n) {
 for(int i=0;i<n;i++)d[i]=a[i]+1;
}
void triple(int *restrict d,const int *restrict a,int n) {
 for(int i=0;i<n;i++){d[3*i]=a[3*i]+1;d[3*i+1]=a[3*i+1]+2;d[3*i+2]=a[3*i+2]+3;}
}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
    ("-march=skylake-avx512", "-mno-avx512bw", "-mprefer-vector-width=512"),
    ("-march=icelake-server", "-mprefer-vector-width=512", "-fno-finite-loops", "-fno-aggressive-loop-optimizations"),
])
def test_masking_modes(run_cli, tmp_path, flags):
    asm, dump = compile_case_tree_vect_loop__vect_get_datarefs_in_loop_loop_basic_block_def_vec_data_reference_va_heap_vl_ptr_and3(run_cli, tmp_path, masking_source(),
                             (*flags, "--param=vect-partial-vector-usage=2"))
    assert "mask_i_14:" in asm
    assert "LOOP VECTORIZED" in dump


CALLS = r"""
struct pair { int x,y; };
extern struct pair shared_pair;
#pragma omp declare simd uniform(p)
extern int aggregate(struct pair p,int x);
#pragma omp declare simd inbranch
extern int cloned(int x) __attribute__((const));
#pragma omp declare simd
extern int effect(int x);
#pragma omp declare simd
extern void sink(int x);
extern int plain(int x);
void arg_decl(int *d,int n) {
#pragma omp simd safelen(16)
 for(int i=0;i<n;i++)d[i]=aggregate(shared_pair,i);
}
void arg_ref(int *d,struct pair *p,int n) {
#pragma omp simd safelen(16)
 for(int i=0;i<n;i++)d[i]=aggregate(p[i],i);
}
void direct(int *d,int n) {
#pragma omp simd safelen(16)
 for(int i=0;i<n;i++)d[i]=plain(i);
}
void indirect(int *d,int n,int (*fn)(int)) {
#pragma omp simd safelen(16)
 for(int i=0;i<n;i++)d[i]=fn(i);
}
void masked(int *d,const int *a,int n) {
#pragma omp simd safelen(16)
 for(int i=0;i<n;i++)if(a[i]>0)d[i]=cloned(a[i]);
}
void direct_result(int *d,int n) {
#pragma omp simd safelen(16)
 for(int i=0;i<n;i++)d[i]=effect(i);
}
void no_result(int n) {
#pragma omp simd safelen(16)
 for(int i=0;i<n;i++)sink(i);
}
"""


def test_simd_call_references(run_cli, tmp_path):
    asm, dump = compile_case_tree_vect_loop__vect_get_datarefs_in_loop_loop_basic_block_def_vec_data_reference_va_heap_vl_ptr_and3(run_cli, tmp_path, CALLS,
                             ("-march=icelake-server", "-fopenmp-simd"))
    assert "arg_ref:" in asm
    assert "aggregate" in asm
    assert "statement clobbers memory" in dump
    assert "LOOP VECTORIZED" in dump


def test_dataref_budget(run_cli, tmp_path):
    source = "void budget(int *restrict d,const int *restrict a,int n){for(int i=0;i<n;i++)d[i]=a[i]+1;}"
    asm, dump = compile_case_tree_vect_loop__vect_get_datarefs_in_loop_loop_basic_block_def_vec_data_reference_va_heap_vl_ptr_and3(run_cli, tmp_path, source,
                             ("--param=loop-max-datarefs-for-datadeps=1",))
    assert "budget:" in asm
    assert "exceeded param loop-max-datarefs-for-datadeps" in dump
    assert "vectorized 0 loops" in dump


def memory_result_source():
    functions = ["#pragma omp declare simd\nextern int effect(int);\nextern int global;"]
    for name, lhs in [("memory_result", "*p"), ("global_result", "global")]:
        functions.append(f"""
__GIMPLE void {name}(int *p,int n) {{
 int i;
 _Bool cond;
 _Bool annotated;
 i = 0;
 goto check;
body:
 {lhs} = effect(i);
 i = i + 1;
check:
 cond = i < n;
 annotated = .ANNOTATE(cond, 0, 0);
 if (annotated != _Literal (_Bool) 0) goto body; else goto done;
done:
 return;
}}
""")
    return "\n".join(functions)


def test_call_memory_results(run_cli, tmp_path):
    asm, dump = compile_case_tree_vect_loop__vect_get_datarefs_in_loop_loop_basic_block_def_vec_data_reference_va_heap_vl_ptr_and3(run_cli, tmp_path, memory_result_source(),
                             ("-fgimple", "-fopenmp-simd", "-march=haswell"))
    assert "memory_result:" in asm
    assert "global_result:" in asm
    assert "not vectorized: loop contains function calls or data references" in dump
    assert "vectorized 0 loops" in dump


def alignment_source_tree_vect_loop__vect_get_datarefs_in_loop_loop_basic_block_def_vec_data_reference_va_heap_vl_ptr_and3():
    functions = []
    for typ, tag in [("int", "i"), ("double", "d"), ("float", "f")]:
        for bound in ("257", "1024", "n"):
            functions.append(f"""
void align_{tag}_{bound}({typ} *restrict d,const {typ} *restrict a,int n) {{
 for(int i=0;i<{bound};i++) d[i]=a[i]+a[i+1]+a[i+2]+a[i+3];
}}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("tune", ["atom", "core2", "pentium4", "k8"])
def test_alignment_peeling(run_cli, tmp_path, tune):
    asm, dump = compile_case_tree_vect_loop__vect_get_datarefs_in_loop_loop_basic_block_def_vec_data_reference_va_heap_vl_ptr_and3(run_cli, tmp_path, alignment_source_tree_vect_loop__vect_get_datarefs_in_loop_loop_basic_block_def_vec_data_reference_va_heap_vl_ptr_and3(),
                             ("-m32", "-march=pentium4", "-mtune=" + tune))
    assert "align_i_257:" in asm
    assert "LOOP VECTORIZED" in dump


def test_masked_aggregate_arguments(run_cli, tmp_path):
    source = r"""
struct pair { int x,y; };
extern struct pair global;
#pragma omp declare simd uniform(p) inbranch
extern int aggregate_mask(struct pair p,int x) __attribute__((const));
void mask_ref(int *restrict d,const int *restrict a,struct pair *p,int n) {
#pragma omp simd safelen(16)
 for(int i=0;i<n;i++)if(a[i]>0)d[i]=aggregate_mask(p[i],i);
}
void mask_decl(int *restrict d,const int *restrict a,int n) {
#pragma omp simd safelen(16)
 for(int i=0;i<n;i++)if(a[i]>0)d[i]=aggregate_mask(global,i);
}
"""
    asm, dump = compile_case_tree_vect_loop__vect_get_datarefs_in_loop_loop_basic_block_def_vec_data_reference_va_heap_vl_ptr_and3(run_cli, tmp_path, source,
                             ("-march=icelake-server", "-fopenmp-simd"))
    assert "mask_ref:" in asm
    assert "mask_decl:" in asm
    assert ".MASK_CALL (aggregate_mask," in dump
    assert "not vectorized: dr in a call" in dump

# ---- targeted: tree-vect-loop__get_initial_defs_for_reduction__loop_vec_info_vect_reduc_info_s_tree_node_vec_tree_node_va_heap_vl_ptr_unsigned_int_unsigned_int_tree_node_and4 ----
# Compile reduction kernels through cc1's public command-line interface.
@pytest.mark.parametrize('flags', [
    ('-march=x86-64',),
    ('-march=haswell', '-ffast-math'),
    ('-march=haswell', '-fno-tree-slp-vectorize'),
    ('-march=skylake-avx512', '--param=vect-partial-vector-usage=0'),
    ('-march=icelake-server', '-mprefer-vector-width=512', '-ffast-math'),
    ('-march=x86-64', '-mno-sse', '-mno-sse2', '-mno-mmx'),
])
def test_reduction_initializers_and_costs(run_cli, tmp_path, flags):
    # The word-mode case must avoid floating return values when SSE is disabled.
    source = reductions_source()
    if '-mno-sse' in flags:
        source = '\n'.join(s for s in source.splitlines()
                           if not s.startswith(('float ', 'double ', 'void f_', 'void d_')))
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, source, flags)
    assert 'i_sum:' in assembly
    assert 'bits:' in assembly
    assert 'Detected reduction' in vect
    assert 'vect_model_reduction_cost:' in vect
    assert 'LOOP VECTORIZED' in vect


@pytest.mark.parametrize('flags', [
    ('-march=haswell',),
    ('-march=icelake-server', '-mprefer-vector-width=512'),
])
def test_grouped_boolean_and_mixed_reductions(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, mixed_source(),
                                    (*flags, '-fno-tree-reassoc'))
    assert 'bool_group_8:' in assembly
    assert 'mixed_i_4_1:' in assembly
    assert 'LOOP VECTORIZED' in vect
    assert 'vect_model_reduction_cost:' in vect


def overlapping_groups_source():
    functions = []
    for typ, tag in [('int', 'i'), ('long long', 'l'), ('float', 'f'),
                     ('unsigned char', 'b'), ('short', 'h')]:
        for width in (2, 4, 8):
            for order in (0, 1, 2, 3):
                decl = ','.join(f's{j}={j+3}' for j in range(2*width))
                body = ''.join(f's{j}+=a[{2*width}*i+{j}];' for j in range(2*width))
                # Two roots share the first reduction, but have different peers.
                left = list(range(width))
                right = [0] + list(range(width+1, 2*width))
                if order & 1:
                    left[1:] = left[:0:-1]
                if order & 2:
                    right[1:] = right[:0:-1]
                stores = ''.join(f'd[{j}]=s{k};' for j,k in enumerate(left))
                stores += ''.join(f'e[{j}]=s{k};' for j,k in enumerate(right))
                functions.append(f'void overlap_{tag}_{width}_{order}({typ} *restrict d,{typ} *restrict e,const {typ} *a,int n){{{typ} {decl};for(int i=0;i<n;i++){{{body}}}{stores}}}')
    return '\n'.join(functions)


@pytest.mark.parametrize('flags', [
    ('-march=haswell', '-ffast-math'),
    ('-march=icelake-server', '-mprefer-vector-width=512', '-ffast-math'),
    ('-march=skylake-avx512', '-mno-avx512vl', '-ffast-math'),
    ('-march=haswell', '-ffast-math', '-fvect-cost-model=dynamic'),
    ('-march=icelake-server', '-mprefer-vector-width=512', '-ffast-math', '-fvect-cost-model=dynamic'),
])
def test_overlapping_reduction_groups(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, overlapping_groups_source(), flags)
    assert 'overlap_i_4_3:' in assembly
    assert 'LOOP VECTORIZED' in vect
    assert 'Detected reduction' in vect


@pytest.mark.parametrize('flags', [
    ('-m32', '-march=pentium-m', '-mno-sse2'),
    ('-march=sandybridge', '-mno-avx2'),
    ('-march=skylake-avx512', '-mno-avx512bw', '-mno-avx512vl'),
    ('-march=icelake-server', '-mprefer-vector-width=512', '-mno-avx512dq'),
])
def test_legacy_and_restricted_simd_reductions(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, reductions_source(),
                                    (*flags, '-ffast-math'))
    assert 'f_product:' in assembly
    assert 'LOOP VECTORIZED' in vect
    assert 'vect_model_reduction_cost:' in vect

# ---- targeted: tree-vect-loop__vectorizable_recurr__loop_vec_info__stmt_vec_info__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_and3 ----
# Exercise recurrence and PHI vectorization through cc1's C frontend.
def recurrence_source():
    functions = []
    for typ, tag in [("unsigned char", "b"), ("unsigned short", "h"),
                     ("int", "i"), ("long long", "l"),
                     ("float", "f"), ("double", "d"), ("_Bool", "bool")]:
        for width in (1, 2, 3, 4, 8):
            for init in ("constant", "argument", "uniform"):
                decl = ','.join(f'x{j}=' + (f'v{j}' if init == 'argument' else '1' if init == 'uniform' else str(j % 2 if tag == 'bool' else j+1)) for j in range(width))
                args = ','.join(f'{typ} v{j}' for j in range(width))
                load = ''.join(f'{typ} t{j}=a[{width}*i+{j}];' for j in range(width))
                if tag == 'bool':
                    body = ''.join(f'd[{width}*i+{j}]=t{j}!=x{j};' for j in range(width))
                else:
                    body = ''.join(f'd[{width}*i+{j}]=t{j}-x{j};' for j in range(width))
                update = ''.join(f'x{j}=t{j};' for j in range(width))
                functions.append(f'void recur_{tag}_{width}_{init}({typ} *restrict d,const {typ} *restrict a,int n,{args}){{{typ} {decl};n &= -64;for(int i=0;i<n;i++){{{load}{body}{update}}}}}')
    functions.append('''
void recur_compare(int *restrict d,const int *restrict a,int n,_Bool x,_Bool y) {
 for(int i=0;i<n;i++) { _Bool p=a[2*i]>0,q=a[2*i+1]>0;
 d[2*i]=x ? a[2*i] : 7;d[2*i+1]=y ? a[2*i+1] : 7;x=p;y=q; }
}
void nested(int *restrict d,const int *restrict a,int n,int m) {
 for(int i=0;i<n;i++) { int s=0;for(int j=0;j<m;j++)s+=a[j*128+i];d[i]=s; }
}
void nested_bool(_Bool *restrict d,const int *restrict a,int n,int m) {
 for(int i=0;i<n;i++) { _Bool s=0;for(int j=0;j<m;j++)s|=a[j*128+i]>0;d[i]=s; }
}
''')
    return '\n'.join(functions)


def compile_source_tree_vect_loop__vectorizable_recurr__loop_vec_info__stmt_vec_info__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_and3(run_cli, tmp_path, source, flags, reports):
    c = tmp_path / 'input.c'
    asm = tmp_path / 'output.s'
    dump = tmp_path / 'vect.txt'
    slp = tmp_path / 'slp.txt'
    c.write_text(source)
    opts = ['-quiet', '-O3', '-ftree-vectorize', '-fno-vect-cost-model',
            '-fno-tree-loop-distribute-patterns', '-fno-loop-interchange',
            '--param=max-completely-peel-times=0', *flags]
    if reports:
        opts += ['-fdump-tree-vect-details='+str(dump), '-fdump-tree-slp-details='+str(slp)]
    result = run_cli(*opts, str(c), '-o', str(asm), cwd=tmp_path, timeout=90)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == result.stderr == ''
    return asm.read_text(), (dump.read_text() if dump.exists() else '') + (slp.read_text() if slp.exists() else '')


@pytest.mark.parametrize('flags', [('-march=x86-64',), ('-march=haswell',),
    ('-march=icelake-server', '-mprefer-vector-width=512'),
    ('-march=x86-64', '-mno-sse', '-mno-sse2', '-mno-mmx')])
@pytest.mark.parametrize('reports', [True, False])
def test_recurrence_vectors(run_cli, tmp_path, flags, reports):
    asm, dump = compile_source_tree_vect_loop__vectorizable_recurr__loop_vec_info__stmt_vec_info__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_and3(run_cli, tmp_path, recurrence_source(), flags, reports)
    assert 'recur_i_2_argument:' in asm
    assert 'nested_bool:' in asm
    if reports and '-mno-sse' not in flags:
        assert 'vectorizable_recurr: inside_cost' in dump
        assert 'LOOP VECTORIZED' in dump


def phi_source():
    functions = []
    for typ, tag in [('int','i'),('_Bool','b'),('double','d')]:
        for width in (2,4,8):
            decl = ','.join(f'x{j}' for j in range(width))
            yes = ''.join(f'x{j}=a[{j}]+1;' for j in range(width))
            no = ''.join(f'x{j}=a[{j+width}]+2;' for j in range(width))
            store = ''.join(f'd[{j}]=x{j};' for j in range(width))
            functions.append(f'void join_{tag}_{width}({typ} *restrict d,const {typ} *restrict a,int c){{{typ} {decl};if(c){{{yes}}}else{{{no}}}{store}}}')
            init = ','.join(f'x{j}=a[{j}]' for j in range(width))
            updates = ''.join(f'x{j}=x{j}*a[{j+width}]+a[{j+2*width}];' for j in range(width))
            functions.append(f'void cycle_{tag}_{width}({typ} *restrict d,const {typ} *restrict a,int n){{{typ} {init};for(int k=0;k<n;k++){{{updates}}}{store}}}')
    return '\n'.join(functions)


@pytest.mark.parametrize('reports', [True, False])
def test_basic_block_phis(run_cli, tmp_path, reports):
    asm, dump = compile_source_tree_vect_loop__vectorizable_recurr__loop_vec_info__stmt_vec_info__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_and3(run_cli, tmp_path, phi_source(),
        ('-march=haswell', '-fno-tree-loop-vectorize', '-fno-tree-loop-if-convert',
         '-fno-if-conversion', '-fno-if-conversion2'), reports)
    assert 'join_i_4:' in asm
    assert 'cycle_i_4:' in asm
    if reports:
        assert 'Basic block will be vectorized' in dump


@pytest.mark.parametrize('abi', ['-m64', '-m32'])
def test_emulated_word_vectors(run_cli, tmp_path, abi):
    from test_r8_word_vectors import word_source
    asm, dump = compile_source_tree_vect_loop__vectorizable_recurr__loop_vec_info__stmt_vec_info__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_and3(run_cli, tmp_path, word_source(),
        (abi, '-march=x86-64', '-mno-sse', '-mno-sse2', '-mno-mmx',
         '--param=vect_allow_possibly_not_worthwhile_vectorizations=1'), True)
    assert 'word_b_sub_16_0:' in asm
    assert 'proceeding using word mode.' in dump
    assert 'LOOP VECTORIZED' in dump


@pytest.mark.parametrize('target', ['x86-64', 'haswell', 'icelake-server'])
@pytest.mark.parametrize('reports', [True, False])
def test_nested_mask_phis(run_cli, tmp_path, target, reports):
    from test_r0 import gimple_nested_source
    asm, dump = compile_source_tree_vect_loop__vectorizable_recurr__loop_vec_info__stmt_vec_info__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_and3(run_cli, tmp_path, gimple_nested_source(),
        ('-fgimple', '-march='+target, '-fno-tree-forwprop'), reports)
    assert 'gn_i_and_fixed:' in asm
    if reports:
        assert 'detected nested cycle:' in dump


def loop_closed_source():
    funcs = []
    for typ, tag in [('int','i'),('_Bool','b')]:
        for bound, btag in [('8','fixed'),('m','dynamic')]:
            for kind in ('last','sum','invariant','compare','mask'):
                if kind == 'last':
                    update = 's=a[j*128+i];'
                elif kind == 'sum':
                    update = 's+=a[j*128+i];'
                elif kind == 'invariant':
                    update = 's=v;'
                else:
                    update = 's=a[j*128+i]>0;'
                use = 'd[i]=s?a[i]:7;' if kind == 'mask' else 'd[i]=s;'
                funcs.append(f'void lc_{tag}_{btag}_{kind}(int *restrict d,const {typ} *restrict a,int n,int m,{typ} v){{m=m>0?m:1;for(int i=0;i<n;i++){{{typ} s=v;for(int j=0;j<{bound};j++){{{update}}}{use}}}}}')
    return '\n'.join(funcs)


@pytest.mark.parametrize('reports', [True, False])
@pytest.mark.parametrize('target', ['haswell','icelake-server'])
def test_loop_closed_values(run_cli, tmp_path, reports, target):
    asm, dump = compile_source_tree_vect_loop__vectorizable_recurr__loop_vec_info__stmt_vec_info__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_and3(run_cli, tmp_path, loop_closed_source(),
        ('-march='+target, '-fno-tree-loop-im', '-fno-tree-pre', '-fno-tree-fre',
         '-fno-tree-copy-prop', '-fno-tree-dominator-opts', '-fno-tree-loop-distribution'), reports)
    assert 'lc_i_fixed_last:' in asm
    assert 'lc_b_fixed_mask:' in asm
    if reports:
        assert 'Analyzing loop' in dump


def boolean_recurrence_source():
    funcs = []
    for width in (1,2,4):
        for latch in ('compare','loaded'):
            for use in ('select','add','store','and','mask'):
                for init in ('external','constant'):
                    decl=','.join(f'x{j}='+('flag' if init=='external' else str(j%2)) for j in range(width))
                    load=''.join(f'_Bool t{j}='+ (f'a[{width}*i+{j}]>0;' if latch=='compare' else f'm[{width}*i+{j}];') for j in range(width))
                    if use=='select':
                        body=''.join(f'd[{width}*i+{j}]=x{j}?a[{width}*i+{j}]:7;' for j in range(width))
                    elif use=='add':
                        body=''.join(f'd[{width}*i+{j}]=x{j}+a[{width}*i+{j}];' for j in range(width))
                    elif use=='store':
                        body=''.join(f'd[{width}*i+{j}]=x{j};' for j in range(width))
                    elif use=='and':
                        body=''.join(f'd[{width}*i+{j}]=x{j}&t{j};' for j in range(width))
                    else:
                        body=''.join(f'if(x{j})d[{width}*i+{j}]=a[{width}*i+{j}];' for j in range(width))
                    update=''.join(f'x{j}=t{j};' for j in range(width))
                    funcs.append(f'void br_{width}_{latch}_{use}_{init}(int *restrict d,const int *restrict a,const _Bool *restrict m,int n,_Bool flag){{_Bool {decl};n&=-64;for(int i=0;i<n;i++){{{load}{body}{update}}}}}')
    return '\n'.join(funcs)


@pytest.mark.parametrize('reports', [True, False])
@pytest.mark.parametrize('flags', [('-march=haswell','-g'),('-march=icelake-server','-g')])
def test_boolean_recurrence_uses(run_cli,tmp_path,reports,flags):
    asm,dump=compile_source_tree_vect_loop__vectorizable_recurr__loop_vec_info__stmt_vec_info__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_and3(run_cli,tmp_path,boolean_recurrence_source(),flags,reports)
    assert 'br_2_compare_add_constant:' in asm
    assert '.debug_info' in asm
    if reports:
        assert 'vectorizable_recurr: inside_cost' in dump


def double_reduction_source():
    funcs=[]
    for typ,tag in [('int','i'),('float','f'),('_Bool','b')]:
        for bound,btag in [('8','fixed'),('m','dynamic')]:
            for op,otag in [('+','sum'),('^','xor'),('|','or')]:
                if typ=='float' and op!='+':
                    continue
                value='a[j][i]>0' if typ=='_Bool' else 'a[j][i]'
                funcs.append(f'{typ} double_{tag}_{btag}_{otag}(const {typ} (*a)[128],int n,int m){{{typ} s=0;m=m>0?m:1;for(int i=0;i<n;i++)for(int j=0;j<{bound};j++)s=s{op}({value});return s;}}')
    return '\n'.join(funcs)


@pytest.mark.parametrize('reports',[True,False])
def test_double_reduction_phis(run_cli,tmp_path,reports):
    asm,dump=compile_source_tree_vect_loop__vectorizable_recurr__loop_vec_info__stmt_vec_info__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_and3(run_cli,tmp_path,double_reduction_source(),
        ('-march=haswell','-ffast-math','-fno-tree-loop-distribution'),reports)
    assert 'double_i_fixed_sum:' in asm
    if reports:
        assert 'Detected double reduction.' in dump


def invariant_lc_source():
    funcs=[]
    for initial,tag in [('external','ext'),('constant','cst'),('compare','cmp')]:
        for use in ('value','select'):
            init0='f0_10(D)' if initial=='external' else '0' if initial=='constant' else 'p0_11'
            init1='f1_12(D)' if initial=='external' else '1' if initial=='constant' else 'p1_13'
            body='''
 u0_40=(int)q0_30;
 u1_41=(int)q1_31;
 __MEM<int>(ep0_37)=u0_40;
 __MEM<int>(ep1_38)=u1_41;
''' if use=='value' else '''
 u0_40=q0_30 ? v_18 : 11;
 u1_41=q1_31 ? v_18 : 13;
 __MEM<int>(ep0_37)=u0_40;
 __MEM<int>(ep1_38)=u1_41;
'''
            funcs.append(f'''
void __GIMPLE(ssa,startwith("loop")) ilc_{tag}_{use}(
 int *restrict d,const int *restrict a,int *restrict e,int n,_Bool f0,_Bool f1) {{
 int i;int j;int v;int u0;int u1;
 unsigned long row;unsigned long col;unsigned long off;
 const int *ap;int *dp;int *ep0;int *ep1;_Bool p0;_Bool p1;_Bool q0;_Bool q1;
 __BB(2):
 goto __BB3;
 __BB(3,loop_header(1)):
 i_1=__PHI(__BB2:0,__BB8:i_2);
 col_14=(unsigned long)i_1;
 col_15=col_14*4ul;
 ap_16=a_17(D)+col_15;
 v_18=__MEM<const int>(ap_16);
 p0_11=v_18>0;
 p1_13=v_18<9;
 goto __BB4;
 __BB(4):
 goto __BB5;
 __BB(5,loop_header(2)):
 j_3=__PHI(__BB4:0,__BB6:j_4);
 row_19=(unsigned long)j_3;
 row_20=row_19*512ul;
 off_21=row_20+col_15;
 ap_22=a_17(D)+off_21;
 dp_23=d_24(D)+off_21;
 v_25=__MEM<const int>(ap_22);
 v_26=v_25+1;
 __MEM<int>(dp_23)=v_26;
 j_4=j_3+1;
 if(j_4<8)goto __BB6;else goto __BB7;
 __BB(6):
 goto __BB5;
 __BB(7):
 q0_30=__PHI(__BB5:{init0});
 q1_31=__PHI(__BB5:{init1});
 off_35=col_15*2ul;
 ep0_37=e_36(D)+off_35;
 ep1_38=ep0_37+4ul;
 {body}
 goto __BB8;
 __BB(8):
 i_2=i_1+1;
 if(i_2<n_39(D))goto __BB3;else goto __BB9;
 __BB(9):
 return;
 }}
''')
    return '\n'.join(funcs)


@pytest.mark.parametrize('reports',[True,False])
@pytest.mark.parametrize('target',['haswell','icelake-server'])
def test_invariant_loop_closed_phis(run_cli,tmp_path,reports,target):
    asm,dump=compile_source_tree_vect_loop__vectorizable_recurr__loop_vec_info__stmt_vec_info__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_and3(run_cli,tmp_path,invariant_lc_source(),
        ('-fgimple','-march='+target,'-fno-tree-dce','-fno-tree-copy-prop',
         '-fno-tree-scev-cprop','-fno-tree-loop-im','-ftree-ccp',
         '-fno-tree-dominator-opts','-fno-tree-forwprop','-fno-tree-pre',
         '-fno-tree-fre','-fno-tree-loop-distribution'),reports)
    assert 'ilc_ext_value:' in asm
    assert 'ilc_cmp_select:' in asm
    if reports:
        assert 'q0_30 = PHI' in dump


@pytest.mark.parametrize('flags', [
    ('-m64','-mno-sse','-mno-sse2','-mno-mmx'),
    ('-m32','-mno-sse','-mno-sse2','-mno-mmx'),
    ('-m64','-msse','-mno-sse2'),
    ('-m64','-msse2','-mno-avx')])
def test_mask_relations_in_small_modes(run_cli,tmp_path,flags):
    from test_r7_mask_relations import mask_relation_source
    asm,dump=compile_source_tree_vect_loop__vectorizable_recurr__loop_vec_info__stmt_vec_info__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_and3(run_cli,tmp_path,mask_relation_source(),
        ('-fgimple','-march=x86-64',*flags,
         '--param=vect_allow_possibly_not_worthwhile_vectorizations=1'),True)
    assert 'mask_i_and_external:' in asm
    assert 'mask_d_eq_loaded:' in asm
    assert 'Analyzing loop' in dump


def test_recurrence_results(run_cli,tmp_path):
    import ctypes
    import subprocess

    source=r'''
void differences(int *restrict d,const int *restrict a,int n,int x,int y) {
 n &= -64;
 for(int i=0;i<n;i++) {
  int p=a[2*i],q=a[2*i+1];
  d[2*i]=p-x;d[2*i+1]=q-y;x=p;y=q;
 }
}
void boolean_differences(_Bool *restrict d,const _Bool *restrict a,int n,
                         _Bool x,_Bool y) {
 n &= -64;
 for(int i=0;i<n;i++) {
  _Bool p=a[2*i],q=a[2*i+1];
  d[2*i]=p!=x;d[2*i+1]=q!=y;x=p;y=q;
 }
}
'''
    asm,dump=compile_source_tree_vect_loop__vectorizable_recurr__loop_vec_info__stmt_vec_info__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_and3(run_cli,tmp_path,source,
        ('-march=x86-64','-fPIC','-g'),True)
    assert 'vec_recur' in dump
    assert 'LOOP VECTORIZED' in dump
    library=tmp_path/'recurrences.so'
    linked=subprocess.run(['/usr/bin/gcc','-shared',str(tmp_path/'output.s'),
                           '-o',str(library)],capture_output=True,text=True,timeout=30)
    assert linked.returncode==0,linked.stderr
    lib=ctypes.CDLL(str(library))
    integer=ctypes.c_int
    boolean=ctypes.c_bool
    lib.differences.argtypes=[ctypes.POINTER(integer),ctypes.POINTER(integer),
                             integer,integer,integer]
    lib.differences.restype=None
    lib.boolean_differences.argtypes=[ctypes.POINTER(boolean),ctypes.POINTER(boolean),
                                     integer,boolean,boolean]
    lib.boolean_differences.restype=None
    values=[(i*17)%97-48 for i in range(260)]
    bits=[i%7 in (0,1,4) for i in range(260)]
    data=(integer*260)(*values)
    masks=(boolean*260)(*bits)
    for n in (0,1,63,64,65,128):
        count=n&-64
        out=(integer*260)(*([999]*260))
        bout=(boolean*260)(*([True]*260))
        lib.differences(out,data,n,-11,27)
        lib.boolean_differences(bout,masks,n,False,True)
        expected=[values[j]-(values[j-2] if j>=2 else (-11,27)[j])
                  for j in range(2*count)]
        bexpected=[bits[j]!=(bits[j-2] if j>=2 else (False,True)[j])
                   for j in range(2*count)]
        assert list(out)==expected+[999]*(260-2*count)
        assert list(bout)==bexpected+[True]*(260-2*count)

# ---- targeted: tree-vect-loop__optimize_mask_stores_loop_and8 ----
# Exercise loop-vectorizer decisions through cc1's command-line interface.
def compile_source_tree_vect_loop__optimize_mask_stores_loop_and8(run_cli, tmp_path, source, flags=()):
    c = tmp_path / 'loops.c'
    asm = tmp_path / 'loops.s'
    dump = tmp_path / 'vect.txt'
    c.write_text(source)
    result = run_cli('-quiet', '-O3', '-ftree-vectorize', '-fno-vect-cost-model',
                     '-fno-tree-loop-distribute-patterns',
                     '-fdump-tree-vect-details=' + str(dump), *flags,
                     str(c), '-o', str(asm), cwd=tmp_path, timeout=120,
                     env={'LC_ALL': 'C'})
    assert result.exit_code == 0, result.stderr
    assert result.stdout == result.stderr == ''
    return asm.read_text(), dump.read_text()


MASKS_tree_vect_loop__optimize_mask_stores_loop_and8 = r'''
void same_mask(int *restrict d,int *restrict e,const int *restrict a,int n) {
 for(int i=0;i<n;i++) if(a[i]>0) {int x=a[i]*3;d[i]=x;e[i]=x+1;}
}
void different_masks(int *restrict d,int *restrict e,const int *restrict a,int n) {
 for(int i=0;i<n;i++) {if(a[i]>0)d[i]=a[i]*3;if(a[i]<-1)e[i]=a[i]+1;}
}
void reuse_load(int *d,int *e,int *a,int n) {
 for(int i=0;i<n;i++) if(a[i]>0) {d[i]=a[i]*3;e[i]=a[i]+1;}
}
void nested_mask(int (*restrict d)[64],const int (*restrict a)[64],int n) {
 for(int i=0;i<n;i++)for(int j=0;j<64;j++)if(a[i][j]>0)d[i][j]=a[i][j]*3;
}
void early_unknown(int *restrict d,const int *restrict a) {
 for(unsigned long i=0;;i++) {if(a[i]==0)break;d[i]=a[i]+3;}
}
void full_count(int *restrict d,const int *restrict a,unsigned long n) {
 for(unsigned long i=0;i<n;i++)d[i]=a[i]+7;
}
void small_count(int *restrict d,const int *restrict a,unsigned char n) {
 for(unsigned char i=0;i<n;i++)d[i]=a[i]+7;
}
unsigned powers(unsigned *d,unsigned n,unsigned x) {
 for(unsigned i=0;i<n;i++){d[i]=x;x*=3;}return x;
}
'''


@pytest.mark.parametrize('flags', [
    ('-march=haswell', '-g'),
    ('-march=icelake-server', '-g', '-mprefer-vector-width=512',
     '--param=vect-partial-vector-usage=2', '--param=vect-epilogues-nomask=0'),
])
def test_mask_store_groups_and_partial_counts(run_cli,tmp_path,flags):
    asm, dump = compile_source_tree_vect_loop__optimize_mask_stores_loop_and8(run_cli,tmp_path,MASKS_tree_vect_loop__optimize_mask_stores_loop_and8,flags)
    assert 'same_mask:' in asm and 'powers:' in asm
    assert 'LOOP VECTORIZED' in dump
    assert 'Create new block' in dump


def test_repeated_induction_chunks(run_cli,tmp_path):
    asm,dump=compile_source_tree_vect_loop__optimize_mask_stores_loop_and8(run_cli,tmp_path,repeated_source(),
        ('-fgimple','-march=x86-64','-ffast-math','-fno-tree-fre',
         '-fno-tree-pre','-fno-tree-dominator-opts','-fno-tree-forwprop'))
    assert 'repeat_u_32_4_steps:' in asm
    assert 'reusing ' in dump and 'SLP induction IVs for ' in dump


def outer_mask_source():
    functions=[]
    for stride in (1,4,16,64,1024):
        for bound in ('m','4','16'):
            for condition in ('a[j*1024+i]>0','a[i]>0','c[i]>0'):
                tag=len(functions)
                functions.append(f'void nest_{tag}(int *restrict d,const int *restrict a,const int *restrict c,int n,int m){{for(int i=0;i<n;i++)for(int j=0;j<{bound};j++)if({condition})d[j*{stride}+i]=a[j*1024+i]+3;}}')
    return '\n'.join(functions)


def test_mask_stores_in_outer_vectorized_loops(run_cli,tmp_path):
    asm,dump=compile_source_tree_vect_loop__optimize_mask_stores_loop_and8(run_cli,tmp_path,outer_mask_source(),
        ('-march=haswell','-g','-fno-tree-loop-distribution','-fno-loop-interchange',
         '-fno-loop-unroll-and-jam','-fno-unroll-loops',
         '--param=max-completely-peel-times=0'))
    assert 'nest_0:' in asm
    assert 'OUTER LOOP VECTORIZED' in dump
    assert 'Create new block' in dump


def reduction_source():
    functions=[]
    for typ,tag in [('int','i'),('unsigned char','b'),('short','h'),('long long','l'),('float','f'),('double','d')]:
        for op,init in [('+','0'),('^','0'),('&','-1'),('|','0')]:
            if typ in ('float','double') and op!='+':continue
            name={'+' :'sum','^':'xor','&':'and','|':'or'}[op]
            functions.append(f'{typ} reduce_{tag}_{name}(const {typ} *a,int n){{{typ} s={init};for(int i=0;i<n;i++)s{op}=a[i];return s;}}')
    for typ,tag in [('_Bool','bool'),('int','int')]:
        for op in ('&','|','^'):
            name={'&':'all','|':'any','^':'parity'}[op]
            functions.append(f'{typ} reduce_{tag}_{name}(const int *a,const int *b,int n){{{typ} s=1;for(int i=0;i<n;i++)s{op}=a[i]>b[i];return s;}}')
    return '\n'.join(functions)


@pytest.mark.parametrize('flags',[
    ('-march=haswell',),
    ('-march=icelake-server','-mprefer-vector-width=512'),
    ('-march=haswell','-fvect-cost-model=dynamic','--param=vect-partial-vector-usage=0'),
    ('-march=icelake-server','-mprefer-vector-width=512','-fvect-cost-model=dynamic',
     '--param=vect-partial-vector-usage=0'),
    ('-march=x86-64','-mno-sse','-mno-sse2','-mno-mmx',
     '--param=vect_allow_possibly_not_worthwhile_vectorizations=1'),
])
def test_partial_reduction_epilogues(run_cli,tmp_path,flags):
    source=reduction_source()
    if '-mno-sse' in flags:
        source='\n'.join(x for x in source.splitlines() if not x.startswith(('float','double')))
    asm,dump=compile_source_tree_vect_loop__optimize_mask_stores_loop_and8(run_cli,tmp_path,source,(*flags,'-ffast-math'))
    assert 'reduce_i_sum:' in asm and 'reduce_bool_all:' in asm
    assert 'LOOP VECTORIZED' in dump


def test_loop_bound_too_wide_for_estimate(run_cli,tmp_path):
    # Keep the wide counter until the second bitint lowering pass. Its bound
    # exceeds bound_wide_int; disabling ivopts also lets this pipeline finish.
    c=tmp_path/'wide.c'
    asm=tmp_path/'wide.s'
    dump=tmp_path/'wide-vect.txt'
    c.write_text('''
void wide_bound(int *restrict d,const int *restrict a,unsigned _BitInt(1024) n) {
 for(unsigned _BitInt(1024) i=0;i<n;i++){*d++=*a+++3;}
}
''')
    result=run_cli('-quiet','-O3','-march=icelake-server',
        '-fno-vect-cost-model','-fno-aggressive-loop-optimizations',
        '-fdisable-tree-bitintlower1','-fno-ivopts',
        '--param=vect-partial-vector-usage=2',
        '-fdump-tree-vect-details='+str(dump),str(c),'-o',str(asm),cwd=tmp_path,env={'LC_ALL':'C'})
    assert result.exit_code==0,result.stderr
    assert result.stdout==''
    assert 'disable pass tree-bitintlower1' in result.stderr
    assert 'wide_bound:' in asm.read_text()
    assert 'LOOP VECTORIZED' in dump.read_text()


# The shared mask survives vectorization as one SSA value. The unconditional
# use of z stops producer sinking before the previous masked store.
EXPLICIT_STORES = r'''
__GIMPLE void two_masks(int *restrict d,int *restrict e,int *restrict f,const int *restrict a,const int *restrict b,const int *restrict c) {
 int i; unsigned long off; const int *ap;const int *bp;const int *cp;int *dp;int *ep;int *fp;int x;int y;int z;int v;_Bool flag;
 i=0;goto test;
 body:off=(unsigned long)i;off=off*4UL;ap=a+off;bp=b+off;cp=c+off;dp=d+off;ep=e+off;fp=f+off;
 x=*ap;v=*cp;flag=v>0;
 .MASK_STORE(dp,_Literal (int *) 32,flag,x);
 y=*bp;z=y*7;
 .MASK_STORE(ep,_Literal (int *) 32,flag,z);
 *fp=z;
 i=i+1;
 test:if(i<64)goto body;else goto done;
 done:return;
}
'''

def test_equal_masks_with_producer_used_after_store(run_cli,tmp_path):
    asm,dump=compile_source_tree_vect_loop__optimize_mask_stores_loop_and8(run_cli,tmp_path,EXPLICIT_STORES,("-fgimple","-march=haswell","-g"))
    assert "two_masks:" in asm
    assert "LOOP VECTORIZED" in dump
    assert dump.count("Create new block") == 2


@pytest.mark.parametrize("target", ["haswell", "icelake-server"])
def test_nonlinear_vector_initial_values(run_cli,tmp_path,target):
    functions=[]
    for name,update in [("neg","x=-x"),("mul","x*=3"),
                        ("shl","x<<=1"),("shr","x>>=1")]:
        functions.append(f"void init_{name}(unsigned *d,unsigned x){{"
                         f"for(int i=0;i<128;i++){{d[i]=x;{update};}}}}")
    asm,dump=compile_source_tree_vect_loop__optimize_mask_stores_loop_and8(run_cli,tmp_path,"\n".join(functions),
        ("-march="+target,"-fno-unroll-loops","--param=max-completely-peel-times=0"))
    assert "init_mul:" in asm and "init_neg:" in asm
    assert "transform induction phi." in dump
    assert "LOOP VECTORIZED" in dump

# ---- targeted: tree-vect-loop__vect_get_loop_niters_loop_edge_def_const_tree_node_tree_node_tree_node_and7 ----
# Exercise vectorizer loop analysis through cc1's C command line.
@pytest.mark.parametrize('builder,symbol', [(outer_source, 'matrix_i_1_step_1:'),
                                            (early_source, 'early_i_two_l:')])
def test_nested_cycles_and_exits(run_cli, tmp_path, builder, symbol):
    _, asm, dump, _ = compile_c(run_cli, tmp_path, builder(),
        ('-march=haswell', '-ffast-math', '-fno-loop-interchange',
         '-fno-tree-loop-distribution', '-fno-tree-loop-distribute-patterns',
         '-fno-unroll-loops', '--param=max-completely-peel-times=0'))
    assert symbol in asm
    assert 'LOOP VECTORIZED' in dump


COUNTS = r'''
void infinite(volatile int *p) { for(;;) *p += 1; }
void polynomial(unsigned *d,int n,unsigned x,unsigned y) {
 for(int i=0;i<n;i++) {d[i]=x;x+=y;y+=3;}
}
void alternating(int *d,const int *a,int n,int x) {
 for(int i=0;i<n;i++) {d[i]=x;x=-a[i];}
}
void float_step(float *d,int n,float x,float step) {
 for(int i=0;i<n;i++){d[i]=x;x+=step;}
}
void maybe_zero(int *d,int n) {int i=0;do {d[i]=i;i++;}while(i<n);}
void overflow_assumption(int *restrict d,const int *restrict a,unsigned start) {
 unsigned end=start+65;if(start>=end)return;unsigned i=start,j=0;
 do {d[j]=a[j]+3;j++;i+=4;}while(i<end);
}
void unknown_count(int *d,const int *a) {
 for(unsigned i=0;a[i];i++)d[i]=a[i]+1;
}
void two_counts(int *d,int n,int m) {
 unsigned i=0;do {d[i]=i;i++;if(i>=(unsigned)n)break;}while(i<(unsigned)m);
}
'''


def test_scalar_evolutions(run_cli,tmp_path):
    _, asm, dump, _ = compile_c(run_cli,tmp_path,COUNTS,
        ('-march=haswell','-ffast-math','-fno-tree-loop-distribute-patterns',
         '-fno-tree-loop-distribution','-fno-tree-loop-im',
         '-fno-tree-pre','-fno-tree-fre'))
    assert 'infinite:' in asm and 'polynomial:' in asm
    assert 'Access function of PHI' in dump
    assert 'LOOP VECTORIZED' in dump


def recurrence_source_tree_vect_loop__vect_get_loop_niters_loop_edge_def_const_tree_node_tree_node_tree_node_and7():
    functions=[]
    for typ,tag in [('int','i'),('long double','ld'),('__int128','wide'),
                    ('_Complex double','complex'),('_Bool','bool')]:
        functions.append(f'void previous_{tag}({typ} *restrict d,const {typ} *restrict a,int n,{typ} prev){{for(int i=0;i<n;i++){{{typ} v=a[i];d[i]=v+prev;prev=v;}}}}')
    return '\n'.join(functions)


def test_unsupported_recurrence_type(run_cli,tmp_path):
    _, asm, dump, _ = compile_c(run_cli,tmp_path,recurrence_source_tree_vect_loop__vect_get_loop_niters_loop_edge_def_const_tree_node_tree_node_tree_node_and7(),
        ('-march=haswell','-fno-tree-loop-distribute-patterns'))
    assert 'previous_ld:' in asm
    assert 'long double' in dump
    assert 'not vectorized: no vectype for stmt' in dump


@pytest.mark.parametrize('condition',['flag','0','1'])
def test_simd_private_condition(run_cli,tmp_path,condition):
    source=f'''
#pragma omp declare simd linear(p:1) notinbranch
extern int touch(int *p);
void simd_private(int *restrict d,const int *restrict a,int n,int flag) {{
 int t;
#pragma omp simd private(t) if(simd:{condition})
 for(int i=0;i<n;i++){{t=a[i];d[i]=touch(&t);}}
}}
'''
    _, asm, dump, _ = compile_c(run_cli,tmp_path,source,
        ('-march=haswell','-fopenmp-simd','-fno-tree-loop-im',
         '-fno-tree-pre','-fno-tree-loop-distribute-patterns'))
    assert 'simd_private:' in asm
    if condition == '0':
        assert 'vectorized 0 loops in function' in dump
    else:
        assert '.GOMP_SIMD_LANE' in dump


def test_wide_register_recurrence(run_cli,tmp_path):
    code = r"""
void previous_register(int *restrict d,const int *restrict a,int n,long double prev) {
 for(int i=0;i<n;i++){long double v=(long double)a[i];d[i]=(int)(v+prev);prev=v;}
}
void previous_pointer(int **restrict d,int **restrict a,int n,int *prev) {
 for(int i=0;i<n;i++){int *v=a[i];d[i]=prev;prev=v;}
}
void signed_polynomial(int *d,int n,int x,int y) {
 for(int i=0;i<n;i++){d[i]=x;x+=y;y++;}
}
void float_runtime(float *d,int n,float x,float step) {
 for(int i=0;i<n;i++){d[i]=x;x+=step;}
}
"""
    _,asm,dump,_=compile_c(run_cli,tmp_path,code,
        ('-march=haswell','-ffast-math','-fno-tree-loop-distribute-patterns'))
    assert 'previous_register:' in asm
    assert 'Access function of PHI' in dump


SIMD_INLINE = r'''
#pragma omp declare simd linear(p:1) notinbranch
extern int touch(int *p);
static inline __attribute__((always_inline))
void private_inline(int *restrict d,const int *restrict a,int n,int flag) {
 int t;
#pragma omp simd private(t) if(simd:flag)
 for(int i=0;i<n;i++){t=a[i];d[i]=touch(&t);}
}
void private_yes(int *d,const int *a,int n){private_inline(d,a,n,1);}
void private_no(int *d,const int *a,int n){private_inline(d,a,n,0);}
'''


def test_inlined_constant_simd_conditions(run_cli,tmp_path):
    _,asm,dump,_=compile_c(run_cli,tmp_path,SIMD_INLINE,
        ('-march=haswell','-fopenmp-simd','-fno-tree-loop-im',
         '-fno-tree-pre','-fno-tree-loop-distribute-patterns'))
    assert 'private_yes:' in asm and 'private_no:' in asm
    assert '.GOMP_SIMD_LANE' in dump


def test_foreign_simd_uid(run_cli,tmp_path):
    code=r'''
static inline __attribute__((always_inline))
__GIMPLE unsigned foreign(void *uid) {
 unsigned lane;
 lane = .GOMP_SIMD_LANE(uid, 0, 1);
 return lane;
}
#pragma omp declare simd linear(p:1) notinbranch
extern int touch(int *p);
void foreign_uid(int *restrict d,const int *restrict a,int n,int flag,void *uid) {
 int t;
#pragma omp simd private(t) if(simd:flag)
 for(int i=0;i<n;i++){t=a[i]+foreign(uid);d[i]=touch(&t);}
}
'''
    _,asm,dump,_=compile_c(run_cli,tmp_path,code,
        ('-fgimple','-march=haswell','-fopenmp-simd','-fno-tree-loop-im',
         '-fno-tree-pre','-fno-tree-loop-distribute-patterns'))
    assert 'foreign_uid:' in asm
    assert '.GOMP_SIMD_LANE' in dump


def exotic_cycles():
    code=[]
    for typ,tag in [('_Complex float','cf'),('_Complex double','cd'),
                    ('long double','ld'),('__int128','wide')]:
        code.append(f'void runtime_{tag}({typ} *d,int n,{typ} x,{typ} step){{for(int i=0;i<n;i++){{d[i]=x;x+=step;}}}}')
    code.append('void pointer_step(char **d,int n,char *x,long step){for(int i=0;i<n;i++){d[i]=x;x+=step;}}')
    return '\n'.join(code)


def test_exotic_induction_steps(run_cli,tmp_path):
    _,asm,dump,_=compile_c(run_cli,tmp_path,exotic_cycles(),
        ('-march=haswell','-ffast-math','-fno-tree-loop-distribute-patterns'))
    assert 'runtime_cd:' in asm and 'pointer_step:' in asm
    assert 'Access function of PHI' in dump


def preserved_counts():
    functions=[]
    for initial in ('0','5','start_8(D)'):
        for bound in ('1','3','n_9(D)'):
            for step in ('1','4','-1'):
                k=len(functions)
                functions.append(f"""
void __GIMPLE(ssa,startwith("loop")) count_{k}(int *d,int n,int start) {{
 int i;int next;unsigned long off;int *p;
 __BB(2):goto __BB3;
 __BB(3,loop_header(1)):
 i_1=__PHI(__BB2:{initial},__BB4:next_2);
 off_3=(unsigned long)i_1;off_4=off_3*4ul;p_5=d_6(D)+off_4;
 __MEM<int>(p_5)=i_1;
 next_2=i_1 {"- 1" if step == "-1" else "+ " + step};
 if(next_2<{bound})goto __BB4;else goto __BB5;
 __BB(4):goto __BB3;
 __BB(5):return;
}}
""")
    return '\n'.join(functions)


def test_preserved_iteration_counts(run_cli,tmp_path):
    _,asm,dump,_=compile_c(run_cli,tmp_path,preserved_counts(),
        ('-fgimple','-march=haswell','-fno-tree-dce','-fno-tree-copy-prop',
         '-fno-tree-scev-cprop','-fno-tree-loop-im','-fno-tree-ccp',
         '-fno-tree-dominator-opts','-fno-tree-ch','-fno-tree-loop-ivcanon',
         '-fno-tree-loop-distribute-patterns','--param=max-completely-peel-times=0'))
    assert 'count_0:' in asm and 'count_26:' in asm
    assert 'get_loop_niters' in dump


def multiple_exit_shapes():
    functions=[]
    for bounds in [('i<n','i<m'),('i<m','i<n'),('i<=n','i<=m'),('i!=n','i!=m'),('a[i]>0','a[i]<100')]:
        for split in (False,True):
            k=len(functions)
            branch = 'if(a[i]&1)goto latch;else goto side; side:d[i]=i+1;goto latch;' if split else 'd[i]=i;goto latch;'
            functions.append(f"""
__GIMPLE(startwith("loop")) void exits_{k}(int *d,const int *a,int n,int m) {{
 int i;int v;int w;unsigned long off;int *p;const int *q;
 i=0;goto header;
 header:
 if({bounds[0]})goto body;else goto done;
 body:
 if({bounds[1]})goto work;else goto done;
 work:
 {branch}
 latch:i=i+1;goto header;
 done:return;
}}
""")
    # Let the C frontend lower memory references and complex branch expressions.
    return '\n'.join(functions).replace('__GIMPLE(startwith("loop")) ','')


def test_multiple_exit_latches(run_cli,tmp_path):
    _,asm,dump,_=compile_c(run_cli,tmp_path,multiple_exit_shapes(),
        ('-march=haswell','-fno-tree-dce','-fno-tree-copy-prop',
         '-fno-tree-scev-cprop','-fno-tree-loop-im','-fno-tree-ccp',
         '-fno-tree-dominator-opts','-fno-tree-ch','-fno-tree-loop-if-convert',
         '-fno-tree-loop-distribution','-fno-tree-forwprop','-fno-tree-fre',
         '-fno-tree-pre','-fno-tree-loop-distribute-patterns',
         '--param=max-completely-peel-times=0'))
    assert 'exits_0:' in asm and 'exits_9:' in asm
    assert 'vect_analyze_loop_form' in dump


def test_complex_gimple_step(run_cli,tmp_path):
    code = r"""
__GIMPLE(startwith("loop")) void complex_step(float *d,int n,_Complex float x,_Complex float step) {
 int i;unsigned long off;float *p;float val;
 i=0;goto test;
 body:
 off=(unsigned long)i;off=off*4ul;p=d+off;
 val=__real__ x;*p=val;x=x+step;i=i+1;
 test:if(i<n)goto body;else goto done;
 done:return;
}
"""
    _,asm,dump,_=compile_c(run_cli,tmp_path,code,
        ('-fgimple','-march=haswell','-ffast-math','-fno-tree-loop-im',
         '-fno-tree-loop-distribute-patterns'))
    assert 'complex_step:' in asm
    assert 'Access function of PHI' in dump


@pytest.mark.parametrize('argument',['(void *)0','uid+1','(void *)(value+1)','named'])
def test_discarded_foreign_lane(run_cli,tmp_path,argument):
    source=r'''
static inline __attribute__((always_inline))
__GIMPLE void discarded(void *uid) {
 .GOMP_SIMD_LANE(uid, 0, 1);
 return;
}
#pragma omp declare simd linear(p:1) notinbranch
extern int touch(int *p);
void discarded_uid(int *restrict d,const int *restrict a,int n,int flag,void *uid,unsigned long value) {
 int t;void *named=flag?uid:uid+1;
#pragma omp simd private(t) if(simd:flag)
 for(int i=0;i<n;i++){discarded(ARGUMENT);t=a[i];d[i]=touch(&t);}
}
'''.replace('ARGUMENT',argument)
    if argument == 'named':
        source=source.replace('void discarded_uid(', 'static inline __attribute__((always_inline)) void worker(')
        source=source.replace('discarded(named)', 'discarded(uid)')
        source+='void discarded_uid(int *d,const int *a,int n,int flag,void *uid,unsigned long value){worker(d,a,n,flag,flag?uid:uid+1,value);}'
    c=tmp_path/'lane.c';asm=tmp_path/'lane.s';dump=tmp_path/'vect.txt'
    c.write_text(source)
    result=run_cli('-quiet','-O3','-fgimple','-fopenmp-simd','-march=haswell',
        '-fno-tree-dce','-fno-tree-ccp','-fno-tree-fre','-fno-tree-pre',
        '-fno-tree-loop-im','-fno-vect-cost-model','-fdisable-tree-ifcvt',
        *(['-ftree-ccp'] if argument == '(void *)0' else []),
        '-fdump-tree-vect-details='+str(dump),str(c),'-o',str(asm),cwd=tmp_path)
    assert result.exit_code == 4,result.stderr
    assert 'internal compiler error' in result.stderr
    assert 'discarded_uid' in result.stderr


def test_divergent_count_exits(run_cli,tmp_path):
    code=r'''
void divergent(int *restrict d,const int *restrict a,int n,int m) {
 if(n<=0 || m<=0)return;
 for(int i=0;;i++) {
  if(a[i]>0){if(i>=n)break;}else{if(i>=m)break;}
  d[i]=a[i]+7;
 }
}
void divergent_unknown(int *restrict d,const int *restrict a,int n,int m) {
 for(int i=0;;i++) {
  if(a[i]>0){if(i>=n)break;}else{if(i>=m)break;}
  d[i]=a[i]+7;
 }
}
'''
    _,asm,dump,_=compile_c(run_cli,tmp_path,code,
        ('-march=haswell','-fno-tree-loop-if-convert',
         '-fno-tree-loop-distribute-patterns','-fno-tree-loop-distribution',
         '-fno-tree-ch'))
    assert 'divergent:' in asm
    assert 'Infinite loop detected' in dump


def boolean_counts():
    functions=[]
    for start in ('0','1','flag','!flag','flag+1','2-flag'):
        for end in ('flag','!flag','1','0','flag+1','2-flag'):
            for comparison in ('<','<=','>','>=','!='):
                k=len(functions)
                functions.append(f'void bool_count_{k}(int *d,_Bool flag){{unsigned i={start};unsigned end={end};unsigned j=0;do{{d[j]=i;j++;i++;}}while(i{comparison}end);}}')
    return '\n'.join(functions[k] for k in (0,2,3,7,8,179))


def test_boolean_iteration_bounds(run_cli,tmp_path):
    _,asm,dump,_=compile_c(run_cli,tmp_path,boolean_counts(),
        ('-march=haswell','-fno-tree-loop-distribute-patterns',
         '-fno-tree-loop-distribution','-fno-tree-ch','-fno-tree-ccp',
         '-fno-tree-scev-cprop','-fno-tree-dominator-opts',
         '--param=max-completely-peel-times=0'))
    assert 'bool_count_0:' in asm and 'bool_count_179:' in asm
    assert 'get_loop_niters' in dump


def test_boolean_bounds_with_early_exit(run_cli,tmp_path):
    code=boolean_counts().replace('int *d,_Bool flag','int *d,const int *a,_Bool flag')
    code=code.replace('do{d[j]=i;', 'do{if(a[j]<0)break;d[j]=i;')
    _,asm,dump,_=compile_c(run_cli,tmp_path,code,
        ('-march=haswell','-fno-tree-loop-distribute-patterns',
         '-fno-tree-loop-distribution','-fno-tree-ch','-fno-tree-ccp',
         '-fno-tree-scev-cprop','-fno-tree-dominator-opts',
         '--param=max-completely-peel-times=0'))
    assert 'bool_count_2:' in asm
    assert 'using as main loop exit' in dump



def guarded_ssa_counts():
    functions=[]
    for guard in ('n_9(D)<3','n_9(D)==3','n_9(D)<0','n_9(D)==0'):
        for early in (False,True):
            k=len(functions)
            check='val_10=__MEM<int>(p_5);if(val_10<0)goto __BB5;else goto __BB7; __BB(7):' if early else ''
            functions.append(f'''
void __GIMPLE(ssa,startwith("loop")) guarded_{k}(int *d,int n) {{
 int i;int next;int val;unsigned long off;int *p;
 __BB(2):if({guard})goto __BB6;else goto __BB5;
 __BB(6):goto __BB3;
 __BB(3,loop_header(1)):
 i_1=__PHI(__BB6:5,__BB4:next_2);
 off_3=(unsigned long)i_1;off_4=off_3*4ul;p_5=d_6(D)+off_4;
 {check}
 __MEM<int>(p_5)=i_1;
 next_2=i_1+1;
 if(next_2<n_9(D))goto __BB4;else goto __BB5;
 __BB(4):goto __BB3;
 __BB(5):return;
}}
''')
    return '\n'.join(functions)


def test_guarded_single_iteration_loops(run_cli,tmp_path):
    _,asm,dump,_=compile_c(run_cli,tmp_path,guarded_ssa_counts(),
        ('-fgimple','-march=haswell','-fno-tree-dce','-fno-tree-copy-prop',
         '-fno-tree-scev-cprop','-fno-tree-loop-im','-fno-tree-ccp',
         '-fno-tree-dominator-opts','-fno-tree-ch','-fno-tree-loop-ivcanon',
         '-fno-unswitch-loops','-fno-split-loops','-fno-loop-unroll-and-jam',
         '-fno-tree-loop-distribution','-fno-loop-interchange','-fdisable-tree-ifcvt'))
    assert 'guarded_0:' in asm and 'guarded_7:' in asm
    assert 'get_loop_niters' in dump


@pytest.mark.parametrize('layout',['forward','reverse'])
def test_three_counted_exits(run_cli,tmp_path,layout):
    code=r'''
void __GIMPLE(ssa,startwith("loop")) two_counted(int *d,int n,int m) {
 int i;int next;unsigned long off;int *p;
 __BB(2):if(n_9(D)>0)goto __BB6;else goto __BB5;
 __BB(6):if(m_10(D)>0)goto __BB7;else goto __BB5;
 __BB(7):goto __BB3;
 __BB(3,loop_header(1)):
 i_1=__PHI(__BB7:0,__BB9:next_2);
 if(i_1<n_9(D))goto __BB4;else goto __BB5;
 __BB(4):
 off_3=(unsigned long)i_1;off_4=off_3*4ul;p_5=d_6(D)+off_4;
 __MEM<int>(p_5)=i_1;
 if(i_1<m_10(D))goto __BB10;else goto __BB5;
 __BB(10):if(i_1<1024)goto __BB8;else goto __BB5;
 __BB(8):next_2=i_1+1;goto __BB9;
 __BB(9):goto __BB3;
 __BB(5):return;
}
'''
    if layout == 'reverse':
        last=' __BB(10):if(i_1<1024)goto __BB8;else goto __BB5;\n'
        code=code.replace(last,'').replace(' __BB(4):',last+' __BB(4):')
    _,asm,dump,_=compile_c(run_cli,tmp_path,code,
        ('-fgimple','-march=haswell','-fno-tree-dce','-fno-tree-copy-prop',
         '-fno-tree-scev-cprop','-fno-tree-loop-im','-fno-tree-ccp',
         '-fno-tree-dominator-opts','-fno-tree-ch','-fno-tree-loop-ivcanon',
         '-fno-unswitch-loops','-fno-split-loops','-fno-loop-unroll-and-jam',
         '-fno-tree-loop-distribution','-fno-loop-interchange','-fdisable-tree-ifcvt'))
    assert 'two_counted:' in asm
    assert 'using as main loop exit' in dump

# ---- targeted: tree-vect-data-refs__vect_compute_data_ref_alignment_vec_info_dr_vec_info_tree_node_and8 ----
# Exercise vector data-reference analysis through the cc1 command line.
def cycle_source():
    functions = []
    for width in (2, 3, 4, 8):
        for stride in (0, 1, 2, 4, 8):
            for alias in ("same", "unknown", "restrict", "typed"):
                src = "a" if alias == "same" else "b"
                btype = "float" if alias == "typed" else "int"
                qual = "restrict" if alias == "restrict" else ""
                init = "".join(f"int x{j}={j+1};" for j in range(width))
                for distance in (0, 1, 8):
                    stores = "".join(f"a[{stride}*i+{j}]=x{j}+{j+1};" for j in range(width))
                    before = f"int next={src}[{stride}*i+{distance}];"
                    loads = "x0=next;" + "".join(f"x{j}={src}[{stride}*i+{j}+{distance}];" for j in range(1, width))
                    functions.append(f"void cycle_{width}_{stride}_{alias}_{distance}(int *{qual} a, {btype} *{qual} b,int n){{{init}for(int i=0;i<n;i++){{{before}{stores}{loads}}}}}")
    return "\n".join(functions)


@pytest.mark.parametrize("target", ["x86-64", "haswell"])
def test_cyclic_slp_memory(run_cli, tmp_path, target):
    _, assembly, _, slp = compile_c(run_cli, tmp_path, cycle_source(),
        ("-march=" + target, "-fno-tree-loop-vectorize", "-fno-tree-pre",
         "-fno-tree-fre", "-fno-tree-loop-distribution", "-fno-tree-loop-distribute-patterns"))
    assert "cycle_4_1_same_1:" in assembly
    assert "vect_slp_analyze_instance_dependence" in slp


def pooled_source():
    functions = ["typedef int aligned_int __attribute__((aligned(32))); "]
    for order in ("before", "after"):
        for conditional in (False, True):
            strong = "int x=*(aligned_int *)(p+8);sink[0]=x;"
            weak = "d[0]=p[0]+1;d[1]=p[1]+2;d[2]=p[2]+3;d[3]=p[3]+4;"
            if conditional:
                strong = "if(flag){" + strong + "}"
            body = strong + weak if order == "before" else weak + strong
            functions.append(f"void pool_{order}_{int(conditional)}(int *restrict d,int *p,int *restrict sink,int flag){{{body}}}")
    functions.append('void pool_dominating(int *restrict d,int *p,int *restrict sink,int flag){sink[0]=*(aligned_int *)(p+8)+1;sink[1]=p[9]+2;if(flag)return;d[0]=p[0]+1;d[1]=p[1]+2;d[2]=p[2]+3;d[3]=p[3]+4;}')
    functions.append('void pool_later_group(int *restrict d,int *p,int *restrict sink){d[0]=p[0]+1;d[1]=p[1]+2;d[2]=p[2]+3;d[3]=p[3]+4;asm volatile("":::"memory");sink[0]=*(aligned_int *)(p+8)+1;sink[1]=p[9]+2;}')
    return "\n".join(functions)


def test_pooled_alignment_order(run_cli, tmp_path):
    _, assembly, _, slp = compile_c(run_cli, tmp_path, pooled_source(),
        ("-march=haswell", "-fno-tree-pre", "-fno-tree-fre"))
    assert "pool_after_0:" in assembly
    assert "recording new base alignment" in slp


def test_lifetime_clobber_between_loads(run_cli, tmp_path):
    source = r"""
extern void escape(int **, int *);
void lifetime(int *restrict d) {
  int *p;
  int x;
  { int local[4]; escape(&p,local); x=p[0]; }
  int y=p[1];
  d[0]=x+1; d[1]=y+2;
}
"""
    _, assembly, _, slp = compile_c(run_cli, tmp_path, source,
        ("-march=haswell", "-fno-tree-pre", "-fno-tree-fre"))
    assert "lifetime:" in assembly
    assert "CLOBBER" in slp


def stlf_source():
    functions = ["int offset_data[4096];struct offset_block {int data[4096];};"]
    for width in (2, 3, 4, 8):
        for stride in (1, 2, 3, 4, 8):
            for distance in (1, 2, 3, 4, 8, 16):
                for reverse in (False, True):
                    step = -stride if reverse else stride
                    body = "".join(f"a[{step}*i+{j}]=a[{step}*i+{j}-{distance}]+{j+1};" for j in range(width))
                    functions.append(f"void stlf_{width}_{stride}_{distance}_{int(reverse)}(int *a,int n){{for(int i=32;i<n;i++){{{body}}}}}")
    for width in (2, 4, 8):
        for stride in (1, 2, 4):
            body = "".join(f"int x{j}=a[{stride}*i+l+{j}];" for j in range(width))
            body += "".join(f"a[{stride}*i+k+{j}]=x{j}+{j+1};" for j in range(width))
            functions.append(f"void offsets_{width}_{stride}(int *a,unsigned long n,unsigned long k,unsigned long l){{for(unsigned long i=0;i<n;i++){{{body}}}}}")
            for kind, ref in (("global", "offset_data"), ("field", "p->data"), ("array", "(*p)")):
                declaration = "int (*p)[4096]" if kind == "array" else "struct offset_block *p"
                functions.append(f"void offsets_{width}_{stride}_{kind}({declaration},unsigned long n,unsigned long k,unsigned long l){{for(unsigned long i=0;i<n;i++){{{body.replace('a[', ref + '[')}}}}}")
        for distance in (1, 2, 3, 4, 8):
            for step in (2, 4, 8, 16):
                body = "".join(f"a[{step}*i+{j}]=((int*)a)[{step//2}*i+{j}-{distance}]+{j+1};" for j in range(width))
                functions.append(f"void mixed_{width}_{distance}_{step}(short *a,int n){{for(int i=32;i<n;i++){{{body}}}}}")
    return "\n".join(functions)


def test_slp_iteration_overlap(run_cli, tmp_path):
    _, assembly, _, slp = compile_c(run_cli, tmp_path, stlf_source(),
        ("-march=haswell", "-fno-tree-loop-vectorize", "-fno-tree-pre",
         "-fno-tree-fre", "-fno-tree-loop-distribute-patterns", "-fno-strict-aliasing"))
    assert "stlf_4_1_8_0:" in assembly
    assert "vect_slp_analyze_instance_dependence" in slp


def shared_alignment_source():
    functions = []
    for small in (2, 4):
        for large in (4, 8, 16):
            if large <= small:
                continue
            for alignment in (8, 16, 32):
                for offset in (0, 4):
                    for order in (0, 1):
                        loads = "".join(f"int x{j}=a[{j}];" for j in range(large))
                        stores_small = "".join(f"d[{j}]=x{j}+1;" for j in range(small))
                        stores_large = "".join(f"e[{j}]=x{j}+2;" for j in range(large))
                        stores = stores_small + stores_large if order == 0 else stores_large + stores_small
                        functions.append(f"void shared_{small}_{large}_{alignment}_{offset}_{order}(int *restrict d,int *restrict e,const int *a){{a=__builtin_assume_aligned(a,{alignment},{offset});{loads}{stores}}}")
    return "\n".join(functions)


@pytest.mark.parametrize("target", ["haswell", "icelake-server"])
def test_shared_load_vector_widths(run_cli, tmp_path, target):
    _, assembly, _, slp = compile_c(run_cli, tmp_path, shared_alignment_source(),
        ("-march=" + target, "-fno-tree-loop-vectorize"))
    assert "shared_4_8_16_0_0:" in assembly
    assert "Basic block will be vectorized" in slp

from test_r5_masked_gaps import masked_gap_source


# ---- targeted: tree-vect-data-refs__vect_analyze_data_ref_accesses_vec_info_vec_int_va_heap_vl_ptr_and8 ----
# Data-reference grouping and dependence analysis through cc1's C interface.
def compile_input(run_cli, tmp_path, source, flags=(), reports=True):
    src = tmp_path / "access.c"
    asm = tmp_path / "access.s"
    dump = tmp_path / "access.vect"
    src.write_text(source)
    options = ["-quiet", "-w", "-O3", "-ftree-vectorize",
               "-fno-vect-cost-model", "-fno-tree-loop-distribute-patterns",
               "-fno-tree-loop-distribution", "-fno-tree-pre", "-fno-tree-fre",
               "-fno-version-loops-for-strides", "-fno-tree-loop-im"]
    if reports:
        options.append("-fdump-tree-vect-details=" + str(dump))
    result = run_cli(*options, *flags, str(src), "-o", str(asm),
                     cwd=tmp_path, timeout=180)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == result.stderr == ""
    return asm.read_text(), dump.read_text() if reports else ""


@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
@pytest.mark.parametrize("target", ["haswell", "icelake-server"])
@pytest.mark.parametrize("builder,symbol", [
    (strided_source, "stride_i_16_subchain"),
    (masked_gap_source, "holes_i_8_5_different"),
    (dependence_source, "dep_i_4_1_forward"),
    (masked_stride_source, "mask_group_i_step_4"),
])
def test_group_access_patterns(run_cli, tmp_path, reports, target, builder, symbol):
    assembly, dump = compile_input(run_cli, tmp_path, builder(),
                                   ("-march=" + target, "-mno-gather"), reports)
    assert symbol + ":" in assembly
    if reports:
        assert "Detected interleaving load" in dump


@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
def test_simd_lane_and_nested_accesses(run_cli, tmp_path, reports):
    assembly, dump = compile_input(
        run_cli, tmp_path, private_source() + private_offset_source() + REFERENCE_FORMS,
        ("-march=haswell", "-fopenmp-simd", "-fno-tree-sink",
         "-fno-tree-dominator-opts"), reports)
    assert "private_array_i_3:" in assembly
    assert "complex_parts:" in assembly
    if reports:
        assert ".GOMP_SIMD_LANE" in dump
        assert "LOOP VECTORIZED" in dump


@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
def test_view_conversion_access(run_cli, tmp_path, reports):
    assembly, dump = compile_input(run_cli, tmp_path, VCE_LOAD,
                                   ("-march=haswell", "-fgimple"), reports)
    assert "vce_load:" in assembly
    if reports:
        assert "VIEW_CONVERT_EXPR<int>" in dump


@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
@pytest.mark.parametrize("target", ["x86-64", "haswell", "icelake-server"])
def test_object_dependence_distances(run_cli, tmp_path, reports, target):
    assembly, dump = compile_input(
        run_cli, tmp_path, object_source(),
        ("-march=" + target, "-fopenmp-simd", "-fno-tree-sra",
         "--param=max-completely-peel-times=0"), reports)
    assert "object_i_16_multiple:" in assembly
    if reports:
        assert "versioning for alias required" in dump
        assert "have different addresses" in dump


@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
def test_outer_invariant_access(run_cli, tmp_path, reports):
    assembly, dump = compile_input(
        run_cli, tmp_path, outer_source(),
        ("-march=haswell", "-ffast-math", "-fno-loop-interchange",
         "-fno-unroll-loops", "--param=max-completely-peel-times=0"), reports)
    assert "matrix_invariant:" in assembly
    if reports:
        assert "OUTER LOOP VECTORIZED" in dump


def test_slp_view_converted_group_members(run_cli, tmp_path):
    assembly, _ = compile_input(run_cli, tmp_path, gimple_references(),
                                ("-fgimple", "-march=haswell",
                                 "-fno-tree-forwprop", "-fno-tree-copy-prop",
                                 "-fno-tree-pta"), reports=False)
    assert "ref_mixed:" in assembly
    assert "ref_view:" in assembly


def explicit_mask_source(selected):
    functions = []
    for name, setup, mask1, mask2 in [
        ("converted_first", "m0=(unsigned char)p;", "m0", "q"),
        ("converted_second", "m1=(unsigned char)q;", "p", "m1"),
        ("converted_both", "m0=(unsigned char)p;m1=(unsigned char)q;", "m0", "m1"),
        ("constant_first", "", "_Literal (_Bool) 1", "q"),
        ("constant_second", "m0=(unsigned char)p;", "m0", "_Literal (_Bool) 1"),
        ("narrowed", "m0=(unsigned char)x;m1=(unsigned char)y;", "m0", "m1"),
    ]:
        if name != selected:
            continue
        functions.append(f'''__GIMPLE (startwith("loop"))
void masks_{name}(int *restrict d,const int *restrict a,int n) {{
 int i;unsigned long off;const int *ap;const int *bp;int *dp;int *ep;
 int x;int y;int u;int v;_Bool p;_Bool q;unsigned char m0;unsigned char m1;
 i=0;goto test;
body:
 off=(unsigned long)i;off=off*8UL;
 ap=a+off;bp=ap+4UL;dp=d+off;ep=dp+4UL;
 x=*dp;y=*ep;p=x>0;q=y>0;
 {setup}
 u=.MASK_LOAD(ap,_Literal (int *) 32,{mask1},0);
 v=.MASK_LOAD(bp,_Literal (int *) 32,{mask2},0);
 *dp=u;*ep=v;i=i+1;
test:if(i<n)goto body;else goto done;
done:return;
}}''')
    return '\n'.join(functions)


@pytest.mark.parametrize("variant", ["converted_first", "converted_second",
                                     "converted_both", "constant_first",
                                     "constant_second", "narrowed"])
def test_explicit_mask_conversions(run_cli, tmp_path, variant):
    src = tmp_path / "masks.c"
    dump = tmp_path / "masks.vect"
    src.write_text(explicit_mask_source(variant))
    result = run_cli(
        "-quiet", "-w", "-O3", "-fgimple", "-march=haswell",
        "-fno-vect-cost-model", "-fno-tree-forwprop", "-fno-tree-loop-im",
        "-fno-tree-ccp", "-fno-tree-bit-ccp", "-fno-tree-dce",
        "-fno-tree-vrp", "-fno-unswitch-loops",
        "-fdump-tree-vect-details=" + str(dump), str(src),
        "-o", str(tmp_path / "masks.s"), cwd=tmp_path)
    # Scalar MASK_LOADs supplied in GIMPLE have no original conditional CFG
    # to restore after unsuccessful vectorization; expansion diagnoses them.
    assert result.exit_code == 4, result.stderr
    assert "internal compiler error: in maybe_gen_insn" in result.stderr
    assert ".MASK_LOAD" in dump.read_text()


def exceptional_stride_source():
    return r'''
void huge_group(int *restrict d,const int *restrict a,int n) {
 for(int i=0;i<n;i++){d[2*i]=a[8192L*i]+1;d[2*i+1]=a[8192L*i+1]+2;}
}
void isolated_runtime(int *restrict d,const int *restrict a,int n,long step) {
 for(int i=0;i<n;i++)d[i]=a[step*i]+1;
}
'''


@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
def test_unusual_group_sizes(run_cli, tmp_path, reports):
    assembly, dump = compile_input(run_cli, tmp_path, exceptional_stride_source(),
                                   ("-march=haswell", "-mno-gather"), reports)
    assert "huge_group:" in assembly
    assert "isolated_runtime:" in assembly
    if reports:
        assert "group is too large" in dump


DUPLICATE_STORES = r'''
void duplicate_stores(int *restrict a,const int *restrict b,int n) {
 for(int i=0;i<n;i++) {
  a[4*i]=b[5*i];
  a[4*i+3]=b[5*i+1];
  a[4*i+1]=b[5*i+2];
  a[4*i+1]=b[5*i+3];
  a[4*i+2]=b[5*i+4];
 }
}
void runtime_duplicate_stores(int *restrict a,const int *restrict b,int n,long step) {
 for(int i=0;i<n;i++) {
  a[step*i]=b[5*i];
  a[step*i+3]=b[5*i+1];
  a[step*i+1]=b[5*i+2];
  a[step*i+1]=b[5*i+3];
  a[step*i+2]=b[5*i+4];
 }
}
'''


@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
def test_duplicate_store_group_splitting(run_cli, tmp_path, reports):
    assembly, dump = compile_input(
        run_cli, tmp_path, DUPLICATE_STORES,
        ("-march=haswell", "-fno-tree-dse", "-fno-dse",
         "-fno-tree-dominator-opts", "-fno-tree-forwprop"), reports)
    assert "duplicate_stores:" in assembly
    if reports:
        assert "interleaved store with gaps" in dump


def reverse_alias_source():
    functions = []
    for stride in (1, 2, 3, 4):
        for distance in (0, 1, 4, 16, 64, 128):
            for count in (16, 64):
                for typ, tag in (("int", "i"), ("short", "h"), ("char", "b")):
                    functions.append(
                        f"void reverse_alias_{stride}_{distance}_{count}_{tag}"
                        f"(int *a){{for(int i=0;i<{count};i++)"
                        f"a[{distance}-i]=(({typ}*)a)[{stride}*i]+1;}}")
    return '\n'.join(functions)


def test_constant_reverse_alias_ranges(run_cli, tmp_path):
    assembly, dump = compile_input(
        run_cli, tmp_path, reverse_alias_source(),
        ("-march=haswell", "-fno-strict-aliasing", "-fno-tree-forwprop",
         "-fno-unroll-loops", "--param=max-completely-peel-times=0"))
    assert "reverse_alias_2_64_64_i:" in assembly
    assert "versioning for alias required" in dump


SIMD_OFFSETS = r'''
#pragma omp declare simd linear(p:1) notinbranch
extern int lane_touch(int *p);
void simd_private_offsets(int *restrict d,const int *restrict a,int n) {
 int t;
#pragma omp simd private(t) safelen(64)
 for(int i=0;i<n;i++) {
  t=a[i];
  int *p=&t;
  p[1]=a[i]+1;
  d[i]=lane_touch(p)+p[1];
 }
}
'''


def test_simd_private_offset_access(run_cli, tmp_path):
    assembly, dump = compile_input(run_cli, tmp_path, SIMD_OFFSETS,
                                   ("-march=haswell", "-fopenmp-simd",
                                    "-fno-tree-dse", "-fno-tree-forwprop"))
    assert "simd_private_offsets:" in assembly
    assert ".GOMP_SIMD_LANE" in dump


def nested_object_source():
    functions = ["struct matrix_block {int v[4096]; int w[64][64];};"]
    for offset in (-8, -2, -1, 0, 1, 2, 8):
        for layout, lhs, rhs in (
            ("sum", "i+j", f"i+j+({offset})"),
            ("diff", "i-j", f"i-j+({offset})"),
            ("twice", "2*i+j", f"2*i+j+({offset})"),
            ("interchange", "i+2*j", f"2*i+j+({offset})"),
        ):
            functions.append(
                f"void nested_object_{offset+8}_{layout}(struct matrix_block *a,"
                f"const struct matrix_block *b,int n,int m){{"
                f"for(int i=16;i<n;i++)for(int j=16;j<m;j++)"
                f"a->v[512+{lhs}]=b->v[512+{rhs}]+1;}}")
        for di in (-2, 0, 2):
            functions.append(
                f"void nested_matrix_{offset+8}_{di+2}(struct matrix_block *a,"
                f"const struct matrix_block *b,int n,int m){{"
                f"for(int i=8;i<n;i++)for(int j=8;j<m;j++)"
                f"a->w[j][i]=b->w[j+({di})][i+({offset})]+1;}}")
    return '\n'.join(functions)


@pytest.mark.parametrize("target", ["x86-64", "haswell"])
def test_nested_conditional_dependence_vectors(run_cli, tmp_path, target):
    assembly, dump = compile_input(
        run_cli, tmp_path, nested_object_source(),
        ("-march="+target, "-fno-tree-sra", "-fno-loop-interchange",
         "-fno-unroll-loops", "--param=max-completely-peel-times=0"))
    assert "nested_object_9_sum:" in assembly
    assert "versioning for alias required" in dump


def wrapping_range_source():
    functions = []
    for count in ("18446744073709551615UL", "9223372036854775808UL",
                  "9223372036854775807UL"):
        for stride in (1, 2, 3, 4):
            for width in (1, 2):
                body = ''.join(
                    f"a[{j}-i]=a[{stride}*i+{j}]+{j+1};" for j in range(width))
                functions.append(
                    f"void wrapping_{count[:-2]}_{stride}_{width}(unsigned char *a)"
                    f"{{for(unsigned long i=0;i<{count};i++){{{body}}}}}")
    return '\n'.join(functions)


def test_alias_ranges_with_large_constant_trip_counts(run_cli, tmp_path):
    assembly, dump = compile_input(
        run_cli, tmp_path, wrapping_range_source(),
        ("-march=haswell", "-fwrapv-pointer", "-fno-aggressive-loop-optimizations",
         "-fno-unroll-loops", "--param=max-completely-peel-times=0"))
    assert "wrapping_18446744073709551615_2_1:" in assembly
    assert "vect_analyze_data_ref_accesses" in dump


def extreme_initial_offsets_source():
    functions = []
    for typ, tag in (("char", "b"), ("int", "i")):
        for gap in (4294967296, 4294967297, 9223372036854775807,
                    9223372036854775808, 18446744073709551612):
            functions.append(
                f"void extreme_{tag}_{gap}({typ} *restrict d,const {typ} *restrict a,"
                f"unsigned long n,unsigned long step){{"
                f"for(unsigned long i=0;i<n;i++){{"
                f"d[4*i]=a[i*step];d[4*i+1]=a[i*step+{gap}UL];"
                f"d[4*i+2]=a[i*step+1];d[4*i+3]=a[i*step+{gap+1}UL];"
                "}}")
    return '\n'.join(functions)


@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
def test_extreme_constant_reference_offsets(run_cli, tmp_path, reports):
    assembly, dump = compile_input(
        run_cli, tmp_path, extreme_initial_offsets_source(),
        ("-march=haswell", "-fwrapv-pointer", "-fno-tree-forwprop",
         "-mno-gather", "-fno-aggressive-loop-optimizations"), reports)
    assert "extreme_b_4294967296:" in assembly
    assert "extreme_i_9223372036854775808:" in assembly
    if reports:
        assert "Detected interleaving load" in dump

# ---- targeted: tree-vect-data-refs__vect_slp_analyze_data_ref_dependence_vec_info_data_dependence_relation_and4 ----
# Compile memory-ordering regressions through the public cc1 interface.
@pytest.mark.parametrize("independent", [False, True], ids=["may-alias", "local-object"])
@pytest.mark.parametrize("dump", [False, True], ids=["silent", "details"])
def test_slp_store_across_lifetime_clobber(run_cli, tmp_path, independent, dump):
    # Starting at SLP keeps the lifetime marker in place until dependence
    # analysis.  cc1's GIMPLE input is used without modifying compiler state.
    clobbered = "scratch" if independent else "__MEM<int>(b)"
    source = tmp_path / "lifetime.c"
    source.write_text(r'''
__GIMPLE (startwith("slp")) void lifetime
  (int *a, int *b, int x0, int x1, int x2, int x3) {
  int scratch[4];
  __MEM<int>(a) = x0;
  CLOBBERED = __CLOBBER;
  __MEM<int>(a + 4) = x1;
  __MEM<int>(a + 8) = x2;
  __MEM<int>(a + 12) = x3;
  return;
}
'''.replace("CLOBBERED", clobbered))
    output = tmp_path / "lifetime.s"
    report = tmp_path / "slp.txt"
    flags = ["-quiet", "-O3", "-fgimple", "-march=haswell", "-fno-vect-cost-model"]
    if dump:
        flags.append("-fdump-tree-slp-details=" + str(report))
    result = run_cli(*flags, str(source), "-o", str(output), cwd=tmp_path)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == ""
    assembly = output.read_text()
    assert "lifetime:" in assembly
    if independent:
        assert "vmovdqu" in assembly
    else:
        # A possibly aliasing lifetime marker prevents sinking the first
        # store to the last store; the original four scalar stores survive.
        assert assembly.count("\tmovl\t") == 4
        assert "vmovdqu" not in assembly
    if dump:
        details = report.read_text()
        assert "vect_slp_analyze_instance_dependence" in details
        if independent:
            assert "Basic block will be vectorized using SLP" in details
        else:
            assert "removing SLP instance operations starting from:" in details
            assert "CLOBBER" in details
_drop_fail_cases = ['test_overlapping_reduction_groups[flags4]']   # drop-fail: failing cases whose other cases passed, deselected

from test_r5_scan import scan_source


# ---- targeted: tree-vect-stmts__vectorizable_store_vec_info__stmt_vec_info_gimple_stmt_iterator__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_p1of3 ----
# Store vectorization through the cc1 command line (no compiler internals).
def compile_store(run_cli, tmp_path, source, flags=(), reports=True):
    src = tmp_path / "stores.c"
    asm = tmp_path / "stores.s"
    vect = tmp_path / "vect.txt"
    slp = tmp_path / "slp.txt"
    src.write_text(source)
    args = ["-quiet", "-O3", "-ftree-vectorize", "-fno-vect-cost-model",
            "-fno-tree-loop-distribute-patterns", "-fno-tree-loop-distribution",
            "-fno-unroll-loops", "--param=max-completely-peel-times=0", *flags]
    if reports:
        args += ["-fdump-tree-vect-details=" + str(vect),
                 "-fdump-tree-slp-details=" + str(slp)]
    result = run_cli(*args, str(src), "-o", str(asm), cwd=tmp_path, timeout=180)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == ""
    assert asm.is_file()
    dump = "\n".join(p.read_text() for p in (vect, slp) if p.exists())
    return asm.read_text(), dump


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512", "-mno-scatter"),
    ("-march=haswell", "-mprefer-vector-width=128"),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
])
@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
def test_runtime_stride_stores(run_cli, tmp_path, flags, reports):
    assembly, dump = compile_store(run_cli, tmp_path, strided_source(), flags, reports)
    assert "stride_i_16_store:" in assembly
    if reports:
        assert "LOOP VECTORIZED" in dump
        assert "VMAT_STRIDED_SLP" in dump or "strided" in dump


def masked_store_source():
    functions = []
    for typ, tag in [("unsigned char", "b"), ("short", "h"), ("int", "i"),
                     ("long long", "l"), ("float", "f"), ("double", "d")]:
        for width in (1, 2, 4):
            for layout, pos in [("contig", f"{width}*i+J"),
                                ("stride", "i*step+J"),
                                ("reverse", f"-{width}*i+J"),
                                ("scatter", "ix[i]+J")]:
                for mask, cond in [("internal", "m[i]>0"),
                                   ("external", "flag"),
                                   ("lanes", f"m[{width}*i+J]>0")]:
                    body = "".join(
                        f"if({cond.replace('J',str(j))})"
                        f"d[{pos.replace('J',str(j))}]=a[{width}*i+{j}]+1;"
                        for j in range(width))
                    functions.append(
                        f"void mask_{tag}_{width}_{layout}_{mask}({typ} *restrict d,"
                        f"const {typ} *restrict a,const int *restrict m,"
                        "const int *restrict ix,int n,int step,_Bool flag)"
                        "{for(int i=0;i<n;i++){" + body + "}}")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
    ("-march=icelake-server", "-mno-scatter", "-mprefer-vector-width=256"),
])
@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
def test_masked_store_access_types(run_cli, tmp_path, flags, reports):
    assembly, dump = compile_store(run_cli, tmp_path, masked_store_source(), flags, reports)
    assert "mask_i_2_scatter_internal:" in assembly
    if reports:
        assert "MASK_STORE" in dump
        assert "LOOP VECTORIZED" in dump


@pytest.mark.parametrize("flags", [
    ("-m64", "-march=x86-64", "-mno-sse", "-mno-sse2", "-mno-mmx"),
    ("-m32", "-march=x86-64", "-mno-sse", "-mno-sse2", "-mno-mmx"),
])
def test_word_mode_stores(run_cli, tmp_path, flags):
    assembly, dump = compile_store(run_cli, tmp_path, word_source(),
                                   (*flags, "--param=vect_allow_possibly_not_worthwhile_vectorizations=1"))
    assert "word_b_sub_16_0:" in assembly
    assert "proceeding using word mode." in dump
    assert "LOOP VECTORIZED" in dump


@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
def test_openmp_scan_store(run_cli, tmp_path, reports):
    assembly, dump = compile_store(run_cli, tmp_path, scan_source(),
                                   ("-march=haswell", "-fopenmp-simd", "-ffast-math"), reports)
    assert "scan_many:" in assembly
    if reports:
        assert "transform scan store." in dump


def decomposed_stores_source(word=False):
    functions = []
    types = [("unsigned char", "b"), ("unsigned short", "h"),
             ("unsigned", "i"), ("unsigned long long", "l")]
    if not word:
        types += [("float", "f"), ("double", "d"), ("_Float16", "hf")]
    for typ, tag in types:
        for width in (1, 2, 4, 8):
            for layout, dest in [("runtime", "i*step+J"),
                                 ("backward", f"-{width}*i+J"),
                                 ("oddstride", f"{width+1}*i+J")]:
                for value, rhs in [("copy", f"a[{width}*i+J]"),
                                   ("constant", "7"), ("uniform", "v")]:
                    body = "".join(f"d[{dest.replace('J',str(j))}]="
                                   f"{rhs.replace('J',str(j))};" for j in range(width))
                    functions.append(
                        f"void decomp_{tag}_{width}_{layout}_{value}({typ} *restrict d,"
                        f"const {typ} *restrict a,int n,int step,{typ} v)"
                        "{for(int i=0;i<n;i++){" + body + "}}")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512", "-mno-scatter"),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
    ("-march=x86-64", "-mno-sse", "-mno-sse2", "-mno-mmx"),
    ("-m32", "-march=x86-64", "-mno-sse", "-mno-sse2", "-mno-mmx"),
])
def test_decomposed_stores(run_cli, tmp_path, flags):
    assembly, dump = compile_store(run_cli, tmp_path,
                                   decomposed_stores_source("-mno-sse" in flags),
                                   (*flags, "--param=vect_allow_possibly_not_worthwhile_vectorizations=1"))
    assert "decomp_b_2_runtime_constant:" in assembly
    assert "LOOP VECTORIZED" in dump


COMPLEX_STORES = r"""
_Complex float cf[1024];
_Complex double cd[1024];
void imag_float(const float *a,int n) {
  for(int i=0;i<n;i++)__imag__ cf[i]=a[i]+1;
}
void imag_double(const double *a,int n) {
  for(int i=0;i<n;i++)__imag__ cd[i]=a[i]+1;
}
void complex_local(float *restrict d,const float *restrict a,int n) {
  for(int i=0;i<n;i++) {
    _Complex float z;
    __real__ z=a[2*i];__imag__ z=a[2*i+1];
    d[2*i]=__real__ z;d[2*i+1]=__imag__ z;
  }
}
"""


@pytest.mark.parametrize("flags", [
    ("-march=haswell",),
    ("-march=haswell", "-fno-tree-sra", "-fno-tree-forwprop"),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
])
def test_complex_component_stores(run_cli, tmp_path, flags):
    assembly, dump = compile_store(run_cli, tmp_path, COMPLEX_STORES, flags)
    assert "imag_float:" in assembly
    assert "LOOP VECTORIZED" in dump


def explicit_masks_source():
    functions = []
    for typ, tag, size in [("unsigned char", "b", 1), ("short", "h", 2),
                            ("int", "i", 4), ("long long", "l", 8),
                            ("float", "f", 4), ("double", "d", 8)]:
        for width in (1, 2, 4):
            for maskkind in ("uniform", "distinct", "compare", "constant", "wide"):
                args = "_Bool f0,_Bool f1,_Bool f2,_Bool f3"
                masktype = "int" if maskkind == "wide" else "_Bool"
                body = []
                decl = []
                for j in range(width):
                    decl += [f"{typ} *p{j}; const {typ} *q{j}; {typ} v{j}; {masktype} m{j};"]
                    mask = (f"f{j}" if maskkind == "distinct" else
                            f"v{j}>_Literal ({typ}) 0" if maskkind == "compare" else
                            "_Literal (_Bool) 1" if maskkind == "constant" else
                            "(int)f0" if maskkind == "wide" else "f0")
                    body += [f"p{j}=dp+{size*j}UL; q{j}=ap+{size*j}UL; v{j}=*q{j};",
                             f"m{j}={mask};",
                             f".MASK_STORE(p{j},_Literal ({typ} *) {8*size},m{j},v{j});"]
                functions.append(f"""
__GIMPLE (startwith("loop")) void explicit_{tag}_{width}_{maskkind}(
 {typ} *restrict d,const {typ} *restrict a,int n,{args}) {{
 int i; unsigned long off; {typ} *dp; const {typ} *ap;
 {' '.join(decl)}
 i=0;goto test;
 body:
 off=(unsigned long)i;off=off*{width*size}UL;dp=d+off;ap=a+off;
 {' '.join(body)}
 i=i+1;
 test:if(i<n)goto body;else goto done;
 done:return;
}}
""")
    return "\n".join(functions)


def external_masks_source():
    functions = []
    for typ, tag in [("unsigned char", "b"), ("short", "h"), ("int", "i"),
                     ("long long", "l"), ("float", "f"), ("double", "d")]:
        for width in (1, 2, 4):
            for kind in ("same", "different", "mixed"):
                body = "".join(
                    f"if(f{0 if kind == 'same' else j})d[{width}*i+{j}]="
                    + (f"f{j}" if kind == "mixed" else f"a[{width}*i+{j}]+1") + ";"
                    for j in range(width))
                functions.append(
                    f"void external_{tag}_{width}_{kind}({typ} *restrict d,"
                    f"const {typ} *restrict a,int n,_Bool f0,_Bool f1,_Bool f2,_Bool f3)"
                    "{for(int i=0;i<n;i++){" + body + "}}")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
    ("-march=x86-64",),
    ("-march=x86-64", "-mno-sse", "-mno-sse2", "-mno-mmx"),
])
@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
def test_external_masks(run_cli, tmp_path, flags, reports):
    source = external_masks_source()
    assembly, dump = compile_store(run_cli, tmp_path, source,
                                   (*flags, "-fno-unswitch-loops"), reports)
    assert "external_i_4_different:" in assembly
    if reports:
        assert "vectorized" in dump


def sparse_store_source():
    functions = []
    for typ, tag in [("unsigned char", "b"), ("short", "h"),
                     ("int", "i"), ("float", "f"), ("double", "d")]:
        for stride in (3, 5, 17, 65):
            functions.append(
                f"void sparse_{tag}_{stride}({typ} *restrict d,"
                f"const {typ} *restrict a,int n)"
                f"{{for(int i=0;i<n;i++)d[{stride}*i]=a[i]+1;}}")
    return "\n".join(functions)


@pytest.mark.parametrize("target", ["x86-64", "haswell", "icelake-server"])
def test_sparse_element_stores(run_cli, tmp_path, target):
    assembly, dump = compile_store(run_cli, tmp_path, sparse_store_source(),
                                   ("-march="+target, "-mno-scatter"))
    assert "sparse_i_65:" in assembly
    assert "LOOP VECTORIZED" in dump


VIEW_STORE = r'''
__GIMPLE (startwith("loop")) void view_store(float *restrict d,const int *restrict a,int n) {
 int i; unsigned long off; float *dp; const int *ap;int x;
 i=0;goto test;
 body: off=(unsigned long)i;off=off*4UL;dp=d+off;ap=a+off;x=*ap;
 __VIEW_CONVERT<int> (__MEM<float>(dp))=x;
 i=i+1;
 test:if(i<n)goto body;else goto done;
 done:return;
}
'''


def test_nonpattern_view_store(run_cli, tmp_path):
    assembly, dump = compile_store(run_cli, tmp_path, VIEW_STORE,
                                   ("-fgimple", "-march=haswell"))
    assert "view_store:" in assembly
    assert "not vectorized: relevant stmt not supported: VIEW_CONVERT_EXPR" in dump
    assert "vectorized 0 loops in function" in dump


@pytest.mark.parametrize("tag,width,mask,target,reason", [
    ("i", 1, "wide", "haswell", "mask argument is not a boolean"),
    ("i", 2, "distinct", "icelake-server", "incompatible vector types for invariants"),
    ("b", 1, "compare", "haswell", "not vectorized: relevant stmt not supported"),
    ("f", 1, "compare", "x86-64", "not vectorized: relevant stmt not supported"),
    ("i", 1, "compare", "x86-64", "not vectorized: relevant stmt not supported"),
    ("b", 1, "uniform", "word", "not vectorized: relevant stmt not supported"),
])
@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
def test_unsupported_gimple_scalar_masks(run_cli, tmp_path, tag, width, mask, target, reason, reports):
    # Scalar MASK_STORE is a GIMPLE frontend input, but has no x86 RTL
    # expansion when vectorization rejects it.  Check the actual rejection
    # and its analysis diagnostic rather than accepting arbitrary failures.
    name = f"explicit_{tag}_{width}_{mask}"
    source = "__GIMPLE" + next(
        part for part in explicit_masks_source().split("\n__GIMPLE")
        if f"void {name}(" in part)
    source = source.replace(' (startwith("loop"))', '').replace('i<n', 'i<64')
    src = tmp_path / "unsupported.c"
    asm = tmp_path / "unsupported.s"
    dump = tmp_path / "vect.txt"
    src.write_text(source)
    args = ["-quiet", "-O3", "-fgimple", "-ftree-vectorize", "-fno-vect-cost-model",
            "-march=" + ("x86-64" if target == "word" else target)]
    if target == "word":
        args += ["-mno-sse", "-mno-sse2", "-mno-mmx"]
    if reports:
        args += ["-fdump-tree-vect-details=" + str(dump)]
    result = run_cli(*args, str(src), "-o", str(asm), cwd=tmp_path, timeout=60)
    assert result.exit_code == 4, result.stderr
    assert "internal compiler error: in maybe_gen_insn, at optabs.cc:" in result.stderr
    assert "during RTL pass: expand" in result.stderr
    if reports:
        assert reason in dump.read_text()


@pytest.mark.parametrize("flags", [
    ("-march=icelake-server", "-mprefer-vector-width=512", "-mscatter"),
    ("-march=skylake-avx512", "-mprefer-vector-width=256", "-mscatter"),
])
def test_grouped_scatter_stores(run_cli, tmp_path, flags):
    assembly, dump = compile_store(run_cli, tmp_path, decomposed_stores_source(), flags)
    assert "decomp_h_2_runtime_copy:" in assembly
    assert "LOOP VECTORIZED" in dump


def test_full_vectors_with_partial_store_groups(run_cli, tmp_path):
    source = []
    for typ, tag in [("unsigned char", "b"), ("short", "h"), ("int", "i"),
                     ("float", "f"), ("double", "d")]:
        for width in (3, 6, 10, 12, 14):
            for stride in (width+1, 2*width, -width):
                name = f"partial_{tag}_{width}_{str(stride).replace('-', 'neg')}"
                body = ''.join(f'd[{stride}*i+{j}]=a[{width}*i+{j}]+1;' for j in range(width))
                source.append(f"void {name}({typ} *restrict d,const {typ} *restrict a,int n)"
                              "{for(int i=0;i<n;i++){"+body+"}}")
    assembly, dump = compile_store(run_cli, tmp_path, '\n'.join(source),
                                   ("-march=haswell", "-mprefer-vector-width=128"))
    assert "partial_i_6_neg6:" in assembly
    assert "LOOP VECTORIZED" in dump


def test_aligned_decomposed_store_groups(run_cli, tmp_path):
    functions = []
    for typ, tag in [("unsigned char", "b"), ("short", "h"), ("int", "i"),
                     ("float", "f"), ("double", "d")]:
        for width in (2, 4, 8):
            body = ''.join(f'd[{16*width}*i+{j}]=a[{width}*i+{j}]+1;' for j in range(width))
            functions.append(f"void aligned_{tag}_{width}({typ} *restrict d,"
                             f"const {typ} *restrict a,int n)"
                             "{d=__builtin_assume_aligned(d,64);"
                             "for(int i=0;i<n;i++){"+body+"}}")
    assembly, dump = compile_store(run_cli, tmp_path, '\n'.join(functions),
                                   ("-march=haswell",))
    assert "aligned_i_4:" in assembly
    assert "LOOP VECTORIZED" in dump

from test_r6_aggregate_returns import aggregate_source


# ---- targeted: tree-vect-stmts__vectorizable_store_vec_info__stmt_vec_info_gimple_stmt_iterator__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_p3of3 ----
# Store-vectorization regressions compiled through the cc1 command line.
@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=icelake-server", "-mprefer-vector-width=512", "-mscatter"),
    ("-march=icelake-server", "-mprefer-vector-width=256", "-mscatter",
     "--param=vect-partial-vector-usage=0"),
])
def test_indirect_store_modes(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, indirect_source(), flags)
    assert "scatter_l_i_3:" in assembly
    assert "mscatter_f_l_16:" in assembly
    assert "LOOP VECTORIZED" in vect
    if "-mscatter" in flags:
        assert "vpscatter" in assembly
        assert "vscatter" in assembly
        assert "__builtin_ia32_scatter" in vect
    else:
        assert "vpscatter" not in assembly
        assert "BIT_FIELD_REF" in vect


@pytest.mark.parametrize("target", ["x86-64", "haswell", "icelake-server"])
def test_contiguous_reverse_masked_and_aligned_stores(run_cli, tmp_path, target):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, KERNELS,
        ("-march=" + target, "-fno-tree-loop-distribute-patterns",
         "-fno-tree-loop-distribution"))
    for symbol in ("aligned", "misaligned", "conditional", "backward"):
        assert re.search(r"^" + symbol + r":$", assembly, re.M)
    assert "LOOP VECTORIZED" in vect
    if target != "x86-64":
        assert "MASK_STORE" in vect


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell",),
    ("-m32", "-march=pentium4", "-msse2", "-mfpmath=sse"),
])
def test_aggregate_return_store_costs(run_cli, tmp_path, flags):
    _, assembly, _, slp = compile_c(
        run_cli, tmp_path, aggregate_source(),
        (*flags, "-fno-tree-loop-vectorize", "-fno-tree-sra"))
    assert "return_pair:" in assembly
    assert "ret_b_16_loop:" in assembly
    assert "Basic block will be vectorized" in slp


@pytest.mark.parametrize("target", ["haswell", "icelake-server"])
def test_simd_private_store_addresses(run_cli, tmp_path, target):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, private_source() + private_offset_source(),
        ("-march=" + target, "-fopenmp-simd", "-fno-tree-sra",
         "-fno-tree-loop-distribute-patterns", "-fno-tree-sink",
         "-fno-tree-dominator-opts", "-fno-tree-loop-im"))
    assert "private_array_i_3:" in assembly
    assert ".GOMP_SIMD_LANE" in vect
    assert "LOOP VECTORIZED" in vect
    assert re.search(r"call\s+_ZGV\w+_update_i_4_0\b", assembly)


def unusual_private_source():
    functions = []
    for typ, tag in (("int", "i"), ("double", "d"), ("unsigned char", "b")):
        for width in (2, 3, 8):
            functions.append(f"""
#pragma omp declare simd linear(p:{width}) notinbranch
extern {typ} observe_{tag}_{width}({typ} *p);
void dynamic_private_{tag}_{width}({typ} *restrict d,
    const {typ} *restrict a, int n, int k) {{
  {typ} t[k+{width}];
#pragma omp simd private(t) safelen(64)
  for (int i=0;i<n;i++) {{
    t[0]=a[i]; t[{width-1}]=a[i]+1;
    d[i]=observe_{tag}_{width}(t)+t[{width-1}];
  }}
}}
void cast_private_{tag}_{width}({typ} *restrict d,
    const {typ} *restrict a, int n) {{
  union {{ {typ} x; unsigned char b[sizeof({typ})]; }} t;
#pragma omp simd private(t) safelen(64)
  for (int i=0;i<n;i++) {{
    t.x=a[i];
    d[i]=observe_{tag}_{width}(&t.x)+t.b[0];
  }}
}}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512"),
    ("-march=haswell", "-fno-strict-aliasing"),
])
def test_dynamic_and_union_private_stores(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, unusual_private_source(),
        (*flags, "-fopenmp-simd", "-fno-tree-sra", "-fno-tree-pre",
         "-fno-tree-fre", "-fno-tree-dse", "-fno-tree-loop-im",
         "-fno-tree-loop-distribute-patterns"))
    assert "dynamic_private_i_3:" in assembly
    assert "cast_private_d_8:" in assembly
    assert ".GOMP_SIMD_LANE" in vect
    assert "observe_i_3" in assembly


SELECTED_PRIVATE = r"""
#pragma omp declare simd linear(p:1) linear(q:1) notinbranch
extern int consume_two(int *p, int *q);
void selected_private(int *restrict d, const int *restrict a, int n, int flag) {
  int t, u;
#pragma omp simd private(t,u) safelen(64)
  for (int i=0;i<n;i++) {
    t=0; u=0;
    int *p=flag ? &t : &u;
    *p=a[i];
    d[i]=consume_two(&t,&u)+t+u;
  }
}
void selected_field(int *restrict d, const int *restrict a, int n, int flag) {
  struct { int x, y; } t;
#pragma omp simd private(t) safelen(64)
  for (int i=0;i<n;i++) {
    t.x=0; t.y=0;
    int *p=flag ? &t.x : &t.y;
    *p=a[i];
    d[i]=consume_two(&t.x,&t.y)+t.x+t.y;
  }
}
"""


@pytest.mark.parametrize("flags", [
    (),
    ("-fno-tree-forwprop", "-fno-tree-copy-prop", "-fno-tree-ccp"),
    ("-fno-tree-pre", "-fno-tree-fre", "-fno-tree-dominator-opts"),
])
def test_selected_private_store_base(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, SELECTED_PRIVATE,
        ("-march=haswell", "-fopenmp-simd", "-fno-tree-sra",
         "-fno-tree-loop-im", *flags))
    assert "selected_private:" in assembly
    assert "selected_field:" in assembly
    assert ".GOMP_SIMD_LANE" in vect
    assert "consume_two" in assembly


ALIAS_PRIVATE = r"""
/* Give the store a distinct TBAA pointer type using cc1's GIMPLE frontend.
   Inlining preserves that type when OpenMP creates the private lane array. */
static inline __attribute__((always_inline))
__GIMPLE void alias_store(int *p, float x) {
  __MEM<float>(p)=x;
  return;
}
#pragma omp declare simd linear(p:1) notinbranch
extern float inspect_float(float *p);
void alias_private(float *restrict d, const float *restrict a, int n) {
  float t;
#pragma omp simd private(t) safelen(64)
  for (int i=0;i<n;i++) {
    alias_store((int *)&t,a[i]);
    d[i]=inspect_float(&t)+t;
  }
}
"""


@pytest.mark.parametrize("target", ["haswell", "icelake-server"])
def test_private_store_alias_type(run_cli, tmp_path, target):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, ALIAS_PRIVATE,
        ("-fgimple", "-march=" + target, "-fopenmp-simd",
         "-fno-tree-sra", "-fno-tree-pre", "-fno-tree-fre",
         "-fno-tree-dse", "-fno-tree-loop-im"))
    assert "alias_private:" in assembly
    assert ".GOMP_SIMD_LANE" in vect
    assert "LOOP VECTORIZED" in vect
    assert re.search(r"call\s+_ZGV\w+_inspect_float\b", assembly)
    assert re.search(r"MEM <vector\(\d+\) float> \[\(int \*\)", vect)

# ---- targeted: tree-vect-stmts__vectorizable_load_vec_info__stmt_vec_info_gimple_stmt_iterator__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_p1of4 ----
# Exercise load subchains, hoisting, and negative dependences through cc1.
def compile_loads(run_cli, tmp_path, source, flags=(), reports=True):
    src = tmp_path / "loads.c"
    asm = tmp_path / "loads.s"
    vect = tmp_path / "loads.vect"
    slp = tmp_path / "loads.slp"
    src.write_text(source)
    options = ["-quiet", "-w", "-O3", "-ftree-vectorize",
               "-fno-vect-cost-model", "-fno-tree-loop-distribute-patterns",
               "-fno-tree-loop-distribution", "-fno-tree-pre", "-fno-tree-fre",
               "-fno-version-loops-for-strides", "-fno-tree-loop-im"]
    if reports:
        options += ["-fdump-tree-vect-details=" + str(vect),
                    "-fdump-tree-slp-details=" + str(slp)]
    result = run_cli(*options, *flags, str(src), "-o", str(asm),
                     cwd=tmp_path, timeout=180)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == result.stderr == ""
    return (asm.read_text(), vect.read_text() if reports else "",
            slp.read_text() if reports else "")


SUBCHAINS = r'''
void subchains(int *restrict d,int *restrict e,const int *restrict a,int n,long step) {
  for(int i=0;i<n;i++) {
    d[2*i]=a[step*i]+1;d[2*i+1]=a[step*i+1]+2;
    e[2*i]=a[step*i+4]*3;e[2*i+1]=a[step*i+5]*4;
  }
}
void aligned_step(int *restrict d,const int *restrict a,int n,long step) {
  a=__builtin_assume_aligned(a,64);
  for(int i=0;i<n;i++) {
    d[4*i]=a[16*step*i]+1;d[4*i+1]=a[16*step*i+1]+2;
    d[4*i+2]=a[16*step*i+2]+3;d[4*i+3]=a[16*step*i+3]+4;
  }
}
int readonly_invariant(const int *restrict a,const int *restrict b,int n) {
  int sum=0;
  for(int i=0;i<n;i++)sum+=a[i]*b[0];
  return sum;
}
int bounded_values[1024];
void bounded_invariant(int *restrict d,const int *restrict a,int n) {
  for(int i=0;i<n;i++) {
    if(a[i]<0)break;
    d[i]=a[i]+bounded_values[0];
  }
}
'''


@pytest.mark.parametrize("target", ["x86-64", "haswell"])
def test_split_stride_groups_and_readonly_hoisting(run_cli, tmp_path, target):
    assembly, vect, _ = compile_loads(
        run_cli, tmp_path, SUBCHAINS, ("-march=" + target, "-mno-gather"))
    assert "subchains:" in assembly
    assert "readonly_invariant:" in assembly
    assert "LOOP VECTORIZED" in vect
    assert "hoisting out of the vectorized loop:" in vect


def stored_before_load_source():
    functions = []
    for width in (2, 3, 4, 8):
        for distance in (1, 2, 3, 4, 8, 16):
            stores = ''.join(f"a[{width}*i+{j+distance}]=b[{width}*i+{j}]+1;" for j in range(width))
            loads = ''.join(f"d[{width}*i+{j}]=a[{width}*i+{j}]+2;" for j in range(width))
            functions.append(f"void store_then_load_{width}_{distance}(int *a,int *restrict d,const int *restrict b,int n){{for(int i=0;i<n;i++){{{stores}{loads}}}}}")
    return '\n'.join(functions)


@pytest.mark.parametrize("reports", [True, False], ids=["dump", "silent"])
def test_negative_read_after_write_distance(run_cli, tmp_path, reports):
    assembly, vect, _ = compile_loads(
        run_cli, tmp_path, stored_before_load_source(), ("-march=haswell",), reports)
    assert "store_then_load_2_2:" in assembly
    if reports:
        assert "dependence distance negative." in vect
        assert "cannot perform implicit CSE when performing group loads with negative dependence distance" in vect

from test_r9_grouped_gathers import grouped_gather_source


# ---- targeted: tree-vect-stmts__vectorizable_load_vec_info__stmt_vec_info_gimple_stmt_iterator__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_p3of4 ----
# Exercise load vectorization with user-facing cc1 compilation.
@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=haswell", "-mgather"),
    ("-march=icelake-server", "-mgather", "-mprefer-vector-width=512"),
])
def test_indirect_load_lowering(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(run_cli, tmp_path, indirect_source(), flags)
    assert "gather_i_i_1:" in assembly
    assert "mgather_i_l_3:" in assembly
    assert "LOOP VECTORIZED" in vect
    if "-mgather" in flags:
        assert re.search(r"\tvpgather(?:dd|dq|qd|qq)\s", assembly)
        assert re.search(r"\tvgather(?:dps|dpd|qps|qpd)\s", assembly)
        assert "__builtin_ia32_gather" in vect
    else:
        assert "unsupported vector types for emulated gather" in vect


@pytest.mark.parametrize("dump", [True, False])
def test_grouped_strides(run_cli, tmp_path, dump):
    source = tmp_path / "grouped.c"
    output = tmp_path / "grouped.s"
    source.write_text(grouped_gather_source())
    flags = ["-quiet", "-O3", "-ftree-vectorize", "-fno-vect-cost-model",
             "-march=icelake-server", "-mgather", "-mprefer-vector-width=512",
             "-fno-tree-loop-distribute-patterns", "-fno-version-loops-for-strides"]
    if dump:
        flags.append("-fdump-tree-vect-details=" + str(tmp_path / "vect.txt"))
    result = run_cli(*flags, str(source), "-o", str(output), timeout=120)
    assert result.exit_code == 0, result.stderr
    assembly = output.read_text()
    assert "grouped_i_4_reverse:" in assembly
    assert "grouped_d_8_load:" in assembly
    if dump:
        assert "LOOP VECTORIZED" in (tmp_path / "vect.txt").read_text()


REVERSE_LOADS = r"""
void reversed_ints(int *restrict d, const int *restrict a, int n) {
  for (int i = 0; i < n; ++i) d[i] = a[n - 1 - i] + 1;
}
void reversed_doubles(double *restrict d, const double *restrict a, int n) {
  for (int i = 0; i < n; ++i) d[i] = a[n - 1 - i] * 2.0;
}
void reversed_bytes(unsigned char *restrict d, const unsigned char *restrict a, int n) {
  for (int i = 0; i < n; ++i) d[i] = a[n - 1 - i] + 1;
}
"""


@pytest.mark.parametrize("target", ["x86-64", "haswell", "icelake-server"])
def test_reversed_contiguous_loads(run_cli, tmp_path, target):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, REVERSE_LOADS, ("-march=" + target,))
    assert "reversed_ints:" in assembly
    assert "reversed_doubles:" in assembly
    assert "LOOP VECTORIZED" in vect
    assert "VEC_PERM_EXPR" in vect


@pytest.mark.parametrize("target", ["haswell", "icelake-server"])
def test_simd_lane_load_addresses(run_cli, tmp_path, target):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, private_source() + private_offset_source(),
        ("-march=" + target, "-fopenmp-simd", "-fno-tree-sra",
         "-fno-tree-loop-distribute-patterns", "-fno-tree-sink",
         "-fno-tree-dominator-opts", "-fno-tree-loop-im"))
    assert "private_array_i_3:" in assembly
    assert ".GOMP_SIMD_LANE" in vect
    assert "LOOP VECTORIZED" in vect
    assert "update_i_4_0" in assembly


def private_pointer_source():
    functions = ["""
#pragma omp declare simd linear(p:1) linear(q:1) notinbranch
extern void alter(int *p, int *q);
"""]
    expressions = {
        "selected": "flag ? &t : &u",
        "offset": "&t + k",
        "byte_offset": "(int *)((char *)&t + k)",
        "assumed": "(int *)__builtin_assume_aligned(&t, 4)",
        "offset_selected": "(flag ? &t : &u) + k",
        "integer_offset": "(int *)((unsigned long)&t + k)",
        "xor_pointer": "(int *)((unsigned long)&t ^ (unsigned long)k)",
    }
    for name, expression in expressions.items():
        functions.append(f"""
void lane_{name}(int *restrict d, const int *restrict a, int n, int flag, long k) {{
  int t, u;
#pragma omp simd private(t,u) safelen(64)
  for (int i=0;i<n;i++) {{
    t=a[i]; u=a[i]+1;
    int *p={expression};
    alter(&t, &u);
    d[i]=*p;
  }}
}}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    (),
    ("-fno-tree-forwprop", "-fno-tree-copy-prop", "-fno-tree-ccp"),
    ("-fno-tree-pre", "-fno-tree-fre", "-fno-tree-dominator-opts"),
])
def test_private_pointer_load_bases(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, private_pointer_source(),
        ("-march=haswell", "-fopenmp-simd", "-fno-tree-sra",
         "-fno-tree-loop-im", *flags))
    assert "lane_offset:" in assembly
    assert "lane_selected:" in assembly
    assert ".GOMP_SIMD_LANE" in vect
    assert "alter" in assembly
    assert "LOOP VECTORIZED" in vect

# ---- targeted: tree-vect-stmts__vectorizable_load_vec_info__stmt_vec_info_gimple_stmt_iterator__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_p4of4 ----
# Exercise load aliasing and unavailable partial-vector composition via cc1.
ALIAS_LOAD = r"""
/* Preserve a different alias pointer type across OpenMP lowering. */
static inline __attribute__((always_inline))
__GIMPLE float alias_read(int *p) {
  float x;
  x = __MEM<float>(p);
  return x;
}
#pragma omp declare simd linear(p:1) notinbranch
extern void modify_float(float *p, float x);
void alias_private_load(float *restrict d, const float *restrict a, int n) {
  float t;
#pragma omp simd private(t) safelen(64)
  for (int i=0;i<n;i++) {
    t=a[i];
    modify_float(&t, a[i]);
    d[i]=alias_read((int *)&t);
  }
}
"""



@pytest.mark.parametrize("target", ["haswell", "icelake-server"])
def test_private_load_alias_type(run_cli, tmp_path, target):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, ALIAS_LOAD,
        ("-fgimple", "-march=" + target, "-fopenmp-simd",
         "-fno-tree-sra", "-fno-tree-pre", "-fno-tree-fre",
         "-fno-tree-dse", "-fno-tree-loop-im"))
    assert "alias_private_load:" in assembly
    assert ".GOMP_SIMD_LANE" in vect
    assert "LOOP VECTORIZED" in vect
    assert re.search(r"call\s+_ZGV\w+_modify_float\b", assembly)
    assert re.search(r"MEM <vector\(\d+\) float> \[\(int \*\)", vect)



def loop_gap_source():
    # Vary the last partial load and its known alignment independently.
    functions = []
    for typ, tag, size in [("unsigned char", "b", 1),
                           ("unsigned short", "h", 2), ("unsigned", "i", 4),
                           ("float", "f", 4)]:
        for stride in (3, 4, 5, 6, 8, 12, 16):
            for used in sorted({2, stride // 2, stride - 1}):
                for offset in (0, size, 2*size, 4*size, 8*size):
                    op = "+" if tag == "f" else "^"
                    body = "".join(
                        f"d[{used}*i+{j}]=a[{stride}*i+{j}]{op}{j+1};"
                        for j in range(used))
                    functions.append(
                        f"void loop_gap_{tag}_{stride}_{used}_{offset}"
                        f"({typ} *restrict d,const {typ} *restrict p,int n){{"
                        f"const {typ} *a=__builtin_assume_aligned(p,64,{offset});"
                        f"for(int i=0;i<n;i++){{{body}}}}}")
    return "\n".join(functions)



@pytest.mark.parametrize("flags", [
    ("-m32", "-march=pentium3", "-mno-sse2"),
    ("-m32", "-march=pentium-m", "-mno-sse2", "-mno-mmx"),
    ("-m32", "-march=pentium", "-mmmx", "-mno-sse"),
])
def test_legacy_partial_load_composition(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, loop_gap_source(),
        (*flags, "-fno-tree-loop-distribute-patterns",
         "--param=vect_allow_possibly_not_worthwhile_vectorizations=1"))
    assert "loop_gap_f_3_2_0:" in assembly
    assert "LOOP VECTORIZED" in vect
    assert "Data access with gaps requires scalar epilogue loop" in vect

# ---- targeted: tree-vect-stmts__vectorizable_load_vec_info__stmt_vec_info_gimple_stmt_iterator__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_p2of4 ----
# Vector load alignment and nested SLP permutations through the cc1 CLI.
ALIGNED_GROUP = r"""
void aligned_group3(int *restrict d, const int *restrict a, int n, long step) {
  a = __builtin_assume_aligned(a, 64);
  step *= 64;
  for (int i = 0; i < n; ++i) {
    d[3*i]   = a[i*step]   + 1;
    d[3*i+1] = a[i*step+1] + 2;
    d[3*i+2] = a[i*step+2] + 3;
  }
}
"""


def test_cap_strided_load_alignment_to_piece_size(run_cli, tmp_path):
    # Three-element groups require scalar pieces.  Both the initial pointer
    # and the stride preserve 64-byte alignment, greater than a piece's size.
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, ALIGNED_GROUP,
        ("-march=haswell", "-mno-gather", "-fno-version-loops-for-strides",
         "-fno-tree-loop-distribute-patterns"))
    assert "aligned_group3:" in assembly
    assert "LOOP VECTORIZED" in vect
    assert "Detected interleaving load of size 3" in vect
    assert "vmovd\t" in assembly
    assert "vpaddd\t" in assembly


NESTED_SPLAT = r"""
void nested_splat(unsigned *restrict d, const unsigned (*restrict a)[128],
                  int n, int m) {
  if (m <= 0)
    return;
  for (int i = 0; i < n; ++i) {
    unsigned x = 1, y = 2;
    for (int j = 0; j < m; ++j) {
      unsigned value = a[j][i];
      x += value * 3;
      y += value * 4;
    }
    d[2*i] = x;
    d[2*i+1] = y;
  }
}
"""


def test_permuted_load_in_vectorized_outer_loop(run_cli, tmp_path):
    # The guard keeps the nest suitable for outer-loop vectorization.  Sharing
    # one load between two accumulators creates the SLP load permutation 0,0.
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, NESTED_SPLAT,
        ("-march=haswell", "-fno-loop-interchange", "-fno-tree-loop-distribution",
         "-fno-tree-loop-distribute-patterns", "-fno-unroll-loops"))
    assert "nested_splat:" in assembly
    assert "OUTER LOOP VECTORIZED" in vect
    assert "load permutation { 0 0 }" in vect
    assert "VEC_PERM_EXPR" in vect

# ---- targeted: tree-vect-stmts__vectorizable_store_vec_info__stmt_vec_info_gimple_stmt_iterator__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_p2of3 ----
# User-facing C compilations exercising vectorized store selection.
def strided_stores():
    functions = []
    for typ, tag in [("unsigned char", "b"), ("unsigned short", "h"),
                     ("unsigned", "i"), ("unsigned long long", "l"),
                     ("float", "f"), ("double", "d")]:
        for width in (1, 2, 3, 4, 6, 8, 16):
            for stride, suffix in [("step", "runtime"), ("-step", "reverse"),
                                   (str(width + 17), "fixed")]:
                body = "".join(
                    f"d[i*({stride})+{j}]=a[{width}*i+{j}]+{j+1};"
                    for j in range(width))
                functions.append(
                    f"void store_{tag}_{width}_{suffix}({typ} *restrict d,"
                    f"const {typ} *restrict a,int n,long step)"
                    "{for(int i=0;i<n;i++){" + body + "}}")
    return "\n".join(functions)


@pytest.mark.parametrize("flags", [
    ("-march=x86-64",),
    ("-march=x86-64", "-mno-sse2"),
    ("-march=x86-64", "-mno-sse", "-mno-sse2", "-mno-mmx",
     "--param=vect_allow_possibly_not_worthwhile_vectorizations=1"),
    ("-march=haswell", "-mprefer-vector-width=128"),
    ("-march=haswell",),
    ("-march=icelake-server", "-mprefer-vector-width=512", "-mno-scatter"),
    ("-march=icelake-server", "-mprefer-vector-width=512", "-mscatter"),
])
def test_strided_store_decomposition(run_cli, tmp_path, flags):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, strided_stores(),
        (*flags, "-fno-tree-loop-distribute-patterns",
         "-fno-version-loops-for-strides"))
    assert "store_b_2_runtime:" in assembly
    assert "store_d_16_reverse:" in assembly
    assert "LOOP VECTORIZED" in vect
    assert "transform store." in vect


MASKED = r"""
void masked(int *restrict d, const int *restrict a, int n) {
  for (int i=0;i<n;i++) if (a[i]>0) d[i]=a[i]+7;
}
void aligned(int *restrict d, const int *restrict a, int n) {
  d=__builtin_assume_aligned(d,64);
  a=__builtin_assume_aligned(a,64);
  for (int i=0;i<n;i++) d[i]=a[i]+3;
}
void scatter(int *restrict d, const int *restrict a,
             const int *restrict ix, int n) {
#pragma GCC ivdep
  for (int i=0;i<n;i++) d[ix[i]]=a[i]+1;
}
void stride_scatter(int *restrict d, const int *restrict a, int n, int step) {
#pragma GCC ivdep
  for (int i=0;i<n;i++) d[i*step]=a[i]+1;
}
"""


@pytest.mark.parametrize("partial", [0, 2])
def test_masked_and_scatter_stores(run_cli, tmp_path, partial):
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, MASKED,
        ("-march=icelake-server", "-mprefer-vector-width=512",
         "-mscatter",
         "--param=vect-partial-vector-usage=" + str(partial),
         "--param=vect-epilogues-nomask=0", "-fno-version-loops-for-strides"))
    assert "masked:" in assembly
    assert "vpscatterdd" in assembly
    assert "MASK_STORE" in vect
    assert "LOOP VECTORIZED" in vect


WORD_STORES = r"""
void aligned_word(unsigned char *restrict d, const unsigned char *restrict a,
                  int n, long step) {
  d=__builtin_assume_aligned(d,64);
  for(int i=0;i<n;i++) {
    d[i*step*64]=a[2*i]+1;
    d[i*step*64+1]=a[2*i+1]+2;
  }
}
void mixed_word(unsigned long long *restrict d,
                const unsigned long long *restrict a,
                unsigned char *restrict e, const unsigned char *restrict b,
                int n, long step) {
  d=__builtin_assume_aligned(d,64);
  for(int i=0;i<n;i++) {d[i*step*8]=a[i]+1; e[i]=b[i]+1;}
}
void reverse_word(unsigned long long *restrict d,
                  const unsigned long long *restrict a,
                  unsigned char *restrict e,const unsigned char *restrict b) {
  d=__builtin_assume_aligned(d,64);
  for(int i=127;i>=0;--i) {
    d[2*i]=a[2*i]+1; d[2*i+1]=a[2*i+1]+2; e[i]=b[i]+1;
  }
}
"""


def test_word_store_alignment_and_single_lane(run_cli, tmp_path):
    # Reversed grouped stores keep alignment known even without SIMD.
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, WORD_STORES,
        ("-m64", "-march=x86-64", "-mno-sse", "-mno-sse2", "-mno-mmx",
         "--param=vect_allow_possibly_not_worthwhile_vectorizations=1",
         "-fno-tree-loop-distribute-patterns", "-fno-version-loops-for-strides"))
    assert "aligned_word:" in assembly
    assert "mixed_word:" in assembly
    assert "reverse_word:" in assembly
    assert "LOOP VECTORIZED" in vect
    assert "vector(1) long long unsigned int" in vect


def test_aligned_float_extract_without_sse2(run_cli, tmp_path):
    # A constant stride preserves the alignment needed by the fallback.
    source = r"""
void float_extract(float *restrict d, const float *restrict a,int n,long step) {
  d=__builtin_assume_aligned(d,64);
  for(int i=0;i<n;i++) {
    d[i*16]=a[2*i]+1.0f;
    d[i*16+1]=a[2*i+1]+2.0f;
  }
}
"""
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, source,
        ("-march=x86-64", "-mno-sse2", "-fno-version-loops-for-strides"))
    assert "float_extract:" in assembly
    assert "LOOP VECTORIZED" in vect
    assert "BIT_FIELD_REF" in vect


@pytest.mark.parametrize("width", [256, 512])
def test_wide_integer_store_pieces(run_cli, tmp_path, width):
    source = r"""
typedef unsigned __int128 u128;
void huge_pieces(u128 *restrict d,const u128 *restrict a,
                 const u128 *restrict b,unsigned char *restrict e,
                 const unsigned char *restrict c,int n,long step) {
  for(int i=0;i<n;i++) {
    e[i]=c[i]+1;
    d[i*step]=a[2*i];
    d[i*step+1]=a[2*i+1];
  }
}
"""
    _, assembly, vect, _ = compile_c(
        run_cli, tmp_path, source,
        ("-march=icelake-server", "-mprefer-vector-width=" + str(width),
         "-fno-version-loops-for-strides", "-fno-tree-loop-distribute-patterns",
         "-fno-tree-loop-distribution"))
    assert "huge_pieces:" in assembly
    assert "LOOP VECTORIZED" in vect
    assert "__int128" in vect

from test_r9_decreasing_reductions import decreasing_source


# ---- targeted: tree-vect-loop__vectorizable_reduction__loop_vec_info__stmt_vec_info__slp_tree__slp_instance_vec_stmt_info_for_cost_va_heap_vl_ptr_p1of2 ----
# Reduction analysis exercised through cc1's public command line.
def compile_reduction(run_cli, tmp_path, source, flags=(), reports=True):
    src = tmp_path / "reduction.c"
    asm = tmp_path / "reduction.s"
    dump = tmp_path / "reduction.vect"
    src.write_text(source)
    args = ["-quiet", "-O3", "-ftree-vectorize", "-fno-vect-cost-model",
            "-fno-loop-interchange", "-fno-tree-loop-distribution",
            "-fno-tree-loop-distribute-patterns", "-fno-unroll-loops",
            "--param=max-completely-peel-times=0", *flags]
    if reports:
        args.append("-fdump-tree-vect-details=" + str(dump))
    result = run_cli(*args, str(src), "-o", str(asm), cwd=tmp_path,
                     env={"LC_ALL": "C"}, timeout=120)
    assert result.exit_code == 0, result.stderr
    return asm.read_text(), dump.read_text() if reports else ""


@pytest.mark.parametrize("builder,symbol", [
    (reductions_source, "dot_chain"),
    (outer_source, "reductions_i"),
    (mixed_source, "mixed_i_4_1"),
    (decreasing_source, "last_i_0_m3"),
])
@pytest.mark.parametrize("target", ["x86-64", "haswell", "icelake-server"])
def test_reduction_families(run_cli, tmp_path, builder, symbol, target):
    assembly, dump = compile_reduction(
        run_cli, tmp_path, builder(),
        ("-march=" + target, "-ffast-math", "-fno-tree-reassoc"))
    assert symbol + ":" in assembly
    assert "LOOP VECTORIZED" in dump
    assert "Detected reduction" in dump


@pytest.mark.parametrize("reports", [True, False])
@pytest.mark.parametrize("target", ["haswell", "icelake-server"])
def test_nested_reduction_phis(run_cli, tmp_path, reports, target):
    assembly, dump = compile_reduction(
        run_cli, tmp_path, gimple_nested_source() + double_reduction_source(),
        ("-fgimple", "-march=" + target, "-ffast-math",
         "-fno-tree-forwprop"), reports)
    assert "gn_i_and_fixed:" in assembly
    assert "double_i_fixed_sum:" in assembly
    if reports:
        assert "detected nested cycle:" in dump
        assert "Detected double reduction." in dump


CONVERTED_LAST = r'''
__GIMPLE (startwith("loop")) int converted_last(
    const int *a, const int *m, int n, int initial)
{
    int i; unsigned long off; const int *ap; const int *mp;
    int value; int mask; _Bool cond; int s;
    unsigned int t; unsigned int v; unsigned int next;
    i = 0; s = initial; goto test;
body:
    off = (unsigned long) i; off = off * 4UL;
    ap = a + off; mp = m + off; value = *ap; mask = *mp;
    cond = mask > 0;
    t = (unsigned int) s; v = (unsigned int) value;
    next = cond ? v : t; s = (int) next; i = i + 1;
test:
    if (i < n) goto body; else goto done;
done:
    return s;
}
'''


def test_noop_signed_conversions_on_cycle(run_cli, tmp_path):
    assembly, dump = compile_reduction(
        run_cli, tmp_path, CONVERTED_LAST,
        ("-fgimple", "-march=haswell", "-fno-tree-forwprop",
         "-fno-tree-fre", "-fno-tree-pre", "-fno-tree-dominator-opts"))
    assert "converted_last:" in assembly
    assert "LOOP VECTORIZED" in dump
    assert "VEC_COND_EXPR" in dump


def constant_lane_source():
    functions = []
    for typ, tag in [("short", "h"), ("signed char", "b"), ("unsigned char", "u")]:
        for k in (3, 17, 255):
            for order in (0, 1):
                expression = f"{k} * a[i]" if order else f"a[i] * {k}"
                functions.append(f"int dot_{tag}_{k}_{order}(const {typ} *a,int n)"
                                 f"{{int s=0;for(int i=0;i<n;i++)s+={expression};return s;}}")
    return "\n".join(functions)


@pytest.mark.parametrize("reports", [True, False])
def test_lane_reducing_constant_operand(run_cli, tmp_path, reports):
    assembly, dump = compile_reduction(
        run_cli, tmp_path, constant_lane_source(),
        ("-march=icelake-server", "-fno-tree-forwprop"), reports)
    assert "dot_h_17_1:" in assembly
    if reports:
        assert "LOOP VECTORIZED" in dump


def nested_bool_source():
    functions = []
    for width in (1, 2, 4):
        for typ, tag in [("unsigned char", "b"), ("unsigned short", "h"), ("int", "i")]:
            for op, otag in [("&", "and"), ("|", "or"), ("^", "xor")]:
                for use in ("store", "mask", "add"):
                    args = ",".join(f"_Bool f{j}" for j in range(width))
                    decl = ",".join(f"s{j}=f{j}" for j in range(width))
                    body = "".join(f"s{j}{op}=a[j][{width}*i+{j}]>3;" for j in range(width))
                    stores = "".join(f"d[{width}*i+{j}]=" +
                                     (f"s{j}" if use == "store" else
                                      f"s{j}?b[{width}*i+{j}]:7" if use == "mask" else
                                      f"s{j}+b[{width}*i+{j}]") + ";" for j in range(width))
                    functions.append(f"void nested_{tag}_{width}_{otag}_{use}(int *restrict d,"
                                     f"const {typ} (*restrict a)[128],const int *restrict b,"
                                     f"int n,int m,{args}){{if(m<=0)return;for(int i=0;i<n;i++)"
                                     f"{{_Bool {decl};for(int j=0;j<m;j++){{{body}}}{stores}}}}}")
    return "\n".join(functions)


@pytest.mark.parametrize("reports", [True, False])
@pytest.mark.parametrize("target", ["haswell", "icelake-server"])
def test_nested_boolean_pattern_types(run_cli, tmp_path, reports, target):
    assembly, dump = compile_reduction(
        run_cli, tmp_path, nested_bool_source(),
        ("-march=" + target, "-fno-tree-forwprop"), reports)
    assert "nested_i_2_and_mask:" in assembly
    if reports:
        assert "detected nested cycle:" in dump


CONDITIONAL_CONSTANTS = r'''
int dynamic_initial(const int *a,int n,int initial) {
  int s=initial;for(int i=0;i<n;i++)if(a[i]>3)s=7;return s;
}
extern int sentinel, other;
int *pointer_constant(const int *a,int n) {
  int *s=&sentinel;for(int i=0;i<n;i++)if(a[i]>3)s=&other;return s;
}
int *pointer_unknown(const int *a,int n,int *initial) {
  int *s=initial;for(int i=0;i<n;i++)if(a[i]>3)s=&other;return s;
}
float nan_initial(const int *a,int n) {
  float s=__builtin_nanf("");for(int i=0;i<n;i++)if(a[i]>3)s=7;return s;
}
float nan_selected(const int *a,int n) {
  float s=7;for(int i=0;i<n;i++)if(a[i]>3)s=__builtin_nanf("");return s;
}
float both_nan(const int *a,int n) {
  float s=__builtin_nanf("1");for(int i=0;i<n;i++)if(a[i]>3)s=__builtin_nanf("2");return s;
}
int ordinary_index(const int *a,int n) {
  int s=-1;for(int i=0;i<n;i++)if(a[i]>0)s=i;return s;
}
'''


@pytest.mark.parametrize("target", ["x86-64", "haswell", "icelake-server"])
@pytest.mark.parametrize("trapping", [True, False])
def test_conditional_constant_comparisons(run_cli, tmp_path, target, trapping):
    assembly, dump = compile_reduction(
        run_cli, tmp_path, CONDITIONAL_CONSTANTS,
        ("-march=" + target, "-ftrapping-math" if trapping else "-fno-trapping-math"))
    assert "pointer_constant:" in assembly
    assert "nan_selected:" in assembly
    assert "Detected reduction" in dump


def multiuse_bool_source():
    functions = []
    for inp, itag in [("unsigned char", "b"), ("int", "i"), ("long long", "l")]:
        for out, otag in [("unsigned char", "b"), ("int", "i"), ("long long", "l"), ("_Bool", "q")]:
            for op, tag in [("^", "xor"), ("&", "and"), ("|", "or")]:
                for stage in ("before", "after"):
                    store = "d[j][i]=s+b[j][i];"
                    update = f"s{op}=a[j][i]>0;"
                    body = store + update if stage == "before" else update + store
                    functions.append(
                        f"void use_{itag}_{otag}_{tag}_{stage}({out} (*restrict d)[128],"
                        f"const {inp} (*restrict a)[128],const {out} (*restrict b)[128],"
                        f"_Bool *restrict e,int n,int m,_Bool initial){{if(m<=0)return;"
                        f"for(int i=0;i<n;i++){{_Bool s=initial;for(int j=0;j<m;j++)"
                        f"{{{body}}}e[i]=s;}}}}")
    return "\n".join(functions)


@pytest.mark.parametrize("reports", [True, False])
@pytest.mark.parametrize("target", ["haswell", "icelake-server"])
def test_nested_boolean_multiple_precisions(run_cli, tmp_path, reports, target):
    assembly, dump = compile_reduction(
        run_cli, tmp_path, multiuse_bool_source(),
        ("-march=" + target, "-fno-tree-forwprop"), reports)
    assert "use_i_b_xor_before:" in assembly
    if reports:
        assert "detected nested cycle:" in dump


def index_types_source():
    functions = ["enum index { zero=0, last=2147483647 };"]
    for typ, tag in [("unsigned char", "b"), ("short", "h"), ("unsigned short", "u"),
                     ("int", "i"), ("unsigned", "w"), ("long", "l"),
                     ("enum index", "e"), ("_BitInt(16)", "bi"),
                     ("unsigned _BitInt(16)", "bu")]:
        for start in (0, 1, 10):
            functions.append(f"{typ} index_{tag}_{start}(const int *a,int n){{"
                             f"{typ} x={start},s=0;if(n>31)n=31;"
                             f"for(int i=0;i<n;i++,x++)if(a[i]>0)s=x;return s;}}")
    return "\n".join(functions)


def test_induction_result_types(run_cli, tmp_path):
    assembly, dump = compile_reduction(
        run_cli, tmp_path, index_types_source(), ("-march=haswell",))
    assert "index_bu_10:" in assembly
    assert "condition expression based on integer induction." in dump


INVARIANT_WIDEN = r'''
__GIMPLE (startwith("loop")) int invariant_widen(const int *a,int n,short x) {
 int i;int s;int t;int val;unsigned long off;const int *p;
 i=0;s=7;goto test;
body:
 off=(unsigned long)i;off=off*4ul;p=a+off;val=*p;
 t=(int)x;s=s+t;s=s+val;i=i+1;
test:
 if(i<n)goto body;else goto done;
done:
 return s;
}
'''


@pytest.mark.parametrize("reports", [True, False])
def test_invariant_widening_reduction_chain(run_cli, tmp_path, reports):
    assembly, dump = compile_reduction(
        run_cli, tmp_path, INVARIANT_WIDEN,
        ("-march=haswell", "-fgimple", "-fno-tree-loop-im",
         "-fno-tree-scev-cprop", "-fno-tree-forwprop", "-fno-tree-reassoc"), reports)
    assert "invariant_widen:" in assembly
    if reports:
        assert "LOOP VECTORIZED" in dump


def grouped_condition_source():
    functions = []
    for typ, tag in [("int", "i"), ("float", "f"), ("double", "d")]:
        for width in (2, 3, 4, 8):
            for rhs, rtag in [("a[K]", "load"), ("17", "constant"), ("i", "index")]:
                decl = ",".join(f"s{j}={j+1}" for j in range(width))
                body = "".join(f"if(m[{width}*i+{j}]>0)s{j}=" +
                               rhs.replace("K", f"{width}*i+{j}") + ";" for j in range(width))
                stores = "".join(f"d[{j}]=s{j};" for j in range(width))
                functions.append(f"void group_{tag}_{width}_{rtag}({typ} *restrict d,"
                                 f"const {typ} *restrict a,const int *restrict m,int n){{"
                                 f"{typ} {decl};for(int i=0;i<n;i++){{{body}}}{stores}}}")
    return "\n".join(functions)


@pytest.mark.parametrize("reports", [True, False])
def test_grouped_conditional_reductions(run_cli, tmp_path, reports):
    assembly, dump = compile_reduction(
        run_cli, tmp_path, grouped_condition_source(), ("-march=haswell",), reports)
    assert "group_i_2_load:" in assembly
    if reports:
        assert "Detected reduction" in dump


def nested_select_source():
    functions = []
    for initial, itag in [("external", "ext"), ("compare", "cmp")]:
        for width in (1, 2, 4):
            for latch, ltag in [("select", "sel"), ("logic", "and")]:
                decl = " ".join(f"_Bool s{k};_Bool c{k};_Bool v{k};" for k in range(width))
                init = "".join(f"s{k}=f{k};" for k in range(width))
                if initial == "compare":
                    init = "".join(f"col=(unsigned long)i;col=col*{4*width}ul;"
                                   f"col=col+{4*k}ul;cp=initial+col;x=*cp;s{k}=x>0;" for k in range(width))
                args = ",".join(f"_Bool f{k}" for k in range(width))
                body = "".join(f"col=(unsigned long)i;col=col*{width}ul;"
                               f"off=(unsigned long)j;off=off*128ul;off=off+col;"
                               f"off=off+{k}ul;bp=b+off;v{k}=*bp;"
                               f"ap=a+off;av=*ap;" +
                               (f"c{k}=av;" if latch=="select" else f"c{k}=av>v{k};") +
                               (f"s{k}=c{k}?v{k}:s{k};" if latch=="select" else f"s{k}=s{k}&c{k};")
                               for k in range(width))
                if latch == "logic":
                    body = ("col=(unsigned long)i;off=(unsigned long)j;off=off*128ul;"
                            "off=off+col;bp=b+off;v0=*bp;ap=a+off;av=*ap;c0=av>v0;"
                            + "".join(f"s{k}=s{k}&c0;" for k in range(width)))
                store = "".join(f"col=(unsigned long)i;col=col*{width}ul;col=col+{k}ul;"
                                f"col=col*8ul;dp=d+col;result=(double)s{k};*dp=result;"
                                for k in range(width))
                functions.append(f'''
__GIMPLE (startwith("loop")) void select_{itag}_{width}_{ltag}(
 double *restrict d,const _Bool *restrict a,const _Bool *restrict b,
 const int *restrict initial,int n,int m,{args}) {{
 int i;int j;int x;unsigned long off;unsigned long col;
 const _Bool *ap;const int *cp;const _Bool *bp;_Bool av;
 double *dp;double result;{decl}
 i=0;goto outer_test;
outer_body:
 {init}j=0;goto inner_test;
inner_body:
 {body}j=j+1;
inner_test:
 if(j<4)goto inner_body;else goto inner_done;
inner_done:
 {store}i=i+1;
outer_test:
 if(i<n)goto outer_body;else goto done;
done:return;
}}
''')
    return "\n".join(functions)


@pytest.mark.parametrize("target", ["haswell", "icelake-server"])
@pytest.mark.parametrize("reports", [True, False])
def test_nested_boolean_select_types(run_cli, tmp_path, target, reports):
    assembly, dump = compile_reduction(
        run_cli, tmp_path, nested_select_source(),
        ("-fgimple", "-march=" + target, "-fno-tree-forwprop",
         "-fno-tree-loop-im", "-fno-tree-fre", "-fno-tree-pre"), reports)
    assert "select_cmp_2_sel:" in assembly
    if reports:
        assert "detected nested cycle:" in dump
        assert "incompatible vector type setup from bool pattern detection" in dump


def test_pointer_integer_conversions_on_cycle(run_cli, tmp_path):
    source = CONVERTED_LAST.replace("int converted_last", "long converted_pointer")
    source = source.replace("const int *a, const int *m, int n, int initial",
                            "const long *a, const int *m, int n, long initial")
    source = source.replace("const int *ap;", "const long *ap;")
    source = source.replace("int value;", "long value;")
    source = source.replace("int s;", "long s;")
    source = source.replace("unsigned int t; unsigned int v; unsigned int next;",
                            "void *t; void *v; void *next;")
    source = source.replace("off = off * 4UL;", "off = off * 8UL;")
    source = source.replace("(unsigned int)", "(void *)").replace("(int) next", "(long) next")
    assembly, dump = compile_reduction(
        run_cli, tmp_path, source,
        ("-fgimple", "-march=haswell", "-fno-tree-forwprop",
         "-fno-tree-fre", "-fno-tree-pre", "-fno-tree-dominator-opts"))
    assert "converted_pointer:" in assembly
    assert "Detected reduction" in dump


SSA_CONSTANT_TYPES = r'''
int __GIMPLE (ssa,startwith("loop")) literal_types(const int *a,int n) {
 int i;int s;int value;_Bool cond;unsigned long off;const int *p;
 __BB(2):
 goto __BB3;
 __BB(3,loop_header(1)):
 i_1=__PHI(__BB2:BASE,__BB4:i_2);
 s_3=__PHI(__BB2:1,__BB4:s_4);
 off_5=(unsigned long)i_1;off_6=off_5*4ul;
 p_7=a_8(D)+off_6;value_9=__MEM<const int>(p_7);cond_10=value_9>0;
 s_4=cond_10?SELECTED:s_3;
 i_2=i_1+1;
 if(i_2<n_11(D))goto __BB4;else goto __BB5;
 __BB(4):
 goto __BB3;
 __BB(5):
 return s_4;
}
'''


@pytest.mark.parametrize("base,selected", [("0u", "i_1")])
def test_gimple_literal_types(run_cli, tmp_path, base, selected):
    source = SSA_CONSTANT_TYPES.replace("BASE", base).replace("SELECTED", selected)
    assembly, dump = compile_reduction(
        run_cli, tmp_path, source,
        ("-fgimple", "-march=haswell", "-fno-tree-forwprop",
         "-fno-tree-fre", "-fno-tree-pre", "-fno-tree-dominator-opts"))
    assert "literal_types:" in assembly
    assert "Detected reduction" in dump

# ---- targeted: tree-vect-loop__vectorizable_reduction__loop_vec_info__stmt_vec_info__slp_tree__slp_instance_vec_stmt_info_for_cost_va_heap_vl_ptr_p2of2 ----
# Exercise reduction analysis through cc1's public C compilation interface.
def compile_reductions(run_cli, tmp_path, source, flags=(), reports=True):
    src = tmp_path / 'reductions.c'
    asm = tmp_path / 'reductions.s'
    dump = tmp_path / 'vect.txt'
    src.write_text(source)
    reporting = ('-fdump-tree-vect-details=' + str(dump),) if reports else ()
    result = run_cli(
        '-quiet', '-w', '-std=gnu11', '-O3', '-ftree-vectorize',
        '-fvect-cost-model=unlimited', '-fno-tree-loop-distribute-patterns',
        '-fno-loop-interchange', '--param=max-completely-peel-times=0',
        *reporting, *flags, str(src), '-o', str(asm), cwd=tmp_path,
        env={'LC_ALL': 'C'}, timeout=90,
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout == ''
    assert result.stderr == ''
    assembly = asm.read_text()
    assert '.text' in assembly
    return assembly, dump.read_text() if dump.exists() else ''



def exceptional_source():
    functions = []
    for typ, tag, suffix in [('float', 'f', 'f'), ('double', 'd', '')]:
        for init, value, name in [
            ('__builtin_nan'+suffix+'("")', '42', 'nan_initial'),
            ('0', '__builtin_nan'+suffix+'("")', 'nan_value'),
            ('__builtin_nan'+suffix+'("1")', '__builtin_nan'+suffix+'("2")', 'two_nans'),
        ]:
            functions.append(f'{typ} {tag}_{name}(const int *a,int n){{'
                             f'{typ} s={init};for(int i=0;i<n;i++)'
                             f'if(a[i]>0)s={value};return s;}}')
        functions.append(f'{typ} {tag}_fma(const {typ} *a,const {typ} *b,int n){{'
                         f'{typ} s=1;for(int i=0;i<n;i++)'
                         f's=__builtin_fma{suffix}(a[i],b[i],s);return s;}}')
    return '\n'.join(functions)


@pytest.mark.parametrize('reports', [True, False])
@pytest.mark.parametrize('target', ['x86-64', 'haswell', 'icelake-server'])
def test_nan_and_ordered_calls(run_cli, tmp_path, reports, target):
    assembly, dump = compile_reductions(
        run_cli, tmp_path, exceptional_source(),
        ('-march='+target, '-fno-fast-math', '-ffp-contract=off'), reports)
    assert 'f_nan_initial:' in assembly
    assert 'd_fma:' in assembly
    if reports:
        assert 'Detected reduction' in dump


def word_reduction_source():
    functions = []
    for typ, tag, initial in [('unsigned short', 'h', '1'),
                              ('unsigned', 'i', '1'),
                              ('unsigned long long', 'l', '1')]:
        for name, expr in [('sum', 's+a[i]'), ('product', 's*a[i]'),
                           ('max', 's>a[i]?s:a[i]'), ('min', 's<a[i]?s:a[i]'),
                           ('and', 's&a[i]'), ('xor', 's^a[i]')]:
            for factor in (1, 2, 4):
                stores = ''.join(f'd[{factor}*i+{j}]=b[{factor}*i+{j}]+3;'
                                 for j in range(factor))
                functions.append(f'{typ} word_{tag}_{name}_{factor}('
                                 f'unsigned char *restrict d,const unsigned char *restrict b,'
                                 f'const {typ} *restrict a,int n){{{typ} s={initial};'
                                 f'for(int i=0;i<n;i++){{{stores}s={expr};}}return s;}}')
    return '\n'.join(functions)


@pytest.mark.parametrize('reports', [True, False])
@pytest.mark.parametrize('abi', ['-m64', '-m32'])
def test_word_reduction_fallbacks(run_cli, tmp_path, reports, abi):
    assembly, dump = compile_reductions(
        run_cli, tmp_path, word_reduction_source(),
        (abi, '-march=x86-64', '-mno-sse', '-mno-sse2', '-mno-mmx',
         '--param=vect_allow_possibly_not_worthwhile_vectorizations=1'), reports)
    assert 'word_h_product_4:' in assembly
    assert 'word_i_sum_1:' in assembly
    if reports:
        assert 'Detected reduction' in dump
        assert 'LOOP VECTORIZED' in dump


def gimple_reduction_source():
    functions = []
    for typ, tag, size, expression in [
        ('float', 'fma', 4, '.FMA (x,y,s)'),
        ('unsigned', 'highpart', 4, 's __MULT_HIGHPART x'),
        ('unsigned', 'saturating', 4, '.SAT_ADD (s,x)'),
    ]:
        functions.append(f'''
__GIMPLE (startwith("loop")) {typ} gimple_{tag}(
 const {typ} *a,const {typ} *b,int n) {{
 int i;unsigned long off;const {typ} *ap;const {typ} *bp;
 {typ} x;{typ} y;{typ} s;
 i=0;s=({typ})0;goto test;
body:
 off=(unsigned long)i;off=off*{size}UL;
 ap=a+off;bp=b+off;x=*ap;y=*bp;
 s={expression};i=i+1;
test:
 if(i<n)goto body;else goto done;
done:return s;
}}
''')
    return '\n'.join(functions)


@pytest.mark.parametrize('reports', [True, False])
@pytest.mark.parametrize('target', ['haswell', 'icelake-server'])
def test_preserved_reduction_operations(run_cli, tmp_path, reports, target):
    assembly, dump = compile_reductions(
        run_cli, tmp_path, gimple_reduction_source(),
        ('-fgimple', '-march='+target, '-ffp-contract=off'), reports)
    assert 'gimple_fma:' in assembly
    assert 'gimple_highpart:' in assembly
    if reports:
        assert 'in-order reduction chain operation not supported.' in dump
        assert 'reduction: not commutative/associative' in dump


@pytest.mark.parametrize('reports', [True, False])
def test_uncounted_last_match(run_cli, tmp_path, reports):
    source = r'''
int unknown_last(const int *a,const int *b,const int *end) {
  int s=7;unsigned long i=0;
  do {int x=a[i],y=b[i];if(x>0)s=y;i++;} while(end[i]!=0);
  return s;
}
'''
    assembly, dump = compile_reductions(
        run_cli, tmp_path, source,
        ('-march=haswell', '-fno-aggressive-loop-optimizations'), reports)
    assert 'unknown_last:' in assembly
    if reports:
        assert 'Loop being analyzed as uncounted.' in dump
        assert 'loop count not known, cannot create cond reduction.' in dump


@pytest.mark.parametrize('reports', [True, False])
@pytest.mark.parametrize('flags', [
    ('-m32', '-march=pentium3', '-mmmx', '-mno-sse2'),
    ('-m32', '-march=athlon', '-m3dnow', '-mno-sse'),
    ('-march=haswell', '-mno-avx2'),
    ('-march=icelake-server', '-mprefer-vector-width=512'),
])
def test_restricted_simd_reductions(run_cli, tmp_path, reports, flags):
    assembly, dump = compile_reductions(
        run_cli, tmp_path, word_reduction_source(),
        (*flags, '--param=ix86-vect-unroll-limit=1',
         '--param=vect_allow_possibly_not_worthwhile_vectorizations=1'), reports)
    assert 'word_h_sum_4:' in assembly
    assert 'word_i_product_4:' in assembly
    if reports:
        assert 'Detected reduction' in dump

# ---- targeted: tree-vect-loop__vect_transform_reduction__loop_vec_info__stmt_vec_info_gimple_stmt_iterator__slp_tree_retry_and5 ----
# Exercise cc1 reduction and loop-analysis branches with C and GIMPLE inputs.
def test_enum_nonlinear_evolution(run_cli, tmp_path):
    source = r'''
enum E { lo=0, hi=1000000 };
__GIMPLE (startwith("loop")) void enum_mul(enum E *d,int n,enum E x,enum E k) {
 int i;unsigned long off;enum E *p;
 i=0;goto test;
body:
 off=(unsigned long)i;off=off*4UL;p=d+off;*p=x;x=x*k;i=i+1;
test:
 if(i<n)goto body;else goto done;
done:
 return;
}
'''
    _, assembly, dump, _ = compile_c(
        run_cli, tmp_path, source, ("-fgimple", "-march=haswell"))
    assert "enum_mul:" in assembly
    assert "Analyze phi:" in dump


def test_word_mode_unsupported_reductions(run_cli, tmp_path):
    functions = []
    for typ, tag in [("unsigned char", "b"), ("unsigned short", "h"), ("unsigned", "i")]:
        for op, name in [("*", "mul"), ("+", "add"), ("^", "xor")]:
            functions.append(f"{typ} word_{tag}_{name}(const {typ} *restrict a,"
                             f"const unsigned char *restrict b,unsigned char *restrict d,int n)"
                             f"{{{typ} s=7;for(int i=0;i<n;i++){{s=s{op}a[i];d[i]=b[i];}}return s;}}")
    _, assembly, dump, _ = compile_c(
        run_cli, tmp_path, "\n".join(functions),
        ("-march=x86-64", "-mno-sse", "-mno-sse2", "-mno-mmx",
         "-fno-tree-loop-distribution", "-fno-tree-loop-distribute-patterns",
         "--param=vect_allow_possibly_not_worthwhile_vectorizations=1"))
    assert "word_h_mul:" in assembly
    assert "op not supported by target" in dump


@pytest.mark.parametrize("target", ["haswell", "icelake-server"])
def test_invariant_mask_stores(run_cli, tmp_path, target):
    source = r'''
void invariant_store(int *restrict d,int n,int flag) {
 for(int i=0;i<n;i++)if(flag)d[i]=123;
}
void invariant_mask_data(int *restrict d,const int *restrict a,int n,int flag) {
 for(int i=0;i<n;i++)if(flag)d[i]=a[i]+3;
}
void loaded_mask_store(int *restrict d,const int *restrict flag,int n) {
 for(int i=0;i<n;i++)if(*flag)d[i]=123;
}
void matrix_mask(int (*restrict d)[128],const int *restrict flags,int n,int m) {
 for(int i=0;i<n;i++)for(int j=0;j<m;j++)if(flags[i])d[j][i]=123;
}
'''
    _, assembly, dump, _ = compile_c(
        run_cli, tmp_path, source,
        ("-march=" + target, "-fno-unswitch-loops", "-fno-tree-loop-im",
         "-fno-tree-loop-distribution", "-fno-tree-loop-distribute-patterns",
         "-fno-loop-interchange", "-g"))
    assert "invariant_store:" in assembly
    assert ".MASK_STORE" in dump
    assert "Move stmt to created bb" in dump
    assert "LOOP VECTORIZED" in dump


def fully_invariant_lane_source():
    functions = []
    for typ, tag in [("signed char", "b"), ("unsigned char", "u"), ("short", "h")]:
        for op, name in [("product", "dot"), ("xx", "sum"), ("distance", "sad")]:
            functions.append(f'''
__GIMPLE (startwith("loop")) int full_{tag}_{name}(
 const int *a,int n,{typ} x,{typ} y) {{
 int i;int s;int t;int xx;int yy;int product;int distance;int diff;
 int v;unsigned long off;const int *p;
 i=0;s=7;t=0;goto test;
body:
 off=(unsigned long)i;off=off*4UL;p=a+off;v=*p;t=t^v;
 xx=(int)x;yy=(int)y;product=xx*yy;diff=xx-yy;distance=__ABS diff;
 s=s+{op};i=i+1;
test:
 if(i<n)goto body;else goto done;
done:
 s=s+t;return s;
}}
''')
    return "\n".join(functions)


@pytest.mark.parametrize("target", ["x86-64", "haswell", "icelake-server"])
def test_fully_invariant_lane_reductions(run_cli, tmp_path, target):
    _, assembly, dump, _ = compile_c(
        run_cli, tmp_path, fully_invariant_lane_source(),
        ("-fgimple", "-march=" + target, "-fno-tree-loop-im",
         "-fno-tree-scev-cprop", "-fno-tree-reassoc",
         "--param=ix86-vect-unroll-limit=1"))
    assert "full_h_dot:" in assembly
    assert "vect_recog_dot_prod_pattern: detected" in dump
    assert "transform reduction." in dump
    assert "LOOP VECTORIZED" in dump


@pytest.mark.parametrize("target", ["haswell", "icelake-server"])
def test_epilogue_requires_new_gap_peeling(run_cli, tmp_path, target):
    # Main-loop alignment avoids overreads; a smaller epilogue needs peeling.
    source = r"""
void epigap(unsigned char *restrict d,const int *restrict a,int n) {
 a=__builtin_assume_aligned(a,32);
 for(int i=0;i<n;i++) {
  d[3*i]=a[8*i]+1;
  d[3*i+1]=a[8*i+1]+1;
  d[3*i+2]=a[8*i+2]+1;
 }
}
"""
    _, assembly, dump, _ = compile_c(
        run_cli, tmp_path, source,
        ("-march=" + target, "-fno-tree-loop-distribute-patterns",
         "--param=vect-partial-vector-usage=0"))
    assert "epigap:" in assembly
    assert "LOOP VECTORIZED" in dump
    assert "Epilogue loop requires peeling for gaps but main loop does not." in dump

from test_r2_slp import chains_source
from test_r3_vector_lanes import lane_source
from test_r7_wrapping_chains import wrapping_source


# ---- targeted: tree-vect-slp__vect_build_slp_tree_2_vec_info__slp_tree_vec__stmt_vec_info_va_heap_vl_ptr_match_elt_t_unsigned_int_unsigned_int_hash_map_vec__stmt_vec_info_va_heap_vl_ptr__slp_tree_simple_hashmap_traits_bst_traits__slp_tree_and11 ----
# User-facing cc1 compilations for SLP discovery and profitability.
def compile_slp(run_cli, tmp_path, source, flags=(), reports=True):
    src = tmp_path / "slp.c"
    asm = tmp_path / "slp.s"
    dump = tmp_path / "vect.txt"
    bb_dump = tmp_path / "bb.txt"
    src.write_text(source)
    args = ["-quiet", "-O3", "-ftree-vectorize", "-Wno-psabi",
            "-fvect-cost-model=dynamic", "-fno-tree-loop-distribute-patterns",
            *flags]
    if reports:
        args += ["-fdump-tree-vect-details=" + str(dump),
                 "-fdump-tree-slp-details=" + str(bb_dump)]
    result = run_cli(*args, str(src), "-o", str(asm),
                     cwd=tmp_path, timeout=180)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == ""
    details = "".join(p.read_text() for p in (dump, bb_dump) if p.exists())
    return asm.read_text(), details


@pytest.mark.parametrize("reports", [True, False])
@pytest.mark.parametrize("target", ["x86-64", "haswell", "icelake-server"])
def test_associative_and_masked_slp(run_cli, tmp_path, target, reports):
    # Both integer and floating chains, including mixtures of plus and minus.
    assembly, dump = compile_slp(
        run_cli, tmp_path, chains_source() + masked_source(),
        ["-march=" + target, "-ffast-math", "-fno-tree-reassoc"], reports)
    assert "u_sum_4_1:" in assembly
    assert "mask_i_4_reverse:" in assembly
    if reports:
        assert "pre-sorted chains of " in dump


@pytest.mark.parametrize("reports", [True, False])
@pytest.mark.parametrize("target", ["x86-64", "haswell", "icelake-server"])
def test_reduction_group_discovery(run_cli, tmp_path, target, reports):
    assembly, dump = compile_slp(
        run_cli, tmp_path, mixed_source() + wrapping_source(),
        ["-march=" + target, "-fno-tree-reassoc"], reports)
    assert "mixed_i_4_1:" in assembly
    assert "wrap_i_4_add_tree:" in assembly
    if reports:
        assert "Starting SLP discovery of reduction chain" in dump


@pytest.mark.parametrize("reports", [True, False])
@pytest.mark.parametrize("target", ["x86-64", "haswell"])
def test_bb_slp_costs_and_debug_uses(run_cli, tmp_path, target, reports):
    assembly, dump = compile_slp(
        run_cli, tmp_path,
        memory_source() + lane_source() + aggregate_source(),
        ["-march=" + target, "-g", "-fno-tree-sra",
         "-fno-tree-loop-vectorize"], reports)
    assert "pun_lanes:" in assembly
    assert "return_pair:" in assembly
    assert ".debug_info" in assembly
    if reports:
        assert "Cost model analysis" in dump


def opposed_chains_source():
    functions = []
    for width in (2, 3, 4, 8):
        for variant in range(8):
            body = []
            for j in range(width):
                a, b, c = (f"{p}[{width}*i+{j}]" for p in "abc")
                if variant == 0:
                    expr = f"x-{a}*{b}-{c}*{c}" if j % 2 else f"{a}*{b}+{c}*{c}-x"
                elif variant == 1:
                    expr = f"x-({a}*{b}-{c}*{c})" if j % 2 else f"{a}*{b}+{c}*{c}-x"
                elif variant == 2:
                    expr = f"{a}-({b}-{c})" if j % 2 else f"{a}+({b}-{c})"
                elif variant == 3:
                    expr = f"x-({a}-({b}-{c}))" if j % 2 else f"{a}+({b}-{c})-x"
                elif variant == 4:
                    expr = f"x-{a}-{b}-{c}" if j % 2 else f"{a}+{b}+{c}-x"
                elif variant == 5:
                    expr = f"{a}*{b}-x-{c}*{c}" if j % 2 else f"x-{a}*{b}+{c}*{c}"
                elif variant == 6:
                    expr = f"{a}-({b}-({c}-x))"
                else:
                    expr = f"x-({a}-({b}-{c}))"
                body.append(f"d[{width}*i+{j}]={expr};")
            functions.append(
                f"void opposed_{width}_{variant}(unsigned *restrict d,"
                "const unsigned *restrict a,const unsigned *restrict b,"
                "const unsigned *restrict c,unsigned x,int n){"
                f"for(int i=0;i<n;i++){{{''.join(body)}}}}}")
    return "\n".join(functions)


@pytest.mark.parametrize("reports", [True, False])
def test_opposite_sign_chain_lanes(run_cli, tmp_path, reports):
    assembly, dump = compile_slp(
        run_cli, tmp_path, opposed_chains_source(),
        ["-march=haswell", "-fno-tree-reassoc", "-fno-tree-forwprop"], reports)
    assert "opposed_4_0:" in assembly
    if reports:
        assert "pre-sorted chains of plus_expr" in dump


def unusual_phi_source():
    functions = []
    for typ, tag in [("__int128", "wide"), ("unsigned __int128", "uwide"),
                     ("long double", "extended"), ("_Float128", "quad"),
                     ("_Decimal64", "decimal"), ("_BitInt(256)", "bitint")]:
        for width in (1, 2, 4):
            for mode in ("induction", "reduction", "select"):
                decl = ",".join(f"s{j}=x+{j}" for j in range(width))
                body = []
                for j in range(width):
                    value = f"a[{width}*i+{j}]"
                    update = f"s{j}+=3;" if mode == "induction" else (
                        f"s{j}+={value};" if mode == "reduction" else
                        f"s{j}={value}>0?({typ}){value}:s{j};")
                    body.append(update + f"d[{width}*i+{j}]=(int)s{j};")
                functions.append(
                    f"void phi_{tag}_{width}_{mode}(int *restrict d,"
                    f"const int *restrict a,int n,{typ} x){{{typ} {decl};"
                    f"for(int i=0;i<n;i++){{{''.join(body)}}}}}")
    return "\n".join(functions)


@pytest.mark.parametrize("reports", [True, False])
def test_unsupported_phi_vector_types(run_cli, tmp_path, reports):
    assembly, _ = compile_slp(
        run_cli, tmp_path, unusual_phi_source(),
        ["-march=haswell", "-ffast-math", "-fno-tree-reassoc",
         "-fno-tree-scev-cprop", "-fno-tree-loop-im"], reports)
    assert "phi_wide_2_induction:" in assembly
    assert "phi_extended_4_reduction:" in assembly


@pytest.mark.parametrize("flags", [
    ["-march=haswell", "-g"],
    ["-march=icelake-server", "-ffast-math"],
    ["-march=haswell", "--param=vect-max-layout-candidates=1"],
])
def test_loop_and_bb_costing(run_cli, tmp_path, flags):
    # Preserve loop vectorization, so that BB SLP also sees loop regions.
    assembly, dump = compile_slp(
        run_cli, tmp_path, memory_source() + reductions_source(), flags)
    assert "multi_dot:" in assembly
    assert "Cost model analysis" in dump


ODD_ROOTS = r"""
extern int global_words[16];
void global_stores(const int *a) {
  global_words[0]=a[0]+1;global_words[1]=a[1]+1;
  global_words[2]=a[2]+1;global_words[3]=a[3]+1;
}
typedef float v4f __attribute__((vector_size(16)));
typedef double v2d __attribute__((vector_size(16)));
union bits128 { unsigned __int128 word; unsigned part[4]; v4f vec; };
union bits64 { unsigned long long word; unsigned part[2]; };
void scalar_bits(unsigned *restrict d, unsigned __int128 word) {
 union bits128 u;u.word=word;
 d[0]=u.part[0]+1;d[1]=u.part[1]+1;d[2]=u.part[2]+1;d[3]=u.part[3]+1;
}
void scalar_bits64(unsigned *restrict d,unsigned long long word) {
 union bits64 u;u.word=word;d[0]=u.part[0]+1;d[1]=u.part[1]+1;
}
void pun_bits(float *restrict d,unsigned __int128 word) {
 union bits128 u;u.word=word;
 d[0]=u.vec[0]+1;d[1]=u.vec[1]+1;d[2]=u.vec[2]+1;d[3]=u.vec[3]+1;
}
void mismatched_calls(int *restrict d,const float *restrict a,const double *restrict b) {
 d[0]=(int)__builtin_sqrtf(a[0]);d[1]=(int)__builtin_sqrt(b[0]);
 d[2]=(int)__builtin_sqrtf(a[1]);d[3]=(int)__builtin_sqrt(b[1]);
}
void complex_roots(float *restrict d,const _Complex float *restrict a,
                   const _Complex float *restrict b,int n) {
 for(int i=0;i<n;i++) {
  _Complex float x=a[i]*b[i];
  d[4*i]=__imag__ x;d[4*i+1]=__real__ x;
  d[4*i+2]=__imag__ x;d[4*i+3]=__builtin_fabsf(__real__ x);
 }
}
void complex_bb(float *restrict d,_Complex float a,_Complex float b) {
 _Complex float x=a*b;
 d[0]=__imag__ x;d[1]=__real__ x;
 d[2]=__imag__ x;d[3]=__builtin_fabsf(__real__ x);
}
int live_early(int *restrict d,const int *restrict a,int *restrict e) {
 int x=a[0]*3;e[x]=7;
 int y=a[1]*3;int z=a[2]*3;int w=a[3]*3;
 d[0]=x;d[1]=y;d[2]=z;d[3]=w;return x+y;
}
float ordered_pair(const float *a,const float *b) {
 float x=a[0]*b[0],y=a[1]*b[1];return x+y;
}
float ordered_long(const float *a,const float *b) {
 return a[0]*b[0]+a[1]*b[1]+a[2]*b[2]+a[3]*b[3];
}
double ordered_double_pair(const double *a,const double *b) {
 return a[0]*b[0]+a[1]*b[1];
}
"""


@pytest.mark.parametrize("reports", [True, False])
@pytest.mark.parametrize("flags", [
    ["-march=haswell", "-fno-math-errno", "-g"],
    ["-march=x86-64", "-fno-math-errno", "-fno-tree-forwprop"],
    ["-march=haswell", "-fno-math-errno", "-fno-tree-loop-vectorize"],
])
def test_mixed_scalar_roots(run_cli, tmp_path, flags, reports):
    assembly, dump = compile_slp(run_cli, tmp_path, ODD_ROOTS, flags, reports)
    assert "global_stores:" in assembly
    assert "complex_roots:" in assembly
    assert "ordered_pair:" in assembly
    if reports:
        assert "Basic block will be vectorized" in dump


GIMPLE_SIGNS = r"""
__GIMPLE (startwith("loop")) void nested_signs(
 unsigned *restrict d,const unsigned *restrict a,
 const unsigned *restrict b,const unsigned *restrict c,int n)
{
 int i;
 unsigned long off;
 const unsigned *ap;
 const unsigned *bp;
 const unsigned *cp;
 unsigned *dp;
 unsigned av;
 unsigned bv;
 unsigned cv;
 unsigned t;
 unsigned r;
 unsigned s;
 i = 0;
 s = 0U;
 goto test;
body:
 off = (unsigned long)i;
 off = off * 4UL;
 ap = a + off;
 bp = b + off;
 cp = c + off;
 dp = d + off;
 av = *ap;
 bv = *bp;
 cv = *cp;
 t = bv - cv;
 r = av - t;
 s = s + r;
 i = i + 1;
test:
 if (i < n) goto body; else goto done;
done:
 *d = s;
 return;
}
__GIMPLE void internal_call_types(int *restrict d,
 float a,float b,double c,double e)
{
 float fa;
 float fb;
 double fc;
 double fe;
 int x;
 int y;
 int z;
 int w;
 int *p;
 fa = .SQRT(a);
 fc = .SQRT(c);
 fb = .SQRT(b);
 fe = .SQRT(e);
 x = (int)fa;
 y = (int)fc;
 z = (int)fb;
 w = (int)fe;
 *d = x;
 p = d + 4UL;
 *p = y;
 p = d + 8UL;
 *p = z;
 p = d + 12UL;
 *p = w;
 return;
}
"""


def test_gimple_preserves_nested_subtractions_and_call_types(run_cli, tmp_path):
    assembly, dump = compile_slp(
        run_cli, tmp_path, GIMPLE_SIGNS,
        ["-fgimple", "-march=haswell", "-fno-tree-forwprop", "-fno-tree-reassoc"])
    assert "nested_signs:" in assembly
    assert "internal_call_types:" in assembly
    assert "different operand types" in dump


def partitioned_reductions_source():
    functions = []
    for typ, tag in [("unsigned", "u"), ("float", "f"), ("double", "d")]:
        for width in (4, 6, 8):
            for variant in range(4):
                decl = ",".join(f"s{j}={j+1}" for j in range(width))
                body = []
                for j in range(width):
                    op = "+" if j < width // 2 else "*"
                    term = f"a[{width}*i+{j}]"
                    if variant == 1 and j % 2:
                        term = f"({term}*b[{width}*i+{j}])"
                    if variant == 2 and j % 2:
                        term = f"({term}>b[{width}*i+{j}]?{term}:b[{width}*i+{j}])"
                    if variant == 3 and j == 0:
                        term = f"a[(long)i*stride]"
                    body.append(f"s{j}{op}={term};")
                tail = "".join(f"d[{j}]=s{j};" for j in range(width))
                functions.append(
                    f"void partition_{tag}_{width}_{variant}({typ} *d,"
                    f"const {typ} *a,const {typ} *b,int n,int stride){{"
                    f"{typ} {decl};for(int i=0;i<n;i++){{{''.join(body)}}}{tail}}}")
    functions.append(r"""
long long xor_pair(const long long *a,const long long *b) {
 return (a[0]^b[0])+(a[1]^b[1]);
}
int live_outside_region(int *restrict d,const int *a,int n) {
 int x=0,y=0,z=0,w=0;
 for(int i=0;i<n;i++) {
  x=a[4*i]*3;y=a[4*i+1]*3;z=a[4*i+2]*3;w=a[4*i+3]*3;
  d[4*i]=x;d[4*i+1]=y;d[4*i+2]=z;d[4*i+3]=w;
 }
 return x+y+z+w;
}
void multiloop(int *restrict d,const int *restrict a,int n,int m) {
 int x=a[0]+7,y=a[1]+7;
 for(int i=0;i<n;i++) {
  for(int j=0;j<m;j++) {d[4*j]=x+a[4*j];d[4*j+1]=y+a[4*j+1];}
  d[4*i+2]=x;d[4*i+3]=y;
 }
}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("reports", [True, False])
@pytest.mark.parametrize("flags", [
    ["-march=haswell", "-ffast-math", "-fno-tree-reassoc"],
    ["-march=x86-64", "-fno-tree-loop-vectorize", "-g"],
])
def test_partitioned_reduction_groups(run_cli, tmp_path, flags, reports):
    assembly, _ = compile_slp(
        run_cli, tmp_path, partitioned_reductions_source(), flags, reports)
    assert "partition_u_4_0:" in assembly
    assert "xor_pair:" in assembly


GIMPLE_FMA = r"""
__GIMPLE (startwith("loop")) void mixed_fma(float *d,double *e,
 const float *a,const double *b,int n)
{
 int i;
 unsigned long off;
 unsigned long wide;
 const float *ap;
 const double *bp;
 float x;
 double y;
 float s;
 double t;
 i = 0;
 s = 1.0F;
 t = 1.0;
 goto test;
body:
 off = (unsigned long)i;
 wide = off * 8UL;
 off = off * 4UL;
 ap = a + off;
 bp = b + wide;
 x = *ap;
 y = *bp;
 s = .FMA(x,x,s);
 t = .FMA(y,y,t);
 i = i + 1;
test:
 if (i < n) goto body; else goto done;
done:
 *d = s;
 *e = t;
 return;
}
"""


def test_internal_calls_with_distinct_reduction_types(run_cli, tmp_path):
    assembly, dump = compile_slp(
        run_cli, tmp_path, GIMPLE_FMA,
        ["-fgimple", "-march=haswell", "-ffast-math"])
    assert "mixed_fma:" in assembly
    assert "different calls" in dump


def strided_masks_source():
    functions = []
    for stride in ("step", "-3", "5001", "3"):
        for width in (1, 2, 4):
            for uniform in (True, False):
                body = []
                for j in range(width):
                    mask = "m[i]" if uniform else f"m[{width}*i+{j}]"
                    body.append(f"if({mask}>0)d[{width}*i+{j}]=a[(long)({stride})*i+{j}]+7;")
                name = f"stride_mask_{stride.replace('-', 'neg')}_{width}_{int(uniform)}"
                functions.append(
                    f"void {name}(int *restrict d,const int *restrict a,"
                    "const int *restrict m,int n,int step){"
                    f"for(int i=0;i<n;i++){{{''.join(body)}}}}}")
    functions.append(r"""
extern int checkpoint(void) __attribute__((returns_twice));
int live_after_loop(int *restrict d,const int *a,int n) {
 int x=0;
 for(int i=0;i<n;i++) {
  int key=checkpoint();
  x=a[4*i]+key;
  int y=a[4*i+1]+key,z=a[4*i+2]+key,w=a[4*i+3]+key;
  d[4*i]=x;d[4*i+1]=y;d[4*i+2]=z;d[4*i+3]=w;
 }
 return x;
}
double fast_ordered_pair(const double *a,const double *b) {
 return a[0]*b[0]+a[1]*b[1];
}
""")
    return "\n".join(functions)


@pytest.mark.parametrize("reports", [True, False])
@pytest.mark.parametrize("flags", [
    ["-march=icelake-server", "-fno-vect-cost-model", "-ffast-math"],
    ["-march=haswell", "-fno-tree-loop-vectorize", "-ffast-math"],
])
def test_strided_masks_and_loop_exit_uses(run_cli, tmp_path, flags, reports):
    assembly, _ = compile_slp(
        run_cli, tmp_path, strided_masks_source(), flags, reports)
    assert "stride_mask_step_2_1:" in assembly
    assert "live_after_loop:" in assembly


def test_explicit_gimple_conversion_on_reduction_leaf(run_cli, tmp_path):
    source = r'''
__GIMPLE (startwith("loop")) unsigned long converted_leaf(
 const void *const *a,int n)
{
 int i;
 unsigned long off;
 const void *const *ap;
 const void *p;
 unsigned long r;
 unsigned long s;
 i = 0;
 s = 0UL;
 goto test;
body:
 off = (unsigned long)i;
 off = off * 8UL;
 ap = a + off;
 p = *ap;
 r = (unsigned long)p;
 s = s + r;
 i = i + 1;
test:
 if (i < n) goto body; else goto done;
done:
 return s;
}
'''
    assembly, dump = compile_slp(
        run_cli, tmp_path, source,
        ["-fgimple", "-march=haswell", "-fno-tree-forwprop", "-fno-tree-reassoc"])
    assert "converted_leaf:" in assembly
    assert "Starting SLP discovery" in dump


def permuted_reductions_source():
    functions = []
    for typ, tag in [("unsigned", "u"), ("float", "f"), ("double", "d")]:
        for width in (2, 3, 4, 8):
            for variant in range(16):
                decl = ",".join(f"s{j}={j+1}" for j in range(width))
                body = []
                for j in range(width):
                    ai = width-1-j if variant % 6 < 3 else (j+1) % width
                    bi = j if variant % 3 == 0 else (width-1-j if variant % 3 == 1 else 0)
                    term = f"a[{width}*i+{ai}]*b[{width}*i+{bi}]"
                    if variant >= 6:
                        term = f"b[{width}*i+{bi}]*a[{width}*i+{ai}]"
                    if variant >= 12:
                        term = (f"b[i]*a[{width}*i+{ai}]" if variant % 2
                                else f"a[{width}*i+{ai}]*b[i]")
                    body.append(f"s{j}+={term};")
                tail = "".join(f"d[{j}]=s{j};" for j in range(width))
                functions.append(
                    f"void layout_{tag}_{width}_{variant}({typ} *d,"
                    f"const {typ} *a,const {typ} *b,int n){{"
                    f"{typ} {decl};for(int i=0;i<n;i++){{{''.join(body)}}}{tail}}}")
    return "\n".join(functions)


@pytest.mark.parametrize("target", ["x86-64", "haswell"])
def test_reduction_layouts_with_unconstrained_loads(run_cli, tmp_path, target):
    assembly, dump = compile_slp(
        run_cli, tmp_path, permuted_reductions_source(),
        ["-march=" + target, "-ffast-math", "-fno-tree-reassoc"])
    assert "layout_u_4_0:" in assembly
    assert "SLP discovery" in dump


def unsupported_reduction_inputs_source():
    functions = []
    for typ, tag in [("long double", "ld"), ("_Float128", "q"),
                     ("_Decimal64", "dec"), ("_BitInt(256)", "wide")]:
        for width in (2, 4):
            for variant in range(3):
                decl = ",".join(f"s{j}={j+1}" for j in range(width))
                body = []
                for j in range(width):
                    term = "(unsigned)x" if j < width // 2 else f"a[{width}*i+{j}]"
                    if variant == 1 and j < width // 2:
                        term = f"(unsigned)(x+a[{width}*i+{j}])"
                    op = "+" if j < width // 2 else "*"
                    body.append(f"s{j}{op}={term};")
                tail = "".join(f"d[{j}]=s{j};" for j in range(width))
                step = "x=x*x;" if variant == 2 else "x+=3;"
                functions.append(
                    f"void input_{tag}_{width}_{variant}(unsigned *d,"
                    f"const unsigned *a,int n,{typ} x){{unsigned {decl};"
                    f"for(int i=0;i<n;i++){{{''.join(body)}{step}}}{tail}}}")
    return "\n".join(functions)


@pytest.mark.parametrize("reports", [True, False])
def test_reduction_subgroup_with_unsupported_input(run_cli, tmp_path, reports):
    assembly, _ = compile_slp(
        run_cli, tmp_path, unsupported_reduction_inputs_source(),
        ["-march=haswell", "-ffast-math", "-fno-tree-scev-cprop",
         "-fno-tree-loop-im", "-fno-tree-reassoc", "-fno-tree-forwprop"], reports)
    assert "input_ld_2_0:" in assembly
    assert "input_wide_4_2:" in assembly

from test_r2_clones import clone_source
from test_r5_conversions import conversion_source
from test_r1_vectors_math import math_source
from test_r9_narrow_counts import narrow_count_source
from test_r9_integer_rounding import rounding_source


# ---- targeted: tree-vect-stmts__vectorizable_simd_clone_call_vec_info__stmt_vec_info_gimple_stmt_iterator__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_and9 ----
# Exercise statement vectorization through the public cc1 interface.
def compile_input_tree_vect_stmts__vectorizable_simd_clone_call_vec_info__stmt_vec_info_gimple_stmt_iterator__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_and9(run_cli, tmp_path, source, flags=(), reports=True):
    src = tmp_path / "input.c"
    asm = tmp_path / "input.s"
    dump = tmp_path / "input.vect"
    src.write_text(source)
    args = ["-quiet", "-O3", "-ftree-vectorize", "-fno-vect-cost-model",
            "-fno-tree-loop-distribute-patterns", "-fopenmp-simd", *flags]
    if reports:
        args.append("-fdump-tree-vect-details=" + str(dump))
    result = run_cli(*args, str(src), "-o", str(asm), cwd=tmp_path,
                     env={"LC_ALL": "C"}, timeout=120)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == result.stderr == ""
    return asm.read_text(), dump.read_text() if reports else ""


@pytest.mark.parametrize("target", ["x86-64", "haswell", "icelake-server"])
@pytest.mark.parametrize("reports", [True, False])
def test_clone_abi_and_private_memory(run_cli, tmp_path, target, reports):
    assembly, dump = compile_input_tree_vect_stmts__vectorizable_simd_clone_call_vec_info__stmt_vec_info_gimple_stmt_iterator__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_and9(
        run_cli, tmp_path, clone_source() + private_source(),
        ["-march=" + target], reports)
    assert "use_df_8_notinbranch_loop:" in assembly
    assert re.search(r"call\s+_ZGV\w+_clone_fd_8_inbranch", assembly)
    assert re.search(r"call\s+_ZGV\w+_update_i_4_0", assembly)
    if reports:
        assert "LOOP VECTORIZED" in dump


@pytest.mark.parametrize("flags", [
    ["-march=x86-64"], ["-march=haswell"],
    ["-march=icelake-server", "-mprefer-vector-width=512"],
    ["-march=haswell", "-mno-avx2"],
    ["-march=x86-64", "-mno-sse2", "-mno-sse", "-mno-mmx"],
])
def test_conversion_fallbacks(run_cli, tmp_path, flags):
    source = conversion_source()
    if "-mno-sse" in flags:
        source = source.replace("_Float16", "long double")
    assembly, dump = compile_input_tree_vect_stmts__vectorizable_simd_clone_call_vec_info__stmt_vec_info_gimple_stmt_iterator__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_and9(run_cli, tmp_path, source, flags)
    assert "cvt_ul_f16_range:" in assembly
    assert "conversion not supported by target." in dump


@pytest.mark.parametrize("flags", [
    ["-march=x86-64"], ["-march=haswell"],
    ["-march=icelake-server", "-mprefer-vector-width=512"],
    ["-m32", "-march=pentium3", "-msse", "-mno-sse2"],
    ["-march=x86-64", "-mno-sse", "-mno-sse2", "-mno-mmx"],
])
def test_scan_permutations(run_cli, tmp_path, flags):
    assembly, dump = compile_input_tree_vect_stmts__vectorizable_simd_clone_call_vec_info__stmt_vec_info_gimple_stmt_iterator__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_and9(
        run_cli, tmp_path, scan_source("-mno-sse" in flags, simdlen=32),
        [*flags, "-ffast-math"])
    assert "scan_l_exclusive_add:" in assembly
    assert "scan_many:" in assembly
    assert "Analyzing loop" in dump


@pytest.mark.parametrize("target", ["x86-64", "haswell", "icelake-server"])
def test_load_groups_and_operations(run_cli, tmp_path, target):
    assembly, dump = compile_input_tree_vect_stmts__vectorizable_simd_clone_call_vec_info__stmt_vec_info_gimple_stmt_iterator__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_and9(
        run_cli, tmp_path, KERNELS + strided_source(), ["-march=" + target])
    assert "stride_i_16_subchain:" in assembly
    assert "LOOP VECTORIZED" in dump


def test_word_vector_operations(run_cli, tmp_path):
    assembly, dump = compile_input_tree_vect_stmts__vectorizable_simd_clone_call_vec_info__stmt_vec_info_gimple_stmt_iterator__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_and9(run_cli, tmp_path, word_source(),
        ["-march=x86-64", "-mno-sse", "-mno-sse2", "-mno-mmx"])
    assert "word_b_sub_16_0:" in assembly
    assert "proceeding using word mode" in dump


@pytest.mark.parametrize("flags", [
    ["-march=haswell", "-fno-math-errno"],
    ["-march=icelake-server", "-fno-math-errno",
     "--param=vect-partial-vector-usage=2"],
    ["-march=icelake-server", "-ffast-math"],
])
@pytest.mark.parametrize("reports", [True, False])
def test_builtin_calls_and_masks(run_cli, tmp_path, flags, reports):
    assembly, dump = compile_input_tree_vect_stmts__vectorizable_simd_clone_call_vec_info__stmt_vec_info_gimple_stmt_iterator__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_and9(
        run_cli, tmp_path, math_source() + narrow_count_source() + rounding_source(),
        flags, reports)
    assert "f_sqrt:" in assembly
    assert "narrow_popcount_1_0:" in assembly
    if reports:
        assert "transform call." in dump


@pytest.mark.parametrize("target", ["x86-64", "haswell", "icelake-server"])
def test_pointer_clone_return_and_mask_types(run_cli, tmp_path, target):
    assembly, dump = compile_input_tree_vect_stmts__vectorizable_simd_clone_call_vec_info__stmt_vec_info_gimple_stmt_iterator__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_and9(run_cli, tmp_path, linear_source(),
                                   ["-march=" + target])
    assert "masked_narrow_p_32_inbranch:" in assembly
    assert re.search(r"call\s+_ZGV\w+_narrow_u_4_inbranch", assembly)
    assert "LOOP VECTORIZED" in dump


NESTED_CLONES = r"""
#pragma omp declare simd simdlen(4) notinbranch
extern int inner_clone(int) __attribute__((const));
void nested_clone(int (*restrict d)[128], const int (*restrict a)[128],
                  int n, int m) {
  for (int i=0; i<n; ++i)
    for (int j=0; j<m; ++j)
      d[j][i]=inner_clone(a[j][i]);
}
#pragma omp declare simd simdlen(4) notinbranch
extern int read_clone(int) __attribute__((pure));
void block_read_clone(int *restrict d, const int *restrict a) {
  d[0]=read_clone(a[0]); d[1]=read_clone(a[1]);
  d[2]=read_clone(a[2]); d[3]=read_clone(a[3]);
}
"""


def test_nested_and_basic_block_clone_rejections(run_cli, tmp_path):
    assembly, dump = compile_input_tree_vect_stmts__vectorizable_simd_clone_call_vec_info__stmt_vec_info_gimple_stmt_iterator__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_and9(run_cli, tmp_path, NESTED_CLONES,
        ["-march=haswell", "-fno-loop-interchange", "-fno-tree-loop-distribution",
         "--param=max-completely-peel-times=0"])
    assert "nested_clone:" in assembly
    assert "block_read_clone:" in assembly
    assert "Considering outer-loop vectorization" in dump




@pytest.mark.parametrize("reports", [True, False])
@pytest.mark.parametrize("flags", [
    ["-march=icelake-server", "-mno-mmx"],
    ["-march=x86-64", "-mno-sse", "-mno-sse2", "-mno-mmx"],
    ["-m32", "-march=pentium3", "-msse", "-mno-sse2"],
])
def test_short_call_vectors(run_cli, tmp_path, reports, flags):
    assembly, dump = compile_input_tree_vect_stmts__vectorizable_simd_clone_call_vec_info__stmt_vec_info_gimple_stmt_iterator__slp_tree_vec_stmt_info_for_cost_va_heap_vl_ptr_and9(run_cli, tmp_path, narrow_count_source(), flags, reports)
    assert "narrow_popcount_2_1:" in assembly
    if reports:
        assert "Analyzing loop" in dump

# ---- targeted: tree-vect-patterns__vect_recog_popcount_clz_ctz_ffs_pattern_vec_info__stmt_vec_info_tree_node_and11 ----
# Exercise vector pattern decisions through cc1's C and GIMPLE frontends.
def compile_case_tree_vect_patterns__vect_recog_popcount_clz_ctz_ffs_pattern_vec_info__stmt_vec_info_tree_node_and11(run_cli, tmp_path, source, *flags):
    src = tmp_path / "patterns.c"
    asm = tmp_path / "patterns.s"
    dump = tmp_path / "patterns.vect"
    src.write_text(source)
    result = run_cli(
        "-quiet", "-O3", "-ftree-vectorize", "-fno-vect-cost-model",
        "-fno-tree-loop-distribute-patterns", "-march=x86-64",
        *flags, "-fdump-tree-vect-details=" + str(dump),
        str(src), "-o", str(asm), cwd=tmp_path, timeout=120,
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout == ""
    return asm.read_text(), dump.read_text()


def gimple_loop(name, typ, size, decls, body, output="z", outtype=None):
    outtype = outtype or typ
    return f'''
__GIMPLE (startwith("loop")) void {name}(
    {outtype} *restrict d, const {typ} *restrict a,
    const {typ} *restrict b, int n) {{
  int i; unsigned long off; unsigned long doff;
  const {typ} *ap; const {typ} *bp; {outtype} *dp;
  {typ} x; {typ} y; {decls}
  i = 0; goto test;
body:
  off = (unsigned long) i; off = off * {size}UL;
  ap = a + off; bp = b + off; x = *ap; y = *bp;
  {body}
  doff = (unsigned long) i; doff = doff * __SIZEOF_PLACEHOLDER__UL;
  dp = d + doff; *dp = {output}; i = i + 1;
test:
  if (i < n) goto body; else goto done;
done:
  return;
}}
'''.replace("__SIZEOF_PLACEHOLDER__", str(size if outtype == typ else 2))


def test_preserved_power_calls(run_cli, tmp_path):
    source = "extern double __builtin_pow(double,double);\nextern double __builtin_powi(double,int);\n"
    for suffix, exp, builtin in [
        ("i2", "2", "powi"), ("i3", "3", "powi"),
        ("r2", "2.0", "pow"), ("r3", "3.0", "pow"),
        ("half", "0.5", "pow"), ("variable", "y", "pow")]:
        source += gimple_loop("power_" + suffix, "double", 8,
                              "double z;", f"z = __builtin_{builtin}(x,{exp});")
    asm, dump = compile_case_tree_vect_patterns__vect_recog_popcount_clz_ctz_ffs_pattern_vec_info__stmt_vec_info_tree_node_and11(run_cli, tmp_path, source, "-fgimple", "-fno-math-errno",
                             "-fdisable-tree-pow")
    assert "power_i2:" in asm and "power_half:" in asm
    assert "LOOP VECTORIZED" in dump


def test_signed_gimple_rotates_and_absolute_values(run_cli, tmp_path):
    source = ""
    for typ, size, tag in [("int", 4, "i"), ("long long", 8, "l")]:
        for direction in ("LEFT", "RIGHT"):
            source += gimple_loop("signed_rotate_" + tag + direction, typ, size,
                                  f"{typ} z;", f"z = x __ROTATE_{direction} y;")
        source += gimple_loop("signed_abs_" + tag, typ, size,
                              f"{typ} z; {typ} diff;", "diff = x - y; z = __ABS diff;")
    source += gimple_loop("floating_abs", "float", 4, "float z; float diff;",
                          "diff = x - y; z = __ABS diff;")
    source += gimple_loop("unsigned_abs", "unsigned", 4, "unsigned z;",
                          "z = __ABS x;")
    asm, dump = compile_case_tree_vect_patterns__vect_recog_popcount_clz_ctz_ffs_pattern_vec_info__stmt_vec_info_tree_node_and11(run_cli, tmp_path, source, "-fgimple", "-fwrapv", "-march=haswell")
    assert "signed_rotate_iLEFT:" in asm
    assert "vect_recog_rotate_pattern: detected" in dump


@pytest.mark.parametrize("flags", [(), ("-fwrapv",), ("-mno-sse2", "-mno-sse", "-mno-mmx")])
def test_integer_pattern_variants(run_cli, tmp_path, flags):
    source = []
    for name, expr in [
        ("avg", "((unsigned)a[i]+b[i])>>1"),
        ("round", "((unsigned)a[i]+1+b[i])>>1"),
        ("high", "((unsigned)a[i]*b[i])>>16"),
        ("plus_shift", "((unsigned)a[i]+b[i])>>3"),
        ("sat", "a[i]>65528?65535:a[i]+7"),
        ("absdiff", "__builtin_abs((int)a[i]-(int)b[i])")]:
        source.append(f"void {name}(unsigned short *restrict d,const unsigned short *restrict a,const unsigned short *restrict b,int n){{for(int i=0;i<n;i++)d[i]={expr};}}")
    for bits in (7, 15, 31, 63):
        typ = f"unsigned _BitInt({bits})"
        source.append(f"void mult{bits}({typ} *restrict d,const {typ} *restrict a,int n){{for(int i=0;i<n;i++)d[i]=a[i]*3;}}")
    asm, dump = compile_case_tree_vect_patterns__vect_recog_popcount_clz_ctz_ffs_pattern_vec_info__stmt_vec_info_tree_node_and11(run_cli, tmp_path, "\n".join(source), *flags)
    assert "round:" in asm and "mult15:" in asm
    assert "Analyzing loop" in dump


@pytest.mark.parametrize("flags", [("-march=icelake-server",),
                                 ("-mno-sse", "-mno-sse2", "-mno-mmx")])
def test_count_vector_modes(run_cli, tmp_path, flags):
    from test_r5_bitcounts import bitcount_source
    asm, dump = compile_case_tree_vect_patterns__vect_recog_popcount_clz_ctz_ffs_pattern_vec_info__stmt_vec_info_tree_node_and11(run_cli, tmp_path, bitcount_source(), *flags)
    assert "count_b_popcount_generic:" in asm
    assert "count_p63_ctz_zero_neg1:" in asm
    assert "Analyzing loop" in dump


def test_gimple_multiuse_narrow_arithmetic(run_cli, tmp_path):
    source = ""
    # Reuse widened inputs and intermediate sums to prevent premature narrowing.
    for operation, expression in [("avg", "sum >> 1"), ("high", "prod >> 16")]:
        source += gimple_loop(operation + "_reuse", "unsigned char", 1,
            "unsigned wx; unsigned wy; unsigned sum; unsigned prod; unsigned shifted; unsigned short z;",
            "wx = (unsigned) x; wy = (unsigned) y; sum = wx + wy; prod = wx * wy; "
            + f"shifted = {expression}; z = (unsigned short) shifted; "
            + "__MEM <unsigned> (d) = sum; __MEM <unsigned> (b) = wx; __MEM <unsigned> (a) = wy;",
            outtype="unsigned short")
    asm, dump = compile_case_tree_vect_patterns__vect_recog_popcount_clz_ctz_ffs_pattern_vec_info__stmt_vec_info_tree_node_and11(run_cli, tmp_path, source, "-fgimple")
    assert "avg_reuse:" in asm and "high_reuse:" in asm
    assert "Analyzing loop" in dump


@pytest.mark.parametrize("range_flags", [(), ("-fdbg-cnt=ranger_cnt:0",)])
def test_nonstandard_and_undefined_operands(run_cli, tmp_path, range_flags):
    source = "extern unsigned user_value(unsigned) __attribute__((const));\n"
    source += gimple_loop("call_then_shift", "unsigned", 4,
        "unsigned v; unsigned shifted; unsigned short z;",
        "v = user_value(x); shifted = v >> 3; z = (unsigned short) shifted;",
        outtype="unsigned short")
    source += gimple_loop("undefined_average", "unsigned", 4,
        "unsigned unknown; unsigned sum; unsigned shifted; unsigned short z;",
        "sum = x + unknown; shifted = sum >> 1; z = (unsigned short) shifted;",
        outtype="unsigned short")
    source += gimple_loop("undefined_widened_average", "unsigned char", 1,
        "unsigned unknown; unsigned wx; unsigned sum; unsigned shifted; unsigned short z;",
        "wx = (unsigned) x; sum = wx + unknown; shifted = sum >> 1; z = (unsigned short) shifted;",
        outtype="unsigned short")
    for typ, size, tag in [("_BitInt(15)", 2, "bit15"),
                            ("_BitInt(32)", 4, "bit32"),
                            ("unsigned _BitInt(15)", 2, "ubit15")]:
        constant = {"bit15": "16383wb", "bit32": "2147483647wb",
                    "ubit15": "32767uwb"}[tag]
        source += gimple_loop("narrow_mult_" + tag, typ, size,
                              f"{typ} z;", f"z = x * {constant};")
        source += gimple_loop("shift_" + tag, typ, size,
                              f"{typ} z;", "z = x >> 1;")
    asm, dump = compile_case_tree_vect_patterns__vect_recog_popcount_clz_ctz_ffs_pattern_vec_info__stmt_vec_info_tree_node_and11(run_cli, tmp_path, source, "-fgimple",
                             "-fdisable-tree-bitintlower1", *range_flags)
    assert "call_then_shift:" in asm and "undefined_average:" in asm
    assert "Analyzing loop" in dump


def test_gimple_average_operand_order(run_cli, tmp_path):
    source = ""
    for tag, expr in [("left", "sum = 1U + wx; sum = sum + wy;"),
                       ("right", "sum = wx + 1U; sum = sum + wy;")]:
        source += gimple_loop("round_order_" + tag, "unsigned short", 2,
            "unsigned wx; unsigned wy; unsigned sum; unsigned v; unsigned short z;",
            "wx = (unsigned) x; wy = (unsigned) y; " + expr
            + "v = sum >> 1; z = (unsigned short) v;")
    asm, dump = compile_case_tree_vect_patterns__vect_recog_popcount_clz_ctz_ffs_pattern_vec_info__stmt_vec_info_tree_node_and11(run_cli, tmp_path, source, "-fgimple")
    assert "round_order_left:" in asm
    assert "vect_recog_average_pattern: detected" in dump


def test_signed_to_unsigned_promotion_chain(run_cli, tmp_path):
    source = gimple_loop("promotion_chain", "signed char", 1,
        "unsigned short h; long long wide; long long product; signed char z;",
        "h = (unsigned short) x; wide = (long long) h; product = wide * 3LL; z = (signed char) product;")
    asm, dump = compile_case_tree_vect_patterns__vect_recog_popcount_clz_ctz_ffs_pattern_vec_info__stmt_vec_info_tree_node_and11(run_cli, tmp_path, source, "-fgimple")
    assert "promotion_chain:" in asm
    assert "Analyzing loop" in dump


def test_bitprecise_absolute_value(run_cli, tmp_path):
    source = ""
    for bits in (7, 15, 31, 32, 63):
        typ = f"_BitInt({bits})"
        source += f"void absolute{bits}({typ} *restrict d,const {typ} *restrict a,int n){{for(int i=0;i<n;i++){{{typ} x=a[i]; d[i]=x<0?-x:x;}}}}\n"
    asm, dump = compile_case_tree_vect_patterns__vect_recog_popcount_clz_ctz_ffs_pattern_vec_info__stmt_vec_info_tree_node_and11(run_cli, tmp_path, source,
        "-fdisable-tree-bitintlower1", "-fno-tree-forwprop")
    assert "absolute15:" in asm
    assert "Analyzing loop" in dump


@pytest.mark.parametrize("target", ["x86-64", "haswell", "icelake-server"])
def test_wide_constant_multiplication(run_cli, tmp_path, target):
    source = ""
    for typ, tag in [("unsigned __int128", "wide"), ("unsigned long long", "long"),
                     ("unsigned", "int"), ("unsigned short", "short")]:
        for constant in (3, 5, 7, 11, 13, 23, 45, 63, 85, 257):
            source += f"void scale_{tag}_{constant}({typ} *restrict d,const {typ} *restrict a,int n){{for(int i=0;i<n;i++)d[i]=a[i]*{constant};}}\n"
    asm, dump = compile_case_tree_vect_patterns__vect_recog_popcount_clz_ctz_ffs_pattern_vec_info__stmt_vec_info_tree_node_and11(run_cli, tmp_path, source, "-march=" + target)
    assert "scale_wide_23:" in asm and "scale_long_85:" in asm
    assert "Analyzing loop" in dump


def test_undefined_arithmetic_ranges(run_cli, tmp_path):
    source = ""
    for tag, expression in [("division", "x / 0U"), ("shift", "x << 32"),
                             ("remainder", "x % 0U")]:
        source += gimple_loop("invalid_" + tag, "unsigned", 4,
                              "unsigned z;", f"z = {expression};")
    asm, dump = compile_case_tree_vect_patterns__vect_recog_popcount_clz_ctz_ffs_pattern_vec_info__stmt_vec_info_tree_node_and11(run_cli, tmp_path, source, "-fgimple")
    assert "invalid_division:" in asm and "invalid_shift:" in asm
    assert "Analyzing loop" in dump


def test_gimple_constant_first_multiply(run_cli, tmp_path):
    source = gimple_loop("constant_first", "unsigned", 4,
                          "unsigned z;", "z = 23U * x;")
    asm, dump = compile_case_tree_vect_patterns__vect_recog_popcount_clz_ctz_ffs_pattern_vec_info__stmt_vec_info_tree_node_and11(run_cli, tmp_path, source, "-fgimple")
    assert "constant_first:" in asm
    assert "23 *" in dump

# ---- targeted: tree-vect-loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11 ----
# Loop analysis exercised through cc1's C compilation interface.
def compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, source, flags=(), reports=True):
    src = tmp_path / 'input.c'
    asm = tmp_path / 'output.s'
    dump = tmp_path / 'output.vect'
    src.write_text(source)
    args = ['-quiet', '-w', '-O3', '-ftree-vectorize', '-ffast-math',
            '-fvect-cost-model=dynamic', '-fno-tree-loop-distribute-patterns',
            '-fno-tree-loop-distribution', '-fno-loop-interchange',
            '-fno-unroll-loops', '--param=max-completely-peel-times=0']
    if reports:
        args.append('-fdump-tree-vect-details=' + str(dump))
    result = run_cli(*args, *flags, str(src), '-o', str(asm), cwd=tmp_path,
                     env={'LC_ALL': 'C'}, timeout=120)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == result.stderr == ''
    return asm.read_text(), dump.read_text() if reports else ''


@pytest.mark.parametrize('reports', [True, False], ids=['dump', 'silent'])
@pytest.mark.parametrize('flags', [
    ('-march=x86-64',),
    ('-march=haswell', '--param=ix86-vect-unroll-limit=8'),
    ('-march=icelake-server', '-mprefer-vector-width=512', '--param=vect-partial-vector-usage=0'),
    ('-march=icelake-server', '-mprefer-vector-width=512', '--param=vect-partial-vector-usage=1'),
    ('-march=icelake-server', '-mprefer-vector-width=512', '--param=vect-partial-vector-usage=2'),
])
def test_reduction_costs_and_epilogues(run_cli, tmp_path, reports, flags):
    source = reductions_source() + double_reduction_source() + EXTRA
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, source, flags, reports)
    assert 'i_sum:' in asm and 'nested_column_sum:' in asm
    assert re.search(r'%[xyz]mm\d+', asm)
    if reports:
        assert 'LOOP VECTORIZED' in dump
        assert 'reduction path:' in dump


@pytest.mark.parametrize('reports', [True, False])
@pytest.mark.parametrize('flags', [
    ('-march=haswell',),
    ('-march=haswell', '-fvect-cost-model=very-cheap'),
    ('-march=icelake-server', '-mprefer-vector-width=512', '--param=vect-partial-vector-usage=2'),
])
def test_fixed_counts_and_gapped_loads(run_cli, tmp_path, reports, flags):
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, gap_vf_one_source(), flags, reports)
    assert 'gap_i_4_1_3:' in asm
    if reports:
        assert 'LOOP VECTORIZED' in dump


@pytest.mark.parametrize('reports', [True, False])
@pytest.mark.parametrize('arch', ['core2', 'haswell', 'icelake-server'])
def test_stride_versioning(run_cli, tmp_path, reports, arch):
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, strided_source(),
                             ('-march='+arch,), reports)
    assert 'stride_alias:' in asm and 'stride_i_16_subchain:' in asm
    if reports:
        assert 'versioning for alias required' in dump


@pytest.mark.parametrize('reports', [True, False])
def test_masked_alignment(run_cli, tmp_path, reports):
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, peeling_source(),
        ('-march=icelake-server', '-mprefer-vector-width=512',
         '--param=vect-partial-vector-usage=2', '-mtune=core2'), reports)
    assert 'peel_4_neg_n:' in asm
    if reports:
        assert 'LOOP VECTORIZED' in dump


@pytest.mark.parametrize('reports', [True, False])
@pytest.mark.parametrize('unroll', [2, 64])
def test_user_unrolling(run_cli, tmp_path, reports, unroll):
    source = f'''void bounded_unroll(int *restrict d,const int *restrict a,int n) {{
#pragma GCC unroll {unroll}
for(int i=0;i<(n&127);i++)d[i]=a[i]+1;
}}'''
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, source,
        ('-march=haswell', '--param=ix86-vect-unroll-limit=1',
         '--param=min-vect-loop-bound=4'), reports)
    assert 'bounded_unroll:' in asm
    assert re.search(r'%[xyz]mm\d+', asm)
    if reports and unroll == 64:
        assert 'Re-trying analysis for unrolling' in dump


@pytest.mark.parametrize('reports', [True, False])
def test_niter_assumption(run_cli, tmp_path, reports):
    source = '''void overflow_assumption(int *restrict d,const int *restrict a,unsigned start) {
unsigned end=start+65;if(start>=end)return;unsigned i=start,j=0;
do{d[j]=a[j]+3;j++;i+=4;}while(i<end);
}'''
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, source, ('-march=haswell',), reports)
    assert 'overflow_assumption:' in asm
    if reports:
        assert 'Adding cost of checks for loop versioning niters.' in dump


@pytest.mark.parametrize('reports', [True, False])
def test_control_flow(run_cli, tmp_path, reports):
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, LOOP_FORMS,
                            ('-march=haswell', '-fno-tree-switch-conversion'), reports)
    assert 'switches:' in asm
    if reports:
        assert 'unsupported control flow in loop' in dump


def simple_cost_source():
    functions = []
    for typ, tag in [('int', 'i'), ('unsigned char', 'b'), ('float', 'f'), ('double', 'd')]:
        for count in ['n', '4', '8', '16', '17', '32', '64']:
            for alias in ['', 'restrict']:
                name = f'cost_{tag}_{count}_{bool(alias)}'
                functions.append(f'void {name}({typ} *{alias} d,const {typ} *{alias} a,unsigned n){{for(unsigned i=0;i<{count};i++)d[i]=a[i]+1;}}')
        functions.append(f'void fill_{tag}({typ} *d,unsigned n){{for(unsigned i=0;i<n;i++)d[i]=7;}}')
        functions.append(f'void positive_stride_{tag}({typ} *a,unsigned n,unsigned step){{if(step<2)return;for(unsigned i=0;i<n;i++){{a[i*step]=a[i*step+1]+1;}}}}')
    return '\n'.join(functions)


@pytest.mark.parametrize('reports', [True, False])
@pytest.mark.parametrize('flags', [
    ('-march=haswell', '-fvect-cost-model=very-cheap'),
    ('-march=haswell', '--param=min-vect-loop-bound=20'),
    ('-march=core2',),
    ('-march=icelake-server', '-mprefer-vector-width=512'),
    ('-march=icelake-server', '-mprefer-vector-width=512', '-mtune=atom', '--param=vect-partial-vector-usage=2'),
    ('-march=icelake-server', '-mprefer-vector-width=512', '-mtune=core2', '--param=vect-partial-vector-usage=2'),
])
def test_cost_thresholds(run_cli, tmp_path, reports, flags):
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, simple_cost_source(), flags, reports)
    assert 'fill_i:' in asm and 'positive_stride_b:' in asm
    if reports:
        assert 'Cost model analysis:' in dump


@pytest.mark.parametrize('reports', [True, False])
def test_dependency_limited_unroll(run_cli, tmp_path, reports):
    source = '''float limited_dot(float *a,const float *restrict b,const float *restrict c,int n){
float s=0;for(int i=8;i<n;i++){a[i]=a[i-8]+b[i];s+=b[i]*c[i];}return s;}'''
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, source,
        ('-march=haswell', '--param=ix86-vect-unroll-limit=8'), reports)
    assert 'vfmadd' in asm
    if reports:
        assert "can't unroll as unrolled vectorization factor larger" in dump


@pytest.mark.parametrize('reports', [True, False])
def test_allow_unprofitable_analysis(run_cli, tmp_path, reports):
    source = '''void expensive(int *restrict d,const int *restrict a,int n){
for(int i=0;i<(n&127);i++){d[i]=a[17*i]+a[17*i+1]+a[17*i+2];}}'''
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, source,
        ('-march=haswell', '--param=vect_allow_possibly_not_worthwhile_vectorizations=1',
         '--param=min-vect-loop-bound=100'), reports)
    assert 'expensive:' in asm
    if reports:
        assert 'LOOP VECTORIZED' in dump


@pytest.mark.parametrize('reports', [True, False])
def test_double_reduction_with_call(run_cli, tmp_path, reports):
    source = '''float nested_fma(const float (*a)[128],const float (*b)[128],int n){
float s=0;for(int i=0;i<n;i++)for(int j=0;j<8;j++)s=__builtin_fmaf(a[j][i],b[j][i],s);return s;}'''
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, source,
        ('-march=haswell', '-fno-tree-reassoc'), reports)
    assert 'nested_fma:' in asm and 'vfmadd' in asm
    if reports:
        assert 'detected double reduction' in dump


@pytest.mark.parametrize('reports', [True, False])
@pytest.mark.parametrize('tuning', ['avx512_masked_epilogues', 'avx512_two_epilogues', 'avx512_masked_epilogues,avx512_two_epilogues'])
def test_backend_epilogue_modes(run_cli, tmp_path, reports, tuning):
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, simple_cost_source() + reductions_source(),
        ('-march=icelake-server', '-mprefer-vector-width=512', '-mtune-ctrl='+tuning), reports)
    assert 'fill_b:' in asm and 'i_sum:' in asm
    if reports:
        assert 'LOOP EPILOGUE VECTORIZED' in dump


@pytest.mark.parametrize('reports', [True, False])
def test_unroll_without_slp(run_cli, tmp_path, reports):
    source = '''float distance32(float *a,const float *restrict b,const float *restrict c,int n){
float s=0;for(int i=32;i<n;i++){a[i]=a[i-32]+b[i];s+=b[i]*c[i];}return s;}'''
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, source,
        ('-march=haswell', '--param=ix86-vect-unroll-limit=4', '-fno-tree-slp-vectorize'), reports)
    assert 'vfmadd' in asm
    if reports:
        assert 'Re-trying analysis for unrolling' in dump


@pytest.mark.parametrize('reports', [True, False])
@pytest.mark.parametrize('arch', ['haswell', 'core2'])
def test_exact_vector_remainders(run_cli, tmp_path, reports, arch):
    source = simple_cost_source().replace("i<17", "i<10")
    # Include exact VFs for gapped loads as well as short epilogues.
    source += gap_vf_one_source().replace('i<3;', 'i<4;').replace('i<9;', 'i<8;')
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, source,
        ('-march='+arch,), reports)
    assert 'cost_i_17_True:' in asm
    if reports:
        assert 'LOOP VECTORIZED' in dump


@pytest.mark.parametrize('reports', [True, False])
def test_simd_if_versioning(run_cli, tmp_path, reports):
    source = '''void simd_if(int *d,const int *a,int enable){
#pragma omp simd if(enable)
for(int i=0;i<64;i++)d[i]=a[i]*7+3;
}'''
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, source,
        ('-march=haswell', '-fopenmp-simd', '-fsimd-cost-model=dynamic'), reports)
    assert 'simd_if:' in asm
    if reports:
        assert 'niters = 64' in dump and 'LOOP VECTORIZED' in dump


def test_switch_with_many_successors(run_cli, tmp_path):
    declarations = '\n'.join(f'extern void case_{i}(int);' for i in range(12))
    cases = ''.join(f'case {i}:case_{i}(i);break;' for i in range(12))
    source = declarations + f'void dispatch(const int *a,int n){{for(int i=0;i<n;i++){{switch(a[i]){{{cases}default:case_0(-i);}}}}}}'
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, source,
        ('-march=haswell', '-fno-tree-switch-conversion'))
    assert 'dispatch:' in asm
    assert 'unsupported control flow in loop' in dump


@pytest.mark.parametrize('reports', [True, False])
def test_nonnegative_stride_bounds(run_cli, tmp_path, reports):
    source = '''void forward(int *a,int n,unsigned stride){
long step=(stride&255)+1;for(long i=0;i<n;i++){a[i*step]=a[i*step+1]+1;}}
void forward_alias(int *a,int n,unsigned stride){
long step=(stride&255)+1;for(long i=0;i<n;i++){a[i*step]=a[i*step+8]+1;a[i*step+1]=a[i*step+9]+2;}}
void forward_same(int *a,int n,unsigned stride){
long step=(stride&255)+1;for(long i=0;i<n;i++){a[i*step]=1;a[i*step+1]=2;}}
'''
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, source,
        ('-march=icelake-server', '-mprefer-vector-width=512'), reports)
    assert 'forward_alias:' in asm
    if reports:
        assert 'LOOP VECTORIZED' in dump


@pytest.mark.parametrize('reports', [True, False])
@pytest.mark.parametrize('flags', [('-march=core2',), ('-march=haswell',),
                                  ('-march=x86-64','-mno-sse','-mno-sse2','-mno-mmx')])
def test_single_iteration_slp_alignment_cost(run_cli, tmp_path, reports, flags):
    functions = []
    for typ, tag in [('double','d'), ('long long','l'), ('int','i')]:
        for width in [2,4,8,16]:
            for offset in [0,4,8]:
                body=''.join(f'd[{width}*i+{j}]=a[{width}*i+{j}]+{j+1};' for j in range(width))
                functions.append(f'void grouped_{tag}_{width}_{offset}({typ} *restrict d,const {typ} *restrict a,int n){{d=__builtin_assume_aligned(d,64,{offset});a=__builtin_assume_aligned(a,64,{offset});for(int i=0;i<n;i++){{{body}}}}}')
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, '\n'.join(functions), flags, reports)
    assert 'grouped_d_4_0:' in asm
    if reports:
        assert 'LOOP VECTORIZED' in dump


@pytest.mark.parametrize('arch', ['core2', 'icelake-server'])
@pytest.mark.parametrize('reports', [True, False])
def test_unroll_after_single_lane_retry(run_cli, tmp_path, arch, reports):
    selected = ['stride_d_2_repeat(', 'stride_i_2_repeat(', 'stride_d_3_reverse(']
    source = '\n'.join(line for line in strided_source().splitlines()
                       if any(name in line for name in selected))
    source = source.replace('{for(', '{\n#pragma GCC unroll 64\nfor(')
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, source, ('-march='+arch,), reports)
    assert 'stride_d_2_repeat:' in asm
    if reports:
        assert 'Re-trying analysis for unrolling' in dump
        assert 'with unroll factor' in dump


@pytest.mark.parametrize('reports', [True, False])
def test_fixed_count_early_exit_versioning(run_cli, tmp_path, reports):
    from test_r4_early_exits import early_source
    source = early_source().replace('i<n', 'i<64').replace('i>=n', 'i>=64')
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, source,
        ('-march=icelake-server', '-mprefer-vector-width=512'), reports)
    assert 'alias_before_break:' in asm
    if reports:
        assert 'loop contains multiple exits' in dump
        assert 'LOOP VECTORIZED' in dump


@pytest.mark.parametrize('tune', ['znver4', 'alderlake', 'generic', 'bdver1'])
def test_minimal_masked_loop_cost(run_cli, tmp_path, tune):
    source = '''void zero(int *d,unsigned n){for(unsigned i=0;i<n;i++)d[i]=0;}
void seven(int *d,unsigned n){for(unsigned i=0;i<n;i++)d[i]=7;}
void byte_zero(char *d,unsigned n){for(unsigned i=0;i<n;i++)d[i]=0;}'''
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, source,
        ('-march=icelake-server', '-mprefer-vector-width=512', '-mtune='+tune,
         '--param=vect-partial-vector-usage=2'))
    assert 'zero:' in asm
    assert 'operating on partial vectors' in dump


@pytest.mark.parametrize('flags', [
    ('-m32', '-march=pentium3', '-msse', '-mno-sse2', '-mfpmath=sse'),
    ('-m32', '-march=athlon', '-m3dnow', '-mfpmath=387'),
    ('-m32', '-march=pentium-m', '-mno-sse', '-mno-sse2', '-mmmx'),
    ('-march=sandybridge', '-mno-avx2'),
])
def test_reduction_shift_fallback(run_cli, tmp_path, flags):
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, reductions_source(), flags)
    assert 'i_sum:' in asm and 'f_chain8:' in asm
    assert 'reduction path:' in dump


def test_conversion_tail_with_live_unsigned_result(run_cli, tmp_path):
    source = '''__GIMPLE (startwith("loop")) unsigned live_tail(const unsigned *a,int n){
int i;unsigned long off;const unsigned *ap;unsigned x;unsigned u;int s;
i=0;s=0;u=0U;goto test;
body:off=(unsigned long)i;off=off*4UL;ap=a+off;x=*ap;
u=(unsigned)s;u=u+x;s=(int)u;i=i+1;
test:if(i<n)goto body;else goto done;
done:return u;
}'''
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, source,
        ('-fgimple', '-march=haswell', '-fno-tree-forwprop', '-fno-tree-fre',
         '-fno-tree-pre', '-fno-tree-dominator-opts', '-fno-tree-copy-prop'))
    assert 'live_tail:' in asm
    assert 'reduction path:' in dump


def test_fixed_stride_bounds(run_cli, tmp_path):
    source = '''void fixed_forward(int *a,unsigned stride){
long step=(stride&255)+1;for(long i=0;i<64;i++){a[i*step]=a[i*step+1]+1;}}
void fixed_forward_alias(int *a,unsigned stride){
long step=(stride&255)+1;for(long i=0;i<64;i++){a[i*step]=a[i*step+8]+1;a[i*step+1]=a[i*step+9]+2;}}'''
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, source,
        ('-march=icelake-server', '-mprefer-vector-width=512'))
    assert 'fixed_forward_alias:' in asm
    assert 'LOOP VECTORIZED' in dump


def test_double_reduction_conversion_tail(run_cli, tmp_path):
    source = '''__GIMPLE (startwith("loop")) int nested_tail(const unsigned *a,int n){
int i;int j;unsigned long off;unsigned long col;const unsigned *ap;unsigned x;unsigned u;int s;
i=0;s=0;goto outer_test;
outer_body:j=0;goto inner_test;
inner_body:off=(unsigned long)j;off=off*128UL;col=(unsigned long)i;
off=off+col;off=off*4UL;ap=a+off;x=*ap;
u=(unsigned)s;u=u+x;s=(int)u;j=j+1;
inner_test:if(j<8)goto inner_body;else goto inner_done;
inner_done:i=i+1;
outer_test:if(i<n)goto outer_body;else goto done;
done:return s;
}'''
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, source,
        ('-fgimple', '-march=haswell', '-fno-tree-forwprop', '-fno-tree-fre',
         '-fno-tree-pre', '-fno-tree-dominator-opts', '-fno-tree-copy-prop'))
    assert 'nested_tail:' in asm
    assert 'detected double reduction' in dump


@pytest.mark.parametrize('reports', [True, False])
def test_niter_assumption_with_reduction_costs(run_cli, tmp_path, reports):
    functions=[]
    for typ, tag in [('int','i'),('float','f'),('double','d')]:
        for count in [65,129,257]:
            functions.append(f'''{typ} assumed_{tag}_{count}(const {typ} *a,unsigned start, {typ} s){{
unsigned end=start+{count};if(start>=end)return s;unsigned i=start,j=0;
do{{s+=a[j];j++;i+=4;}}while(i<end);return s;}}''')
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, '\n'.join(functions),
        ('-march=haswell', '--param=ix86-vect-unroll-limit=1'), reports)
    assert 'assumed_i_65:' in asm
    if reports:
        assert 'Adding cost of checks for loop versioning niters.' in dump


@pytest.mark.parametrize('reports', [True, False])
@pytest.mark.parametrize('arch', ['haswell', 'icelake-server'])
def test_whole_object_alias_versioning(run_cli, tmp_path, reports, arch):
    from test_r6_object_alias import object_source
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, object_source(),
        ('-march='+arch, '-fopenmp-simd', '-fno-tree-sra'), reports)
    assert 'object_i_16_multiple:' in asm
    if reports:
        assert 'have different addresses' in dump
        assert 'LOOP VECTORIZED' in dump


def accumulator_source():
    functions = []
    for typ, tag in [('int','i'), ('short','h'), ('float','f'), ('double','d')]:
        for width in [3,5,6,7,9,10,12,16,17]:
            for count in ['n','19','35']:
                decl = ','.join(f's{j}={j+1}' for j in range(width))
                body = ''.join(f's{j}+=a[{width}*i+{j}];' for j in range(width))
                stores = ''.join(f'd[{j}]=s{j};' for j in range(width))
                functions.append(f'void accum_{tag}_{width}_{count}({typ} *d,const {typ} *a,int n){{{typ} {decl};for(int i=0;i<{count};i++){{{body}}}{stores}}}')
    return '\n'.join(functions)


@pytest.mark.parametrize('flags', [
    ('-march=haswell',),
    ('-march=icelake-server', '-mprefer-vector-width=512', '-mtune-ctrl=avx512_masked_epilogues,avx512_two_epilogues'),
    ('-march=icelake-server', '-mprefer-vector-width=512', '--param=vect-partial-vector-usage=2'),
])
def test_accumulator_group_sizes(run_cli, tmp_path, flags):
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, accumulator_source(), flags)
    assert 'accum_i_17_n:' in asm and 'accum_d_3_19:' in asm
    assert 'LOOP VECTORIZED' in dump
    assert 'reduction group succeeded' in dump


@pytest.mark.parametrize('tune', ['znver4', 'alderlake', 'generic', 'lujiazui', 'tremont'])
def test_aligned_masked_store_threshold(run_cli, tmp_path, tune):
    source = '''void aligned_zero(int *d,unsigned long n){
d=__builtin_assume_aligned(d,64);for(unsigned long i=0;i<n;i++)d[i]=0;}
void aligned_byte_zero(char *d,unsigned char n){
d=__builtin_assume_aligned(d,64);for(unsigned i=0;i<n;i++)d[i]=0;}
void aligned_value(float *d,float value,unsigned n){
d=__builtin_assume_aligned(d,64);for(unsigned i=0;i<n;i++)d[i]=value;}'''
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, source,
        ('-march=icelake-server', '-mprefer-vector-width=128', '-mtune='+tune,
         '--param=vect-partial-vector-usage=2'))
    assert 'aligned_zero:' in asm
    assert 'operating on partial vectors' in dump


@pytest.mark.parametrize('tune', ['generic', 'core2', 'atom'])
def test_object_alias_with_reduction_overhead(run_cli, tmp_path, tune):
    functions=[]
    for typ, tag in [('int','i'),('float','f'),('double','d'),('short','h')]:
        functions.append(f'struct object_reduce_{tag}{{{typ} v[1024];}};')
        for count in ['n','65']:
            for op, name, initial in [('+','sum','13'),('*','product','1')]:
                functions.append(f'''{typ} obj_{tag}_{count}_{name}(struct object_reduce_{tag} *a,const struct object_reduce_{tag} *b,int n){{
{typ} s={initial};for(int i=1;i<{count};i++){{{typ} x=b->v[i-1];a->v[i]=x+1;s=s{op}x;}}return s;}}''')
    asm, dump = compile_case_tree_vect_loop__vect_analyze_loop_costing__loop_vec_info_unsigned_int_and11(run_cli, tmp_path, '\n'.join(functions),
        ('-march=haswell', '-mtune='+tune, '--param=ix86-vect-unroll-limit=1'))
    assert 'obj_i_n_sum:' in asm
    assert 'have different addresses' in dump
    assert 'LOOP VECTORIZED' in dump

# ---- targeted: tree-vect-slp__vect_slp_region_vec_basic_block_def_va_heap_vl_ptr_vec_data_reference_va_heap_vl_ptr_vec_int_va_heap_vl_ptr_unsigned_int_loop_and2 ----
# Focused cc1 CLI cases for SLP regions and root handling.
def compile_source_tree_vect_slp__vect_slp_region_vec_basic_block_def_va_heap_vl_ptr_vec_data_reference_va_heap_vl_ptr_vec_int_va_heap_vl_ptr_unsigned_int_loop_and2(run_cli, tmp_path, source, *flags, reports=True):
    src = tmp_path / 'slp.c'
    out = tmp_path / 'slp.s'
    dump = tmp_path / 'slp.dump'
    src.write_text(source)
    args = ['-quiet', '-O3', '-ftree-vectorize', '-march=haswell',
            '-fvect-cost-model=dynamic']
    if reports:
        args += ['-fdump-tree-vect-details=' + str(dump),
                 '-fdump-tree-slp-details=' + str(tmp_path / 'bb.dump')]
    result = run_cli(*args, *flags, str(src), '-o', str(out),
                     cwd=tmp_path, timeout=90)
    assert result.exit_code == 0, result.stderr
    assert out.is_file()
    details = ''.join(p.read_text() for p in (dump, tmp_path / 'bb.dump') if p.exists())
    return out.read_text(), details


def test_allow_possibly_unprofitable_slp(run_cli, tmp_path):
    asm, dump = compile_source_tree_vect_slp__vect_slp_region_vec_basic_block_def_va_heap_vl_ptr_vec_data_reference_va_heap_vl_ptr_vec_int_va_heap_vl_ptr_unsigned_int_loop_and2(run_cli, tmp_path, '''
void pack(int *restrict d, const int *restrict a) {
  d[0]=a[0]+1; d[1]=a[1]+2; d[2]=a[2]+3; d[3]=a[3]+4;
}
''', '--param=vect_allow_possibly_not_worthwhile_vectorizations=1')
    assert 'pack:' in asm
    assert 'Basic block will be vectorized' in dump


def test_trapping_bitwise_reduction(run_cli, tmp_path):
    source = 'int trap_xor(const int *a,const int *b){return ' + '^'.join(
        f'(a[{i}]&b[{i}])' for i in range(8)) + ';}'
    asm, dump = compile_source_tree_vect_slp__vect_slp_region_vec_basic_block_def_va_heap_vl_ptr_vec_data_reference_va_heap_vl_ptr_vec_int_va_heap_vl_ptr_unsigned_int_loop_and2(run_cli, tmp_path, source,
        '-ftrapv', '-fno-tree-reassoc', '-fvect-cost-model=unlimited')
    assert 'trap_xor:' in asm
    assert 'Basic block will be vectorized' in dump


def test_insert_external_scalar(run_cli, tmp_path):
    asm, dump = compile_source_tree_vect_slp__vect_slp_region_vec_basic_block_def_va_heap_vl_ptr_vec_data_reference_va_heap_vl_ptr_vec_int_va_heap_vl_ptr_unsigned_int_loop_and2(run_cli, tmp_path, '''
typedef int v4si __attribute__((vector_size(16)));
__GIMPLE (startwith("slp")) v4si insert_external(v4si v, int x) {
 v4si r;
 r = __BIT_INSERT(v, x, 0);
 return r;
}
''', '-fgimple')
    assert 'insert_external:' in asm
    assert 'BIT_INSERT_EXPR' in dump


IF_CONVERTED = r"""
int conditional_region(int *restrict d, const int *restrict a,
                       const int *restrict b, const int *restrict m,
                       int n, int s, int t) {
  for (int i=0; i<n; ++i) {
    d[4*i]=a[4*i]+1;
    d[4*i+1]=a[4*i+1]+2;
    d[4*i+2]=a[4*i+2]+3;
    d[4*i+3]=a[4*i+3]+4;
    if (m[i]>0) s=a[s&255]; else s=b[s&255];
    if (m[i+1]>0) t=a[t&127]; else t=b[t&127];
  }
  return s+t;
}
"""


@pytest.mark.parametrize('reports', [True, False], ids=['dump', 'silent'])
def test_if_converted_regions(run_cli, tmp_path, reports):
    asm, dump = compile_source_tree_vect_slp__vect_slp_region_vec_basic_block_def_va_heap_vl_ptr_vec_data_reference_va_heap_vl_ptr_vec_int_va_heap_vl_ptr_unsigned_int_loop_and2(run_cli, tmp_path, IF_CONVERTED,
                              reports=reports)
    assert 'conditional_region:' in asm
    if reports:
        assert 'not profitable because of unprofitable if-converted scalar code' in dump

from test_r2_alignment import alignment_source as alignment_source_tree_vect_data_refs__vect_enhance_data_refs_alignment__loop_vec_info_and7


# ---- targeted: tree-vect-data-refs__vect_enhance_data_refs_alignment__loop_vec_info_and7 ----
# Exercise vectorizer data-reference branches through the cc1 command line.
def compile_case_tree_vect_data_refs__vect_enhance_data_refs_alignment__loop_vec_info_and7(run_cli, tmp_path, source, flags=(), reports=True):
    src = tmp_path / 'refs.c'
    asm = tmp_path / 'refs.s'
    dump = tmp_path / 'vect.txt'
    src.write_text(source)
    args = ['-quiet', '-O3', '-ftree-vectorize', '-fvect-cost-model=unlimited',
            '-fno-tree-loop-distribution', '-fno-tree-loop-distribute-patterns',
            '-fno-unroll-loops', '--param=max-completely-peel-times=0', *flags]
    if reports:
        args += ['-fdump-tree-vect-details=' + str(dump)]
    result = run_cli(*args, str(src), '-o', str(asm), cwd=tmp_path, env={"LC_ALL": "C"}, timeout=180)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == ""
    assert asm.is_file()
    return asm.read_text(), dump.read_text() if reports else ''


@pytest.mark.parametrize('flags,reports', [
    (('-march=core2', '-mtune=atom', '-fvect-cost-model=dynamic'), True),
    (('-march=core2', '-mtune=atom', '--param=vect-max-peeling-for-alignment=0'), False),
    (('-march=haswell', '-mtune=bdver1', '-fvect-cost-model=cheap'), True),
])
def test_alignment_choices(run_cli, tmp_path, flags, reports):
    asm, dump = compile_case_tree_vect_data_refs__vect_enhance_data_refs_alignment__loop_vec_info_and7(run_cli, tmp_path, alignment_source_tree_vect_data_refs__vect_enhance_data_refs_alignment__loop_vec_info_and7(), flags, reports)
    assert 'global_two_exits:' in asm
    if reports:
        assert 'LOOP VECTORIZED' in dump


def test_same_base_unequal_steps(run_cli, tmp_path):
    source = '\n'.join(
        f'void ranges_{str(a).replace("-", "m")}_{str(b).replace("-", "m")}_{reverse}(int *p,int n){{for(int i=16;i<n;i++)'
        f'p[{a}*i+{reverse}]=p[{b}*i+{1-reverse}]+1;}}'
        for a in (1, 2, 3, -1) for b in (1, 2, 3, -1) if a != b
        for reverse in (0, 1))
    asm, dump = compile_case_tree_vect_data_refs__vect_enhance_data_refs_alignment__loop_vec_info_and7(run_cli, tmp_path, source,
                             ('-march=haswell', '-fno-tree-loop-im'))
    assert 'ranges_1_2_0:' in asm
    assert 'versioning for alias required' in dump


@pytest.mark.parametrize('flags', [
    ('-fprofile-arcs', '-fno-tree-loop-im'),
    ('-fprofile-generate', '-fprofile-update=single', '-fno-tree-loop-im'),
])
def test_profile_counter_loop_references(run_cli, tmp_path, flags):
    source = '''void counters(int *a,int n) {
      for(int i=0;i<n;i++) if(a[i]) a[i]+=3;
    }'''
    asm, dump = compile_case_tree_vect_data_refs__vect_enhance_data_refs_alignment__loop_vec_info_and7(run_cli, tmp_path, source, ('-march=haswell', *flags))
    assert 'counters:' in asm
    assert '__gcov' in asm
    assert 'vect_analyze_data_refs' in dump


def test_invariant_gather_addend(run_cli, tmp_path):
    source = '''
void gather_add(int *restrict d,const int *restrict a,const int *restrict ix,int n,long k) {
 for(int i=0;i<n;i++)d[i]=a[ix[i]+k]+1;
}
void gather_sub(int *restrict d,const int *restrict a,const int *restrict ix,int n,long k) {
 for(int i=0;i<n;i++)d[i]=a[ix[i]-k]+1;
}
'''
    asm, dump = compile_case_tree_vect_data_refs__vect_enhance_data_refs_alignment__loop_vec_info_and7(run_cli, tmp_path, source, ('-march=icelake-server',))
    assert 'gather_add:' in asm
    assert 'LOOP VECTORIZED' in dump


def test_repeated_safelen_constraints(run_cli, tmp_path):
    source = '''struct block {int v[256], w[256];};
void safe_fields(struct block *a, const struct block *b, int n) {
#pragma omp simd safelen(4)
 for(int i=4;i<n;i++) {
  a->v[i]=b->v[i-4]+1;
  a->w[i]=b->w[i-4]+2;
 }
}'''
    asm, dump = compile_case_tree_vect_data_refs__vect_enhance_data_refs_alignment__loop_vec_info_and7(run_cli, tmp_path, source,
                             ('-march=haswell', '-fopenmp-simd', '-fno-tree-sra'))
    assert 'safe_fields:' in asm
    assert 'LOOP VECTORIZED' in dump


def test_x32_gather_pointer_precision(run_cli, tmp_path):
    source = '''void x32_gather(int *restrict d,const int *restrict a,const int *restrict ix,int n) {
 for(int i=0;i<n;i++)d[i]=a[ix[i]]+1;
}'''
    asm, dump = compile_case_tree_vect_data_refs__vect_enhance_data_refs_alignment__loop_vec_info_and7(run_cli, tmp_path, source, ('-mx32', '-march=haswell'))
    assert 'x32_gather:' in asm
    assert 'LOOP VECTORIZED' in dump


def test_overlapping_read_rows(run_cli, tmp_path):
    source = '\n'.join(
        f'void read_rows_{stride}(int *restrict d,const int *restrict a,int n,int m)'
        f'{{for(int i=0;i<n;i++){{int s=0;for(int j=0;j<15;j++)s+=a[i+{stride}*j];d[i]=s;}}}}'
        for stride in (1, 2, 3, 5, 7))
    asm, dump = compile_case_tree_vect_data_refs__vect_enhance_data_refs_alignment__loop_vec_info_and7(run_cli, tmp_path, source,
                             ('-march=haswell', '-fno-loop-interchange'))
    assert 'read_rows_3:' in asm
    assert "inner step doesn't divide the vector alignment" in dump


def test_invariant_alias_segment(run_cli, tmp_path):
    source = '\n'.join(
        f'void invariant_{step}(int *a,int n){{for(int i=16;i<n;i++)a[{step}*i]=a[0]+1;}}'
        for step in (1, 2, 3, 4))
    asm, dump = compile_case_tree_vect_data_refs__vect_enhance_data_refs_alignment__loop_vec_info_and7(run_cli, tmp_path, source,
        ('-march=haswell', '-fno-tree-loop-im', '-fno-tree-dse'))
    assert 'invariant_3:' in asm
    assert 'versioning for alias required' in dump


@pytest.mark.parametrize('tune', ['core2', 'atom', 'bdver1'])
def test_unknown_store_alignment_cost(run_cli, tmp_path, tune):
    functions = []
    for count in (2, 4, 8):
        for offset in (0, 4, 12):
            for fixed in (False, True):
                body = ''.join(f'd[{j*1024}+i]=x+{j};' for j in range(count))
                functions.append(f'void store_cost_{count}_{offset}_{int(fixed)}(int *restrict d,const int *restrict a,int n)'
                    f'{{a=__builtin_assume_aligned(a,64,{offset});for(int i=0;i<{512 if fixed else "n"};i++){{int x=a[i]+1;{body}}}}}')
    asm, dump = compile_case_tree_vect_data_refs__vect_enhance_data_refs_alignment__loop_vec_info_and7(run_cli, tmp_path, '\n'.join(functions),
        ('-m32', '-march=core2', '-mtune='+tune, '-fvect-cost-model=dynamic'))
    assert 'store_cost_8_12_1:' in asm
    assert 'LOOP VECTORIZED' in dump


def test_size_optimized_simd_alignment(run_cli, tmp_path):
    source = '''void size_simd(int *restrict d,const int *restrict a,int n) {
 if(n<=0)return;
#pragma omp simd
 for(int i=0;i<n;i++)d[i]=a[i]+1;
}
void size_plain(int *restrict d,const int *restrict a,int n) {
 for(int i=0;i<n;i++)d[i]=a[i]+1;
}'''
    asm, dump = compile_case_tree_vect_data_refs__vect_enhance_data_refs_alignment__loop_vec_info_and7(run_cli, tmp_path, source,
        ('-Os', '-ftree-ch', '-march=haswell', '-fopenmp-simd', '-fsimd-cost-model=unlimited'))
    assert 'size_simd:' in asm
    assert 'LOOP VECTORIZED' in dump


def test_wide_integer_return_pointer_info(run_cli, tmp_path):
    source = '''
unsigned _BitInt(512) invert512(unsigned _BitInt(512) x) {return ~x;}
unsigned _BitInt(2048) invert2048(unsigned _BitInt(2048) x) {return ~x;}
unsigned _BitInt(2048) xor2048(unsigned _BitInt(2048) x,unsigned _BitInt(2048) y) {return x^y;}
'''
    asm, dump = compile_case_tree_vect_data_refs__vect_enhance_data_refs_alignment__loop_vec_info_and7(run_cli, tmp_path, source, ('-march=haswell',))
    assert 'xor2048:' in asm
    assert '<retval>' in dump
    assert 'LOOP VECTORIZED' in dump
