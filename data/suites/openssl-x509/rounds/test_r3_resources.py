"""RFC 3779 inheritance, canonicality, AFI/SAFI printers, and SXNET."""
import pytest

from test_r1_x509 import cert, ok
from test_r1_verify import chain, verify
from test_r1_der_extensions import seq, tlv, exp
from test_r2_asn1_templates import integer
from test_r2_extension_config import request


@pytest.mark.parametrize("value,expected", [
    ("-1:Negative,0x100:Hex", "Zone: 256, User: Hex"),
    ("999999999999999999999999:Large", "Zone: 999999999999999999999999, User: Large"),
])
def test_sxnet_config(run_cli, tmp_path, value, expected):
    result, path = request(run_cli, tmp_path, "SXNetID=" + value + "\n")
    assert result.exit_code == 0, result.stderr
    text = ok(run_cli, "req", "-in", path, "-noout", "-text").stdout
    assert "Version: 1 (0x0)" in text
    assert expected in text


@pytest.mark.parametrize("value,message", [
    ("1", "invalid null argument"),
])
def test_sxnet_invalid_config(run_cli, tmp_path, value, message):
    result, _ = request(run_cli, tmp_path, "SXNetID=" + value + "\n")
    assert result.exit_code == 1
    assert message in result.stderr.lower()


@pytest.mark.parametrize("version,expected", [
    (-1, "Version: 0 (0xFFFFFFFFFFFFFFFF)"),
    (-2**63-1, "Version: <unsupported>"),
])
def test_sxnet_der_versions(run_cli, tmp_path, version, expected):
    der = seq(integer(version), seq(seq(integer(42), tlv(4, b"a\x00b"))))
    path, _ = cert(run_cli, tmp_path, "sample", "SXNetID=DER:" + der.hex())
    text = ok(run_cli, "x509", "-in", path, "-noout", "-text").stdout
    assert expected in text
    assert "Zone: 42, User: a.b" in text


@pytest.mark.parametrize("safi,label", [(1, "Unicast"), (2, "Multicast"), (3, "Unicast/Multicast"),
    (4, "MPLS"), (64, "Tunnel"), (65, "VPLS"), (66, "BGP MDT"), (128, "MPLS-labeled VPN"), (99, "Unknown SAFI 99")])
def test_rfc3779_safi_labels(run_cli, tmp_path, safi, label):
    der = seq(seq(tlv(4, bytes([0, 1, safi])), seq(tlv(3, b"\x00\xc0\x00\x02"))))
    result, path = request(run_cli, tmp_path, "sbgp-ipAddrBlock=DER:" + der.hex() + "\n")
    assert result.exit_code == 0, result.stderr
    text = ok(run_cli, "req", "-in", path, "-noout", "-text").stdout
    assert "IPv4 (" + label + "):" in text
    assert "192.0.2.0/24" in text


@pytest.mark.parametrize("afi,bits,expected", [
    (b"\x00\x03", b"\x04\xab\xc0", "Unknown AFI 3:\n                      ab:c0[4]/12"),
    (b"\x00", b"\x00", "Unknown AFI 0:"),
    (b"\x00\x02", b"\x00" + bytes(16), "::/128"),
])
def test_rfc3779_unusual_address_printers(run_cli, tmp_path, afi, bits, expected):
    der = seq(seq(tlv(4, afi), seq(tlv(3, bits))))
    result, path = request(run_cli, tmp_path, "sbgp-ipAddrBlock=DER:" + der.hex() + "\n")
    assert result.exit_code == 0, result.stderr
    text = ok(run_cli, "req", "-in", path, "-text", "-noout").stdout
    assert expected in text, text


@pytest.mark.parametrize("kind,root_value,middle_value,leaf_value,code", [
    ("sbgp-ipAddrBlock", "", "", "IPv4:192.0.2.0/24", 2),
    ("sbgp-ipAddrBlock", "IPv4:0.0.0.0/0", "", "IPv4:inherit", 0),
    ("sbgp-ipAddrBlock", "IPv4:0.0.0.0/0", "IPv6:2001:db8::/32", "IPv4:inherit", 0),
    ("sbgp-ipAddrBlock", "IPv4:0.0.0.0/0", "IPv6:2001:db8::/32", "IPv4:192.0.2.0/24", 2),
    ("sbgp-ipAddrBlock", "IPv4:inherit", "IPv4:inherit", "IPv4:inherit", 2),
    ("sbgp-ipAddrBlock", "", "", "IPv4:inherit", 0),
    ("sbgp-autonomousSysNum", "", "", "AS:64500", 2),
    ("sbgp-autonomousSysNum", "AS:1-65535", "", "AS:inherit", 0),
    ("sbgp-autonomousSysNum", "AS:1-65535", "RDI:1-1000", "AS:64500", 2),
    ("sbgp-autonomousSysNum", "RDI:1-1000", "AS:1-65535", "RDI:50", 2),
    ("sbgp-autonomousSysNum", "AS:inherit", "AS:inherit", "AS:inherit", 2),
    ("sbgp-autonomousSysNum", "RDI:inherit", "RDI:inherit", "RDI:inherit", 2),
    ("sbgp-autonomousSysNum", "", "", "RDI:inherit", 0),
])
def test_rfc3779_inheritance_path(run_cli, tmp_path, kind, root_value, middle_value, leaf_value, code):
    def ext(value):
        return kind + "=" + value + "\n" if value else ""
    root, middle, leaf = chain(run_cli, tmp_path, root_extra=ext(root_value),
                               middle_extra=ext(middle_value), leaf_extra=ext(leaf_value))
    result = verify(run_cli, root, middle, leaf)
    assert result.exit_code == code, result.stderr
    if code:
        assert "RFC 3779 resource not subset of parent's resources" in result.stderr
    else:
        assert result.stdout == str(leaf[0]) + ": OK\n"


@pytest.mark.parametrize("kind,der,message", [
    ("sbgp-autonomousSysNum", seq(exp(0, seq(integer(2), integer(1)))), "invalid or inconsistent certificate extension"),
    ("sbgp-autonomousSysNum", seq(exp(0, seq(seq(integer(10), integer(5))))), "invalid or inconsistent certificate extension"),
    ("sbgp-autonomousSysNum", seq(exp(1, seq(integer(-1)))), "RFC 3779 resource not subset of parent's resources"),
    ("sbgp-ipAddrBlock", seq(seq(tlv(4, b"\x00\x01"), seq(tlv(3, b"\x00\xc0"), tlv(3, b"\x00\xc0")))), "invalid or inconsistent certificate extension"),
    ("sbgp-ipAddrBlock", seq(seq(tlv(4, b"\x00\x01"), seq())), "invalid or inconsistent certificate extension"),
    ("sbgp-ipAddrBlock", seq(seq(tlv(4, b"\x00\x01"), seq(tlv(3, b"\x00" + bytes(5))))), "RFC 3779 resource not subset of parent's resources"),
])
def test_noncanonical_resource_der(run_cli, tmp_path, kind, der, message):
    root, middle, leaf = chain(run_cli, tmp_path, leaf_extra=kind + "=DER:" + der.hex() + "\n")
    result = verify(run_cli, root, middle, leaf)
    assert result.exit_code == 2
    assert message in result.stderr
