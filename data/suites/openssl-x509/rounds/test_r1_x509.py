import base64
import hashlib

import pytest


def key_file(directory, name="key", seed=1):
    """A fixed Ed25519 PKCS#8 seed keeps keys and signatures reproducible."""
    der = bytes.fromhex("302e020100300506032b657004220420") + bytes([seed]) * 32
    path = directory / (name + ".pem")
    path.write_text("-----BEGIN PRIVATE KEY-----\n" + base64.b64encode(der).decode()
                    + "\n-----END PRIVATE KEY-----\n")
    return path


def ok(run_cli, *args):
    result = run_cli(*map(str, args))
    assert result.exit_code == 0, result.stderr
    return result


def cert(run_cli, directory, name, extensions="", issuer=None, subject=None, seed=1,
         serial=1, before="20200101000000Z", after="20490101000000Z"):
    key = key_file(directory, name + "-key", seed)
    conf = directory / (name + ".cnf")
    conf.write_text("[req]\ndistinguished_name=dn\n[dn]\n[ext]\n" + extensions + "\n")
    out = directory / (name + ".pem")
    args = ["x509", "-new", "-key", key, "-subj", subject or "/CN=" + name,
            "-set_serial", serial, "-not_before", before, "-not_after", after,
            "-extfile", conf, "-extensions", "ext", "-out", out]
    if issuer:
        args += ["-CA", issuer[0], "-CAkey", issuer[1]]
    if issuer or "proxyCertInfo=" in extensions or ":inherit" in extensions:
        args = ["req", "-new", "-x509", "-key", key, "-subj", subject or "/CN=" + name,
                "-set_serial", serial, "-not_before", before, "-not_after", after,
                "-config", conf, "-extensions", "ext", "-out", out]
        if issuer:
            args += ["-CA", issuer[0], "-CAkey", issuer[1]]
    ok(run_cli, *args)
    return out, key


@pytest.mark.parametrize("extension,expected", [
    ("basicConstraints=critical,CA:TRUE,pathlen:2", "CA:TRUE, pathlen:2"),
    ("basicConstraints=CA:FALSE", "CA:FALSE"),
    ("keyUsage=critical,digitalSignature,nonRepudiation,keyEncipherment,dataEncipherment,keyAgreement,keyCertSign,cRLSign,encipherOnly,decipherOnly", "Decipher Only"),
    ("extendedKeyUsage=serverAuth,clientAuth,emailProtection,codeSigning,timeStamping,OCSPSigning,1.2.3.4", "1.2.3.4"),
    ("subjectKeyIdentifier=01:02:FF", "01:02:FF"),
    ("subjectKeyIdentifier=hash", "X509v3 Subject Key Identifier"),
    ("authorityKeyIdentifier=keyid,issuer:always", "DirName:/CN=sample"),
    ("authorityKeyIdentifier=none", "Signature Algorithm: ED25519"),
    ("subjectAltName=DNS:example.test,DNS:*.example.test,email:user@example.test,URI:https://example.test/x,IP:192.0.2.1,IP:2001:db8::1,RID:1.2.3.4,otherName:1.2.3.5;UTF8:hello", "othername: 1.2.3.5:hello"),
    ("issuerAltName=DNS:issuer.example.test", "DNS:issuer.example.test"),
    ("authorityInfoAccess=OCSP;URI:http://ocsp.example.test,caIssuers;URI:http://ca.example.test", "OCSP - URI:http://ocsp.example.test"),
    ("subjectInfoAccess=caRepository;URI:http://repo.example.test", "CA Repository - URI:http://repo.example.test"),
    ("crlDistributionPoints=URI:http://crl.example.test/a,URI:http://crl.example.test/b", "URI:http://crl.example.test/b"),
    ("freshestCRL=URI:http://crl.example.test/delta", "URI:http://crl.example.test/delta"),
    ("nameConstraints=critical,permitted;DNS:.example.test,excluded;IP:10.0.0.0/255.0.0.0,permitted;email:example.test,permitted;URI:.example.test", "IP:10.0.0.0/255.0.0.0"),
    ("certificatePolicies=1.2.3.4,2.5.29.32.0", "Policy: X509v3 Any Policy"),
    ("policyConstraints=requireExplicitPolicy:0,inhibitPolicyMapping:1", "Inhibit Policy Mapping:1"),
    ("policyMappings=1.2.3.4:1.2.3.5", "1.2.3.4:1.2.3.5"),
    ("inhibitAnyPolicy=2", "X509v3 Inhibit Any Policy"),
    ("tlsfeature=status_request,status_request_v2,123", "status_request, status_request_v2, 123"),
    ("nsCertType=client,server,email,objsign,sslCA,emailCA,objCA", "Object Signing CA"),
    ("nsComment=CLI test comment", "CLI test comment"),
    ("nsBaseUrl=https://example.test/", "https://example.test/"),
    ("nsRevocationUrl=https://example.test/revoke", "https://example.test/revoke"),
    ("noCheck=ignored", "OCSP No Check"),
    ("proxyCertInfo=critical,language:id-ppl-inheritAll,pathlen:3", "Path Length Constraint: 03"),
    ("proxyCertInfo=language:1.2.3.4,policy:text:hello", "Policy Text: hello"),
    ("sbgp-ipAddrBlock=IPv4:192.0.2.0/24,IPv4:198.51.100.1-198.51.100.3,IPv6:2001:db8::/32", "192.0.2.0/24"),
    ("sbgp-ipAddrBlock=IPv4:inherit,IPv6:inherit", "IPv6: inherit"),
    ("sbgp-autonomousSysNum=AS:64496,AS:64500-64510,RDI:100-200", "64500-64510"),
    ("sbgp-autonomousSysNum=AS:inherit,RDI:inherit", "Autonomous System Numbers:\n                  inherit"),
    ("issuerSignTool=signTool:Signer,cATool:CA,signToolCert:SignCert,cAToolCert:CACert", "cAToolCert  : CACert"),
    ("1.2.3.99=ASN1:UTF8:custom", "1.2.3.99"),
    ("subjectDirectoryAttributes=DER:30:00", "<Empty Attributes>"),
    ("privateKeyUsagePeriod=DER:30:22:80:0f:32:30:32:30:30:31:30:31:30:30:30:30:30:30:5a:81:0f:32:30:34:39:30:31:30:31:30:30:30:30:30:30:5a", "Not Before: Jan  1 00:00:00 2020 GMT"),
])
def test_extension_config_and_print(run_cli, tmp_path, extension, expected):
    path, _ = cert(run_cli, tmp_path, "sample", extension)
    expected_code = int("proxyCertInfo=" in extension or ":inherit" in extension)
    result = run_cli("x509", "-in", str(path), "-noout", "-text", "-purpose")
    assert result.exit_code == expected_code, result.stderr
    assert expected in result.stdout
    if extension == "authorityKeyIdentifier=none":
        assert "X509v3 Authority Key Identifier" not in result.stdout
    assert "Serial Number: 1 (0x1)" in result.stdout
    der = tmp_path / "cert.der"
    if expected_code:
        assert "Certificate may not verify: error " in result.stdout
        body = path.read_text().split("-----BEGIN CERTIFICATE-----")[1].split("-----END CERTIFICATE-----")[0]
        der.write_bytes(base64.b64decode(body))
    else:
        result = run_cli("x509", "-in", str(path), "-outform", "DER", "-out", str(der))
        assert result.exit_code == 0, result.stderr
    result = run_cli("x509", "-inform", "DER", "-in", str(der), "-noout", "-text")
    assert result.exit_code == expected_code, result.stderr
    assert expected in result.stdout


@pytest.mark.parametrize("extension,message", [
    ("basicConstraints=CA:maybe", "invalid boolean string"),
    ("basicConstraints=CA:TRUE,CA:FALSE", "duplicate field"),
    ("basicConstraints=pathlen:1,pathlen:2", "duplicate field"),
    ("basicConstraints=pathlen:abc", "bn dec2bn error"),
    ("basicConstraints=unknown:1", "invalid name"),
    ("keyUsage=bogus", "unknown bit string argument"),
    ("extendedKeyUsage=badOID", "invalid object identifier"),
    ("subjectAltName=IP:999.1.1.1", "bad ip address"),
    ("subjectAltName=RID:no-such-oid", "bad object"),
    ("subjectAltName=otherName:1.2.3.4", "othername error"),
    ("subjectAltName=badtype:xyz", "unsupported option"),
    ("subjectAltName=DNS", "missing value"),
    ("subjectAltName=dirName:missing", "section not found"),
    ("subjectAltName=@missing", "invalid extension string"),
    ("authorityKeyIdentifier=keyid:wrong", "unknown option"),
    ("authorityKeyIdentifier=bogus", "unknown value"),
    ("authorityKeyIdentifier=keyid,keyid", "bad value"),
    ("subjectKeyIdentifier=XX", "illegal hex digit"),
    ("certificatePolicies=badOID", "invalid object identifier"),
    ("policyConstraints=bad:0", "invalid name"),
    ("policyConstraints=requireExplicitPolicy:0,requireExplicitPolicy:1", "duplicate field"),
    ("policyMappings=badOID:1.2.3.4", "invalid object identifier"),
    ("policyMappings=1.2.3.4:badOID", "invalid object identifier"),
    ("tlsfeature=70000", "invalid syntax"),
    ("tlsfeature=unknown", "invalid syntax"),
    ("nameConstraints=DNS:example.test", "invalid syntax"),
    ("nameConstraints=permitted;IP:bad", "bad ip address"),
    ("authorityInfoAccess=bogus;URI:http://x", "bad object"),
    ("authorityInfoAccess=OCSP:foo", "invalid syntax"),
    ("1.2.3.4=DER:0Z", "extension value error"),
    ("unknownExtension=hello", "unknown extension name"),
    ("proxyCertInfo=pathlen:1", "no proxy cert policy language defined"),
    ("proxyCertInfo=language:id-ppl-inheritAll,policy:text:x", "policy when proxy language requires no policy"),
    ("proxyCertInfo=language:1.2.3.4,language:1.2.3.5", "policy language already defined"),
    ("proxyCertInfo=language:1.2.3.4,pathlen:1,pathlen:2", "policy path length already defined"),
    ("sbgp-ipAddrBlock=IPv5:192.0.2.0/24", "extension name error"),
    ("sbgp-ipAddrBlock=IPv4:192.0.2.0/33", "extension value error"),
    ("sbgp-ipAddrBlock=IPv4:192.0.2.3-192.0.2.1", "extension value error"),
    ("sbgp-autonomousSysNum=AS:20-10", "extension value error"),
    ("sbgp-autonomousSysNum=AS:abc", "invalid asnumber"),
])
def test_bad_extension_config(run_cli, tmp_path, extension, message):
    key = key_file(tmp_path)
    config = tmp_path / "req.cnf"
    config.write_text("[req]\ndistinguished_name=dn\n[dn]\n")
    result = run_cli("req", "-new", "-key", str(key), "-subj", "/CN=bad",
                     "-config", str(config), "-addext", extension, "-out", str(tmp_path / "bad.pem"))
    assert result.exit_code == 1
    assert message in result.stderr.lower()


def test_certificate_roundtrip_fingerprints_trust_and_request(run_cli, tmp_path):
    path, key = cert(run_cli, tmp_path, "subject", "subjectAltName=DNS:example.test\n"
                     "subjectKeyIdentifier=hash", serial=-129,
                     subject="/C=US/O=Example/OU=One+OU=Two/CN=example.test/emailAddress=user@example.test")
    der = tmp_path / "cert.der"
    ok(run_cli, "x509", "-in", path, "-outform", "DER", "-out", der)
    result = ok(run_cli, "x509", "-in", path, "-noout", "-serial", "-subject", "-issuer",
                "-nameopt", "RFC2253", "-email", "-dates", "-dateopt", "iso_8601", "-sha256", "-fingerprint")
    digest = ":".join(f"{b:02X}" for b in hashlib.sha256(der.read_bytes()).digest())
    assert "sha256 Fingerprint=" + digest in result.stdout
    assert "serial=-81" in result.stdout
    assert "notBefore=2020-01-01 00:00:00Z" in result.stdout
    assert "notAfter=2049-01-01 00:00:00Z" in result.stdout
    assert "CN=example.test" in result.stdout
    trusted = tmp_path / "trusted.pem"
    ok(run_cli, "x509", "-in", path, "-setalias", "nickname", "-addtrust", "serverAuth",
       "-addreject", "clientAuth", "-trustout", "-out", trusted)
    assert "-----BEGIN TRUSTED CERTIFICATE-----" in trusted.read_text()
    text = ok(run_cli, "x509", "-in", trusted, "-text", "-noout", "-alias").stdout
    assert "nickname" in text and "TLS Web Client Authentication" in text
    csr = tmp_path / "request.pem"
    ok(run_cli, "x509", "-in", path, "-x509toreq", "-signkey", key,
       "-copy_extensions", "copy", "-out", csr)
    result = ok(run_cli, "req", "-in", csr, "-verify", "-text", "-noout")
    assert "Certificate request self-signature verify OK" in result.stdout
    assert "DNS:example.test" in result.stdout
    signed = tmp_path / "signed.pem"
    ok(run_cli, "x509", "-req", "-in", csr, "-key", key, "-copy_extensions", "copy",
       "-set_serial", "42", "-out", signed)
    assert ok(run_cli, "x509", "-in", signed, "-noout", "-serial").stdout == "serial=2A\n"
