import base64
import hashlib

import pytest

from test_r1_x509 import cert, ok
from test_r1_verify import CA_EXT, AKID, LEAF_EXT, NOW


def make_crl(run_cli, directory, issuer, name="crl", revoked=False, reason="keyCompromise",
             extra="", number="01", last="20250101000000Z", next="20400101000000Z", md="default"):
    index = directory / (name + ".index")
    entry = "R\t490101000000Z\t250101000000Z," + reason + "\t03\tunknown\t/CN=leaf\n"
    index.write_text(entry if revoked else "")
    crlnumber = directory / (name + ".number")
    crlnumber.write_text(number + "\n")
    config = directory / (name + ".cnf")
    config.write_text(f"[ca]\ndefault_ca=issuer\n[issuer]\ndatabase={index}\n"
                      f"certificate={issuer[0]}\nprivate_key={issuer[1]}\n"
                      f"crlnumber={crlnumber}\ndefault_md={md}\ndefault_crl_days=30\n"
                      "crl_extensions=crlext\n[crlext]\nauthorityKeyIdentifier=keyid:always\n" + extra)
    output = directory / (name + ".pem")
    ok(run_cli, "ca", "-config", config, "-gencrl", "-crl_lastupdate", last,
       "-crl_nextupdate", next, "-out", output)
    return output


@pytest.mark.parametrize("revoked,reason", [(False, "keyCompromise"), (True, "keyCompromise"),
    (True, "superseded"), (True, "certificateHold"), (True, "removeFromCRL"),
    (True, "keyTime,20240101000000Z"), (True, "holdInstruction,1.2.840.10040.2.2")])
def test_crl_encode_print_and_verify(run_cli, tmp_path, revoked, reason):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    path = make_crl(run_cli, tmp_path, root, revoked=revoked, reason=reason)
    result = ok(run_cli, "crl", "-in", path, "-noout", "-text", "-issuer", "-lastupdate",
                "-nextupdate", "-crlnumber", "-verify", "-CAfile", root[0])
    assert "verify OK" in result.stderr + result.stdout
    assert "crlNumber=0x01\n" in result.stdout
    assert "lastUpdate=Jan  1 00:00:00 2025 GMT\n" in result.stdout
    assert "nextUpdate=Jan  1 00:00:00 2040 GMT\n" in result.stdout
    assert ("Serial Number: 03" if revoked else "No Revoked Certificates.") in result.stdout
    der = tmp_path / "crl.der"
    ok(run_cli, "crl", "-in", path, "-outform", "DER", "-out", der)
    result = ok(run_cli, "crl", "-in", der, "-inform", "DER", "-noout", "-fingerprint", "-sha256")
    expected = ":".join(f"{b:02X}" for b in hashlib.sha256(der.read_bytes()).digest())
    assert result.stdout == "SHA2-256 Fingerprint=" + expected + "\n"
    bad = tmp_path / "bad.pem"
    ok(run_cli, "crl", "-in", path, "-badsig", "-out", bad)
    result = run_cli("crl", "-in", str(bad), "-verify", "-CAfile", str(root[0]), "-noout")
    assert result.exit_code == 1
    assert "verify failure" in result.stderr + result.stdout


@pytest.mark.parametrize("revoked,last,next,code,message", [
    (False, "20250101000000Z", "20400101000000Z", 0, ": OK"),
    (True, "20250101000000Z", "20400101000000Z", 2, "certificate revoked"),
    (False, "20310101000000Z", "20400101000000Z", 2, "CRL is not yet valid"),
    (False, "20250101000000Z", "20290101000000Z", 2, "CRL has expired"),
])
def test_revocation_and_crl_times(run_cli, tmp_path, revoked, last, next, code, message):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=3, serial=3)
    crl = make_crl(run_cli, tmp_path, root, revoked=revoked, last=last, next=next)
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore",
                     "-CRLfile", str(crl), "-crl_check", "-attime", NOW, str(leaf[0]))
    assert result.exit_code == code
    assert message in result.stderr + result.stdout


@pytest.mark.parametrize("idp,code,message", [
    ("onlyuser:TRUE", 0, ": OK"),
    ("onlyCA:TRUE", 2, "different CRL scope"),
    ("onlyAA:TRUE", 2, "different CRL scope"),
    ("indirectCRL:TRUE", 2, "unable to get certificate CRL"),
])
def test_issuing_distribution_point(run_cli, tmp_path, idp, code, message):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, serial=3, seed=3)
    crl = make_crl(run_cli, tmp_path, root, extra="issuingDistributionPoint=critical," + idp + "\n")
    text = ok(run_cli, "crl", "-in", crl, "-text", "-noout").stdout
    assert "X509v3 Issuing Distribution Point: critical" in text
    result = run_cli("verify", "-CAfile", str(root[0]), "-CRLfile", str(crl),
                     "-crl_check", "-attime", NOW, str(leaf[0]))
    assert result.exit_code == code
    assert message in result.stdout + result.stderr


def test_delta_crl_generation(run_cli, tmp_path):
    key = tmp_path / "ec.pem"
    ec_der = bytes.fromhex("30310201010420") + bytes(31) + b"\x01" + bytes.fromhex("a00a06082a8648ce3d030107")
    key.write_text("-----BEGIN EC PRIVATE KEY-----\n" + base64.b64encode(ec_der).decode() + "\n-----END EC PRIVATE KEY-----\n")
    root_path = tmp_path / "root.pem"
    conf = tmp_path / "ext.cnf"
    conf.write_text("[ext]\n" + CA_EXT)
    ok(run_cli, "x509", "-new", "-key", key, "-subj", "/CN=root", "-set_serial", "1",
       "-not_before", "20200101000000Z", "-not_after", "20490101000000Z",
       "-extfile", conf, "-extensions", "ext", "-out", root_path)
    root = root_path, key
    base = make_crl(run_cli, tmp_path, root, name="base", number="01", md="sha256")
    updated = make_crl(run_cli, tmp_path, root, name="new", number="02", revoked=True, md="sha256")
    delta = tmp_path / "delta.pem"
    ok(run_cli, "crl", "-in", base, "-gendelta", updated, "-key", root[1], "-out", delta)
    result = ok(run_cli, "crl", "-in", delta, "-text", "-noout", "-verify", "-CAfile", root[0])
    assert "X509v3 Delta CRL Indicator: critical" in result.stdout
    assert "Serial Number: 03" in result.stdout
    assert "verify OK" in result.stderr + result.stdout


def test_crl_distribution_point_sections(run_cli, tmp_path):
    extensions = ("crlDistributionPoints=point\n[point]\nfullname=URI:http://crl.example.test\n"
                  "reasons=keyCompromise,CACompromise\nCRLissuer=dirName:issuer\n"
                  "[issuer]\nCN=CRL Issuer\n")
    path, _ = cert(run_cli, tmp_path, "sample", extensions)
    result = ok(run_cli, "x509", "-in", path, "-noout", "-text")
    assert "Key Compromise, CA Compromise" in result.stdout
    assert "DirName:CN = CRL Issuer" in result.stdout
