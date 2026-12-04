"""Section syntax, copying, and lesser used X509v3 codecs."""
import pytest

from test_r1_x509 import cert, key_file, ok
from test_r1_der_extensions import seq, tlv
from test_r2_asn1_templates import integer


def request(run_cli, directory, extensions):
    conf = directory / "request.cnf"
    conf.write_text("[req]\ndistinguished_name=dn\nreq_extensions=ext\n[dn]\n[ext]\n" + extensions)
    output = directory / "request.pem"
    result = run_cli("req", "-new", "-key", str(key_file(directory)), "-subj", "/CN=sample", "-config", str(conf), "-out", str(output))
    return result, output


@pytest.mark.parametrize("extension,message", [
    ("SXNetID=1:alice,2:bob\n", "Zone: 2, User: bob"),
    ("SXNetID=-1:negative,0:zero\n", "Zone: -1, User: negative"),
    ("SXNetID=DER:" + seq(integer(2**63-1), seq()).hex() + "\n", "Version: <unsupported>"),
    ("SXNetID=DER:" + seq(integer(2**64), seq()).hex() + "\n", "Version: <unsupported>"),
    ("subjectSignTool=CLI signer\n", "CLI signer"),
    ("tlsfeature=@features\n[features]\nfirst=status_request\nsecond=65535\n", "status_request, 65535"),
    ("basicAttConstraints=authority:TRUE,pathlen:0\n", "authority:TRUE, pathlen:0"),
    ("extendedKeyUsage=msSGC,nsSGC,DVCS,anyExtendedKeyUsage\n", "Any Extended Key Usage"),
    ("crlDistributionPoints=point\n[point]\nrelativename=rdn\nreasons=unused,keyCompromise,CACompromise,affiliationChanged,superseded,cessationOfOperation,certificateHold,privilegeWithdrawn,AACompromise\n[rdn]\nCN=relative\n", "Relative Name:"),
    ("crlDistributionPoints=point\n[point]\nfullname=@names\nCRLissuer=@issuer\n[names]\nURI.1=http://crl.example.test\n[issuer]\nDNS=issuer.test\n", "DNS:issuer.test"),
    ("crlDistributionPoints=DER:" + seq(seq(tlv(0x81, b"\x00"))).hex() + "\n", "<EMPTY>"),
])
def test_more_extension_codecs(run_cli, tmp_path, extension, message):
    result, path = request(run_cli, tmp_path, extension)
    assert result.exit_code == 0, result.stderr
    text = ok(run_cli, "req", "-in", path, "-text", "-noout").stdout
    assert message in text


@pytest.mark.parametrize("extension,message", [
    ("SXNetID=1:" + "x"*65 + "\n", "user too long"),
    ("SXNetID=1:one,1:two\n", "duplicate zone id"),
    ("SXNetID=abc:user\n", "error converting zone"),
    ("issuerSignTool=unknown:value\n", "passed invalid argument"),
    ("issuerSignTool=signTool\n", "asn1 lib"),
    ("issuerSignTool=cATool\n", "asn1 lib"),
    ("issuerSignTool=signToolCert\n", "asn1 lib"),
    ("issuerSignTool=cAToolCert\n", "asn1 lib"),
    ("basicAttConstraints=authority:maybe\n", "invalid boolean string"),
    ("basicAttConstraints=authority:TRUE,authority:FALSE\n", "duplicate field"),
    ("basicAttConstraints=pathlen:1,pathlen:2\n", "duplicate field"),
    ("basicAttConstraints=unknown:1\n", "invalid name"),
    ("basicAttConstraints=pathlen:x\n", "bn dec2bn error"),
    ("proxyCertInfo=language:unknown\n", "invalid object identifier"),
    ("proxyCertInfo=language:1.2.3.4,pathlen:x\n", "policy path length"),
    ("proxyCertInfo=language:1.2.3.4,policy:bad:value\n", "incorrect policy syntax tag"),
    ("proxyCertInfo=language:1.2.3.4,policy:hex:0Z\n", "illegal hex digit"),
    ("proxyCertInfo=@missing\n", "invalid section"),
    ("proxyCertInfo=language\n", "invalid proxy policy setting"),
    ("certificatePolicies=1.2.3.4:value\n", "invalid policy identifier"),
    ("certificatePolicies=@missing\n", "invalid section"),
    ("certificatePolicies=@policy\n[policy]\nunknown=value\n", "invalid option"),
    ("certificatePolicies=@policy\n[policy]\npolicyIdentifier=invalid\n", "invalid object identifier"),
    ("certificatePolicies=@policy\n[policy]\npolicyIdentifier=1.2.3.4\nuserNotice=value\n", "expected a section name"),
    ("certificatePolicies=@policy\n[policy]\npolicyIdentifier=1.2.3.4\nuserNotice=@missing\n", "invalid section"),
    ("certificatePolicies=@policy\n[policy]\npolicyIdentifier=1.2.3.4\nuserNotice=@notice\n[notice]\nunknown=value\n", "invalid option"),
    ("certificatePolicies=@policy\n[policy]\npolicyIdentifier=1.2.3.4\nuserNotice=@notice\n[notice]\nnoticeNumbers=1,abc\n", "invalid number"),
    ("crlDistributionPoints=point\n[point]\nrelativename=missing\n", "section not found"),
    ("crlDistributionPoints=point\n[point]\nrelativename=rdn\n[rdn]\nCN=one\nO=two\n", "invalid multiple rdns"),
    ("crlDistributionPoints=point\n[point]\nfullname.1=URI:http://one.test\nfullname.2=URI:http://two.test\n", "distpoint already set"),
    ("crlDistributionPoints=point\n[point]\nfullname=@missing\n", "section not found"),
    ("crlDistributionPoints=point\n[point]\nfullname=badtype:value\n", "unsupported option"),
    ("tlsfeature=-1\n", "invalid syntax"),
    ("tlsfeature=12x\n", "invalid syntax"),
])
def test_extension_section_errors(run_cli, tmp_path, extension, message):
    result, _ = request(run_cli, tmp_path, extension)
    assert result.exit_code == 1
    assert message in result.stderr.lower()


@pytest.mark.parametrize("tag,name", [("UTF8", "UTF8STRING"), ("UTF8String", "UTF8STRING"),
                                     ("IA5", "VISIBLESTRING"), ("IA5STRING", "VISIBLESTRING"),
                                     ("VISIBLE", "VISIBLESTRING"), ("VISIBLESTRING", "VISIBLESTRING"),
                                     ("UNKNOWN", "VISIBLESTRING")])
def test_notice_displaytext_tags(run_cli, tmp_path, tag, name):
    extension = ("certificatePolicies=@policy\n[policy]\npolicyIdentifier=1.2.3.4\n"
                 "userNotice=@notice\n[notice]\nexplicitText=" + tag + ":Notice\n")
    result, path = request(run_cli, tmp_path, extension)
    assert result.exit_code == 0, result.stderr
    cert_path = tmp_path / "cert.pem"
    ok(run_cli, "x509", "-req", "-in", path, "-key", key_file(tmp_path), "-copy_extensions", "copy", "-set_serial", "1", "-not_before", "20200101000000Z", "-not_after", "20490101000000Z", "-out", cert_path)
    parsed = ok(run_cli, "asn1parse", "-in", cert_path).stdout
    # The extension is an OCTET STRING containing a DisplayText value.
    tag_byte = {"UTF8STRING": 12, "IA5STRING": 22, "VISIBLESTRING": 26}[name]
    value = (tag + ":Notice" if tag in ("UNKNOWN", "IA5", "IA5STRING") else "Notice").encode()
    assert tlv(tag_byte, value).hex().upper() in parsed


@pytest.mark.parametrize("mode", ["copy", "move"])
def test_email_subject_copy_or_move(run_cli, tmp_path, mode):
    if mode == "move":
        conf = tmp_path / "move.cnf"
        conf.write_text("[ext]\nsubjectAltName=email:move\n")
        result = run_cli("x509", "-new", "-key", str(key_file(tmp_path)), "-subj", "/CN=sample/emailAddress=one@example.test", "-extfile", str(conf), "-extensions", "ext")
        assert result.exit_code == 1
        assert "name=subjectAltName, value=email:move" in result.stderr
        return
    path, _ = cert(run_cli, tmp_path, "sample", "subjectAltName=email:" + mode,
                   subject="/CN=sample/emailAddress=one@example.test/emailAddress=two@example.test")
    result = ok(run_cli, "x509", "-in", path, "-subject", "-text", "-noout", "-nameopt", "RFC2253")
    assert "email:one@example.test, email:two@example.test" in result.stdout
    subject = result.stdout.splitlines()[0]
    assert ("emailAddress=" in subject) == (mode == "copy")


@pytest.mark.parametrize("length", [4, 4097])
def test_proxy_policy_file_and_concatenation(run_cli, tmp_path, length):
    policy = tmp_path / "policy.txt"
    policy.write_text("a" * length)
    extension = ("proxyCertInfo=language:1.2.3.4,policy:hex:4142,policy:file:" + str(policy) + ",policy:text:CD\n")
    result, path = request(run_cli, tmp_path, extension)
    assert result.exit_code == 0, result.stderr
    text = ok(run_cli, "req", "-in", path, "-text", "-noout").stdout
    assert "AB" + "a" * length + "CD" in text
