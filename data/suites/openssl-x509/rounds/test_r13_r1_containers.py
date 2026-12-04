"""User-facing key, PKCS, Netscape and S/MIME container workflows."""

import base64

import pytest

from test_r1_x509 import key_file, ok

RSA_KEY = """-----BEGIN PRIVATE KEY-----
MIICdwIBADANBgkqhkiG9w0BAQEFAASCAmEwggJdAgEAAoGBAOfiZzHBmmrhJ4bg
pGLZ/oa0+U+D+UIoARR3WtF+r6VNZQxCfRwduRe0U/K2m9jDCVkhW+AXSUpKkkY/
+9KmMxcL99RW22ffq7QtLw3lHZKXdqB3kRu2x79woiGBkgRzpe1T6tXg54iW9j0T
23ALYxMvqTR5dVjsMoMCvnZ3WS3nAgMBAAECgYAjcFaVJCGVdBO2aV62PNrJe58e
p+zQT4zas+MNYW82tD1dQkwcn+5J0SWDUqU+24/yL0b7WJO65uq0EdNKvlvQP1pA
Jl1OoK9gETHPzIArGFkx1+pMYhSwnTCP5zRBWiqCJ4Qu9R/YTE+XoACSxJRKOhdY
YDaDg6V7GofgEVmAAQJBAP4HV5XO1YY8OoviPnPtBQJmEtrnG8MogHYvdXbc2Bi1
FqlMT7yK3r5cZq44xzFCx5z969tXN1lFLPv1kil02+cCQQDprxGYODOGeHPj6QCP
CyUVXSyp2VPgyHsLl/XczKxlRSzm+zBvOslu5Co9whPdN6K4QHxcTkqeJc1wN3H4
/t4BAkEA2Ml5RH6sGI+jwycD9ziqEr77jla2iZkx8CpWS2bzADriqP5X+eZlav0+
H6aSz4ZXBbJpKtnGgWeYmTmcT8bLtwJBAKWWJ0qMsH4dxkj+JyY1SH69+lMUq6oB
hacuc8qUwag0/19hKO34YxoP1ZrTdk3wCX60OysRUzCDKvLUZw+AUgECQChquHqY
9bZFjD9at8SFqVWMxBBJlZxv9XWVHOP0Qbwu2uVfSHhHTfeqBVPwTfNH/NaYHlDE
bVlaWo3bPe84xu4=
-----END PRIVATE KEY-----
"""

def rsa_material(run_cli, directory):
    key = directory / "rsa.pem"
    key.write_text(RSA_KEY)
    conf = directory / "rsa.cnf"
    conf.write_text("[req]\ndistinguished_name=dn\n[dn]\n")
    certificate = directory / "rsa-cert.pem"
    ok(run_cli, "req", "-new", "-x509", "-key", key, "-config", conf, "-subj", "/CN=RSA",
       "-set_serial", "1", "-not_before", "20200101000000Z", "-not_after", "20490101000000Z",
       "-out", certificate)
    return key, certificate

@pytest.mark.parametrize("options", [
    ["-v2", "aes-128-cbc"], ["-v2", "aes-256-cbc", "-v2prf", "hmacWithSHA256"],
    ["-v2", "aes-256-cbc", "-v2prf", "hmacWithSHA1"],
    ["-v2", "des3"], ["-v1", "PBE-SHA1-3DES"],
    ["-v1", "PBE-MD5-DES", "-provider", "default", "-provider", "legacy"],
    ["-scrypt", "-scrypt_N", "1024", "-scrypt_r", "8", "-scrypt_p", "1"],
])
def test_pkcs8_password_encryption__r13(run_cli, tmp_path, options):
    key = key_file(tmp_path)
    encrypted = tmp_path / "encrypted.pem"
    ok(run_cli, "pkcs8", "-topk8", "-in", key, "-out", encrypted, "-passout", "pass:secret",
       "-iter", "10", *options)
    assert encrypted.read_text().startswith("-----BEGIN ENCRYPTED PRIVATE KEY-----")
    restored = tmp_path / "restored.pem"
    providers = ["-provider", "default", "-provider", "legacy"] if "legacy" in options else []
    ok(run_cli, "pkcs8", "-in", encrypted, "-out", restored, "-passin", "pass:secret", *providers)
    expected = tmp_path / "original.der"
    actual = tmp_path / "restored.der"
    ok(run_cli, "pkey", "-in", key, "-outform", "DER", "-out", expected)
    ok(run_cli, "pkey", "-in", restored, "-outform", "DER", "-out", actual)
    assert actual.read_bytes() == expected.read_bytes()
    wrong = run_cli("pkcs8", "-in", str(encrypted), "-passin", "pass:wrong", *providers)
    assert wrong.exit_code == 1
    # A wrong password can coincidentally yield valid block padding. In that
    # case the plaintext is rejected by the ASN.1 decoder instead.
    assert wrong.stderr.startswith("Error decrypting key\n")
    assert "bad decrypt" in wrong.stderr.lower() or "decode error" in wrong.stderr.lower()
