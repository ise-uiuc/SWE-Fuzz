"""Malformed ASN.1 encryption parameters rejected by pkcs8."""
import pytest

from test_r1_der_extensions import seq, tlv
from test_r2_asn1_templates import integer
from test_r3_key_parameters import PBES2_OID, AES128_OID


PBKDF2 = bytes.fromhex("06092a864886f70d01050c")
RC2 = bytes.fromhex("06082a864886f70d0302")


@pytest.mark.parametrize("cipher,parameters", [
    (AES128_OID, tlv(5)),
    (AES128_OID, integer(0)),
    (AES128_OID, tlv(4)),
    (AES128_OID, tlv(4, bytes(15))),
    (AES128_OID, tlv(4, bytes(17))),
    (RC2, tlv(5)),
    (RC2, seq(integer(58), tlv(4))),
    (RC2, seq(integer(58), tlv(4, bytes(7)))),
    (RC2, seq(integer(2**32), tlv(4, bytes(8)))),
    (RC2, seq(integer(58), tlv(4, bytes(8)), tlv(5))),
])
def test_pkcs8_bad_cipher_parameters(run_cli, tmp_path, cipher, parameters):
    kdf = seq(PBKDF2, seq(tlv(4, b"fixedsalt"), integer(1)))
    path = tmp_path / "encrypted.der"
    path.write_bytes(seq(seq(PBES2_OID, seq(kdf, seq(cipher, parameters))), tlv(4, bytes(16))))
    result = run_cli("pkcs8", "-inform", "DER", "-in", str(path), "-passin", "pass:secret",
                     "-provider", "default", "-provider", "legacy")
    assert result.exit_code == 1
    assert "Error decrypting key\n" in result.stderr
    assert "cipher parameter error" in result.stderr
