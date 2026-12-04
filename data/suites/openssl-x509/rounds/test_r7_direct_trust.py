"""Direct leaf trust, self-signed lookalikes, and extreme verification depth."""
import pytest

from test_r1_x509 import cert, ok
from test_r1_verify import CA_EXT, LEAF_EXT, NOW, chain, verify


@pytest.mark.parametrize("partial", [False, True])
@pytest.mark.parametrize("reject", [False, True])
def test_exact_leaf_trust_match(run_cli, tmp_path, partial, reject):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2)
    trusted = tmp_path / "trusted.pem"
    options = ["-addreject", "serverAuth"] if reject else []
    ok(run_cli, "x509", "-in", leaf[0], "-trustout", "-out", trusted, *options)
    result = run_cli("verify", "-trusted", str(trusted), "-no-CAfile", "-no-CApath", "-no-CAstore",
                     "-attime", NOW, "-purpose", "sslserver", *(["-partial_chain"] if partial else []), str(leaf[0]))
    assert result.exit_code == (0 if partial and not reject else 2), result.stderr
    if partial and not reject:
        assert result.stdout == str(leaf[0]) + ": OK\n"
    else:
        expected = "certificate rejected" if partial and reject else "unable to get local issuer certificate"
        assert expected in result.stderr


@pytest.mark.parametrize("partial", [False, True])
def test_self_signed_same_name_and_key_requires_exact_certificate(run_cli, tmp_path, partial):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    mimic = cert(run_cli, tmp_path, "mimic", CA_EXT, subject="/CN=root", serial=42)
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore", "-attime", NOW,
                     *(["-partial_chain"] if partial else []), str(mimic[0]))
    assert result.exit_code == 2
    assert "error 18 at 0 depth lookup: self-signed certificate" in result.stderr


def test_verification_depth_maximum_integer_is_clamped(run_cli, tmp_path):
    root, middle, leaf = chain(run_cli, tmp_path)
    result = verify(run_cli, root, middle, leaf, "-verify_depth", "2147483647")
    assert result.exit_code == 0, result.stderr
    assert result.stdout == str(leaf[0]) + ": OK\n"
