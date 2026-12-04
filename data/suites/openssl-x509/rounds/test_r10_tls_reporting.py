"""s_client's reporting callback continues after strict certificate errors."""
import pytest

from test_r1_x509 import cert
from test_r1_verify import CA_EXT, LEAF_EXT, NOW
from test_r4_tls_verify import tls_server
from test_r2_verify import children, change_cert
from test_r1_der_extensions import seq, exp, tlv, OID
from test_r2_asn1_templates import integer


@pytest.mark.parametrize("mode,code,message", [
    ("ca_no_usage", 92, "CA cert does not include key usage extension"),
    ("ca_no_skid", 86, "Missing Subject Key Identifier"),
    ("leaf_no_akid", 85, "Missing Authority Key Identifier"),
    ("empty_san", 87, "Empty Subject Alternative Name extension"),
    ("duplicate", 104, "Certificate includes more than one instance of a particular extension"),
    ("critical", 34, "unhandled critical extension"),
    ("leaf_certsign", 82, "Key usage keyCertSign invalid for non-CA cert"),
    ("v2_extensions", 93, "Using cert extension requires at least X509v3"),
])
def test_tls_reports_strict_error_and_finishes(run_cli, tmp_path, mode, code, message):
    ca_ext = CA_EXT
    if mode == "ca_no_usage":
        ca_ext = ca_ext.replace("keyUsage=critical,keyCertSign,cRLSign\n", "")
    elif mode == "ca_no_skid":
        ca_ext = ca_ext.replace("subjectKeyIdentifier=hash\n", "")
    root = cert(run_cli, tmp_path, "root", ca_ext)
    leaf_ext = LEAF_EXT.replace("keyid:always", "issuer:always") if mode == "ca_no_skid" else LEAF_EXT
    leaf = cert(run_cli, tmp_path, "leaf", leaf_ext, issuer=root, seed=2)
    def mutate(tbs):
        extensions = children(children(tbs[-1])[0])
        if mode == "leaf_no_akid":
            extensions = [e for e in extensions if children(e)[0] != bytes.fromhex("0603551d23")]
        elif mode == "empty_san":
            extensions.append(seq(bytes.fromhex("0603551d11"), tlv(4, seq())))
        elif mode == "duplicate":
            extension = seq(OID, tlv(4, tlv(5)))
            extensions.extend([extension, extension])
        elif mode == "critical":
            extensions.append(seq(OID, tlv(1, b"\xff"), tlv(4, tlv(5))))
        elif mode == "leaf_certsign":
            extensions = [e for e in extensions if children(e)[0] != bytes.fromhex("0603551d0f")]
            extensions.append(seq(bytes.fromhex("0603551d0f"), tlv(4, tlv(3, b"\x02\x84"))))
        elif mode == "v2_extensions":
            tbs[0] = exp(0, integer(1))
        tbs[-1] = exp(3, seq(*extensions))
    leaf = change_cert(run_cli, tmp_path, leaf, root, mutate)
    with tls_server(run_cli, tmp_path, leaf, root) as address:
        result = run_cli("s_client", "-connect", address, "-tls1_2", "-CAfile", str(root[0]),
                         "-no-CApath", "-no-CAstore", "-attime", NOW, "-verify", "5",
                         "-x509_strict", "-ign_eof", stdin="GET / HTTP/1.0\r\n\r\n", timeout=10)
    assert result.exit_code == 0, result.stdout + result.stderr
    assert f"verify error:num={code}:{message}" in result.stderr
    assert f"Verify return code: {code} ({message})" in result.stdout
    assert "HTTP/1.0 200 ok" in result.stdout
