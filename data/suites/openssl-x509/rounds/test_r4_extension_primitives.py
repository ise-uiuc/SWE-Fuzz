"""Direct GeneralName printers and RFC 3779 config canonicalization."""
import pytest

from test_r1_x509 import cert, ok
from test_r1_der_extensions import seq, tlv, exp, utf, OID, DN
from test_r2_extension_config import request


OTHER = [
    (bytes.fromhex("06082b06010505070809"), 12, "SmtpUTF8Mailbox"),
    (bytes.fromhex("06082b06010505070805"), 12, "XmppAddr"),
    (bytes.fromhex("06082b06010505070807"), 22, "SRVName"),
    (bytes.fromhex("060a2b060104018237140203"), 12, "UPN"),
    (bytes.fromhex("06082b06010505070808"), 12, "NAIRealm"),
]


@pytest.mark.parametrize("oid,tag,label", OTHER)
@pytest.mark.parametrize("value", [b"value", b""])
def test_general_name_registered_othername_printer(run_cli, tmp_path, oid, tag, label, value):
    name = tlv(0xa0, oid + exp(0, tlv(tag, value)))
    result, path = request(run_cli, tmp_path, "issuedOnBehalfOf=DER:" + name.hex())
    assert result.exit_code == 0, result.stderr
    text = ok(run_cli, "req", "-in", path, "-noout", "-text").stdout
    assert "othername:" + label + ":" + value.decode() + "\n" in text


@pytest.mark.parametrize("name,expected", [
    (tlv(0xa0, OID + exp(0, utf("value"))), "othername:<unsupported>"),
    (tlv(0xa0, OTHER[0][0] + exp(0, tlv(22, b"value"))), "othername:<unsupported>"),
    (tlv(0xa0, OTHER[2][0] + exp(0, utf("value"))), "othername:<unsupported>"),
    (tlv(0xa3, seq()), "X400Name:<unsupported>"),
    (tlv(0xa5, exp(1, utf("party"))), "EdiPartyName:<unsupported>"),
    (tlv(0x81, b"user@example.test"), "email:user@example.test"),
    (tlv(0x86, b"https://example.test"), "URI:https://example.test"),
    (exp(4, DN), "DirName:CN = Alice"),
    (tlv(0x87, bytes.fromhex("c0000201")), "IP Address:192.0.2.1"),
    (tlv(0x87, bytes.fromhex("20010db8000000000000000000000001")), "IP Address:2001:DB8:0:0:0:0:0:1"),
    (tlv(0x88, OID[2:]), "Registered ID:1.2.3.4"),
])
def test_general_name_choice_printer(run_cli, tmp_path, name, expected):
    result, path = request(run_cli, tmp_path, "issuedOnBehalfOf=DER:" + name.hex())
    assert result.exit_code == 0, result.stderr
    assert expected in ok(run_cli, "req", "-in", path, "-noout", "-text").stdout


@pytest.mark.parametrize("value,expected", [
    ("AS:12,AS:10,AS:11", "10-12"),
    ("AS:10,AS:11-20,AS:21-30,AS:50", "10-30\n                      50"),
    ("AS:10-20,AS:21,AS:22-30,AS:50-60", "10-30\n                      50-60"),
    ("RDI:3,RDI:1,RDI:2", "1-3"),
    ("AS:18446744073709551615,AS:18446744073709551616", "18446744073709551615-18446744073709551616"),
    ("AS:10-10", "10"),
    ("AS:10-20,AS:22-30", "10-20\n                      22-30"),
])
def test_as_resource_adjacency(run_cli, tmp_path, value, expected):
    result, path = request(run_cli, tmp_path, "sbgp-autonomousSysNum=" + value)
    assert result.exit_code == 0, result.stderr
    assert expected in ok(run_cli, "req", "-in", path, "-text", "-noout").stdout


@pytest.mark.parametrize("value", [
    "AS:10,AS:10", "AS:10-20,AS:15-30", "AS:10,AS:11,AS:11-20",
    "AS:10-20,AS:21,AS:22-30,AS:25-35", "RDI:10-20,RDI:20",
])
def test_as_resource_overlap_after_merge(run_cli, tmp_path, value):
    result, _ = request(run_cli, tmp_path, "sbgp-autonomousSysNum=" + value)
    assert result.exit_code == 1
    assert "extension value error" in result.stderr


@pytest.mark.parametrize("value,expected", [
    ("IPv4-SAFI:1:192.0.2.0/24", "IPv4 (Unicast):\n                      192.0.2.0/24"),
    ("IPv6-SAFI:0x02:2001:db8::/32", "IPv6 (Multicast):\n                      2001:db8::/32"),
    ("IPv4-SAFI:3:inherit", "IPv4 (Unicast/Multicast): inherit"),
    ("IPv4:192.0.2.0/25,IPv4:192.0.2.128/25", "192.0.2.0/24"),
    ("IPv4:192.0.2.1,IPv4:192.0.2.2-192.0.2.3,IPv4:192.0.2.5", "192.0.2.1-192.0.2.3"),
    ("IPv6:2001:db8::1", "2001:db8:0:0:0:0:0:1/128"),
])
def test_ip_resource_config(run_cli, tmp_path, value, expected):
    result, path = request(run_cli, tmp_path, "sbgp-ipAddrBlock=" + value)
    assert result.exit_code == 0, result.stderr
    assert expected in ok(run_cli, "req", "-in", path, "-text", "-noout").stdout


@pytest.mark.parametrize("value,message", [
    ("IPv4-SAFI:256:192.0.2.0/24", "invalid safi"),
    ("IPv6-SAFI:1;2001:db8::/32", "invalid safi"),
    ("IPv4:192.0.2.0/", "extension value error"),
    ("IPv4:192.0.2.0/24x", "extension value error"),
    ("IPv4:192.0.2.0-", "extension value error"),
    ("IPv4:192.0.2.0-192.0.2.3x", "extension value error"),
    ("IPv4:192.0.2.0-999.0.2.3", "invalid ipaddress"),
    ("IPv4:999.0.2.0/24", "invalid ipaddress"),
    ("IPv6:gggg::/32", "invalid ipaddress"),
    ("IPv4:192.0.2.0x", "extension value error"),
    ("IPv4:192.0.2.0/24,IPv4:inherit", "invalid inheritance"),
    ("IPv4:inherit,IPv4:192.0.2.0/24", "x509v3 lib"),
])
def test_ip_resource_config_errors(run_cli, tmp_path, value, message):
    result, _ = request(run_cli, tmp_path, "sbgp-ipAddrBlock=" + value)
    assert result.exit_code == 1
    assert message in result.stderr.lower()
