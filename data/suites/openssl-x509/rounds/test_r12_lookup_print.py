"""CAfile CRL loading and multiline certificate text."""
import pytest

from test_r1_x509 import cert, ok
from test_r1_verify import CA_EXT, LEAF_EXT, NOW
from test_r1_crl import make_crl


@pytest.mark.parametrize("revoked", [False, True])
def test_cafile_bundle_supplies_crl(run_cli, tmp_path, revoked):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=3)
    crl = make_crl(run_cli, tmp_path, root, revoked=revoked)
    bundle = tmp_path / "trust.pem"
    bundle.write_bytes(root[0].read_bytes() + crl.read_bytes())
    result = run_cli("verify", "-CAfile", str(bundle), "-no-CApath", "-no-CAstore",
                     "-attime", NOW, "-crl_check", str(leaf[0]))
    assert result.exit_code == (2 if revoked else 0), result.stderr
    if revoked:
        assert "error 23 at 0 depth lookup: certificate revoked\n" in result.stderr
    else:
        assert result.stdout == str(leaf[0]) + ": OK\n"


def test_certificate_multiline_distinguished_names(run_cli, tmp_path):
    certificate, _ = cert(run_cli, tmp_path, "name", subject="/C=GB/O=Example/CN=Alice")
    result = ok(run_cli, "x509", "-in", certificate, "-text", "-noout", "-nameopt", "multiline")
    name = "\n            countryName               = GB\n            organizationName          = Example\n            commonName                = Alice\n"
    assert "        Issuer:" + name in result.stdout
    assert "        Subject:" + name in result.stdout


def test_expired_cached_issuer_with_crl_in_same_bucket(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT, after="20290101000000Z")
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2)
    crl = make_crl(run_cli, tmp_path, root)
    bundle = tmp_path / "trust.pem"
    bundle.write_bytes(root[0].read_bytes() + crl.read_bytes())
    result = run_cli("verify", "-CAfile", str(bundle), "-no-CApath", "-no-CAstore",
                     "-attime", NOW, str(leaf[0]))
    assert result.exit_code == 2
    assert "error 10 at 1 depth lookup: certificate has expired\n" in result.stderr

