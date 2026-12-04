"""Cipher-specific ASN.1 parameters and scrypt limits through PKCS#8."""
import base64
import pytest

from test_r1_x509 import ok, key_file
from test_r1_der_extensions import seq, tlv
from test_r2_asn1_templates import integer
from test_r2_verify import children, contents


@pytest.mark.parametrize("cipher,scrypt", [("rc2-cbc", False), ("rc2-cbc", True),
    ("aes-128-ecb", False), ("aes-256-ctr", False), ("aes-128-cfb", False),
    ("aes-128-ofb", False), ("des-ede3", False)])
def test_cipher_parameter_roundtrip(run_cli, tmp_path, cipher, scrypt):
    key = key_file(tmp_path)
    encrypted, recovered = tmp_path / "encrypted.der", tmp_path / "recovered.pem"
    options = ["-scrypt", "-scrypt_N", "1024", "-scrypt_r", "8", "-scrypt_p", "1"] if scrypt else ["-iter", "2"]
    result = run_cli("pkcs8", "-topk8", "-in", str(key), "-outform", "DER", "-out", str(encrypted),
        "-passout", "pass:secret", "-v2", cipher, "-provider", "default", "-provider", "legacy", *options)
    if cipher in ("aes-256-ctr", "des-ede3"):
        assert result.exit_code == 1
        assert "cipher has no object identifier" in result.stderr
        return
    assert result.exit_code == 0, result.stderr
    params = children(children(children(encrypted.read_bytes())[0])[1])
    # The PBES2 encryption scheme precedes ciphertext in EncryptedPrivateKeyInfo.
    assert len(params) == 2
    ok(run_cli, "pkcs8", "-inform", "DER", "-in", encrypted, "-passin", "pass:secret", "-out", recovered,
        "-provider", "default", "-provider", "legacy")
    assert base64.b64decode("".join(recovered.read_text().splitlines()[1:-1])) == base64.b64decode("".join(key.read_text().splitlines()[1:-1]))


@pytest.mark.parametrize("N,r,p", [(1, 8, 1), (3, 8, 1), (1024, 2**32, 1), (1024, 8, 2**32)])
def test_scrypt_generation_parameters_rejected(run_cli, tmp_path, N, r, p):
    result = run_cli("pkcs8", "-topk8", "-in", str(key_file(tmp_path)), "-passout", "pass:secret",
        "-scrypt", "-scrypt_N", str(N), "-scrypt_r", str(r), "-scrypt_p", str(p))
    assert result.exit_code == 1
    assert "invalid scrypt parameters" in result.stderr


SCRYPT_OID = bytes.fromhex("06092b06010401da47040b")
PBES2_OID = bytes.fromhex("06092a864886f70d01050d")
AES128_OID = bytes.fromhex("0609608648016503040102")


@pytest.mark.parametrize("params,message", [
    (tlv(5), "decode error"),
    (seq(tlv(4, b"salt"), integer(-1), integer(8), integer(1)), "illegal scrypt parameters"),
    (seq(tlv(4, b"salt"), integer(1024), integer(-1), integer(1)), "illegal scrypt parameters"),
    (seq(tlv(4, b"salt"), integer(1024), integer(8), integer(-1)), "illegal scrypt parameters"),
    (seq(tlv(4, b"salt"), integer(2**64), integer(8), integer(1)), "illegal scrypt parameters"),
    (seq(tlv(4, b"salt"), integer(3), integer(8), integer(1)), "illegal scrypt parameters"),
    (seq(tlv(4, b"salt"), integer(1024), integer(8), integer(1), integer(15)), "unsupported keylength"),
    (seq(tlv(4, b"salt"), integer(1024), integer(8), integer(1), integer(-1)), "unsupported keylength"),
])
def test_scrypt_der_parameter_errors(run_cli, tmp_path, params, message):
    scheme = seq(AES128_OID, tlv(4, bytes(16)))
    algorithm = seq(PBES2_OID, seq(seq(SCRYPT_OID, params), scheme))
    path = tmp_path / "encrypted.der"
    path.write_bytes(seq(algorithm, tlv(4, bytes(16))))
    result = run_cli("pkcs8", "-inform", "DER", "-in", str(path), "-passin", "pass:secret")
    assert result.exit_code == 1
    assert message in result.stderr
