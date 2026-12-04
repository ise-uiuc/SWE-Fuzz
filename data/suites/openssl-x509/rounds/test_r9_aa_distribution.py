"""Inline GeneralName configuration for an attribute-authority CRL point."""
import pytest

from test_r2_extension_config import request
from test_r1_x509 import ok
from test_r1_der_extensions import seq, tlv, exp


@pytest.mark.parametrize("name,der,label", [
    ("URI:http://crl.example.test/aa", tlv(0x86, b"http://crl.example.test/aa"), "URI:http://crl.example.test/aa"),
    ("DNS:crl.example.test", tlv(0x82, b"crl.example.test"), "DNS:crl.example.test"),
    ("IP:192.0.2.1", tlv(0x87, bytes([192, 0, 2, 1])), "IP Address:192.0.2.1"),
])
def test_aa_distribution_inline_name(run_cli, tmp_path, name, der, label):
    result, path = request(run_cli, tmp_path, "aAissuingDistributionPoint=" + name + "\n")
    assert result.exit_code == 0, result.stderr
    text = ok(run_cli, "req", "-in", path, "-text", "-noout").stdout
    assert "Full Name:\n" in text
    assert label in text
    parsed = ok(run_cli, "asn1parse", "-in", path).stdout
    assert "[HEX DUMP]:" + seq(exp(0, tlv(0xa0, der))).hex().upper() + "\n" in parsed


@pytest.mark.parametrize("name,message", [("badtype:value", "unsupported option"),
                                         ("IP:999.0.0.1", "bad ip address"),
                                         ("dirName:missing", "section not found")])
def test_aa_distribution_inline_invalid_name(run_cli, tmp_path, name, message):
    result, _ = request(run_cli, tmp_path, "aAissuingDistributionPoint=" + name + "\n")
    assert result.exit_code == 1
    assert message in result.stderr
