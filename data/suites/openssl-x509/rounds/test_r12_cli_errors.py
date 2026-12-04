"""Error and default paths exposed by normal OpenSSL command options."""
import pytest

from test_r1_x509 import cert, ok
from test_r1_verify import CA_EXT, NOW
from test_r1_containers import RSA_KEY
from test_r1_der_extensions import exp, seq
from test_r2_asn1_templates import integer
from test_r2_verify import children, pem_der, write_pem
from test_r2_extension_config import request
from test_r2_algorithms import ec_certificate


@pytest.mark.parametrize("extension,message", [
    ("targetInformation=ignored\n", "extension setting not supported:"),
    ("CN=ignored\n", "unknown extension:"),
    ("unknownExtension=DER:0500\n", "extension name error:"),
])
def test_extension_dispatch_errors(run_cli, tmp_path, extension, message):
    result, _ = request(run_cli, tmp_path, extension)
    assert result.exit_code == 1
    assert message in result.stderr
    assert "name=" + extension.split("=")[0] in result.stderr


def test_extension_prefix_whitespace(run_cli, tmp_path):
    result, path = request(run_cli, tmp_path, "1.2.3.4=critical,  DER:  05:00\n")
    assert result.exit_code == 0, result.stderr
    der = tmp_path / "request.der"
    ok(run_cli, "req", "-in", path, "-outform", "DER", "-out", der)
    extension = bytes.fromhex("300c06032a03040101ff04020500")
    attrs = children(children(der.read_bytes())[0])[3]
    assert extension in attrs


def test_export_rejects_private_key_of_another_type(run_cli, tmp_path):
    certificate = cert(run_cli, tmp_path, "ed")
    rsa = tmp_path / "rsa.key"
    rsa.write_text(RSA_KEY)
    result = run_cli("pkcs12", "-export", "-in", str(certificate[0]), "-inkey", str(rsa),
                     "-passout", "pass:secret", "-out", str(tmp_path / "bundle.p12"))
    assert result.exit_code == 1
    assert result.stderr == f"No cert in -in file '{certificate[0]}' matches private key\n"


@pytest.mark.parametrize("depth,version", [(0, 0), (0, 1), (1, 0), (1, 1)])
def test_suite_b_requires_v3_certificates(run_cli, tmp_path, depth, version):
    root = ec_certificate(run_cli, tmp_path, "root", "P256", CA_EXT)
    leaf = ec_certificate(run_cli, tmp_path, "leaf", "P256", "basicConstraints=CA:FALSE\n", issuer=root)
    target = leaf if depth == 0 else root
    fields = children(pem_der(target[0]))
    tbs = children(fields[0])
    tbs = [field for field in tbs if field[0] != 0xa3]
    tbs[0:1] = [exp(0, integer(version))] if version else []
    fields[0] = seq(*tbs)
    write_pem(target[0], seq(*fields))
    result = run_cli("verify", "-no-CApath", "-no-CAstore", "-CAfile", str(root[0]),
                     "-attime", NOW, "-suiteB_128", str(leaf[0]))
    assert result.exit_code == 2
    assert f"error 56 at {depth} depth lookup: Suite B: certificate version invalid\n" in result.stderr
