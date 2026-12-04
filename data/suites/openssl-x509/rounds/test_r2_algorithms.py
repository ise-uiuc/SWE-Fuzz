"""Suite B and explicit EC parameters in certificates users can verify."""
import base64

import pytest

from test_r1_x509 import ok
from test_r1_verify import CA_EXT, NOW
from test_r1_der_extensions import seq, tlv, exp
from test_r2_asn1_templates import integer


CURVES = {
    "P256": (32, bytes.fromhex("06082a8648ce3d030107")),
    "P384": (48, bytes.fromhex("06052b81040022")),
    "P521": (66, bytes.fromhex("06052b81040023")),
}


def ec_key(directory, curve, name, scalar=1):
    size, oid = CURVES[curve]
    der = seq(integer(1), tlv(4, scalar.to_bytes(size, "big")), exp(0, oid))
    path = directory / (name + ".key")
    path.write_text("-----BEGIN EC PRIVATE KEY-----\n" + base64.b64encode(der).decode() + "\n-----END EC PRIVATE KEY-----\n")
    return path


def ec_certificate(run_cli, directory, name, curve, extensions, issuer=None, digest="sha256", explicit=False):
    key = ec_key(directory, curve, name, 1 if name == "root" else 2)
    if explicit:
        converted = directory / (name + "-explicit.key")
        ok(run_cli, "ec", "-in", key, "-param_enc", "explicit", "-out", converted)
        key = converted
    config = directory / (name + ".cnf")
    config.write_text("[req]\ndistinguished_name=dn\n[dn]\n[ext]\n" + extensions)
    path = directory / (name + ".pem")
    args = ["req", "-new", "-x509", "-key", key, "-subj", "/CN=" + name, "-config", config,
            "-extensions", "ext", "-set_serial", "1", "-not_before", "20200101000000Z",
            "-not_after", "20490101000000Z", "-" + digest, "-out", path]
    if issuer:
        args += ["-CA", issuer[0], "-CAkey", issuer[1]]
    ok(run_cli, *args)
    return path, key


@pytest.mark.parametrize("root_curve,leaf_curve,root_digest,leaf_digest,option,message", [
    ("P256", "P256", "sha256", "sha256", "-suiteB_128", ": OK"),
    ("P256", "P256", "sha256", "sha256", "-suiteB_128_only", ": OK"),
    ("P256", "P256", "sha256", "sha256", "-suiteB_192", "Suite B: curve not allowed for this LOS"),
    ("P384", "P384", "sha384", "sha384", "-suiteB_192", ": OK"),
    ("P384", "P384", "sha384", "sha384", "-suiteB_128", ": OK"),
    ("P384", "P384", "sha384", "sha384", "-suiteB_128_only", "Suite B: curve not allowed for this LOS"),
    ("P384", "P256", "sha384", "sha384", "-suiteB_128", ": OK"),
    ("P256", "P384", "sha256", "sha256", "-suiteB_128", "Suite B: cannot sign P-384 with P-256"),
    ("P256", "P256", "sha384", "sha256", "-suiteB_128", "Suite B: invalid signature algorithm"),
    ("P384", "P384", "sha384", "sha256", "-suiteB_192", "Suite B: invalid signature algorithm"),
    ("P521", "P521", "sha512", "sha512", "-suiteB_128", "Suite B: invalid ECC curve"),
])
def test_suite_b_certificates(run_cli, tmp_path, root_curve, leaf_curve, root_digest, leaf_digest, option, message):
    root = ec_certificate(run_cli, tmp_path, "root", root_curve, CA_EXT, digest=root_digest)
    leaf = ec_certificate(run_cli, tmp_path, "leaf", leaf_curve, "basicConstraints=CA:FALSE\nkeyUsage=digitalSignature\n", issuer=root, digest=leaf_digest)
    result = run_cli("verify", "-no-CApath", "-no-CAstore", "-CAfile", str(root[0]), "-attime", NOW, option, str(leaf[0]))
    assert result.exit_code == (0 if message == ": OK" else 2), result.stderr
    assert message in result.stdout + result.stderr


def test_explicit_curve_chain_rejected(run_cli, tmp_path):
    root = ec_certificate(run_cli, tmp_path, "root", "P256", CA_EXT)
    leaf = ec_certificate(run_cli, tmp_path, "leaf", "P256", "basicConstraints=CA:FALSE\n", issuer=root, explicit=True)
    result = run_cli("verify", "-CAfile", str(root[0]), "-attime", NOW, str(leaf[0]))
    assert result.exit_code == 2
    assert "Certificate public key has explicit ECC parameters" in result.stderr
