"""A TLS client's reporting callback permits checks after a CRL error."""
import pytest

from test_r1_crl import make_crl
from test_r1_verify import CA_EXT, LEAF_EXT, NOW
from test_r1_x509 import cert, ok
from test_r4_tls_verify import tls_server


@pytest.mark.parametrize("mode,code,message", [
    ("no_crlsign", 35, "key usage does not include CRL signing"),
    ("only_ca", 44, "different CRL scope"),
    ("only_aa", 44, "different CRL scope"),
    ("invalid_idp", 3, "unable to get certificate CRL"),
    ("bad_signature", 8, "CRL signature failure"),
    ("future", 11, "CRL is not yet valid"),
    ("expired", 12, "CRL has expired"),
    ("revoked", 23, "certificate revoked"),
    ("critical", 36, "unhandled critical CRL extension"),
])
def test_tls_reports_crl_errors_and_completes(run_cli, tmp_path, mode, code, message):
    extensions = CA_EXT.replace(",cRLSign", "") if mode == "no_crlsign" else CA_EXT
    root = cert(run_cli, tmp_path, "root", extensions)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=3, serial=3)
    extra = {
        "only_ca": "issuingDistributionPoint=critical,onlyCA:TRUE\n",
        "only_aa": "issuingDistributionPoint=critical,onlyAA:TRUE\n",
        # RFC 5280 forbids setting both onlyContainsUserCerts and onlyContainsCACerts.
        "invalid_idp": "issuingDistributionPoint=critical,onlyuser:TRUE,onlyCA:TRUE\n",
        "critical": "1.2.3.4=critical,DER:0500\n",
    }.get(mode, "")
    crl = make_crl(run_cli, tmp_path, root, extra=extra, revoked=mode == "revoked",
                   last="20310101000000Z" if mode == "future" else "20250101000000Z",
                   next="20290101000000Z" if mode == "expired" else "20400101000000Z")
    if mode == "bad_signature":
        bad = tmp_path / "bad-crl.pem"
        ok(run_cli, "crl", "-in", crl, "-badsig", "-out", bad)
        crl = bad
    with tls_server(run_cli, tmp_path, leaf, root) as address:
        result = run_cli("s_client", "-connect", address, "-tls1_2", "-CAfile", str(root[0]),
                         "-no-CApath", "-no-CAstore", "-attime", NOW, "-verify", "5",
                         "-CRL", str(crl), "-crl_check", "-ign_eof",
                         stdin="GET / HTTP/1.0\r\n\r\n", timeout=10)
    assert result.exit_code == 0, result.stdout + result.stderr
    assert f"verify error:num={code}:{message}" in result.stderr
    if mode in ("only_ca", "only_aa"):
        # A scope mismatch leaves revocation reasons uncovered. The verifier
        # reports the lack of another applicable CRL after accepting that error.
        assert "verify error:num=3:unable to get certificate CRL" in result.stderr
        assert "Verify return code: 3 (unable to get certificate CRL)" in result.stdout
    else:
        assert f"Verify return code: {code} ({message})" in result.stdout
    assert "HTTP/1.0 200 ok" in result.stdout
