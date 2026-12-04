"""Fixed-width ASN.1 integer boundaries and recursive template decoding."""
import pytest

from test_r1_der_extensions import tlv, seq, exp
from test_r2_asn1_templates import integer


@pytest.mark.parametrize("item", ["INT32", "UINT32", "ZINT32", "ZUINT32", "INT64", "UINT64", "ZINT64", "ZUINT64"])
def test_integer_empty_content_legacy_compatibility(run_cli, tmp_path, item):
    path = tmp_path / "integer.der"
    path.write_bytes(tlv(2))
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path), "-item", item)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == item + ": 0\n"


@pytest.mark.parametrize("item,value,message", [
    ("INT32", -2**31-1, "too small"),
    ("ZINT32", -2**31-1, "too small"),
    ("INT32", 2**31, "too large"),
    ("ZINT32", 2**31, "too large"),
    ("UINT32", -1, "illegal negative value"),
    ("ZUINT32", -1, "illegal negative value"),
    ("INT64", 2**63, "too large"),
    ("ZINT64", 2**63, "too large"),
    ("UINT64", -1, "illegal negative value"),
    ("ZUINT64", -1, "illegal negative value"),
    ("INT32", 2**64, "too large"),
    ("INT64", 2**64, "too large"),
])
def test_fixed_width_integer_range_rejection(run_cli, tmp_path, item, value, message):
    path = tmp_path / "integer.der"
    path.write_bytes(integer(value))
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path), "-item", item)
    assert result.exit_code == 1
    assert "Error parsing item " + item in result.stderr
    assert message in result.stderr


def test_recursive_safe_contents_template_depth_limit(run_cli, tmp_path):
    safe_contents_oid = bytes.fromhex("060b2a864886f70d010c0a0106")
    der = seq()
    for _ in range(40):
        der = seq(seq(safe_contents_oid, exp(0, der)))
    path = tmp_path / "bags.der"
    path.write_bytes(der)
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path), "-item", "PKCS12_SAFEBAGS")
    assert result.exit_code == 1
    assert "Error parsing item PKCS12_SAFEBAGS" in result.stderr
    assert "asn1_template_noexp_d2i:nested asn1 error" in result.stderr
