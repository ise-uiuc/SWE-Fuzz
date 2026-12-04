"""A self-issued certificate may contain a key different from its signer."""
import hashlib

import pytest

from test_r1_x509 import key_file, ok
from test_r2_verify import children, contents


@pytest.mark.parametrize("choice", ["keyid", "keyid:always", "keyid:nonss", "keyid:always,issuer:always"])
def test_self_issued_authority_id_uses_signing_key(run_cli, tmp_path, choice):
    signer = key_file(tmp_path, "signer", seed=1)
    subject = key_file(tmp_path, "subject", seed=2)
    signer_pub = tmp_path / "signer.der"
    subject_pub = tmp_path / "subject.pem"
    ok(run_cli, "pkey", "-in", signer, "-pubout", "-outform", "DER", "-out", signer_pub)
    ok(run_cli, "pkey", "-in", subject, "-pubout", "-out", subject_pub)
    config = tmp_path / "extensions.cnf"
    config.write_text("[ext]\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=" + choice + "\n")
    path = tmp_path / "certificate.pem"
    result = run_cli("x509", "-new", "-key", str(signer), "-force_pubkey", str(subject_pub),
                     "-subj", "/CN=issued", "-set_serial", "42", "-not_before", "20200101000000Z",
                     "-not_after", "20490101000000Z", "-extfile", str(config), "-extensions", "ext", "-out", str(path))
    if "issuer:always" in choice:
        assert result.exit_code == 1
        assert "unable to get issuer details" in result.stderr
        assert "Warning: Signature key and public key of cert do not match" in result.stderr
        return
    assert result.exit_code == 0, result.stderr
    text = ok(run_cli, "x509", "-in", path, "-text", "-noout").stdout
    key_hash = hashlib.sha1(contents(children(signer_pub.read_bytes())[1])[1:]).digest()
    expected = ":".join(f"{v:02X}" for v in key_hash)
    assert "X509v3 Authority Key Identifier: \n                " + expected in text
