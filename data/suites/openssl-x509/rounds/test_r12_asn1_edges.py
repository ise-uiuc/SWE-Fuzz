"""Empty explicit values, nonminimal lengths, and failed time conversion."""
import pytest

from test_r1_der_extensions import seq, exp, tlv, OID, CN, aset
from test_r1_x509 import ok
from test_r3_printing import csr


@pytest.mark.parametrize("item,data,message", [
    ("RSA_PSS_PARAMS", seq(exp(0, b"")), "too small"),
    ("RSA_OAEP_PARAMS", seq(exp(1, b"")), "too small"),
    ("GENERAL_NAME", exp(4, b""), "too small"),
    ("NETSCAPE_CERT_SEQUENCE", seq(OID, exp(0, b"")), "too small"),
    ("ASN1_ANY", b"\x01", "header too long"),
])
def test_template_empty_explicit_field(run_cli, tmp_path, item, data, message):
    path = tmp_path / "bad.der"
    path.write_bytes(data)
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path), "-item", item)
    assert result.exit_code == 1
    assert "Error parsing item " + item + "\n" in result.stderr
    assert message in result.stderr


@pytest.mark.parametrize("tag,value", [
    (23, b""), (23, b"3001010000Z"),
    (24, b"203001010000Z"), (24, b"20300101000000+X000"),
    (24, b"20300101000000+00X0"),
])
def test_time_item_short_and_nondigit_offsets(run_cli, tmp_path, tag, value):
    path = tmp_path / "time.der"
    path.write_bytes(tlv(tag, value))
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path), "-item", "ASN1_TIME")
    if len(value) < (13 if tag == 23 else 15):
        assert result.exit_code == 1
        assert result.stdout == ""
        time_type = "utctime" if tag == 23 else "generalizedtime"
        assert "asn1_ex_c2i:" + time_type + " is too short:" in result.stderr
    else:
        assert result.exit_code == 0
        assert result.stdout == "ASN1_TIME: Bad time value"


@pytest.mark.parametrize("length", [b"\x81\x00", b"\x82\x00\x00", b"\x83\x00\x00\x00"])
def test_nonminimal_zero_length_is_accepted(run_cli, tmp_path, length):
    path = tmp_path / "null.der"
    path.write_bytes(b"\x05" + length)
    result = ok(run_cli, "asn1parse", "-inform", "DER", "-in", path, "-item", "ASN1_NULL")
    assert result.stdout == "ASN1_NULL: NULL\n"


@pytest.mark.parametrize("options,expected", [
    ("sep_comma_plus,nofname", "Alice"),
    ("RFC2253,dump_unknown", "1.2.3.4=#0C05416C696365"),
])
def test_name_field_suppression_and_unknown_oid_dump(run_cli, tmp_path, options, expected):
    name = seq(aset(seq(OID if "dump_unknown" in options else CN, tlv(12, b"Alice"))))
    path = csr(run_cli, tmp_path, name=name)
    result = ok(run_cli, "req", "-inform", "DER", "-in", path, "-subject", "-noout", "-nameopt", options)
    assert result.stdout == "subject=" + expected + "\n"

