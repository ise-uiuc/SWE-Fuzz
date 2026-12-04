"""Verify real certificate chains with constrained names and resources."""
import pytest

from test_r1_x509 import cert, ok
from test_r1_verify import CA_EXT, LEAF_EXT, AKID, NOW, chain, verify
from test_r1_der_extensions import seq, tlv, exp, integer


@pytest.mark.parametrize("constraint,san,subject,message", [
    ("permitted;DNS:example.test", "DNS:EXAMPLE.TEST", None, ": OK"),
    ("permitted;DNS:example.test", "DNS:notexample.test", None, "permitted subtree violation"),
    ("permitted;DNS:example.test", "DNS:x", None, "permitted subtree violation"),
    ("permitted;DNS:example.test,permitted;DNS:other.test", "DNS:a.example.test,DNS:b.other.test", None, ": OK"),
    ("permitted;email:.example.test", "email:a@sub.example.test", None, ": OK"),
    ("permitted;email:.example.test", "email:a@example.test", None, "permitted subtree violation"),
    ("permitted;email:User@example.test", "email:user@example.test", None, "permitted subtree violation"),
    ("permitted;email:User@example.test", "email:User@EXAMPLE.TEST", None, ": OK"),
    ("permitted;email:long@example.test", "email:a@example.test", None, "permitted subtree violation"),
    ("permitted;email:@example.test", "email:any@example.test", None, ": OK"),
    ("permitted;email:example.test", "email:missing-at", None, "unsupported or invalid name syntax"),
    ("permitted;email:example.test", "DNS:example.test", "/CN=leaf/emailAddress=a@other.test", "permitted subtree violation"),
    ("permitted;email:example.test", "DNS:example.test", "/CN=leaf/emailAddress=a@example.test", ": OK"),
    ("permitted;URI:example.test", "URI:https://EXAMPLE.TEST:443/a", None, ": OK"),
    ("permitted;URI:example.test", "URI:https://sub.example.test", None, "permitted subtree violation"),
    ("permitted;URI:example.test", "URI:example.test/a", None, "unsupported or invalid name syntax"),
    ("permitted;URI:.example.test", "URI:https://example.test", None, "permitted subtree violation"),
    ("permitted;IP:2001:db8::/ffff:ffff::", "IP:192.0.2.1", None, "permitted subtree violation"),
    ("permitted;IP:192.0.2.0/255.255.255.0", "IP:2001:db8::1", None, "permitted subtree violation"),
    ("permitted;otherName:1.2.3.4;UTF8:x", "otherName:1.2.3.4;UTF8:x", None, "unsupported name constraint type"),
    ("permitted;RID:1.2.3.4", "RID:1.2.3.4", None, "unsupported name constraint type"),
])
def test_constraint_matching_edges(run_cli, tmp_path, constraint, san, subject, message):
    root, middle, leaf = chain(run_cli, tmp_path,
        middle_extra="nameConstraints=critical," + constraint + "\n",
        leaf_extra="subjectAltName=" + san + "\n", leaf_subject=subject)
    result = verify(run_cli, root, middle, leaf)
    assert result.exit_code == (0 if message == ": OK" else 2), result.stderr
    assert message in result.stdout + result.stderr


@pytest.mark.parametrize("base,value,kind,message", [
    ("example.test", "üser@example.test", "UTF8", ": OK"),
    ("EXAMPLE.TEST", "üser@example.test", "UTF8", ": OK"),
    ("example.test", "üser@other.test", "UTF8", "permitted subtree violation"),
    (".example.test", "üser@sub.example.test", "UTF8", "permitted subtree violation"),
    (".example.test", "üser@example.test", "UTF8", "permitted subtree violation"),
    ("xn--bcher-kva.test", "user@bücher.test", "UTF8", ": OK"),
    (".xn--bcher-kva.test", "user@sub.bücher.test", "UTF8", "permitted subtree violation"),
    ("example.test", "missing-at", "UTF8", "unsupported or invalid name syntax"),
    ("example.test", "user@example.test", "IA5", "unsupported or invalid name syntax"),
])
def test_international_email_constraints(run_cli, tmp_path, base, value, kind, message):
    # RFC 8398 id-on-SmtpUTF8Mailbox is 1.3.6.1.5.5.7.8.9.
    san = seq(tlv(0xa0, bytes.fromhex("06082b06010505070809") + exp(0, tlv(12 if kind == "UTF8" else 22, value.encode()))))
    root, middle, leaf = chain(run_cli, tmp_path,
        middle_extra="nameConstraints=critical,permitted;email:" + base + "\n",
        leaf_extra="subjectAltName=DER:" + san.hex() + "\n")
    result = verify(run_cli, root, middle, leaf)
    assert result.exit_code == (0 if message == ": OK" else 2), result.stderr
    assert message in result.stdout + result.stderr


@pytest.mark.parametrize("base,extra,san,message", [
    (tlv(0x82, b""), b"", "DNS:any.test", ": OK"),
    (tlv(0x82, b"example.test"), tlv(0x80, b"\x00"), "DNS:example.test", ": OK"),
    (tlv(0x82, b"example.test"), tlv(0x80, b"\x01"), "DNS:example.test", "name constraints minimum and maximum not supported"),
    (tlv(0x82, b"example.test"), tlv(0x81, b"\x00"), "DNS:example.test", "name constraints minimum and maximum not supported"),
    (tlv(0x82, b"example.test"), tlv(0x80, b"\xff"), "DNS:example.test", "name constraints minimum and maximum not supported"),
    (tlv(0x87, bytes(4)), b"", "IP:192.0.2.1", "unsupported or invalid name syntax"),
])
def test_der_subtree_bounds(run_cli, tmp_path, base, extra, san, message):
    nc = seq(tlv(0xa0, seq(base, extra)))
    root, middle, leaf = chain(run_cli, tmp_path,
        middle_extra="nameConstraints=critical,DER:" + nc.hex() + "\n",
        leaf_extra="subjectAltName=" + san + "\n")
    result = verify(run_cli, root, middle, leaf)
    assert result.exit_code == (0 if message == ": OK" else 2), result.stderr
    assert message in result.stdout + result.stderr


IP = "sbgp-ipAddrBlock="
AS = "sbgp-autonomousSysNum="
@pytest.mark.parametrize("root_ext,middle_ext,leaf_ext,message", [
    ("", "", AS + "AS:10\n", "RFC 3779 resource not subset of parent's resources"),
    (AS + "RDI:1-100\n", AS + "RDI:1-100\n", AS + "AS:10\n", "RFC 3779 resource not subset of parent's resources"),
    (AS + "AS:1-100\n", AS + "AS:1-100\n", AS + "RDI:10\n", "RFC 3779 resource not subset of parent's resources"),
    (AS + "AS:inherit\n", AS + "AS:inherit\n", AS + "AS:inherit\n", "RFC 3779 resource not subset of parent's resources"),
    (AS + "RDI:inherit\n", AS + "RDI:inherit\n", AS + "RDI:inherit\n", "RFC 3779 resource not subset of parent's resources"),
    (AS + "AS:1-100\n", "", AS + "AS:inherit\n", ": OK"),
    (AS + "RDI:1-100\n", "", AS + "RDI:inherit\n", ": OK"),
    (AS + "AS:1-100,RDI:1-100\n", AS + "AS:inherit,RDI:inherit\n", AS + "AS:10,RDI:10\n", ": OK"),
    ("", "", IP + "IPv4:192.0.2.0/24\n", "RFC 3779 resource not subset of parent's resources"),
    (IP + "IPv6:::/0\n", IP + "IPv6:::/0\n", IP + "IPv4:192.0.2.0/24\n", "RFC 3779 resource not subset of parent's resources"),
    (IP + "IPv6:::/0\n", IP + "IPv6:::/0\n", IP + "IPv4:inherit\n", ": OK"),
    (IP + "IPv4:0.0.0.0/0\n", "", IP + "IPv4:inherit\n", ": OK"),
    (IP + "IPv4:inherit\n", IP + "IPv4:inherit\n", IP + "IPv4:inherit\n", "RFC 3779 resource not subset of parent's resources"),
    (IP + "IPv4:0.0.0.0/0\n", IP + "IPv4:inherit\n", IP + "IPv4:192.0.2.0/24\n", ": OK"),
])
def test_resource_inheritance_and_absence(run_cli, tmp_path, root_ext, middle_ext, leaf_ext, message):
    root, middle, leaf = chain(run_cli, tmp_path, root_ext, middle_ext, leaf_ext)
    result = verify(run_cli, root, middle, leaf)
    assert result.exit_code == (0 if message == ": OK" else 2), result.stderr
    assert message in result.stdout + result.stderr


@pytest.mark.parametrize("subject", ["/CN=proxy", "/CN=leaf/CN=one/CN=two", "/CN=leaf+CN=proxy", "/CN=leaf/OU=proxy", "/CN=other/CN=proxy"])
def test_proxy_subject_rules(run_cli, tmp_path, subject):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    signer = cert(run_cli, tmp_path, "leaf", LEAF_EXT + "subjectKeyIdentifier=hash\n", issuer=root, seed=2)
    proxy = cert(run_cli, tmp_path, "proxy", "proxyCertInfo=critical,language:id-ppl-inheritAll\n" + AKID,
                 issuer=signer, subject=subject, seed=3)
    result = verify(run_cli, root, signer, proxy, "-allow_proxy_certs")
    assert result.exit_code == 2
    assert "proxy subject name violation" in result.stderr
