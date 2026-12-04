"""S/MIME canonicalisation and digest labels through cms and smime."""
import pytest

from test_r1_containers import rsa_material
from test_r1_x509 import ok


@pytest.mark.parametrize("digest,label", [("sha1", "sha1"), ("md5", "md5"),
                                         ("sha384", "sha-384"), ("sha512", "sha-512"),
                                         ("sha224", "unknown"), ("sha3-256", "unknown")])
def test_detached_micalg_labels(run_cli, tmp_path, digest, label):
    key, certificate = rsa_material(run_cli, tmp_path)
    path = tmp_path / "signed.smime"
    payload = "a\nb\n"
    result = run_cli("smime", "-sign", "-noattr", "-md", digest, "-signer", str(certificate),
                     "-inkey", str(key), "-out", str(path), stdin=payload)
    assert result.exit_code == 0, result.stderr
    assert 'micalg="' + label + '";' in path.read_text()
    recovered = tmp_path / "recovered"
    ok(run_cli, "smime", "-verify", "-noverify", "-in", path, "-out", recovered)
    assert recovered.read_bytes() == b"a\r\nb\r\n"


@pytest.mark.parametrize("options,payload,expected", [
    ([], b"\nalpha\n\nbeta\r\n\r\n", b"\r\nalpha\r\n\r\nbeta\r\n\r\n"),
    (["-asciicrlf"], b"\nalpha \t\n\nbeta\r\n\r\n", b"\r\nalpha \t\r\n\r\nbeta\r\n"),
    ([], b"a"*2050 + b"\nend", b"a"*2050 + b"\r\nend"),
    (["-text"], b"alpha\nbeta\n", b"Content-Type: text/plain\r\n\r\nalpha\r\nbeta\r\n"),
    (["-binary"], b"\x00\xff\r\n", b"\x00\xff\r\n"),
])
def test_streaming_text_conversion(run_cli, tmp_path, options, payload, expected):
    key, certificate = rsa_material(run_cli, tmp_path)
    source = tmp_path / "input"
    source.write_bytes(payload)
    signed = tmp_path / "signed.der"
    ok(run_cli, "cms", "-sign", "-noattr", "-nosmimecap", "-stream", "-nodetach", "-outform", "DER",
       "-signer", certificate, "-inkey", key, "-in", source, "-out", signed, *options)
    recovered = tmp_path / "output"
    ok(run_cli, "cms", "-verify", "-noverify", "-binary", "-inform", "DER", "-in", signed, "-out", recovered)
    assert recovered.read_bytes() == expected


@pytest.mark.parametrize("headers,message", [
    ("Content-Type: multipart/signed; boundary=boundary\n\n--boundary\nContent-Type: text/plain\n\ndata\n--boundary--\n", "no multipart body failure"),
    ("Content-Type: multipart/signed; boundary=boundary\n\n--boundary\nContent-Type: text/plain\n\ndata\n--boundary\nContent-Type: text/plain\n\nsig\n--boundary--\n", "sig invalid mime type"),
])
def test_multipart_signature_part_errors(run_cli, tmp_path, headers, message):
    path = tmp_path / "input.smime"
    path.write_text(headers)
    result = run_cli("cms", "-verify", "-noverify", "-in", str(path))
    assert result.exit_code == 2
    assert message in result.stderr.lower()
