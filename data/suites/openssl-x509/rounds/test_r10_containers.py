"""Additional CMS ASN.1 content forms and unavailable hash algorithms."""
import pytest

from test_r1_x509 import cert, ok
from test_r1_containers import rsa_material


@pytest.mark.parametrize("operation,extract", [("data_create", "data_out"), ("digest_create", "digest_verify")])
@pytest.mark.parametrize("stream", [False, True])
def test_cms_simple_content_smime_roundtrip(run_cli, tmp_path, operation, extract, stream):
    source = tmp_path / "source.txt"
    source.write_bytes(b"ASN.1 payload\r\n" * 300)
    encoded = tmp_path / "content.smime"
    output = tmp_path / "restored.txt"
    ok(run_cli, "cms", "-" + operation, "-in", source, "-out", encoded,
       "-outform", "SMIME", "-binary", *(["-stream"] if stream else []))
    assert 'Content-Type: application/pkcs7-mime; name="smime.p7m"' in encoded.read_text()
    result = ok(run_cli, "cms", "-" + extract, "-binary", "-in", encoded, "-out", output)
    assert output.read_bytes() == source.read_bytes()
    if operation == "digest_create":
        assert "Verification successful" in result.stderr


@pytest.mark.parametrize("stream", [False, True])
def test_authenticated_envelope_smime_roundtrip(run_cli, tmp_path, stream):
    key, certificate = rsa_material(run_cli, tmp_path)
    source = tmp_path / "source.txt"
    source.write_bytes(b"authenticated payload\r\n")
    encoded = tmp_path / "encrypted.smime"
    restored = tmp_path / "plain.txt"
    ok(run_cli, "cms", "-encrypt", "-aes-128-gcm", "-binary", "-in", source,
       "-out", encoded, *(["-stream"] if stream else []), certificate)
    assert "smime-type=authEnveloped-data;" in encoded.read_text()
    ok(run_cli, "cms", "-decrypt", "-binary", "-in", encoded, "-recip", certificate,
       "-inkey", key, "-out", restored)
    assert restored.read_bytes() == source.read_bytes()


def test_certificate_legacy_hash_without_digest_provider(run_cli, tmp_path):
    path, _ = cert(run_cli, tmp_path, "hash")
    result = ok(run_cli, "x509", "-in", path, "-provider", "base", "-noout",
                "-subject_hash_old", "-issuer_hash_old")
    assert result.stdout == "00000000\n00000000\n"


def test_certificate_public_key_print_without_key_provider(run_cli, tmp_path):
    path, _ = cert(run_cli, tmp_path, "unavailable")
    result = run_cli("x509", "-in", str(path), "-provider", "base", "-noout", "-text", "-purpose")
    assert result.exit_code == 0, result.stderr
    assert "Unable to load Public Key" in result.stdout
    assert "Public Key Algorithm: ED25519\n" in result.stdout
    assert "SSL client : Yes\n" in result.stdout
