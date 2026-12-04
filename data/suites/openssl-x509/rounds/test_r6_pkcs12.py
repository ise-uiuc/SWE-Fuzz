"""PKCS#12 key/certificate attributes and PBE parameter round trips."""
import base64

import pytest

from test_r1_x509 import cert, ok
from test_r1_verify import CA_EXT, LEAF_EXT


@pytest.mark.parametrize("options,info", [
    ([], "PBES2, PBKDF2, AES-256-CBC, Iteration 2, PRF hmacWithSHA256"),
    (["-legacy"], "pbeWithSHA1And3-KeyTripleDES-CBC, Iteration 2"),
    (["-keypbe", "NONE", "-certpbe", "NONE", "-nomac"], "Key bag"),
    (["-pbmac1_pbkdf2"], "MAC: PBMAC1"),
    (["-pbmac1_pbkdf2", "-pbmac1_pbkdf2_md", "sha512", "-macalg", "sha384"], "MAC: PBMAC1"),
    (["-keyex", "-CSP", "Test CSP", "-LMK"], "Shrouded Keybag"),
    (["-keysig"], "Shrouded Keybag"),
])
def test_pkcs12_export_import_attributes(run_cli, tmp_path, options, info):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2)
    pfx = tmp_path / "bundle.p12"
    ok(run_cli, "pkcs12", "-export", "-in", leaf[0], "-inkey", leaf[1],
       "-certfile", root[0], "-name", "Café €", "-caname", "Root CA", "-iter", "2",
       "-passout", "pass:secret", "-out", pfx, *options)
    parsed = tmp_path / "parsed.pem"
    providers = ["-provider", "default", "-provider", "legacy"] if "-legacy" in options else []
    result = ok(run_cli, "pkcs12", "-in", pfx, "-passin", "pass:secret", "-info", "-noenc",
                "-out", parsed, *providers)
    assert info in result.stderr
    text = parsed.read_bytes().decode("latin1")
    # PKCS#12's attribute printer uses OPENSSL_uni2asc, the low byte
    # of each BMP character (U+20AC therefore prints as byte AC).
    assert "friendlyName: Café ¬\n" in text
    assert "friendlyName: Root CA\n" in text
    assert text.count("-----BEGIN CERTIFICATE-----") == 2
    key_der = tmp_path / "restored.der"
    ok(run_cli, "pkey", "-in", parsed, "-outform", "DER", "-out", key_der)
    assert key_der.read_bytes() == base64.b64decode("".join(leaf[1].read_text().splitlines()[1:-1]))
    cert_der = tmp_path / "restored-cert.der"
    ok(run_cli, "x509", "-in", parsed, "-outform", "DER", "-out", cert_der)
    assert cert_der.read_bytes() == base64.b64decode("".join(leaf[0].read_text().splitlines()[1:-1]))
    if "-CSP" in options:
        assert "Microsoft CSP Name: Test CSP\n" in text
        assert "Microsoft Local Key set: <No Values>" in text
    if "-nomac" not in options:
        wrong = run_cli("pkcs12", "-in", str(pfx), "-passin", "pass:wrong", "-noout", *providers)
        assert wrong.exit_code == 1
        assert "Mac verify error: invalid password?" in wrong.stderr


@pytest.mark.parametrize("v1,saltlen,iterations,expected_salt", [
    (False, None, None, 16), (False, 1, 2, 1), (True, None, None, 8), (True, 1, 2, 1),
])
def test_pkcs8_default_iterations_and_salt_lengths(run_cli, tmp_path, v1, saltlen, iterations, expected_salt):
    from test_r1_x509 import key_file
    from test_r2_verify import children, contents
    key = key_file(tmp_path)
    encrypted = tmp_path / "encrypted.der"
    options = ["-v1", "PBE-SHA1-3DES"] if v1 else ["-v2", "aes-256-cbc"]
    if iterations is not None:
        options += ["-iter", iterations]
    if saltlen is not None:
        options += ["-saltlen", saltlen]
    ok(run_cli, "pkcs8", "-topk8", "-in", key, "-outform", "DER", "-out", encrypted,
       "-passout", "pass:secret", *options)
    algorithm = children(children(encrypted.read_bytes())[0])
    params = children(algorithm[1])
    if not v1:
        params = children(children(params[0])[1])
    assert len(contents(params[0])) == expected_salt
    assert int.from_bytes(contents(params[1]), "big") == (2048 if iterations is None else iterations)
    restored = tmp_path / "restored.pem"
    ok(run_cli, "pkcs8", "-inform", "DER", "-in", encrypted, "-passin", "pass:secret", "-out", restored)
    assert base64.b64decode("".join(restored.read_text().splitlines()[1:-1])) == base64.b64decode("".join(key.read_text().splitlines()[1:-1]))
