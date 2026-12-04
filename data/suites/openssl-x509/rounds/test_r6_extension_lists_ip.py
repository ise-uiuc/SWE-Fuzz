"""Extension-list grammar, address parsers, extraction, and constraint limits."""
import ipaddress

import pytest

from test_r1_x509 import cert, ok, key_file
from test_r1_verify import CA_EXT, LEAF_EXT, NOW
from test_r1_der_extensions import seq, tlv, exp
from test_r2_extension_config import request


@pytest.mark.parametrize("ip", [
    "1:2:3:4:5:6:7:8", "::1", "1::", "1::8", "::ffff:192.0.2.1",
    "1:2:3:4:5:6:192.0.2.1", "2001:DB8:abcd:1234:5678:90ab:cdef:1234",
])
def test_subject_alt_name_ip_encoding(run_cli, tmp_path, ip):
    result, path = request(run_cli, tmp_path, "subjectAltName=IP:" + ip + "\n")
    assert result.exit_code == 0, result.stderr
    parsed = ok(run_cli, "asn1parse", "-in", path).stdout
    expected = seq(tlv(0x87, ipaddress.ip_address(ip).packed))
    assert "[HEX DUMP]:" + expected.hex().upper() + "\n" in parsed


@pytest.mark.parametrize("ip", [
    "1:2:3", "1:2:3:4:5:6:7:8:9", "1::2::3", "1:2:3:4:5:6::7:8",
    "::::", "1:::2", "1:", ":1", "1:2:xyz:4::", "1:2:12345:4::",
    "1:2:3:4:5:6:7:192.0.2.1", "::192.0.2.1:1", "::999.0.2.1",
    "01.2.3.4", "1", "1.2", "1.2.3", "1.x.3.4", "1.2.x.4", "1.2.3.x", "1.2.3.4.5",
])
def test_subject_alt_name_bad_addresses(run_cli, tmp_path, ip):
    result, _ = request(run_cli, tmp_path, "subjectAltName=IP:" + ip + "\n")
    assert result.exit_code == 1
    assert "bad ip address" in result.stderr
    assert "value=" + ip in result.stderr


@pytest.mark.parametrize("ip", [
    "bad/255.255.255.0", "192.0.2.1/bad", "192.0.2.1/ffff:ffff::",
    "2001:db8::1/255.255.255.0", "2001:xyz::1/ffff:ffff::", "2001:db8::1/ffff:xyz::",
])
def test_name_constraint_bad_address_or_mask(run_cli, tmp_path, ip):
    result, _ = request(run_cli, tmp_path, "nameConstraints=permitted;IP:" + ip + "\n")
    assert result.exit_code == 1
    assert "bad ip address" in result.stderr
    assert "value=" + ip in result.stderr


@pytest.mark.parametrize("extension,message", [
    ("keyUsage=,digitalSignature", "invalid empty name"),
    ("keyUsage=digitalSignature,", "invalid empty name"),
    ("keyUsage=digitalSignature,,keyEncipherment", "invalid empty name"),
    ("basicConstraints=:TRUE", "invalid empty name"),
    ("basicConstraints=CA:,pathlen:1", "invalid null value"),
    ("basicConstraints=CA:", "invalid null value"),
    ("nameConstraints=permitted:DNS:example.test", "invalid syntax"),
    ("nameConstraints=excluded:DNS:example.test", "invalid syntax"),
    ("SXNetID=bogus:User", "error converting zone"),
    ("SXNetID=1:" + "x" * 65, "user too long"),
    ("SXNetID=1:One,1:Two", "duplicate zone id"),
])
def test_extension_list_empty_values_and_sxnet_limits(run_cli, tmp_path, extension, message):
    result, _ = request(run_cli, tmp_path, extension + "\n")
    assert result.exit_code == 1
    assert message in result.stderr.lower()


def test_extension_list_whitespace_is_trimmed(run_cli, tmp_path):
    result, path = request(run_cli, tmp_path, 'basicConstraints=" CA : TRUE , pathlen : 12 "\n')
    assert result.exit_code == 0, result.stderr
    text = ok(run_cli, "req", "-in", path, "-text", "-noout").stdout
    assert "CA:TRUE, pathlen:12" in text


@pytest.mark.parametrize("length", [0, 1, 3, 4, 5, 16, 17, 31])
def test_name_constraint_invalid_octet_lengths_still_print(run_cli, tmp_path, length):
    der = seq(exp(0, seq(tlv(0x87, bytes(length)))))
    path, _ = cert(run_cli, tmp_path, "constraints", "nameConstraints=DER:" + der.hex())
    text = ok(run_cli, "x509", "-in", path, "-text", "-noout").stdout
    part1 = 16 if length >= 16 else 4 if length >= 4 else length
    def render(n):
        if n == 4:
            return "0.0.0.0"
        if n == 16:
            return "0:0:0:0:0:0:0:0"
        return "<invalid length=" + str(n) + ">"
    assert "IP:" + render(part1) + "/" + render(length - part1) in text


def test_email_and_ocsp_uri_extraction_preserves_first_occurrence(run_cli, tmp_path):
    extensions = ("subjectAltName=email:z@example.test,email:a@example.test,email:z@example.test,DNS:example.test\n"
                  "authorityInfoAccess=OCSP;URI:http://z.test,OCSP;URI:http://a.test,"
                  "OCSP;URI:http://z.test,caIssuers;URI:http://ca.test,OCSP;DNS:example.test\n")
    path, _ = cert(run_cli, tmp_path, "extract", extensions,
                   subject="/CN=extract/emailAddress=z@example.test/emailAddress=a@example.test")
    result = ok(run_cli, "x509", "-in", path, "-noout", "-email", "-ocsp_uri")
    assert result.stdout == "z@example.test\na@example.test\nhttp://z.test\nhttp://a.test\n"


@pytest.mark.parametrize("value", [b"", b"a\x00b", b"a@example.test"])
def test_email_extraction_rejects_empty_and_nul_san(run_cli, tmp_path, value):
    der = seq(tlv(0x81, value), tlv(0x81, b"valid@example.test"))
    path, _ = cert(run_cli, tmp_path, "email", "subjectAltName=DER:" + der.hex())
    result = ok(run_cli, "x509", "-in", path, "-noout", "-email")
    expected = "a@example.test\nvalid@example.test\n" if value == b"a@example.test" else "valid@example.test\n"
    assert result.stdout == expected


def test_name_constraint_comparison_budget(run_cli, tmp_path):
    # (1024 SANs + one subject entry) * 1024 subtrees exceeds 2**20.
    subtrees = b"".join(seq(tlv(0x82, ("n" + str(i) + ".test").encode())) for i in range(1024))
    constraint = seq(tlv(0xa0, subtrees))
    root = cert(run_cli, tmp_path, "root", CA_EXT + "nameConstraints=critical,DER:" + constraint.hex() + "\n")
    sans = seq(*(tlv(0x82, ("n" + str(i) + ".test").encode()) for i in range(1024)))
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT + "subjectAltName=DER:" + sans.hex() + "\n", issuer=root, seed=2)
    result = run_cli("verify", "-no-CApath", "-no-CAstore", "-CAfile", str(root[0]),
                     "-attime", NOW, str(leaf[0]))
    assert result.exit_code == 2
    assert "error 1 at 0 depth lookup: unspecified certificate verification error" in result.stderr
