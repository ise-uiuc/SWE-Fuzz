"""Raw email constraint boundaries and ASN.1 times with omitted seconds."""
import pytest

from test_r1_der_extensions import seq, tlv, exp, utf
from test_r1_verify import chain, verify


@pytest.mark.parametrize("base,mailbox,code,message", [
    (b"exa\x00mple.test", "é@example.test", 2, "unsupported or invalid name syntax"),
    (b"", "é@example.test", 2, "permitted subtree violation"),
    (b"x" * 256 + b".test", "é@example.test", 2, "unspecified certificate verification error"),
    (b"." + b"x" * 256 + b".test", "é@example.test", 2, "unspecified certificate verification error"),
    (b"xn--.test", "é@example.test", 2, "permitted subtree violation"),
    (b".example.test", "é@sub..example.test", 0, ": OK"),
    (b".example.test", "@x", 2, "permitted subtree violation"),
])
def test_smtputf8_constraint_conversion_boundaries(run_cli, tmp_path, base, mailbox, code, message):
    nc = seq(exp(0, seq(tlv(0x81, base))))
    smtp = tlv(0xa0, bytes.fromhex("06082b06010505070809") + exp(0, utf(mailbox)))
    root, middle, leaf = chain(run_cli, tmp_path,
        middle_extra="nameConstraints=critical,DER:" + nc.hex() + "\n",
        leaf_extra="subjectAltName=DER:" + seq(smtp).hex() + "\n")
    result = verify(run_cli, root, middle, leaf)
    assert result.exit_code == code, result.stderr
    assert message in result.stderr + result.stdout


@pytest.mark.parametrize("tag,value,expected", [
    (23, "3001010000+0130", "ASN1_TIME: Dec 31 22:30:00 2029 GMT\n"),
    (23, "3001010000-0130", "ASN1_TIME: Jan  1 01:30:00 2030 GMT\n"),
    (24, "203001010000+0130", "ASN1_TIME: Dec 31 22:30:00 2029 GMT\n"),
    (24, "203001010000-0130", "ASN1_TIME: Jan  1 01:30:00 2030 GMT\n"),
    (24, "20300101000000.", "ASN1_TIME: Bad time value"),
])
def test_time_omitted_seconds_and_empty_fraction(run_cli, tmp_path, tag, value, expected):
    path = tmp_path / "time.der"
    path.write_bytes(tlv(tag, value.encode("ascii")))
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path), "-item", "ASN1_TIME")
    assert result.exit_code == 0, result.stderr
    assert result.stdout == expected
