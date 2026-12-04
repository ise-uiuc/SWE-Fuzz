"""BER boundaries and custom ASN.1 primitives through asn1parse."""
import pytest

from test_r1_der_extensions import tlv, seq, exp, OID


def integer(value):
    raw = value.to_bytes(max(1, (value.bit_length() + 8) // 8), "big", signed=True)
    while len(raw) > 1 and ((raw[0] == 0 and raw[1] < 128) or (raw[0] == 255 and raw[1] >= 128)):
        raw = raw[1:]
    return tlv(2, raw)


@pytest.mark.parametrize("item,der,message", [
    ("ASN1_INTEGER", tlv(0x22, integer(1)), "type not primitive"),
    ("ASN1_BOOLEAN", tlv(0x21, tlv(1, b"\xff")), "type not primitive"),
    ("ASN1_NULL", tlv(0x25, tlv(5)), "type not primitive"),
    ("ASN1_OBJECT", tlv(0x26, OID), "type not primitive"),
    ("ASN1_ENUMERATED", tlv(0x2a, tlv(10, b"\x01")), "type not primitive"),
    ("ASN1_SEQUENCE", tlv(0x10), "type not constructed"),
    ("ASN1_ANY", tlv(0x11), "type not constructed"),
    ("ASN1_OCTET_STRING", tlv(0x24, b"\x00\x00"), "unexpected eoc"),
    ("ASN1_OCTET_STRING", bytes.fromhex("2480040141"), "missing eoc"),
    ("ASN1_ANY", bytes.fromhex("a080020101"), "missing eoc"),
    ("ASN1_ANY", bytes.fromhex("308030800201010000"), "missing eoc"),
    ("ASN1_ANY", bytes.fromhex("308002020100ff"), "header too long"),
    ("ASN1_SEQUENCE_ANY", seq(b"\x00\x00"), "unexpected eoc"),
    ("ASN1_SEQUENCE_ANY", bytes.fromhex("3080020101"), "missing eoc"),
    ("BASIC_CONSTRAINTS", seq(tlv(1, b"\xff"), integer(1), tlv(5)), "sequence length mismatch"),
    ("BASIC_CONSTRAINTS", seq(b"\x00\x00"), "unexpected eoc"),
    ("BASIC_CONSTRAINTS", bytes.fromhex("30800101ff"), "missing eoc"),
    ("RSA_PSS_PARAMS", seq(tlv(0x80, seq(OID))), "explicit tag not constructed"),
    ("RSA_PSS_PARAMS", seq(exp(0, seq(OID) + tlv(5))), "explicit length mismatch"),
    ("RSA_PSS_PARAMS", seq(bytes.fromhex("a080300506032a0304")), "missing eoc"),
    ("ASN1_UTCTIME", tlv(23, b"3001010000Z"), "utctime is too short"),
    ("ASN1_GENERALIZEDTIME", tlv(24, b"203001010000Z"), "generalizedtime is too short"),
    ("ASN1_INTEGER", tlv(2, b"\xff\xff"), "illegal padding"),
    ("ASN1_INTEGER", tlv(2), "illegal zero content"),
    ("BIGNUM", tlv(2), "invalid value"),
    ("BIGNUM", integer(-1), "invalid value"),
    ("CBIGNUM", integer(-1), "invalid value"),
    ("UINT64", integer(-1), "illegal negative value"),
    ("UINT32", integer(2**32), "too large"),
    ("LONG", integer(2**63), "integer too large for long"),
    ("ZLONG", integer(0), "integer too large for long"),
    ("ASN1_TBOOLEAN", tlv(1, b"\x00"), "Error parsing item ASN1_TBOOLEAN"),
    ("ASN1_OBJECT", tlv(6, b"\x80\x01"), "invalid object encoding"),
])
def test_template_rejection(run_cli, tmp_path, item, der, message):
    path = tmp_path / "input.der"
    path.write_bytes(der)
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path), "-item", item)
    assert result.exit_code == 1
    assert message.lower() in result.stderr.lower()


@pytest.mark.parametrize("item,der,expected", [
    ("CBIGNUM", integer(128), "80"),
    ("CBIGNUM", integer(0), "0"),
    ("LONG", integer(-2**63), "-9223372036854775808"),
    ("ZINT32", integer(-2**31), "-2147483648"),
    ("ZUINT32", integer(2**32-1), "4294967295"),
    ("ZINT64", integer(-2**63), "-9223372036854775808"),
    ("ZUINT64", integer(2**64-1), "18446744073709551615"),
    ("ASN1_FBOOLEAN", tlv(1, b"\x01"), "TRUE"),
    ("ASN1_TBOOLEAN", tlv(1, b"\xff"), "TRUE"),
    ("ASN1_OCTET_STRING", tlv(0x24, tlv(0x80, b"a")), "61"),
    ("ASN1_ANY", bytes.fromhex("a080308002010100000000"), "INTEGER           :01"),
    ("ASN1_OCTET_STRING", tlv(0x24, tlv(4) + tlv(0x24, tlv(4, b"ABC"))), "41 42 43"),
    ("ASN1_UTF8STRING", bytes.fromhex("2c800401410401420000"), "AB"),
    ("RSA_PSS_PARAMS", seq(bytes.fromhex("a080300506032a03040000")), "1.2.3.4"),
    ("ASN1_SET_ANY", tlv(0x31, integer(42) + tlv(5)), "42"),
    ("ASN1_SEQUENCE_ANY", bytes.fromhex("30800201010000"), "1"),
])
def test_template_ber_and_primitive_values(run_cli, tmp_path, item, der, expected):
    path = tmp_path / "input.der"
    path.write_bytes(der)
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path), "-item", item)
    assert result.exit_code == 0, result.stderr
    assert expected in result.stdout


@pytest.mark.parametrize("tag,text,expected", [
    (23, "300101000000-0130", "Jan  1 01:30:00 2030 GMT"),
    (23, "300101000000+1230", "Dec 31 11:30:00 2029 GMT"),
    (24, "20000229000000Z", "Feb 29 00:00:00 2000 GMT"),
    (24, "19000229000000Z", "Bad time value"),
    (24, "20240431000000Z", "Bad time value"),
    (24, "20241301000000Z", "Bad time value"),
    (24, "20240001000000Z", "Bad time value"),
    (24, "20240100000000Z", "Bad time value"),
    (24, "20240101240000Z", "Bad time value"),
    (24, "20240101006000Z", "Bad time value"),
    (24, "20240101000060Z", "Bad time value"),
    (24, "20240101000000.Z", "Bad time value"),
    (24, "20240101000000.123", "Bad time value"),
    (24, "20240101000000Zx", "Bad time value"),
    (24, "20240101000000+1300", "Bad time value"),
    (24, "20240101000000+0060", "Bad time value"),
    (24, "20240101000000+0x00", "Bad time value"),
    (24, "20240101000000+000x", "Bad time value"),
    (24, "20240101000000+000", "Bad time value"),
    (24, "20240101000000X", "Bad time value"),
    (24, "2024010100000xZ", "Bad time value"),
    (24, "202401010000x0Z", "Bad time value"),
    (24, "00000101000000+0100", "Bad time value"),
    (24, "99991231235959-0100", "Bad time value"),
    (24, "20240101000000.000001-0000", "Jan  1 00:00:00.000001 2024 GMT"),
])
def test_time_printer_validation(run_cli, tmp_path, tag, text, expected):
    path = tmp_path / "time.der"
    path.write_bytes(tlv(tag, text.encode("ascii")))
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path), "-item", "ASN1_TIME")
    assert result.exit_code == 0, result.stderr
    assert expected in result.stdout


def test_constructed_string_depth_limit(run_cli, tmp_path):
    der = tlv(4, b"A")
    for _ in range(7):
        der = tlv(0x24, der)
    path = tmp_path / "nested.der"
    path.write_bytes(der)
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path), "-item", "ASN1_OCTET_STRING")
    assert result.exit_code == 1
    assert "nested asn1 string" in result.stderr
