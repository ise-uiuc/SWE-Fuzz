"""Unusual names, CSR attributes, certificate IDs and auxiliary PEM data."""
import base64
import hashlib
import pytest

from test_r1_x509 import cert, ok, key_file
from test_r1_der_extensions import seq, aset, tlv, exp, CN, OID, utf
from test_r2_asn1_templates import integer
from test_r2_verify import children, contents, pem_der, write_pem
from test_r2_extension_config import request


def csr(run_cli, directory, attributes=b"", version=0, public=None, alg=None, bits=0, name=None):
    if public is None:
        path = directory / "public.der"
        ok(run_cli, "pkey", "-in", key_file(directory), "-pubout", "-outform", "DER", "-out", path)
        public = path.read_bytes()
    info = seq(integer(version), name if name is not None else seq(aset(seq(CN, utf("Alice")))), public, tlv(0xa0, attributes))
    path = directory / "csr.der"
    path.write_bytes(seq(info, alg or seq(bytes.fromhex("06032b6570")), tlv(3, bytes([bits]) + bytes(64))))
    return path


@pytest.mark.parametrize("flag,hidden", [
    ("no_header", "Certificate Request:"), ("no_version", "Version:"),
    ("no_subject", "Subject:"), ("no_pubkey", "Subject Public Key Info:"),
    ("no_attributes", "Attributes:"), ("no_extensions", "Requested Extensions:"),
    ("no_sigdump", "Signature Value:"),
])
def test_request_print_flags(run_cli, tmp_path, flag, hidden):
    result, path = request(run_cli, tmp_path, "subjectAltName=DNS:example.test\n")
    assert result.exit_code == 0
    normal = ok(run_cli, "req", "-in", path, "-noout", "-text").stdout
    assert hidden in normal
    filtered = ok(run_cli, "req", "-in", path, "-noout", "-text", "-reqopt", flag).stdout
    assert hidden not in filtered


@pytest.mark.parametrize("version", [-1, 1, 2**63-1])
def test_request_unknown_version(run_cli, tmp_path, version):
    path = csr(run_cli, tmp_path, version=version)
    text = ok(run_cli, "req", "-inform", "DER", "-in", path, "-noout", "-text", "-nameopt", "multiline").stdout
    assert "Version: Unknown (" + str(version) + ")" in text
    assert "Subject:\n" in text


def test_request_empty_attribute_is_print_error(run_cli, tmp_path):
    path = csr(run_cli, tmp_path, attributes=seq(OID, aset()))
    result = run_cli("req", "-inform", "DER", "-in", str(path), "-text", "-noout")
    assert result.exit_code == 0
    assert "Error printing certificate request" in result.stderr
    assert "Signature Value:" not in result.stdout


@pytest.mark.parametrize("public", [seq(seq(OID), tlv(3, b"\x00\x01")),
    seq(seq(bytes.fromhex("06032b6570")), tlv(3, b"\x00\x01"))])
def test_request_public_key_unavailable(run_cli, tmp_path, public):
    path = csr(run_cli, tmp_path, public=public)
    text = ok(run_cli, "req", "-inform", "DER", "-in", path, "-noout", "-text").stdout
    assert "Unable to load Public Key" in text
    assert "Signature Algorithm: ED25519" in text


@pytest.mark.parametrize("alg,bits,message", [
    (seq(OID), 0, "unknown signature algorithm"),
    (seq(bytes.fromhex("06092a864886f70d01010b"), tlv(5)), 0, "wrong public key type"),
    (seq(bytes.fromhex("06092a864886f70d01010a"), seq()), 0, "wrong public key type"),
    (None, 1, "invalid bit string bits left"),
])
def test_request_signature_algorithm_errors(run_cli, tmp_path, alg, bits, message):
    path = csr(run_cli, tmp_path, alg=alg, bits=bits)
    result = run_cli("req", "-inform", "DER", "-in", str(path), "-noout", "-verify")
    assert result.exit_code == 1
    assert message in result.stderr.lower()


@pytest.mark.parametrize("value,expected", [
    (tlv(20, b"a/+\x01\xff"), r"DirName:/CN=a\/\+\x01\xFF"),
    (tlv(30, b"\x00A\x00B"), r"DirName:/CN=\x00A\x00B"),
    (tlv(12, b"A"*300), "DirName:"),
])
def test_directory_name_legacy_printing(run_cli, tmp_path, value, expected):
    der = seq(exp(4, seq(aset(seq(CN, value)))))
    result, path = request(run_cli, tmp_path, "subjectAltName=DER:" + der.hex() + "\n")
    assert result.exit_code == 0, result.stderr
    text = ok(run_cli, "req", "-in", path, "-noout", "-text").stdout
    assert expected in text
    if len(value) > 256:
        assert "A"*300 not in text


def test_certificate_ocsp_hashes(run_cli, tmp_path):
    certificate, _ = cert(run_cli, tmp_path, "Alice", serial=42)
    fields = children(children(pem_der(certificate))[0])
    subject, public = fields[5], contents(children(fields[6])[1])[1:]
    result = ok(run_cli, "x509", "-in", certificate, "-noout", "-ocspid")
    assert result.stdout == ("        Subject OCSP hash: " + hashlib.sha1(subject).hexdigest().upper()
        + "\n        Public key OCSP hash: " + hashlib.sha1(public).hexdigest().upper() + "\n")


def test_certificate_unique_ids_and_unknown_version(run_cli, tmp_path):
    certificate, _ = cert(run_cli, tmp_path, "Alice")
    fields = children(pem_der(certificate))
    info = children(fields[0])
    info[0] = exp(0, integer(9))
    index = len(info) - 1 if info[-1][0] == 0xa3 else len(info)
    info[index:index] = [tlv(0x81, b"\x00\x12\x34"), tlv(0x82, b"\x04\xf0")]
    fields[0] = seq(*info)
    write_pem(certificate, seq(*fields))
    text = ok(run_cli, "x509", "-in", certificate, "-noout", "-text").stdout
    assert "Version: Unknown (9)" in text
    assert "Issuer Unique ID:             12:34" in text, text
    assert "Subject Unique ID:             f0" in text, text


def test_trusted_certificate_auxiliary_data(run_cli, tmp_path):
    certificate, _ = cert(run_cli, tmp_path, "Alice")
    aux = seq(seq(OID, bytes.fromhex("06082b06010505070301")), tlv(0xa0, OID),
              utf("nickname"), tlv(4, b"\x01\xab\xff"), tlv(0xa1, seq(OID, tlv(5))))
    raw = pem_der(certificate) + aux
    trusted = tmp_path / "trusted.pem"
    trusted.write_text("-----BEGIN TRUSTED CERTIFICATE-----\n" + base64.b64encode(raw).decode() + "\n-----END TRUSTED CERTIFICATE-----\n")
    text = ok(run_cli, "x509", "-in", trusted, "-text", "-noout").stdout
    assert "Trusted Uses:\n  1.2.3.4, TLS Web Server Authentication" in text
    assert "Rejected Uses:\n  1.2.3.4" in text
    assert "Alias: nickname" in text
    assert "Key Id: 01:AB:FF" in text
    hidden = ok(run_cli, "x509", "-in", trusted, "-text", "-noout", "-certopt", "no_aux").stdout
    assert "Alias:" not in hidden
    clean = tmp_path / "clean.pem"
    ok(run_cli, "x509", "-in", trusted, "-clrtrust", "-clrreject", "-trustout", "-out", clean)
    text = ok(run_cli, "x509", "-in", clean, "-text", "-noout").stdout
    assert "No Trusted Uses." in text
    assert "No Rejected Uses." in text


@pytest.mark.parametrize("aux", [b"\x30", tlv(5), seq(tlv(2, b"\x01")), seq(tlv(0xa1, tlv(5)))])
def test_bad_auxiliary_data_falls_back_to_certificate(run_cli, tmp_path, aux):
    certificate, _ = cert(run_cli, tmp_path, "Alice")
    trusted = tmp_path / "trusted.pem"
    trusted.write_text("-----BEGIN TRUSTED CERTIFICATE-----\n" + base64.b64encode(pem_der(certificate) + aux).decode() + "\n-----END TRUSTED CERTIFICATE-----\n")
    output = tmp_path / "clean.der"
    result = run_cli("x509", "-in", str(trusted), "-outform", "DER", "-out", str(output))
    assert result.exit_code == 0, result.stderr
    assert output.read_bytes() == pem_der(certificate)
