"""RSA-PSS AlgorithmIdentifier parameters must be usable for verification."""
import pytest

from test_r1_containers import RSA_KEY
from test_r1_der_extensions import seq, exp, tlv, OID
from test_r1_x509 import ok
from test_r2_asn1_templates import integer
from test_r3_printing import csr


PSS = bytes.fromhex("06092a864886f70d01010a")


@pytest.mark.parametrize("params", [
    b"", tlv(5), tlv(4), seq(exp(0, seq(OID))),
    seq(exp(2, integer(-1))), seq(exp(3, integer(2))),
])
def test_csr_rsa_pss_invalid_parameters(run_cli, tmp_path, params):
    key = tmp_path / "rsa.pem"
    key.write_text(RSA_KEY)
    public = tmp_path / "rsa.der"
    ok(run_cli, "pkey", "-in", key, "-pubout", "-outform", "DER", "-out", public)
    path = csr(run_cli, tmp_path, public=public.read_bytes(), alg=seq(PSS, params))
    result = run_cli("req", "-in", str(path), "-inform", "DER", "-verify", "-noout")
    assert result.exit_code == 1
    assert "invalid pss parameters" in result.stderr.lower()
    assert "item_verify:internal error" in result.stderr
