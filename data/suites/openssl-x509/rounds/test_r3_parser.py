"""Malformed primitive values still have precise asn1parse diagnostics."""
import pytest

from test_r1_der_extensions import tlv


@pytest.mark.parametrize("der,expected", [
    (tlv(6), "OBJECT            :BAD OBJECT:[]"),
    (tlv(6, b"\x80\x01"), "OBJECT            :BAD OBJECT:[8001]"),
    (tlv(6, b"\x2a\x80"), "OBJECT            :BAD OBJECT:[2A80]"),
    (tlv(1), "BOOLEAN           :BAD BOOLEAN:[]"),
    (tlv(1, b"\x01\x02"), "BOOLEAN           :BAD BOOLEAN:1:[0102]"),
    (tlv(2), "INTEGER           :BAD INTEGER:[]"),
    (tlv(2, b"\x00\x01"), "INTEGER           :BAD INTEGER:[0001]"),
    (tlv(10), "ENUMERATED        :BAD ENUMERATED:[]"),
    (tlv(10, b"\xff\xff"), "ENUMERATED        :BAD ENUMERATED:[FFFF]"),
    (tlv(10, b"\x00"), "ENUMERATED        :00"),
    (tlv(10, b"\xff"), "ENUMERATED        :-01"),
    (tlv(4), "OCTET STRING"),
    (tlv(4, b"a\t\r\nb"), "OCTET STRING      :a\t\nb"),
    (bytes.fromhex("df1f00"), "priv [ 31 ]"),
    (bytes.fromhex("5f2000"), "appl [ 32 ]"),
    (bytes.fromhex("1f2000"), "<ASN1 32>"),
])
def test_parser_primitive_diagnostics(run_cli, tmp_path, der, expected):
    path = tmp_path / "value.der"
    path.write_bytes(der)
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path))
    assert result.exit_code == 0, result.stderr
    assert expected in result.stdout


@pytest.mark.parametrize("der,message", [
    (bytes.fromhex("1f80"), "header too long"),
    (bytes.fromhex("1f818181818100"), "header too long"),
    (bytes.fromhex("0480"), "header too long"),
    (bytes.fromhex("0489010000000000000000"), "header too long"),
    (bytes.fromhex("04817f41"), "too long"),
])
def test_parser_bad_headers(run_cli, tmp_path, der, message):
    path = tmp_path / "bad.der"
    path.write_bytes(der)
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path))
    assert result.exit_code == 1
    assert "Error in encoding" in result.stdout
    assert message in result.stderr


@pytest.mark.parametrize("raw", [
    b"\xc2", b"\xc2A", b"\xc0\x80", b"\xe2\x82", b"\xe2A\x80", b"\xe2\x82A",
    b"\xe0\x80\x80", b"\xed\xa0\x80", b"\xf0\x90\x80", b"\xf0A\x80\x80",
    b"\xf0\x90A\x80", b"\xf0\x90\x80A", b"\xf0\x80\x80\x80", b"\xf4\x90\x80\x80",
    b"\x80", b"\xff", b"\xf8\x80\x80\x80\x80",
])
def test_invalid_utf8_item_printing(run_cli, tmp_path, raw):
    path = tmp_path / "string.der"
    path.write_bytes(tlv(12, raw))
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path), "-item", "ASN1_UTF8STRING")
    assert result.exit_code == 0
    # The template printer emits its field label before string conversion fails.
    assert result.stdout == "ASN1_UTF8STRING: \n"
