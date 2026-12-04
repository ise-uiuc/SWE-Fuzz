"""Excluded subtrees must report syntax and min/max errors before matching."""
import pytest

from test_r1_der_extensions import seq, exp, tlv, DN
from test_r1_verify import chain, verify


SMTP = bytes.fromhex("06082b06010505070809")
OTHER = bytes.fromhex("06032a0304")


@pytest.mark.parametrize("excluded,base,name,bounds,code,message", [
    (True, tlv(0x82, b"example.test"), tlv(0x82, b"www.example.test"), tlv(0x80, b"\x01"), 49, "name constraints minimum and maximum not supported"),
    (True, tlv(0x82, b"example.test"), tlv(0x82, b"www.example.test"), tlv(0x81, b"\x01"), 49, "name constraints minimum and maximum not supported"),
    (True, tlv(0x81, b"example.test"), tlv(0x81, b"missing-at"), b"", 53, "unsupported or invalid name syntax"),
    (True, tlv(0x86, b"example.test"), tlv(0x86, b"urn:missing-host"), b"", 53, "unsupported or invalid name syntax"),
    (True, tlv(0x87, bytes(8)), tlv(0x87, bytes(5)), b"", 53, "unsupported or invalid name syntax"),
    (False, tlv(0x87, bytes(8)), tlv(0x87, bytes(16)), b"", 47, "permitted subtree violation"),
    (False, tlv(0x86, b"example.test"), tlv(0x86, b"https://different.test"), b"", 47, "permitted subtree violation"),
    (False, tlv(0x86, b".example.test"), tlv(0x86, b"https://www.another.test"), b"", 47, "permitted subtree violation"),
    (False, tlv(0x81, b"example.test"), tlv(0x81, b"a@another.test"), b"", 47, "permitted subtree violation"),
    (False, tlv(0x81, b"x\x00@example.test"), tlv(0x81, b"xy@example.test"), b"", 53, "unsupported or invalid name syntax"),
    (False, tlv(0x81, b"xy@example.test"), tlv(0x81, b"x\x00@example.test"), b"", 53, "unsupported or invalid name syntax"),
    (True, tlv(0x81, b".example.test"), tlv(0x81, b"a@x"), b"", 0, "OK"),
    (False, exp(4, seq()), tlv(0x82, b"example.test"), b"", 0, "OK"),
    (False, exp(4, DN), tlv(0x82, b"example.test"), b"", 47, "permitted subtree violation"),
    (True, tlv(0xa0, OTHER + exp(0, tlv(12, b"x"))), tlv(0xa0, SMTP + exp(0, tlv(12, b"a@example.test"))), b"", 0, "OK"),
    (True, tlv(0xa0, OTHER + exp(0, tlv(12, b"x"))), tlv(0xa0, OTHER + exp(0, tlv(12, b"x"))), b"", 51, "unsupported name constraint type"),
])
def test_name_constraint_edge_matching(run_cli, tmp_path, excluded, base, name, bounds, code, message):
    constraints = seq(exp(1 if excluded else 0, seq(base, bounds)))
    root, middle, leaf = chain(run_cli, tmp_path,
        middle_extra="nameConstraints=critical,DER:" + constraints.hex() + "\n",
        leaf_extra="subjectAltName=DER:" + seq(name).hex() + "\n")
    result = verify(run_cli, root, middle, leaf)
    assert result.exit_code == (2 if code else 0), result.stderr
    if code:
        assert f"error {code} at 0 depth lookup: {message}\n" in result.stderr
    else:
        assert result.stdout == str(leaf[0]) + ": OK\n"

