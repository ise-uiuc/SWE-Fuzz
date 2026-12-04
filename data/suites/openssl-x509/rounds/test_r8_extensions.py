"""Empty attribute values and signature-aware targeting extension printers."""
import pytest

from test_r1_der_extensions import seq, aset, tlv, OID, CN, DNS, utf
from test_r1_x509 import ok
from test_r2_asn1_templates import integer
from test_r5_extension_printing import rendered
from test_r2_extension_config import request


@pytest.mark.parametrize("tag", [7, 12, 18, 19, 20, 22, 25, 26, 27])
def test_empty_directory_attribute_strings(run_cli, tmp_path, tag):
    text = rendered(run_cli, tmp_path, "subjectDirectoryAttributes", seq(seq(OID, aset(tlv(tag)))))
    assert "1.2.3.4:\n                    \n" in text


@pytest.mark.parametrize("oid", [
    bytes.fromhex("060355041f"),  # member
    bytes.fromhex("0603550421"),  # roleOccupant
    bytes.fromhex("0603550422"),  # seeAlso
    bytes.fromhex("0603550420"),  # owner
    CN,
])
def test_directory_attribute_distinguished_name_dispatch(run_cli, tmp_path, oid):
    name = seq(aset(seq(CN, utf("Alice"))))
    text = rendered(run_cli, tmp_path, "subjectDirectoryAttributes", seq(seq(oid, aset(name))))
    if oid == CN:
        assert "OBJECT            :commonName" in text
        assert "UTF8STRING        :Alice" in text
    else:
        assert "CN=Alice" in text


@pytest.mark.parametrize("algorithm,expected", [
    (seq(bytes.fromhex("06092a864886f70d01010b"), tlv(5)), "Signature Algorithm: sha256WithRSAEncryption"),
    (seq(bytes.fromhex("06092a864886f70d01010a"), seq()), "Hash Algorithm: sha1 (default)"),
    (seq(bytes.fromhex("06092a864886f70d01010a"), tlv(5)), "(INVALID PSS PARAMETERS)"),
    (seq(bytes.fromhex("06082a8648ce3d040302")), "Signature Algorithm: ecdsa-with-SHA256"),
])
def test_target_digest_signature_algorithm_dispatch(run_cli, tmp_path, algorithm, expected):
    digest = seq(tlv(10, b"\x02"), OID, algorithm, tlv(3, b"\x00\xab"))
    der = seq(seq(tlv(0xa2, seq(seq(DNS), integer(42)) + digest)))
    text = rendered(run_cli, tmp_path, "targetInformation", der)
    assert "Digest Type: Other" in text
    assert "Digest Type Identifier: 1.2.3.4" in text
    assert expected in text


@pytest.mark.parametrize("body,expected", [
    ("noticeNumbers=1,2\norganization=After numbers\n", "Organization: After numbers"),
    ("organization=Only organization\n", "Organization: Only organization"),
    ("explicitText=\n", "Explicit Text:"),
    ("explicitText=VISIBLE:Text\n", "Explicit Text: Text"),
])
def test_usernotice_section_optional_fields(run_cli, tmp_path, body, expected):
    extension = ("certificatePolicies=@policy\n[policy]\npolicyIdentifier=1.2.3.4\n"
                 "userNotice=@notice\n[notice]\n" + body)
    result, path = request(run_cli, tmp_path, extension)
    assert result.exit_code == 0, result.stderr
    text = ok(run_cli, "req", "-in", path, "-text", "-noout").stdout
    assert expected in text


@pytest.mark.parametrize("body", ["noticeNumbers=,\n", "noticeNumbers=1,\n", "noticeNumbers=\n"])
def test_usernotice_invalid_number_lists(run_cli, tmp_path, body):
    extension = ("certificatePolicies=@policy\n[policy]\npolicyIdentifier=1.2.3.4\n"
                 "userNotice=@notice\n[notice]\n" + body)
    result, _ = request(run_cli, tmp_path, extension)
    assert result.exit_code == 1
    assert "invalid numbers" in result.stderr
