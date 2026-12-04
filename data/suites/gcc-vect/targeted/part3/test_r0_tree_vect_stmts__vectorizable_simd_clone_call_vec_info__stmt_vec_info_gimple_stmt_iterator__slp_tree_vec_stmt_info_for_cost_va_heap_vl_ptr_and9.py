"""Regression inputs for vector statement decisions, compiled through cc1."""

import re
import pytest

from test_r2_clones import clone_source
from test_r1_simd import CLONES
from test_r9_private_clones import private_source
from test_r5_conversions import conversion_source
from test_r5_scan import scan_source
from test_r7_custom_scans import custom_scan_source


def compile_source(run_cli, tmp_path, source, flags=(), reports=True):
    src = tmp_path / 'case.c'
    asm = tmp_path / 'case.s'
    vect = tmp_path / 'vect.txt'
    slp = tmp_path / 'slp.txt'
    src.write_text(source)
    args = ['-quiet', '-std=gnu11', '-O3', '-ftree-vectorize',
            '-fvect-cost-model=unlimited', '-fno-tree-loop-distribute-patterns']
    if reports:
        args += ['-fdump-tree-vect-details=' + str(vect),
                 '-fdump-tree-slp-details=' + str(slp)]
    result = run_cli(*args, *flags, str(src), '-o', str(asm),
                     cwd=tmp_path, env={'LC_ALL': 'C'}, timeout=180)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == ''
    return asm.read_text(), (vect.read_text() if vect.exists() else '') + (slp.read_text() if slp.exists() else '')


@pytest.mark.parametrize('flags', [
    ('-march=x86-64',),
    ('-march=haswell',),
    ('-march=icelake-server', '-mprefer-vector-width=512', '--param=vect-partial-vector-usage=0'),
])
def test_simd_clone_masks_and_abi(run_cli, tmp_path, flags):
    assembly, dump = compile_source(run_cli, tmp_path,
        clone_source() + CLONES + private_source(), ('-fopenmp-simd', *flags))
    assert re.search(r'call\s+_ZGV\w+_clone_df_8_notinbranch', assembly)
    assert re.search(r'call\s+_ZGV\w+_clone_fd_8_inbranch', assembly)
    assert 'LOOP VECTORIZED' in dump


@pytest.mark.parametrize('target', ['x86-64', 'haswell', 'icelake-server'])
def test_narrow_and_widen_conversions(run_cli, tmp_path, target):
    assembly, dump = compile_source(run_cli, tmp_path, conversion_source(),
                                   ('-march=' + target,))
    assert 'cvt_ul_f16_range:' in assembly
    assert 'conversion not supported by target.' in dump
    assert 'LOOP VECTORIZED' in dump


@pytest.mark.parametrize('flags', [
    ('-march=x86-64',),
    ('-march=haswell',),
    ('-march=icelake-server', '-mprefer-vector-width=512'),
    ('-m32', '-march=pentium3', '-msse', '-mno-sse2'),
])
def test_scan_permutations_and_shifts(run_cli, tmp_path, flags):
    assembly, dump = compile_source(run_cli, tmp_path,
        scan_source() + custom_scan_source(), ('-fopenmp-simd', '-ffast-math', *flags))
    assert 'scan_many:' in assembly
    assert 'custom_sub_exclusive:' in assembly
    assert 'transform scan store.' in dump


def grouped_source():
    functions = []
    for typ, tag in [('unsigned char','b'), ('short','h'), ('int','i'), ('long long','l'), ('float','f'), ('double','d')]:
        for stride in (2, 3, 4, 5, 6, 8, 12, 16):
            for width in (1, 2, 3, 4):
                if width >= stride:
                    continue
                for reverse in (False, True):
                    index = f'{stride}*i' if not reverse else f'{stride}*(n-i-1)'
                    body = ''.join(f'd[{width}*i+{j}]=a[{index}+{j}]+{j+1};' for j in range(width))
                    functions.append(f'void group_{tag}_{stride}_{width}_{int(reverse)}({typ} *restrict d,const {typ} *restrict a,int n){{for(int i=0;i<n;i++){{{body}}}}}')
    return '\n'.join(functions)


@pytest.mark.parametrize('flags', [
    ('-march=x86-64',),
    ('-march=haswell', '-mno-gather'),
    ('-march=icelake-server', '-mno-gather', '-mprefer-vector-width=512'),
])
def test_grouped_partial_load_composition(run_cli, tmp_path, flags):
    assembly, dump = compile_source(run_cli, tmp_path, grouped_source(), flags)
    assert 'group_i_8_3_1:' in assembly
    assert 'Detected interleaving load' in dump
    assert 'LOOP VECTORIZED' in dump


TRAPPING_BB = r'''
void roots(double *restrict d,const double *restrict a) {
 d[0]=__builtin_sqrt(a[0]); d[1]=__builtin_sqrt(a[1]);
 d[2]=__builtin_sqrt(a[2]); d[3]=__builtin_sqrt(a[3]);
}
void float_roots(float *restrict d,const float *restrict a) {
 d[0]=__builtin_sqrtf(a[0]); d[1]=__builtin_sqrtf(a[1]);
 d[2]=__builtin_sqrtf(a[2]); d[3]=__builtin_sqrtf(a[3]);
}
void emulated_result(unsigned char *restrict d,const unsigned long long *restrict a,int n) {
 for(int i=0;i<n;i++)d[i]=__builtin_popcountll(a[i]);
}
'''


@pytest.mark.parametrize('flags', [
    ('-march=haswell',),
    ('-march=icelake-server',),
    ('-m32', '-march=pentium3', '-msse', '-mno-sse2'),
])
def test_trapping_builtin_in_basic_block(run_cli, tmp_path, flags):
    assembly, dump = compile_source(run_cli, tmp_path, TRAPPING_BB,
        ('-fno-math-errno', '-ftrapping-math', *flags))
    assert 'roots:' in assembly
    assert 'float_roots:' in assembly
    assert 'sqrt' in assembly


def test_incompatible_clone_mask_diagnostic(run_cli, tmp_path):
    src = tmp_path / 'mismatch.c'
    src.write_text(r'''
#pragma omp declare simd simdlen(4) inbranch
extern double mixed(float, float) __attribute__((const));
void use_mixed(double *restrict d,const float *restrict a,const float *restrict b,int n) {
#pragma omp simd
 for(int i=0;i<n;i++)if(a[i]>0)d[i]=mixed(a[i],b[i]);
}
''')
    result = run_cli('-quiet', '-O3', '-fopenmp-simd', '-fvect-cost-model=unlimited',
        '-march=icelake-server', '-mprefer-vector-width=512',
        '--param=vect-partial-vector-usage=2', str(src), '-o', str(tmp_path/'bad.s'),
        cwd=tmp_path, timeout=30)
    assert result.exit_code == 4, result.stderr
    assert 'internal compiler error: in prepare_vec_mask, at tree-vect-stmts.cc:1600' in result.stderr


def extra_clone_source():
    functions = []
    for typ, tag in [('float','f'),('double','d'),('int','i'),('int *','p')]:
        for width in (4, 8, 16):
            for branch in ('', 'inbranch'):
                key = f'{tag}_{width}_{bool(branch)}'
                functions.append(f'#pragma omp declare simd simdlen({width}) {branch}\nextern {typ} extra_{key}({typ}) __attribute__((const));')
                for masked in (False, True):
                    cond = 'if(a[i])' if masked else ''
                    functions.append(f'void invoke_{key}_{int(masked)}({typ} *restrict d,{typ} const *restrict a,int n){{\n#pragma omp simd\nfor(int i=0;i<n;i++){cond}d[i]=extra_{key}(a[i]);}}')
    functions.append(r'''
#pragma omp declare simd
extern int reads_memory(int) __attribute__((pure));
void ordinary_pure(int *restrict d,const int *restrict a,int n) {
 for(int i=0;i<n;i++)d[i]=reads_memory(a[i]);
}
void bb_pure(int *restrict d,const int *restrict a) {
 d[0]=reads_memory(a[0]);d[1]=reads_memory(a[1]);
 d[2]=reads_memory(a[2]);d[3]=reads_memory(a[3]);
}
''')
    return '\n'.join(functions)


@pytest.mark.parametrize('flags', [
    ('-march=haswell',),
    ('-march=icelake-server', '-mprefer-vector-width=512', '--param=vect-partial-vector-usage=0'),
    ('-march=icelake-server', '-mprefer-vector-width=512', '--param=vect-partial-vector-usage=2'),
])
def test_conditional_clones_and_pointer_returns(run_cli, tmp_path, flags):
    assembly, dump = compile_source(run_cli, tmp_path, extra_clone_source(),
                                   ('-fopenmp-simd', *flags))
    assert re.search(r'call\s+_ZGV\w+_extra_f_', assembly)
    assert 'invoke_p_4_True_0:' in assembly
    assert 'LOOP VECTORIZED' in dump


from test_r9_integer_rounding import rounding_source


def test_legacy_conversion_and_builtin_modes(run_cli, tmp_path):
    assembly, dump = compile_source(run_cli, tmp_path,
        '\n'.join(line for line in conversion_source().splitlines() if '_Float16' not in line) + rounding_source() + grouped_source(),
        ('-m32', '-march=pentium3', '-msse', '-mno-sse2', '-mfpmath=sse',
         '-fno-math-errno', '-fno-trapping-math'))
    assert 'irint_f_4_1:' in assembly
    assert 'LOOP VECTORIZED' in dump


ARITHMETIC = r'''
void bb_multiply(int *restrict d,const short *restrict a,const short *restrict b) {
 d[0]=(int)a[0]*b[0];d[1]=(int)a[1]*b[1];
 d[2]=(int)a[2]*b[2];d[3]=(int)a[3]*b[3];
 d[4]=(int)a[4]*b[4];d[5]=(int)a[5]*b[5];
 d[6]=(int)a[6]*b[6];d[7]=(int)a[7]*b[7];
}
int subtract(const int *a,int n) {int s=37;for(int i=0;i<n;i++)s-=a[i];return s;}
int product(const int *a,int n) {int s=37;for(int i=0;i<n;i++)s*=a[i];return s;}
int sum(const int *a,int n) {int s=37;for(int i=0;i<n;i++)s+=a[i];return s;}
'''


@pytest.mark.parametrize('target', ['x86-64','haswell'])
def test_widening_slp_and_signed_reductions(run_cli, tmp_path, target):
    assembly, dump = compile_source(run_cli, tmp_path, ARITHMETIC,
                                   ('-march='+target, '-fno-tree-reassoc'))
    assert 'bb_multiply:' in assembly
    assert 'subtract:' in assembly
    assert 'LOOP VECTORIZED' in dump
