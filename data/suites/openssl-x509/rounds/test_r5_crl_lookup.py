"""Equal CRL serial numbers must be distinguished by entry issuer."""
import base64

import pytest

from test_r1_x509 import cert
from test_r1_verify import CA_EXT, LEAF_EXT, NOW
from test_r1_der_extensions import seq, exp, tlv, aset, utf, CN
from test_r2_verify import children, pem_der
from test_r5_crl_decode import signed_crl, revoked, extension, CERT_ISSUER, IDP


@pytest.mark.parametrize("matching,later_serial", [(False, False), (False, True), (True, False), (True, True)])
def test_indirect_crl_equal_serials_with_distinct_issuers(run_cli, tmp_path, matching, later_serial):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, serial=3, seed=3)
    root_name = children(children(pem_der(root[0]))[0])[5]
    other = seq(aset(seq(CN, utf("Other"))))
    last = root_name if matching else seq(aset(seq(CN, utf("Another"))))
    def issuer(name):
        return extension(CERT_ISSUER, seq(exp(4, name)), critical=True)
    entries = [revoked(3, issuer(other)), revoked(3, issuer(last))]
    if later_serial:
        entries.append(revoked(4))
    path = signed_crl(run_cli, tmp_path, root, entries,
                      [extension(IDP, seq(tlv(0x84, b"\xff")), critical=True)])
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore", "-attime", NOW,
                     "-CRLfile", str(path), "-crl_check", "-extended_crl", str(leaf[0]))
    assert result.exit_code == (2 if matching else 0), result.stderr
    if matching:
        assert "error 23 at 0 depth lookup: certificate revoked" in result.stderr
    else:
        assert result.stdout == str(leaf[0]) + ": OK\n"


def test_crl_signature_algorithms_must_match(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    path = signed_crl(run_cli, tmp_path, root)
    fields = children(base64.b64decode("".join(path.read_text().splitlines()[1:-1])))
    fields[1] = seq(bytes.fromhex("06032b6571"))  # Ed448 outside; Ed25519 inside.
    path.write_text("-----BEGIN X509 CRL-----\n" + base64.b64encode(seq(*fields)).decode()
                    + "\n-----END X509 CRL-----\n")
    result = run_cli("crl", "-in", str(path), "-noout", "-verify", "-CAfile", str(root[0]),
                     "-no-CApath", "-no-CAstore")
    assert result.exit_code == 1, result.stderr
    assert "def_crl_verify:crl signature algorithm mismatch" in result.stderr
