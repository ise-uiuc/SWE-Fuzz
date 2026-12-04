"""Recursion limits, multi-string class checking, and generator UTF-8 errors."""
import pytest

from test_r1_der_extensions import tlv, seq, aset, OID
from test_r2_asn1_templates import integer


def test_parser_recursion_limit(run_cli, tmp_path):
    data = integer(1)
    for _ in range(130):
        data = seq(data)
    path = tmp_path / "deep.der"
    path.write_bytes(data)
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path))
    assert result.exit_code == 1
    assert "BAD RECURSION DEPTH\n" in result.stdout


@pytest.mark.parametrize("item,data,message", [
    ("DIRECTORYSTRING", tlv(0x82, b"x"), "mstring not universal"),
    ("DIRECTORYSTRING", tlv(2, b"\x01"), "mstring wrong tag"),
    ("DISPLAYTEXT", tlv(4, b"x"), "mstring wrong tag"),
    ("ASN1_PRINTABLE", bytes.fromhex("1f200141"), "mstring wrong tag"),
    ("DIRECTORYSTRING", b"\x0c\x81", "header too long"),
    ("BASIC_CONSTRAINTS", tlv(0x10, tlv(1, b"\xff")), "sequence not constructed"),
    ("GENERAL_NAME", tlv(0x89, b"x"), "no matching choice type"),
    ("GENERAL_NAME", tlv(0xa4, seq(aset(seq(OID, tlv(2, b"\x01"))))), "mstring wrong tag"),
    ("GENERAL_NAMES", seq(tlv(0x89, b"x")), "no matching choice type"),
    ("X509_ATTRIBUTE", seq(OID, aset(tlv(2))), "illegal zero content"),
    ("X509_ALGORS", seq(seq()), "field missing"),
    ("POLICYINFO", seq(OID, seq(seq(OID))), "field missing"),
])
def test_template_structural_errors(run_cli, tmp_path, item, data, message):
    path = tmp_path / "value.der"
    path.write_bytes(data)
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path), "-item", item)
    assert result.exit_code == 1
    assert message in result.stderr.lower()


@pytest.mark.parametrize("raw", [b"\xc0\x80", b"\xc2", b"\xe0\x80\x80", b"\xed\xa0\x80",
                                   b"\xf4\x90\x80\x80", b"\xff"])
def test_generator_invalid_utf8_config_value(run_cli, tmp_path, raw):
    config = tmp_path / "gen.cnf"
    config.write_bytes(b"asn1=FORMAT:UTF8,UTF8:" + raw + b"\n")
    result = run_cli("asn1parse", "-genconf", str(config))
    assert result.exit_code == 1
    assert "invalid utf8string" in result.stderr.lower()


@pytest.mark.parametrize("expression,message", [
    ("INT,INT:1", "missing value"),
    ("EXP:-1,INT:1", "invalid number"),
    ("IMP:-1,INT:1", "invalid number"),
    ("FORMAT:BITLIST,BITSTRING:-1", "invalid number"),
    ("FORMAT:BITLIST,BITSTRING:1,,2", "list error"),
])
def test_generator_modifier_errors(run_cli, expression, message):
    result = run_cli("asn1parse", "-genstr", expression)
    assert result.exit_code == 1
    assert message in result.stderr.lower()
