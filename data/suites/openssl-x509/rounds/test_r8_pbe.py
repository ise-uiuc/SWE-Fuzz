"""PBES2 parameters, legacy RC2 and explicit PBE failures via pkcs8."""
import base64
import pytest

from test_r1_x509 import key_file, ok
from test_r1_der_extensions import tlv
from test_r2_verify import children, contents


@pytest.mark.parametrize("scrypt,cipher", [(False, "rc2-cbc"), (True, "rc2-cbc"),
                                          (False, "aes-128-ecb"), (True, "aes-128-ecb")])
def test_pbes2_rc2_keylength_and_ivless_cipher(run_cli, tmp_path, scrypt, cipher):
    key = key_file(tmp_path)
    encrypted = tmp_path / "encrypted.der"
    options = ["-scrypt", "-scrypt_N", "1024", "-scrypt_r", "8", "-scrypt_p", "1"] if scrypt else ["-iter", "2"]
    providers = ["-provider", "default", "-provider", "legacy"]
    ok(run_cli, "pkcs8", "-topk8", "-in", key, "-outform", "DER", "-out", encrypted,
       "-passout", "pass:secret", "-v2", cipher, *options, *providers)
    kdf, encryption = children(children(children(encrypted.read_bytes())[0])[1])
    params = children(children(kdf)[1])
    if cipher == "rc2-cbc":
        assert params[4 if scrypt else 2] == tlv(2, b"\x10")
    else:
        assert children(encryption)[1] == tlv(4)
    if scrypt:
        assert [int.from_bytes(contents(p), "big") for p in params[1:4]] == [1024, 8, 1]
    else:
        assert params[1] == tlv(2, b"\x02")
    restored = tmp_path / "restored.pem"
    ok(run_cli, "pkcs8", "-in", encrypted, "-inform", "DER", "-passin", "pass:secret",
       "-out", restored, *providers)
    assert base64.b64decode("".join(restored.read_text().splitlines()[1:-1])) == base64.b64decode(
        "".join(key.read_text().splitlines()[1:-1]))


@pytest.mark.parametrize("options,message", [
    (["-scrypt", "-scrypt_N", "3"], "invalid scrypt parameters"),
    (["-scrypt", "-scrypt_N", "1"], "invalid scrypt parameters"),
    (["-v2", "chacha20"], "cipher has no object identifier"),
    (["-scrypt", "-v2", "chacha20"], "cipher has no object identifier"),
])
def test_pkcs8_pbe_parameter_errors(run_cli, tmp_path, options, message):
    result = run_cli("pkcs8", "-topk8", "-in", str(key_file(tmp_path)),
                     "-out", str(tmp_path / "bad.pem"), "-passout", "pass:secret", *options)
    assert result.exit_code == 1
    assert message in result.stderr.lower()
