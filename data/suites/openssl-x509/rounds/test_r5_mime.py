"""CMS conversion covers digest labels independently of provider support."""
import re

import pytest

from test_r1_x509 import ok
from test_r1_der_extensions import seq, aset, exp, tlv, OID
from test_r2_asn1_templates import integer
from test_r1_containers import rsa_material
from test_r2_verify import children


SIGNED = bytes.fromhex("06092a864886f70d010702")
DATA = bytes.fromhex("06092a864886f70d010701")
RECEIPT = bytes.fromhex("060b2a864886f70d0109100101")
SHA256 = bytes.fromhex("0609608648016503040201")


def resign_with_digest_list(run_cli, directory, algorithms, *options):
    key, certificate = rsa_material(run_cli, directory)
    source, signed = directory / "content", directory / "signed.der"
    source.write_bytes(b"payload\r\n")
    ok(run_cli, "cms", "-sign", "-signer", certificate, "-inkey", key,
       "-md", "sha256", "-no_signing_time", "-in", source, "-outform", "DER", "-out", signed)
    outer = children(signed.read_bytes())
    fields = children(children(outer[1])[0])
    fields[1] = aset(seq(SHA256), *(seq(oid) for oid in algorithms))
    outer[1] = exp(0, seq(*fields))
    signed.write_bytes(seq(*outer))
    result = ok(run_cli, "cms", "-resign", "-signer", certificate, "-inkey", key,
                "-md", "sha256", "-inform", "DER", "-in", signed, "-content", source,
                "-outform", "SMIME", *options)
    out = directory / "restored.der"
    restored = run_cli("cms", "-cmsout", "-outform", "DER", "-out", str(out), stdin=result.stdout)
    assert restored.exit_code == 0, restored.stderr
    decoded = children(children(children(out.read_bytes())[1])[0])
    assert decoded[1] == fields[1]
    assert len(children(decoded[-1])) == 2
    return result.stdout


@pytest.mark.parametrize("oid,label", [
    (bytes.fromhex("060960864801650304020b"), "shake-128"),
    (bytes.fromhex("060960864801650304020c"), "shake-256"),
    (bytes.fromhex("06062a8503020209"), "gostr3411-94"),
    (bytes.fromhex("06082a85030701010202"), "gostr3411-2012-256"),
    (bytes.fromhex("06082a85030701010203"), "gostr3411-2012-512"),
])
def test_micalg_for_encoded_digest_identifier(run_cli, tmp_path, oid, label):
    text = resign_with_digest_list(run_cli, tmp_path, [oid])
    labels = {oid: label, SHA256: "sha-256"}
    expected = ",".join(labels[o] for o in sorted(labels, key=lambda o: seq(o)))
    assert re.search(r'micalg="([^"]+)";', text)[1] == expected


def test_micalg_multiple_unknown_algorithms(run_cli, tmp_path):
    # Repeated unknown algorithms collapse to a single label.
    text = resign_with_digest_list(run_cli, tmp_path, [OID, bytes.fromhex("06032a0305")], "-crlfeol")
    assert 'micalg="unknown,sha-256";' in text
    assert "Content-Type: application/pkcs7-signature;" in text


@pytest.mark.parametrize("content_oid,algorithms,label", [
    (DATA, aset(), "certs-only"),
    (RECEIPT, aset(), "signed-receipt"),
    (DATA, aset(seq(OID)), "signed-data"),
])
def test_opaque_signed_mime_subtypes(run_cli, tmp_path, content_oid, algorithms, label):
    der = seq(SIGNED, exp(0, seq(integer(1), algorithms,
                               seq(content_oid, exp(0, tlv(4, b"payload"))), aset())))
    path = tmp_path / "signed.der"
    path.write_bytes(der)
    result = ok(run_cli, "cms", "-cmsout", "-nodetach", "-inform", "DER", "-in", path, "-outform", "SMIME")
    assert "Content-Type: application/pkcs7-mime; smime-type=" + label + '; name="smime.p7m"' in result.stdout
    out = tmp_path / "restored.der"
    r = run_cli("cms", "-cmsout", "-outform", "DER", "-out", str(out), stdin=result.stdout)
    assert r.exit_code == 0, r.stderr
    assert out.read_bytes() == der
