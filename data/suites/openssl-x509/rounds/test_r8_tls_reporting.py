"""TLS's reporting callback continues strict and policy validation errors."""
import pytest

from test_r1_verify import CA_EXT, AKID, LEAF_EXT, NOW, chain
from test_r1_x509 import cert
from test_r4_tls_verify import tls_server, tls_client
from test_r7_dane import record
from test_r2_verify import change_cert, children
from test_r1_der_extensions import seq, exp, tlv


@pytest.mark.parametrize("leaf_ext,middle_ext,subject,code,message", [
    (LEAF_EXT.replace("CA:FALSE", "CA:FALSE,pathlen:1"), None, None, 81, "Path length given without key usage keyCertSign"),
    (LEAF_EXT.replace("digitalSignature", "digitalSignature,keyCertSign"), None, None, 82, "Key usage keyCertSign invalid for non-CA cert"),
    (LEAF_EXT.replace(AKID, "authorityKeyIdentifier=none\n"), None, None, 85, "Missing Authority Key Identifier"),
    (LEAF_EXT.replace(AKID, "authorityKeyIdentifier=DER:3000\n"), None, None, 102, "Empty Authority Key Identifier"),
    (LEAF_EXT + "subjectAltName=DER:3000\n", None, None, 87, "Empty Subject Alternative Name extension"),
    (LEAF_EXT, None, "/", 84, "Subject name empty"),
    (LEAF_EXT, CA_EXT.replace("keyUsage=critical,keyCertSign,cRLSign\n", "") + AKID, None, 92, "CA cert does not include key usage extension"),
    (LEAF_EXT.replace(AKID, "authorityKeyIdentifier=issuer:always\n"), CA_EXT.replace("subjectKeyIdentifier=hash", "subjectKeyIdentifier=none") + "authorityKeyIdentifier=issuer:always\n", None, 86, "Missing Subject Key Identifier"),
])
def test_strict_certificate_errors_with_reporting_callback(run_cli, tmp_path, leaf_ext, middle_ext,
                                                         subject, code, message):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    middle = cert(run_cli, tmp_path, "middle", middle_ext or (CA_EXT + AKID), issuer=root, seed=2, serial=2)
    leaf = cert(run_cli, tmp_path, "leaf", leaf_ext, issuer=middle, seed=3, serial=3, subject=subject)
    if code == 102:
        # Certificate signing drops empty key identifiers; re-sign the exact
        # TBS encoding so the decoder and strict verifier receive one.
        def insert_empty_akid(tbs):
            extensions = children(children(tbs[-1])[0])
            extensions.append(seq(bytes.fromhex("0603551d23"), tlv(4, seq())))
            tbs[-1] = exp(3, seq(*extensions))
        leaf = change_cert(run_cli, tmp_path, leaf, middle, insert_empty_akid)
    with tls_server(run_cli, tmp_path, leaf, middle) as address:
        result = run_cli("s_client", "-connect", address, "-tls1_2", "-CAfile", str(root[0]),
                         "-no-CApath", "-no-CAstore", "-attime", NOW, "-verify", "5",
                         "-x509_strict", "-ignore_critical", "-ign_eof",
                         stdin="GET / HTTP/1.0\r\n\r\n", timeout=10)
    assert result.exit_code == 0, result.stdout + result.stderr
    assert f"verify error:num={code}:{message}" in result.stderr
    assert f"Verify return code: {code} ({message})" in result.stdout
    assert "HTTP/1.0 200 ok" in result.stdout


def test_multiple_invalid_policy_extensions_reported(run_cli, tmp_path):
    invalid = "certificatePolicies=1.2.3.4,1.2.3.4\n"
    root, middle, leaf = chain(run_cli, tmp_path, middle_extra=invalid, leaf_extra=invalid)
    with tls_server(run_cli, tmp_path, leaf, middle) as address:
        result = run_cli("s_client", "-connect", address, "-tls1_2", "-CAfile", str(root[0]),
                         "-no-CApath", "-no-CAstore", "-attime", NOW, "-verify", "5",
                         "-policy_check", "-ign_eof", stdin="GET / HTTP/1.0\r\n\r\n", timeout=10)
    assert result.exit_code == 0, result.stdout + result.stderr
    assert result.stderr.count("verify error:num=42:invalid or inconsistent certificate policy extension") == 2
    assert "Verify return code: 42 (invalid or inconsistent certificate policy extension)" in result.stdout
    assert "HTTP/1.0 200 ok" in result.stdout


def test_dane_bare_authority_policy_check(run_cli, tmp_path):
    policy = "certificatePolicies=1.2.3.4\n"
    root, middle, leaf = chain(run_cli, tmp_path, middle_extra=policy,
                              leaf_extra=policy + "subjectAltName=DNS:example.test\n")
    with tls_server(run_cli, tmp_path, leaf, middle) as address:
        result = tls_client(run_cli, address, "-dane_tlsa_domain", "example.test",
                            "-dane_tlsa_rrdata", record(root, 2, selector=1, matching=0),
                            "-policy_check", "-explicit_policy", "-policy", "1.2.3.4", "-policy_print")
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "Verify return code: 0 (ok)" in result.stdout
    assert "DANE TLSA 2 1 0 " in result.stdout
    assert "signed the peer certificate at depth 1" in result.stdout
    assert "Policy: 1.2.3.4" in result.stderr
