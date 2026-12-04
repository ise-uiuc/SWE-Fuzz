"""Names, request attribute errors, and TPM-style RSA-OAEP public keys."""
import pytest

from test_r1_containers import rsa_material
from test_r1_der_extensions import seq, aset, tlv, CN
from test_r1_x509 import ok
from test_r2_verify import children, pem_der, write_pem
from test_r3_printing import csr


@pytest.mark.parametrize("parameters", [b"", tlv(5), seq(), tlv(4, b"ignored")])
def test_rsa_oaep_certificate_public_key_is_decoded_as_rsa(run_cli, tmp_path, parameters):
    key, certificate = rsa_material(run_cli, tmp_path)
    ordinary = tmp_path / "ordinary.der"
    ok(run_cli, "pkey", "-in", key, "-pubout", "-outform", "DER", "-out", ordinary)
    fields = children(pem_der(certificate))
    info = children(fields[0])
    spki = children(info[6])
    spki[0] = seq(bytes.fromhex("06092a864886f70d010107"), parameters)
    info[6] = seq(*spki)
    fields[0] = seq(*info)
    write_pem(certificate, seq(*fields))
    public = tmp_path / "oaep-public.pem"
    result = ok(run_cli, "x509", "-in", certificate, "-pubkey", "-noout", "-out", public)
    assert public.read_text().startswith("-----BEGIN PUBLIC KEY-----\n")
    restored = tmp_path / "restored.der"
    ok(run_cli, "pkey", "-pubin", "-in", public, "-outform", "DER", "-out", restored)
    assert restored.read_bytes() == ordinary.read_bytes()
    result = ok(run_cli, "x509", "-in", certificate, "-text", "-noout")
    assert "Public Key Algorithm: rsaesOaep\n" in result.stdout
    assert "Public-Key: (1024 bit" in result.stdout


@pytest.mark.parametrize("tag,raw", [
    (30, bytes.fromhex("d800")),
    (30, bytes.fromhex("dfff")),
    (28, bytes.fromhex("0000d800")),
    (28, bytes.fromhex("00110000")),
    (28, bytes.fromhex("ffffffff")),
])
def test_name_canonicalization_rejects_invalid_unicode(run_cli, tmp_path, tag, raw):
    path = tmp_path / "name.der"
    path.write_bytes(seq(aset(seq(CN, tlv(tag, raw)))))
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path), "-item", "X509_NAME")
    assert result.exit_code == 1
    assert "Error parsing item X509_NAME\n" in result.stderr
    assert "ASN1_mbstring_ncopy:illegal characters" in result.stderr
    assert "x509_name_ex_d2i:nested asn1 error" in result.stderr


@pytest.mark.parametrize("raw", [b" ", b" \t\r\n "])
def test_all_space_name_canonicalization(run_cli, tmp_path, raw):
    path = tmp_path / "name.der"
    path.write_bytes(seq(aset(seq(CN, tlv(12, raw)))))
    result = ok(run_cli, "asn1parse", "-inform", "DER", "-in", path, "-item", "X509_NAME")
    # Legacy name display preserves bytes, while canonicalization must consume
    # every leading whitespace byte without walking past the end of the value.
    expected = "".join(chr(b) if 32 <= b <= 126 else f"\\x{b:02X}" for b in raw)
    assert result.stdout == "X509_NAME: CN=" + expected + "\n"


@pytest.mark.parametrize("oid", [bytes.fromhex("06092a864886f70d01090e"), bytes.fromhex("060a2b06010401823702010e")])
@pytest.mark.parametrize("values", [aset(), aset(tlv(12, b"not extensions"))])
def test_csr_extension_request_attribute_wrong_value_type(run_cli, tmp_path, oid, values):
    path = csr(run_cli, tmp_path, attributes=seq(oid, values))
    result = ok(run_cli, "req", "-inform", "DER", "-in", path, "-text", "-noout")
    assert "Requested Extensions:\n" not in result.stdout
    assert "Signature Algorithm: ED25519\n" in result.stdout


def test_csr_multiple_printable_attribute_values(run_cli, tmp_path):
    challenge = bytes.fromhex("06092a864886f70d010907")
    path = csr(run_cli, tmp_path, attributes=seq(challenge, aset(tlv(19, b"One"), tlv(18, b"123"))))
    result = ok(run_cli, "req", "-inform", "DER", "-in", path, "-text", "-noout")
    assert "challengePassword        :123\n" in result.stdout
    assert "                         :One\n" in result.stdout
