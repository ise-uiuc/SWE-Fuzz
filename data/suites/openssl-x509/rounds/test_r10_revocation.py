"""CRL reason partitions, trust-anchor revocation, and Suite B CRL checks."""
import hashlib

import pytest

from test_r1_crl import make_crl
from test_r1_verify import CA_EXT, LEAF_EXT, NOW
from test_r1_x509 import cert, ok
from test_r2_algorithms import ec_certificate
from test_r2_verify import children, pem_der


@pytest.mark.parametrize("complete", [False, True])
@pytest.mark.parametrize("duplicate", [False, True])
def test_partitioned_crl_reasons(run_cli, tmp_path, complete, duplicate):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=3)
    reasons = ["keyCompromise", "CACompromise", "affiliationChanged", "superseded",
               "cessationOfOperation", "certificateHold", "privilegeWithdrawn", "AACompromise"]
    crls = [make_crl(run_cli, tmp_path, root, name=f"reason-{i}", number=f"{i + 1:02X}",
                     extra="issuingDistributionPoint=critical,onlysomereasons:" + reason + "\n")
            for i, reason in enumerate(reasons if complete else reasons[:1])]
    bundle = tmp_path / "crls.pem"
    bundle.write_bytes(b"".join(p.read_bytes() for p in crls) + (crls[0].read_bytes() if duplicate else b""))
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore",
                     "-CRLfile", str(bundle), "-crl_check", "-extended_crl", "-attime", NOW, str(leaf[0]))
    assert result.exit_code == (0 if complete else 2), result.stderr
    if complete:
        assert result.stdout == str(leaf[0]) + ": OK\n"
    else:
        assert "error 3 at 0 depth lookup: unable to get certificate CRL" in result.stderr


def test_crl_check_of_self_signed_trust_anchor(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    crl = make_crl(run_cli, tmp_path, root)
    result = ok(run_cli, "verify", "-CAfile", root[0], "-no-CApath", "-no-CAstore",
                "-CRLfile", crl, "-crl_check", "-attime", NOW, root[0])
    assert result.stdout == str(root[0]) + ": OK\n"
    issuer = children(children(pem_der(root[0]))[0])[5]
    expected = int.from_bytes(hashlib.md5(issuer).digest()[:4], "little")
    assert ok(run_cli, "crl", "-in", crl, "-noout", "-hash_old").stdout == f"{expected:08x}\n"


@pytest.mark.parametrize("digest,code,message", [
    ("sha256", 0, ": OK\n"),
    ("sha384", 2, "Suite B: invalid signature algorithm"),
])
def test_suite_b_crl_signature_digest(run_cli, tmp_path, digest, code, message):
    root = ec_certificate(run_cli, tmp_path, "root", "P256", CA_EXT)
    leaf = ec_certificate(run_cli, tmp_path, "leaf", "P256", LEAF_EXT, issuer=root)
    crl = make_crl(run_cli, tmp_path, root, md=digest)
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore",
                     "-CRLfile", str(crl), "-crl_check", "-suiteB_128", "-attime", NOW, str(leaf[0]))
    assert result.exit_code == code, result.stderr
    assert message in result.stdout + result.stderr
