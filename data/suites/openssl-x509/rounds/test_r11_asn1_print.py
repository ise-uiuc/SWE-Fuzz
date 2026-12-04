"""ASN.1 defaults, opaque values, recursive printing and calendar conversion."""
import pytest

from test_r1_der_extensions import seq, aset, exp, tlv, OID
from test_r1_x509 import ok
from test_r2_asn1_templates import integer


@pytest.mark.parametrize("item,der,expected", [
    ("ASN1_ANY", tlv(1, b"\x00"), "ASN1_ANY: BOOLEAN:FALSE\n"),
    ("BASIC_CONSTRAINTS", seq(), "BASIC_CONSTRAINTS: \n  ca: FALSE\n  pathlen: <ABSENT>\n"),
    ("ASN1_BIT_STRING", tlv(3, b"\x00"), "ASN1_BIT_STRING:  (0 unused bits)\n"),
    ("ASN1_OCTET_STRING", tlv(4), "ASN1_OCTET_STRING: \n"),
    ("ASN1_GENERALSTRING", tlv(27, b"hello"), "ASN1_GENERALSTRING: hello\n"),
])
def test_template_boolean_defaults_and_empty_buffers(run_cli, tmp_path, item, der, expected):
    path = tmp_path / "value.der"
    path.write_bytes(der)
    result = ok(run_cli, "asn1parse", "-inform", "DER", "-in", path, "-item", item)
    assert result.stdout == expected


@pytest.mark.parametrize("item", ["ASN1_ANY", "ASN1_SEQUENCE"])
def test_opaque_sequence_invalid_inner_header_printing(run_cli, tmp_path, item):
    path = tmp_path / "opaque.der"
    path.write_bytes(seq(b"\x04\x82"))
    result = ok(run_cli, "asn1parse", "-inform", "DER", "-in", path, "-item", item)
    assert result.stdout.endswith("Error in encoding\n")
    assert result.stderr == ""


def test_nested_safe_contents_print_indentation(run_cli, tmp_path):
    safe_contents_oid = bytes.fromhex("060b2a864886f70d010c0a0106")
    der = seq()
    for _ in range(7):
        der = seq(seq(safe_contents_oid, exp(0, der)))
    path = tmp_path / "bags.der"
    path.write_bytes(der)
    result = ok(run_cli, "asn1parse", "-inform", "DER", "-in", path, "-item", "PKCS12_SAFEBAGS")
    assert result.stdout.count("type: safeContentsBag (1.2.840.113549.1.12.10.1.6)") == 7
    assert " " * 30 + "<EMPTY>\n" in result.stdout


@pytest.mark.parametrize("der", [tlv(0x24, b"\x04"), tlv(0x24, b"\x04\x02A")])
def test_constructed_octet_string_truncated_segment(run_cli, tmp_path, der):
    path = tmp_path / "truncated.der"
    path.write_bytes(der)
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path), "-item", "ASN1_OCTET_STRING")
    assert result.exit_code == 1
    assert "Error parsing item ASN1_OCTET_STRING" in result.stderr
    assert "asn1_collect:nested asn1 error" in result.stderr


@pytest.mark.parametrize("value,expected", [
    ("20000229000000+0001", "Feb 28 23:59:00 2000 GMT"),
    ("20040229000000-0001", "Feb 29 00:01:00 2004 GMT"),
    ("19000228000000+0001", "Feb 27 23:59:00 1900 GMT"),
    ("20010228000000-0001", "Feb 28 00:01:00 2001 GMT"),
    ("19691231235959+0000", "Dec 31 23:59:59 1969 GMT"),
    ("00000229000000-0001", "Feb 29 00:01:00 0 GMT"),
])
def test_time_zone_conversion_calendar_boundaries(run_cli, tmp_path, value, expected):
    path = tmp_path / "time.der"
    path.write_bytes(tlv(24, value.encode("ascii")))
    result = ok(run_cli, "asn1parse", "-inform", "DER", "-in", path, "-item", "ASN1_TIME")
    assert result.stdout == "ASN1_TIME: " + expected + "\n"


def test_subject_public_key_info_template_print(run_cli, tmp_path):
    # An unrecognized algorithm is still a printable AlgorithmIdentifier.
    path = tmp_path / "spki.der"
    path.write_bytes(seq(seq(OID, tlv(5)), tlv(3, b"\x00\x01\xab")))
    result = ok(run_cli, "asn1parse", "-inform", "DER", "-in", path, "-item", "X509_PUBKEY")
    assert result.stdout.startswith("X509_PUBKEY: X509_PUBKEY: \n")
    assert "parameter: NULL\n" in result.stdout
    assert "public_key:  (0 unused bits)\n" in result.stdout
    assert "01 ab" in result.stdout


@pytest.mark.parametrize("item", ["ASN1_BOOLEAN", "ASN1_FBOOLEAN", "ASN1_TBOOLEAN"])
def test_standalone_false_boolean_is_null_item(run_cli, tmp_path, item):
    # The item decoder represents FALSE as zero; asn1parse treats the returned
    # null pointer as a failed top-level decode.
    path = tmp_path / "false.der"
    path.write_bytes(tlv(1, b"\x00"))
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path), "-item", item)
    assert (result.exit_code, result.stdout, result.stderr) == (1, "", f"Error parsing item {item}\n")
