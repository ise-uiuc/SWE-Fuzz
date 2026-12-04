"""Exact CLI string escaping, universal retagging, and large OID encoding."""
import pytest

from test_r1_der_extensions import seq, aset, tlv, CN, utf
from test_r1_x509 import ok
from test_r3_printing import csr


@pytest.mark.parametrize("value,options,expected", [
    ("a,b+c;d<e>f", "RFC2253", r"CN=a\,b\+c\;d\<e\>f"),
    ('a"b', "RFC2253", r'CN=a\"b'),
    ("#hash", "RFC2253", r"CN=\#hash"),
    (" leading ", "RFC2253", r"CN=\ leading\ "),
    ("a\\b", "RFC2253", r"CN=a\\b"),
    ("a,b+c", "oneline", 'CN = "a,b+c"'),
    (" leading ", "oneline", 'CN = " leading "'),
    ("a\\b", "sep_comma_plus,sname,esc_ctrl", r"CN=a\\b"),
    ("a\\b", "sep_comma_plus,sname", "CN=a\\b"),
    ("a*(b)\x00", "sep_comma_plus,sname,esc_2254", r"CN=a\2A\28b\29\00"),
    ("é", "sep_comma_plus,sname,ignore_type", "CN=é"),
    ("é", "RFC2253,dump_all,-dump_der", "CN=#C3A9"),
    ("", "RFC2253", "CN="),
    ("", "RFC2253,dump_all,-dump_der", "CN=#"),
    ("", "RFC2253,dump_all", "CN=#0C00"),
])
def test_subject_escaping(run_cli, tmp_path, value, options, expected):
    path = csr(run_cli, tmp_path, name=seq(aset(seq(CN, utf(value)))))
    result = ok(run_cli, "req", "-inform", "DER", "-in", path, "-noout",
                "-subject", "-nameopt", options)
    assert result.stdout == "subject=" + expected + "\n"


@pytest.mark.parametrize("tag,raw,options,expected", [
    (30, b"\x00A\x00B", "RFC2253,ignore_type", r"CN=\00A\00B"),
    (28, bytes.fromhex("0001f600"), "RFC2253,-utf8", r"CN=\W0001F600"),
    (28, bytes.fromhex("0000000000000041"), "RFC2253,utf8", r"CN=\00A"),
])
def test_subject_wide_character_conversion(run_cli, tmp_path, tag, raw, options, expected):
    path = csr(run_cli, tmp_path, name=seq(aset(seq(CN, tlv(tag, raw)))))
    result = ok(run_cli, "req", "-inform", "DER", "-in", path, "-noout",
                "-subject", "-nameopt", options)
    assert result.stdout == "subject=" + expected + "\n"


@pytest.mark.parametrize("expression,der", [
    ("IMP:16U,OCTETSTRING:abc", bytes.fromhex("3003616263")),
    ("IMP:17U,OCTETSTRING:abc", bytes.fromhex("3103616263")),
    ("IMP:4U,UTF8:abc", bytes.fromhex("0403616263")),
    ("FORMAT:ASCII,UTF8:abc", bytes.fromhex("0c03616263")),
    ("FORMAT:ASCII,BITSTRING:abc", bytes.fromhex("030400616263")),
])
def test_generator_universal_tagging(run_cli, tmp_path, expression, der):
    output = tmp_path / "generated.der"
    ok(run_cli, "asn1parse", "-genstr", expression, "-out", output, "-noout")
    assert output.read_bytes() == der


@pytest.mark.parametrize("expression,message", [
    ("IMP,UTF8:abc", "unknown tag"),
    ("EXP,UTF8:abc", "unknown tag"),
    ("SEQWRAP," * 21 + "INT:1", "depth exceeded"),
    ("SETWRAP," * 21 + "INT:1", "depth exceeded"),
    ("BITWRAP," * 21 + "INT:1", "depth exceeded"),
    ("OCTWRAP," * 21 + "INT:1", "depth exceeded"),
    ("OID:-1.2.3", "illegal object"),
    ("OID:1x2.3", "invalid separator"),
])
def test_generator_additional_errors(run_cli, tmp_path, expression, message):
    config = tmp_path / "generator.cnf"
    config.write_text("asn1=" + expression + "\n")
    result = run_cli("asn1parse", "-genconf", str(config))
    assert result.exit_code == 1
    assert message.lower() in result.stderr.lower()


def base128(number):
    groups = [number & 127]
    while number >> 7:
        number >>= 7
        groups.append(128 | (number & 127))
    return bytes(reversed(groups))


@pytest.mark.parametrize("arcs", [
    [2, 10**80, 10**160, 1],
    [2, 10**80, 10**160, 10**240],
])
def test_oid_arcs_grow_temporary_bignum_buffer(run_cli, tmp_path, arcs):
    dotted = ".".join(map(str, arcs))
    output = tmp_path / "oid.der"
    ok(run_cli, "asn1parse", "-genstr", "OID:" + dotted, "-out", output, "-noout")
    expected = tlv(6, base128(arcs[0] * 40 + arcs[1]) + b"".join(base128(n) for n in arcs[2:]))
    assert output.read_bytes() == expected
    result = ok(run_cli, "asn1parse", "-inform", "DER", "-in", output)
    assert "OBJECT            :" + dotted + "\n" in result.stdout


def test_oid_spaces_as_arc_separators(run_cli, tmp_path):
    output = tmp_path / "oid.der"
    ok(run_cli, "asn1parse", "-genstr", "OID:1 2 3 4", "-out", output, "-noout")
    assert output.read_bytes() == bytes.fromhex("06032a0304")


@pytest.mark.parametrize("item,raw,code,expected", [
    ("LONG", b"", 1, "Error parsing item LONG"),
    ("LONG", b"\xff\x7f", 0, "LONG: -129\n"),
    ("LONG", b"\xff\xff", 1, "illegal padding"),
    ("LONG", b"\x00\x01", 1, "illegal padding"),
    ("ZLONG", b"", 1, "integer too large for long"),
])
def test_legacy_long_decoder_padding(run_cli, tmp_path, item, raw, code, expected):
    path = tmp_path / "integer.der"
    path.write_bytes(tlv(2, raw))
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path), "-item", item)
    assert result.exit_code == code
    if code:
        assert expected in result.stderr
    else:
        assert result.stdout == expected


@pytest.mark.parametrize("raw", [bytes.fromhex("00110000"), bytes.fromhex("ffffffff")])
def test_universal_string_invalid_codepoint_printing(run_cli, tmp_path, raw):
    path = tmp_path / "universal.der"
    path.write_bytes(tlv(28, raw))
    result = ok(run_cli, "asn1parse", "-inform", "DER", "-in", path, "-item", "ASN1_UNIVERSALSTRING")
    assert result.stdout == "ASN1_UNIVERSALSTRING: \n"


def test_missing_generator_section_has_empty_diagnostic(run_cli, tmp_path):
    config = tmp_path / "missing.cnf"
    config.write_text("asn1=SEQ:missing\n")
    result = run_cli("asn1parse", "-genconf", str(config))
    assert (result.exit_code, result.stdout, result.stderr) == (1, "", "")
