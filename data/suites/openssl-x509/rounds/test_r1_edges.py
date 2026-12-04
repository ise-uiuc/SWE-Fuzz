import base64

import pytest

from test_r1_x509 import cert, key_file, ok
from test_r1_verify import CA_EXT, LEAF_EXT, AKID, NOW, chain, verify
from test_r1_der_extensions import seq, aset, tlv, integer, utf, OID, DNS, ALGOR, ISSUER_SERIAL, OBJECT_DIGEST


@pytest.mark.parametrize("extensions,subject,message", [
    ("basicConstraints=critical,CA:FALSE,pathlen:1\n" + AKID, "/CN=leaf", "Path length invalid for non-CA cert"),
    ("basicConstraints=critical,CA:FALSE\nkeyUsage=keyCertSign\n" + AKID, "/CN=leaf", "Key usage keyCertSign invalid for non-CA cert"),
    ("basicConstraints=critical,CA:FALSE\nsubjectAltName=DER:3000\n" + AKID, "/CN=leaf", "Empty Subject Alternative Name extension"),
    ("basicConstraints=critical,CA:FALSE\nauthorityKeyIdentifier=none\n", "/CN=leaf", "Missing Authority Key Identifier"),
    ("basicConstraints=critical,CA:FALSE\nauthorityKeyIdentifier=DER:3000\n", "/CN=leaf", "Missing Authority Key Identifier"),
    ("basicConstraints=critical,CA:FALSE\nauthorityKeyIdentifier=DER:300382012a\n", "/CN=leaf", "unable to get local issuer certificate"),
    ("basicConstraints=critical,CA:FALSE\n" + AKID, "/", "Subject name empty"),
    ("basicConstraints=critical,CA:FALSE\nsubjectAltName=DNS:example.test\n" + AKID, "/", ": OK"),
    ("basicConstraints=critical,CA:FALSE\nauthorityKeyIdentifier=critical,keyid:always\n", "/CN=leaf", "unhandled critical extension"),
    (LEAF_EXT + "subjectKeyIdentifier=critical,hash\n", "/CN=leaf", "unhandled critical extension"),
])
def test_strict_leaf_extensions(run_cli, tmp_path, extensions, subject, message):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", extensions, issuer=root, subject=subject, seed=3, serial=42)
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore",
                     "-x509_strict", "-attime", NOW, str(leaf[0]))
    assert result.exit_code == (0 if message == ": OK" else 2)
    assert message in result.stderr + result.stdout


@pytest.mark.parametrize("middle_ext,message", [
    ("basicConstraints=CA:TRUE\nkeyUsage=keyCertSign\nsubjectKeyIdentifier=hash\n", ": OK"),
    ("basicConstraints=critical,CA:TRUE\nsubjectKeyIdentifier=hash\n", "CA cert does not include key usage extension"),
    ("basicConstraints=critical,CA:TRUE\nkeyUsage=keyCertSign\nsubjectKeyIdentifier=none\n", "Missing Subject Key Identifier"),
    ("basicConstraints=critical,CA:FALSE\nkeyUsage=digitalSignature\n", "invalid CA certificate"),
])
def test_strict_issuer_extensions(run_cli, tmp_path, middle_ext, message):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    middle = cert(run_cli, tmp_path, "middle", middle_ext + AKID, issuer=root, seed=2, serial=2)
    leaf = cert(run_cli, tmp_path, "leaf", "basicConstraints=CA:FALSE\nkeyUsage=digitalSignature\nauthorityKeyIdentifier=issuer:always\n", issuer=middle, seed=3, serial=3)
    result = verify(run_cli, root, middle, leaf, "-x509_strict")
    assert result.exit_code == (0 if message == ": OK" else 2)
    assert message in result.stderr + result.stdout


@pytest.mark.parametrize("leaf_resources,code", [
    ("sbgp-ipAddrBlock=IPv4:192.0.2.1/32,IPv6:2001:db8::1/128\nsbgp-autonomousSysNum=AS:64500,RDI:150\n", 0),
    ("sbgp-ipAddrBlock=IPv4:inherit,IPv6:inherit\nsbgp-autonomousSysNum=AS:inherit,RDI:inherit\n", 0),
    ("sbgp-ipAddrBlock=IPv4:198.51.100.0/24\n", 2),
    ("sbgp-ipAddrBlock=IPv6:2001:db9::/32\n", 2),
    ("sbgp-autonomousSysNum=AS:65000\n", 2),
    ("sbgp-autonomousSysNum=RDI:999\n", 2),
])
def test_rfc3779_resource_paths(run_cli, tmp_path, leaf_resources, code):
    root, middle, leaf = chain(run_cli, tmp_path,
        root_extra="sbgp-ipAddrBlock=IPv4:0.0.0.0/0,IPv6:::/0\nsbgp-autonomousSysNum=AS:1-65535,RDI:1-1000\n",
        middle_extra="sbgp-ipAddrBlock=IPv4:192.0.2.0/24,IPv6:2001:db8::/32\nsbgp-autonomousSysNum=AS:64496-64510,RDI:100-200\n",
        leaf_extra=leaf_resources)
    result = verify(run_cli, root, middle, leaf)
    assert result.exit_code == code, result.stderr
    assert (": OK" if code == 0 else "RFC 3779 resource not subset of parent's resources") in result.stderr + result.stdout


@pytest.mark.parametrize("allow,code", [(False, 2), (True, 0)])
def test_proxy_certificate_chain(run_cli, tmp_path, allow, code):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT + "subjectKeyIdentifier=hash\n", issuer=root, seed=2, serial=2)
    proxy = cert(run_cli, tmp_path, "proxy", "proxyCertInfo=critical,language:id-ppl-inheritAll,pathlen:1\n" + AKID,
                 issuer=leaf, subject="/CN=leaf/CN=proxy", seed=3, serial=3)
    result = run_cli("verify", "-CAfile", str(root[0]), "-untrusted", str(leaf[0]), "-attime", NOW,
                     *(["-allow_proxy_certs"] if allow else []), str(proxy[0]))
    assert result.exit_code == code, result.stderr
    assert (": OK" if allow else "proxy certificates not allowed, please set the appropriate flag") in result.stdout + result.stderr


@pytest.mark.parametrize("issuer_v2", [False, True])
def test_attribute_certificate_item(run_cli, tmp_path, issuer_v2):
    holder = seq(tlv(0xa0, ISSUER_SERIAL[2:]), tlv(0xa1, DNS))
    issuer = tlv(0xa0, seq(DNS) + tlv(0xa0, ISSUER_SERIAL[2:])) if issuer_v2 else seq(DNS)
    attributes = seq(seq(OID, aset(utf("Role"))))
    validity = seq(tlv(24, b"20200101000000Z"), tlv(24, b"20490101000000Z"))
    info = seq(integer(1), holder, issuer, ALGOR, integer(42), validity, attributes, tlv(3, b"\x00\x80"))
    path = tmp_path / "attribute.der"
    path.write_bytes(seq(info, ALGOR, tlv(3, b"\x00\xab")))
    result = ok(run_cli, "asn1parse", "-inform", "DER", "-in", path, "-item", "X509_ACERT")
    assert "serialNumber: 42" in result.stdout
    assert "Role" in result.stdout
    assert "Jan  1 00:00:00 2049 GMT" in result.stdout


@pytest.mark.parametrize("encoded,message", [
    ("30800201010000", "INTEGER           :01"),
    ("24800401410401420000", "OCTET STRING"),
    ("03020080", "80"),
    ("1b054142004344", "41 42 00 43 44"),
    ("04050001020304", "00 01 02 03 04"),
])
def test_parser_dump_modes(run_cli, tmp_path, encoded, message):
    path = tmp_path / "value.der"
    path.write_bytes(bytes.fromhex(encoded))
    result = ok(run_cli, "asn1parse", "-inform", "DER", "-in", path, "-dump", "-i")
    assert message in result.stdout
    short = ok(run_cli, "asn1parse", "-inform", "DER", "-in", path, "-dlimit", "1")
    assert "Error in encoding" not in short.stdout


@pytest.mark.parametrize("item,der,expected", [
    ("ASN1_SEQUENCE_ANY", bytes.fromhex("30800201010101ff0000"), "TRUE"),
    ("ASN1_OCTET_STRING_NDEF", bytes.fromhex("24800401410401420000"), "41 42"),
    ("GENERAL_NAME", tlv(0xa4, bytes.fromhex("300e310c300a06035504030c03426f62")), "CN=Bob"),
    ("ASN1_ANY", seq(integer(42)), "INTEGER           :2A"),
    ("ASN1_TIME", tlv(23, b"500101000000Z"), "Jan  1 00:00:00 1950 GMT"),
    ("ASN1_TIME", tlv(24, b"20000101013000+0130"), "Jan  1 00:00:00 2000 GMT"),
    ("ASN1_TIME", tlv(24, b"20000101000000.123Z"), "Jan  1 00:00:00.123 2000 GMT"),
    ("INT64", bytes.fromhex("0200"), "0"),
    ("UINT32", bytes.fromhex("0200"), "0"),
    ("LONG", bytes.fromhex("020101"), "1"),
])
def test_additional_items(run_cli, tmp_path, item, der, expected):
    path = tmp_path / "value.der"
    path.write_bytes(der)
    result = ok(run_cli, "asn1parse", "-inform", "DER", "-in", path, "-item", item)
    assert expected in result.stdout


@pytest.mark.parametrize("der", [b"", b"\x30", bytes.fromhex("30820100"), bytes.fromhex("30800201010000"),
                                bytes.fromhex("3088ffffffffffffffff"), b"\x30\x82\x00\x01\x00"])
def test_truncated_certificate_file(run_cli, tmp_path, der):
    path = tmp_path / "bad.der"
    path.write_bytes(der)
    result = run_cli("x509", "-inform", "DER", "-in", str(path), "-noout", "-text")
    assert result.exit_code == 1
    assert "Could not find or decode certificate" in result.stderr


@pytest.mark.parametrize("oid", ["3.1", "1.40.1", "1..2", "1.2.", "1.-2.3", "1.2.x", "", "1"])
def test_invalid_oid_generator(run_cli, oid):
    result = run_cli("asn1parse", "-genstr", "OID:" + oid)
    if oid in ("1..2", "1.2."):
        assert result.exit_code == 0
        assert ("OBJECT            :1.0.2" if oid == "1..2" else "OBJECT            :ISO Member Body") in result.stdout
        return
    assert result.exit_code == 1
    assert "illegal object" in result.stderr


def test_oid_large_arcs_and_custom_name(run_cli, tmp_path):
    path = tmp_path / "oid.der"
    ok(run_cli, "asn1parse", "-genstr", "OID:2.999999999999999999999999999999.123456789012345678901234567890", "-out", path)
    result = ok(run_cli, "asn1parse", "-inform", "DER", "-in", path)
    assert "2.999999999999999999999999999999.123456789012345678901234567890" in result.stdout
    names = tmp_path / "oids"
    names.write_text("1.2.3.4 customOID Custom Object Name\n")
    result = ok(run_cli, "asn1parse", "-oid", names, "-genstr", "OID:1.2.3.4")
    assert "OBJECT            :Custom Object Name" in result.stdout
