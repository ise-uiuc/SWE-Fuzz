"""Signature algorithms with unavailable digests and absent ASN.1 OIDs."""
import pytest

from test_r1_containers import RSA_KEY
from test_r1_der_extensions import seq, tlv
from test_r1_x509 import ok
from test_r3_printing import csr


@pytest.mark.parametrize("oid", ["06092a864886f70d010102", "06092a864886f70d010103"])
def test_request_known_signature_digest_unavailable(run_cli, tmp_path, oid):
    key = tmp_path / "rsa.pem"
    key.write_text(RSA_KEY)
    public = tmp_path / "public.der"
    ok(run_cli, "pkey", "-in", key, "-pubout", "-outform", "DER", "-out", public)
    path = csr(run_cli, tmp_path, public=public.read_bytes(), alg=seq(bytes.fromhex(oid), tlv(5)))
    result = run_cli("req", "-inform", "DER", "-in", str(path), "-verify", "-noout")
    assert result.exit_code == 1
    assert "unknown message digest algorithm" in result.stderr


def test_request_tls_combined_digest_has_no_signature_oid(run_cli, tmp_path):
    key = tmp_path / "rsa.pem"
    key.write_text(RSA_KEY)
    config = tmp_path / "req.cnf"
    config.write_text("[req]\ndistinguished_name=dn\n[dn]\n")
    result = run_cli("req", "-new", "-key", str(key), "-subj", "/CN=combined digest", "-config", str(config), "-md5-sha1")
    assert result.exit_code == 1
    assert "rsa_generate_signature_aid:unsupported" in result.stderr
    assert "Algorithm ID generation - md NID: 114" in result.stderr
