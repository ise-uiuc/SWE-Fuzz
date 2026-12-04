"""Compile vector construction with types made legal by AVX512 features."""
import re
import pytest
from test_r7_mixed_buildvectors import module


@pytest.mark.parametrize('features',['+avx512f,-avx512bw,-avx512vl','+avx512f,+avx512bw,+avx512vl'])
def test_wide_vector_builds_with_avx512_legality(run_cli,tmp_path,features):
    ir,cases = module()
    source = tmp_path/'wide.ll'
    source.write_text(ir)
    result = run_cli('-mtriple=x86_64-unknown-linux-gnu','-mcpu=x86-64',
                     f'-mattr={features}','-O3','-fast-isel=false','-disable-cgp',
                     '-verify-machineinstrs',str(source),'-o','-',timeout=90)
    assert result.exit_code == 0,result.stderr
    expected = [c[0] for c in cases]
    assert re.findall(r'^(r7_build_\d+):',result.stdout,re.M) == expected
    for name in expected:
        body = result.stdout.split(name+':',1)[1].split('.Lfunc_end',1)[0]
        assert re.findall(r'^\s*(retq)\s*$',body,re.M) == ['retq'],name
    # The source builds vectors wider than AVX2, and the requested target makes
    # 512-bit vector registers available for the emitted load/shuffle/store.
    assert bool(re.search(r'%zmm\d+\b',result.stdout)) is True
