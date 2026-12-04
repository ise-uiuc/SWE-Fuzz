"""Delta, delegated, and relative-distribution-point CRLs through verify."""
import pytest

from test_r1_x509 import cert, ok
from test_r1_verify import CA_EXT, LEAF_EXT, AKID, NOW
from test_r1_crl import make_crl
from test_r2_algorithms import ec_certificate


def check(run_cli, root, leaf, crls, *options):
    return run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore", "-attime", NOW,
                   "-CRLfile", str(crls), "-crl_check", *options, str(leaf[0]))


@pytest.mark.parametrize("mode,code,message", [
    ("valid", 0, ": OK"), ("disabled", 2, "unable to get certificate CRL"),
    ("badpath", 2, "CRL path validation error"),
    ("badpurpose", 0, "unsuitable certificate purpose"),
    ("missingissuer", 2, "unable to get certificate CRL"),
])
def test_delegated_crl_signer(run_cli, tmp_path, mode, code, message):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    issuer = root
    if mode == "badpath":
        issuer = cert(run_cli, tmp_path, "untrusted-root", CA_EXT, seed=4)
    usage = "digitalSignature" if mode == "badpurpose" else "cRLSign"
    signer = cert(run_cli, tmp_path, "signer", "basicConstraints=CA:FALSE\nkeyUsage=" + usage + "\nsubjectKeyIdentifier=hash\n" + AKID,
                  issuer=issuer, seed=2, serial=2)
    dp = "crlDistributionPoints=point\n[point]\nCRLissuer=dirName:crlissuer\n[crlissuer]\nCN=signer\n"
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT + dp, issuer=root, seed=3, serial=3)
    crl = make_crl(run_cli, tmp_path, signer, extra="issuingDistributionPoint=critical,indirectCRL:TRUE\n")
    bundle = tmp_path / "issuers.pem"
    bundle.write_bytes(signer[0].read_bytes() + (issuer[0].read_bytes() if issuer != root else b""))
    options = [] if mode == "disabled" else ["-extended_crl"]
    if mode != "missingissuer":
        options += ["-untrusted", str(bundle)]
    result = check(run_cli, root, leaf, crl, *options)
    assert result.exit_code == code, result.stderr
    assert message in result.stderr + result.stdout


@pytest.mark.parametrize("dp_kind,idp_kind,matching,code", [
    ("relative", "relative", True, 0), ("relative", "relative", False, 2),
    ("relative", "full", True, 0), ("relative", "full", False, 2),
    ("full", "relative", True, 0), ("full", "relative", False, 2),
    ("absent", "full", True, 0), ("absent", "full", False, 2),
])
def test_crl_relative_and_full_names(run_cli, tmp_path, dp_kind, idp_kind, matching, code):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    dp_name = "relativename=relative\n[relative]\nOU=list\n" if dp_kind == "relative" else "fullname=dirName:full\n[full]\nCN=root\nOU=list\n"
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT + ("crlDistributionPoints=point\n[point]\n" + dp_name if dp_kind != "absent" else ""),
                issuer=root, seed=3, serial=3)
    label = "list" if matching else "other"
    if dp_kind == "absent":
        name = "fullname=dirName:full\n[full]\nCN=" + ("root" if matching else "other") + "\n"
    elif idp_kind == "relative":
        name = "relativename=relative\n[relative]\nOU=" + label + "\n"
    else:
        name = "fullname=dirName:full\n[full]\nCN=root\nOU=" + label + "\n"
    crl = make_crl(run_cli, tmp_path, root, extra="issuingDistributionPoint=critical,@idp\n[idp]\n" + name)
    result = check(run_cli, root, leaf, crl)
    assert result.exit_code == code, result.stderr
    assert (": OK" if code == 0 else "different CRL scope") in result.stdout + result.stderr


@pytest.mark.parametrize("mode,code,message", [
    ("revoked", 2, "certificate revoked"), ("unused", 0, ": OK"),
    ("expired_base", 2, "certificate revoked"), ("expired_delta", 2, "certificate revoked"),
    ("future_delta", 2, "certificate revoked"), ("no_freshest", 0, ": OK"),
    ("wrong_number", 0, ": OK"), ("wrong_idp", 0, ": OK"),
])
def test_delta_crl_verification(run_cli, tmp_path, mode, code, message):
    root = ec_certificate(run_cli, tmp_path, "root", "P256", CA_EXT)
    freshest = "" if mode == "no_freshest" else "freshestCRL=URI:http://crl.example.test/delta\n"
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT + freshest, issuer=root, seed=3, serial=3)
    base = make_crl(run_cli, tmp_path, root, name="base", md="sha256",
                    next="20290101000000Z" if mode == "expired_base" else "20400101000000Z")
    delta = make_crl(run_cli, tmp_path, root, name="delta", number="02", revoked=True, md="sha256",
                     last="20310101000000Z" if mode == "future_delta" else "20250101000000Z",
                     next="20290101000000Z" if mode == "expired_delta" else "20400101000000Z",
                     extra="2.5.29.27=critical,ASN1:INTEGER:" + ("3" if mode == "wrong_number" else "1") + "\n" +
                         ("issuingDistributionPoint=critical,onlyuser:TRUE\n" if mode == "wrong_idp" else ""))
    bundle = tmp_path / "crls.pem"
    bundle.write_bytes(base.read_bytes() + delta.read_bytes())
    result = check(run_cli, root, leaf, bundle, *([] if mode == "unused" else ["-use_deltas"]))
    assert result.exit_code == code, result.stderr
    assert message in result.stdout + result.stderr
