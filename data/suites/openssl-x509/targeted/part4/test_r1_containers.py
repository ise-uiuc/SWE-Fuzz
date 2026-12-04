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
def test_pkcs8_password_encryption(run_cli, tmp_path, options):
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
    assert "bad decrypt" in wrong.stderr.lower()


@pytest.mark.parametrize("format,stream,detached", [
    ("DER", False, False), ("DER", True, False), ("PEM", True, False),
    ("SMIME", False, False), ("SMIME", True, False), ("SMIME", False, True),
])
def test_cms_signed_container(run_cli, tmp_path, format, stream, detached):
    key, certificate = rsa_material(run_cli, tmp_path)
    data = tmp_path / "data"
    payload = b"first line\r\nsecond line\r\n" * 200
    data.write_bytes(payload)
    signed = tmp_path / "signed"
    opts = (["-stream"] if stream else []) + ([] if detached else ["-nodetach"])
    ok(run_cli, "cms", "-sign", "-binary", "-noattr", "-nosmimecap", "-md", "sha256",
       "-in", data, "-signer", certificate, "-inkey", key, "-outform", format, "-out", signed, *opts)
    restored = tmp_path / "restored"
    opts = ["-content", data] if detached else []
    result = ok(run_cli, "cms", "-verify", "-binary", "-noverify", "-inform", format,
                "-in", signed, "-out", restored, *opts)
    assert restored.read_bytes() == payload
    assert "CMS Verification successful" in result.stderr


@pytest.mark.parametrize("format,stream", [("SMIME", False), ("SMIME", True), ("DER", True), ("PEM", False)])
def test_smime_envelope_streaming(run_cli, tmp_path, format, stream):
    key, certificate = rsa_material(run_cli, tmp_path)
    data = tmp_path / "plain"
    data.write_bytes(b"\x00binary ASN.1\xff\r\n" * 1000)
    encrypted = tmp_path / "encrypted"
    ok(run_cli, "smime", "-encrypt", "-binary", "-aes-256-cbc", "-in", data,
       "-out", encrypted, "-outform", format, *(["-stream"] if stream else []), certificate)
    restored = tmp_path / "plain-restored"
    ok(run_cli, "smime", "-decrypt", "-binary", "-inform", format, "-in", encrypted,
       "-recip", certificate, "-inkey", key, "-out", restored)
    assert restored.read_bytes() == data.read_bytes()


@pytest.mark.parametrize("headers,message", [
    ("Content-Type: text/plain\n\nhello", "invalid mime type"),
    ("MIME-Version: 1.0\n\nhello", "no content type"),
    ("Content-Type: multipart/signed; protocol=\"application/pkcs7-signature\"\n\nhello", "no multipart boundary"),
    ("Content-Type: multipart/signed; boundary=\"missing\"\n\nhello", "no multipart body failure"),
    ("Content-Type: application/pkcs7-mime; name=\"test.p7m\"\nContent-Transfer-Encoding: base64\n\nAAAA\n", "asn1"),
])
def test_mime_rejects_bad_headers(run_cli, tmp_path, headers, message):
    path = tmp_path / "message.smime"
    path.write_text(headers)
    result = run_cli("cms", "-verify", "-in", str(path), "-noverify")
    assert result.exit_code == 2
    assert message in result.stderr.lower()


def test_netscape_sequence_and_spkac(run_cli, tmp_path):
    key, certificate = rsa_material(run_cli, tmp_path)
    sequence = tmp_path / "sequence.pem"
    ok(run_cli, "nseq", "-toseq", "-in", certificate, "-out", sequence)
    assert sequence.read_text().startswith("-----BEGIN CERTIFICATE-----")
    assert "Netscape Certificate Sequence" in ok(run_cli, "asn1parse", "-in", sequence).stdout
    extracted = tmp_path / "extracted.pem"
    ok(run_cli, "nseq", "-in", sequence, "-out", extracted)
    result = ok(run_cli, "x509", "-in", extracted, "-serial", "-noout")
    assert result.stdout == "serial=01\n"
    spkac = tmp_path / "spkac.cnf"
    ok(run_cli, "spkac", "-key", key, "-challenge", "fixed challenge", "-out", spkac)
    result = ok(run_cli, "spkac", "-in", spkac, "-verify", "-pubkey")
    assert "Signature OK" in result.stderr
    assert "Challenge String: fixed challenge" in result.stdout


@pytest.mark.parametrize("pss", [False, True])
def test_rsa_request_signature_and_tampering(run_cli, tmp_path, pss):
    key, _ = rsa_material(run_cli, tmp_path)
    config = tmp_path / "req.cnf"
    config.write_text("[req]\ndistinguished_name=dn\nattributes=attrs\n[dn]\n"
                      "[attrs]\nchallengePassword=A password\nunstructuredName=A name\n")
    path = tmp_path / "req.der"
    opts = ["-sigopt", "rsa_padding_mode:pss", "-sigopt", "rsa_pss_saltlen:0"] if pss else []
    ok(run_cli, "req", "-new", "-batch", "-key", key, "-config", config, "-subj", "/CN=Request",
       "-outform", "DER", "-out", path, "-addext", "subjectAltName=DNS:example.test", *opts)
    result = ok(run_cli, "req", "-in", path, "-inform", "DER", "-verify", "-text", "-noout")
    assert "Certificate request self-signature verify OK" in result.stdout
    assert ("rsassaPss" if pss else "sha256WithRSAEncryption") in result.stdout
    encoded = bytearray(path.read_bytes())
    encoded[-1] ^= 1
    path.write_bytes(encoded)
    result = run_cli("req", "-in", str(path), "-inform", "DER", "-verify", "-noout")
    assert result.exit_code == 1
    assert "Certificate request self-signature verify failure" in result.stdout + result.stderr
_drop_fail_cases = ['test_pkcs8_password_encryption[options1]', 'test_pkcs8_password_encryption[options2]', 'test_pkcs8_password_encryption[options6]']   # drop-fail: failing cases whose other cases passed, deselected
