"""Hand-encoded CRLs exercise extension decoding and indirect entry lookup."""
import base64

import pytest

from test_r1_x509 import cert, ok
from test_r1_verify import CA_EXT, LEAF_EXT, NOW
from test_r1_der_extensions import seq, exp, tlv, aset, utf, CN
from test_r2_asn1_templates import integer
from test_r2_verify import children, pem_der


ED25519 = seq(bytes.fromhex("06032b6570"))
CRL_NUMBER = bytes.fromhex("0603551d14")
DELTA = bytes.fromhex("0603551d1b")
IDP = bytes.fromhex("0603551d1c")
CERT_ISSUER = bytes.fromhex("0603551d1d")
REASON = bytes.fromhex("0603551d15")
INVALIDITY = bytes.fromhex("0603551d18")
AKID = bytes.fromhex("0603551d23")


def extension(oid, value, critical=False):
    return seq(oid, *([tlv(1, b"\xff")] if critical else []), tlv(4, value))


def revoked(serial, *extensions):
    return seq(integer(serial), tlv(23, b"250101000000Z"), *([seq(*extensions)] if extensions else []))


def crl_der(name, entries=(), extensions=(), version=1):
    info = seq(*([integer(version)] if version is not None else []), ED25519, name,
               tlv(23, b"250101000000Z"), tlv(23, b"400101000000Z"),
               *([seq(*entries)] if entries else []), *([exp(0, seq(*extensions))] if extensions else []))
    return seq(info, ED25519, tlv(3, b"\x00" + bytes(64)))


def signed_crl(run_cli, directory, root, entries=(), extensions=(), version=1):
    name = children(children(pem_der(root[0]))[0])[5]
    fields = children(crl_der(name, entries, extensions, version))
    source, signature = directory / "crl-info.der", directory / "crl.sig"
    source.write_bytes(fields[0])
    ok(run_cli, "pkeyutl", "-sign", "-rawin", "-inkey", root[1], "-in", source, "-out", signature)
    fields[2] = tlv(3, b"\x00" + signature.read_bytes())
    path = directory / "crl.pem"
    path.write_text("-----BEGIN X509 CRL-----\n" + base64.b64encode(seq(*fields)).decode() + "\n-----END X509 CRL-----\n")
    return path


@pytest.mark.parametrize("oid,message", [
    (IDP, "CRL: malformed CRL issuing distribution point"),
    (CRL_NUMBER, "CRL: malformed CRL number extension"),
    (DELTA, "CRL: malformed Delta CRL Indicator"),
])
@pytest.mark.parametrize("duplicate", [False, True])
def test_crl_malformed_top_level_extensions(run_cli, tmp_path, oid, message, duplicate):
    value = seq() if oid == IDP else integer(1)
    exts = [extension(oid, value)] * 2 if duplicate else [extension(oid, tlv(5))]
    path = tmp_path / "bad.der"
    path.write_bytes(crl_der(seq(), extensions=exts))
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path), "-item", "X509_CRL")
    assert result.exit_code == 1
    assert message in result.stderr


@pytest.mark.parametrize("indirect", [None, False])
def test_entry_issuer_requires_indirect_crl(run_cli, tmp_path, indirect):
    names = seq(exp(4, seq(aset(seq(CN, utf("Other"))))))
    entry = revoked(3, extension(CERT_ISSUER, names, critical=True))
    exts = [] if indirect is None else [extension(IDP, seq(tlv(0x81, b"\xff")), critical=True)]
    path = tmp_path / "bad.der"
    path.write_bytes(crl_der(seq(), [entry], exts))
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path), "-item", "X509_CRL")
    assert result.exit_code == 1
    assert "CRL Certificate Issuer extension requires Indirect CRL flag to be set" in result.stderr


@pytest.mark.parametrize("value", [tlv(5), tlv(24, b"203001010000Z")])
def test_bad_entry_invalidity_date_rejects_crl(run_cli, tmp_path, value):
    entry = revoked(3, extension(INVALIDITY, value))
    path = tmp_path / "bad.der"
    path.write_bytes(crl_der(seq(), [entry]))
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path), "-item", "X509_CRL")
    assert result.exit_code == 1
    assert "invalidityDate in CRL is not well-formed" in result.stderr


@pytest.mark.parametrize("oid", [CERT_ISSUER, REASON, AKID])
@pytest.mark.parametrize("duplicate", [False, True])
def test_malformed_optional_extensions_preserve_revocation(run_cli, tmp_path, oid, duplicate):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, serial=3, seed=3)
    valid = tlv(10, b"\x01") if oid == REASON else seq()
    exts = [extension(oid, valid)] * 2 if duplicate else [extension(oid, tlv(5))]
    entry_exts, crl_exts = ([], exts) if oid == AKID else (exts, [])
    path = signed_crl(run_cli, tmp_path, root, [revoked(3, *entry_exts)], crl_exts)
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore", "-attime", NOW,
                     "-CRLfile", str(path), "-crl_check", str(leaf[0]))
    assert result.exit_code == 2
    # These optional extension errors mark the CRL invalid internally, but
    # the default CRL lookup still uses its signed revocation entries.
    assert "error 23 at 0 depth lookup: certificate revoked" in result.stderr


@pytest.mark.parametrize("match,inherit", [(True, False), (False, False), (True, True), (False, True)])
def test_indirect_entry_issuer_and_inheritance(run_cli, tmp_path, match, inherit):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, serial=3, seed=3)
    root_name = children(children(pem_der(root[0]))[0])[5]
    other_name = seq(aset(seq(CN, utf("Other"))))
    issuer = root_name if match else other_name
    # Non-directory GeneralNames are skipped when matching entry issuers.
    names = seq(tlv(0x82, b"issuer.test"), exp(4, issuer))
    issuer_ext = extension(CERT_ISSUER, names, critical=True)
    entries = [revoked(1, issuer_ext), revoked(3)] if inherit else [revoked(3, issuer_ext), revoked(4)]
    path = signed_crl(run_cli, tmp_path, root, entries,
                      [extension(IDP, seq(tlv(0x84, b"\xff")), critical=True)])
    text = ok(run_cli, "crl", "-in", path, "-text", "-noout").stdout
    assert "Indirect CRL" in text
    assert "DNS:issuer.test" in text
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore", "-attime", NOW,
                     "-CRLfile", str(path), "-crl_check", "-extended_crl", str(leaf[0]))
    assert result.exit_code == (2 if match else 0), result.stderr
    if match:
        assert "certificate revoked" in result.stderr
    else:
        assert result.stdout == str(leaf[0]) + ": OK\n"


@pytest.mark.parametrize("version,expected", [(None, "Version 1 (0x0)"), (-1, "Version unknown (-1)"), (7, "Version unknown (7)")])
def test_crl_version_text(run_cli, tmp_path, version, expected):
    path = tmp_path / "version.der"
    path.write_bytes(crl_der(seq(), version=version))
    result = ok(run_cli, "crl", "-inform", "DER", "-in", path, "-text", "-noout", "-nameopt", "multiline")
    assert expected in result.stdout
    assert "Issuer:\n" in result.stdout


def test_critical_crl_entry_extension(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, serial=3, seed=3)
    path = signed_crl(run_cli, tmp_path, root,
                      [revoked(4, extension(REASON, tlv(10, b"\x01"), critical=True))])
    args = ["verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore", "-attime", NOW,
            "-CRLfile", str(path), "-crl_check"]
    bad = run_cli(*args, str(leaf[0]))
    assert bad.exit_code == 2
    assert "unhandled critical CRL extension" in bad.stderr
    good = run_cli(*args, "-ignore_critical", str(leaf[0]))
    assert good.exit_code == 0, good.stderr
    assert good.stdout == str(leaf[0]) + ": OK\n"
