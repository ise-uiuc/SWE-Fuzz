"""S/MIME text extraction and header parser boundaries through smime and cms."""
import pytest

from test_r1_containers import rsa_material
from test_r1_x509 import ok


@pytest.mark.parametrize("opaque", [False, True])
def test_smime_verified_text_removes_mime_headers(run_cli, tmp_path, opaque):
    key, certificate = rsa_material(run_cli, tmp_path)
    source = tmp_path / "text.txt"
    source.write_bytes(b"first line\nsecond line\n")
    signed = tmp_path / "signed.smime"
    ok(run_cli, "smime", "-sign", "-text", "-noattr", "-md", "sha256",
       "-signer", certificate, "-inkey", key, "-in", source, "-out", signed,
       *(["-nodetach"] if opaque else []))
    recovered = tmp_path / "recovered.txt"
    result = ok(run_cli, "smime", "-verify", "-text", "-noverify", "-in", signed, "-out", recovered)
    assert "Verification successful\n" in result.stderr
    assert recovered.read_bytes() == b"first line\r\nsecond line\r\n"


@pytest.mark.parametrize("payload,message", [
    (b"body without headers\r\n", "mime no content type"),
    (b"Content-Type:\r\n\r\nbody\r\n", "mime no content type"),
    (b"Content-Type: text/html\r\n\r\n<b>body</b>\r\n", "invalid mime type"),
])
def test_verified_smime_text_requires_plain_text_header(run_cli, tmp_path, payload, message):
    key, certificate = rsa_material(run_cli, tmp_path)
    source = tmp_path / "input.txt"
    source.write_bytes(payload)
    signed = tmp_path / "signed.smime"
    ok(run_cli, "smime", "-sign", "-binary", "-noattr", "-signer", certificate,
       "-inkey", key, "-in", source, "-out", signed)
    result = run_cli("smime", "-verify", "-text", "-noverify", "-in", str(signed),
                     "-out", str(tmp_path / "out.txt"))
    assert result.exit_code == 4
    assert "Verification failure\n" in result.stderr
    assert message in result.stderr


@pytest.mark.parametrize("headers,message", [
    ("Content-Type:\n\n", "no content type"),
    ("Content-Type: \"\n\n", "no content type"),
    (": value\nContent-Type: text/plain\n\n", "invalid mime type"),
    ("Content-Type: multipart/signed; boundary=\n\n", "no multipart boundary"),
    ("Content-Type: multipart/signed; boundary=\"\n\n", "no multipart boundary"),
    ("Content-Type: multipart/signed; boundary=\"x\"\n\n", "no multipart boundary"),
    ("Content-Type: text/plain (comment); x=value (more); y=two\n\n", "invalid mime type"),
    ("Content-Type: text/plain (unfinished\n", "no content type"),
    ("Content-Type: text/plain", "invalid mime type"),
    ("Content-Type: multipart/signed; boundary=boundary; =value; x= ; y=\"\"\n\n", "no multipart body failure"),
])
def test_smime_empty_headers_comments_and_parameters(run_cli, tmp_path, headers, message):
    path = tmp_path / "input.smime"
    path.write_text(headers)
    result = run_cli("cms", "-cmsout", "-in", str(path))
    assert result.exit_code == 2
    assert message in result.stderr.lower()
