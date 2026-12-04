"""Certificate format boundaries exercised through the public CLI."""
import hashlib

import pytest

from test_r1_der_extensions import seq, exp, tlv, OID
from test_r1_x509 import cert, ok
from test_r1_verify import CA_EXT, LEAF_EXT, NOW
from test_r2_verify import children, pem_der, change_cert
from test_r5_extension_printing import rendered


@pytest.mark.parametrize("field", [0, 1])
@pytest.mark.parametrize("tag,value", [
    (23, b"300101000000+0000"),
    (23, b"300101000000X"),
    (23, b"30010100000xZ"),
    (24, b"20300101000000.1Z"),
    (24, b"20300101000000X"),
    (24, b"2030010100000xZ"),
])
def test_verifier_enforces_certificate_time_grammar(run_cli, tmp_path, field, tag, value):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2)
    def mutate(tbs):
        dates = children(tbs[4])
        dates[field] = tlv(tag, value)
        tbs[4] = seq(*dates)
    leaf = change_cert(run_cli, tmp_path, leaf, root, mutate)
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore",
                     "-attime", NOW, str(leaf[0]))
    assert result.exit_code == 2
    date_name = "notBefore" if field == 0 else "notAfter"
    assert f"error {13 + field} at 0 depth lookup: format error in certificate's {date_name} field" in result.stderr


def test_generalized_certificate_dates_verify(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2)
    def mutate(tbs):
        tbs[4] = seq(tlv(24, b"20200101000000Z"), tlv(24, b"20490101000000Z"))
    leaf = change_cert(run_cli, tmp_path, leaf, root, mutate)
    result = ok(run_cli, "verify", "-CAfile", root[0], "-no-CApath", "-no-CAstore",
                "-attime", NOW, leaf[0])
    assert result.stdout == str(leaf[0]) + ": OK\n"


@pytest.mark.parametrize("empty_name", [False, True])
def test_legacy_subject_and_issuer_hash(run_cli, tmp_path, empty_name):
    path, _ = cert(run_cli, tmp_path, "hash", subject="/" if empty_name else "/CN=hash")
    tbs = children(children(pem_der(path))[0])
    subject_hash = int.from_bytes(hashlib.md5(tbs[5]).digest()[:4], "little")
    issuer_hash = int.from_bytes(hashlib.md5(tbs[3]).digest()[:4], "little")
    result = ok(run_cli, "x509", "-in", path, "-noout", "-subject_hash_old", "-issuer_hash_old")
    assert result.stdout == f"{subject_hash:08x}\n{issuer_hash:08x}\n"


@pytest.mark.parametrize("reasons", [b"\x00", b"\x07\x00\x80"])
def test_distribution_point_reason_bit_lengths(run_cli, tmp_path, reasons):
    der = seq(seq(exp(0, tlv(0xa0, tlv(0x86, b"https://crl.test"))), tlv(0x81, reasons)))
    text = rendered(run_cli, tmp_path, "crlDistributionPoints", der)
    assert "URI:https://crl.test" in text
    assert "Reasons:" in text
    if len(reasons) == 3:
        assert "AA Compromise" in text


def test_empty_distribution_point_is_invalid_extension(run_cli, tmp_path):
    path, _ = cert(run_cli, tmp_path, "empty-dp", "crlDistributionPoints=DER:30023000")
    result = run_cli("x509", "-in", str(path), "-noout", "-purpose")
    assert result.exit_code == 0
    assert "SSL client : Yes (WARNING code=-1)\n" in result.stdout


@pytest.mark.parametrize("known", [False, True])
def test_repeated_extension_oid_detection(run_cli, tmp_path, known):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2)
    def mutate(tbs):
        extensions = children(children(tbs[-1])[0])
        duplicate = (seq(bytes.fromhex("06096086480186f842010d"), tlv(4, tlv(22, b"note")))
                     if known else seq(OID, tlv(4, tlv(5))))
        tbs[-1] = exp(3, seq(*extensions, duplicate, duplicate))
    leaf = change_cert(run_cli, tmp_path, leaf, root, mutate)
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore",
                     "-attime", NOW, str(leaf[0]))
    assert result.exit_code == 2
    assert "Certificate includes more than one instance of a particular extension" in result.stderr


@pytest.mark.parametrize("size", [0, 1, 4, 5, 16, 17, 31])
def test_name_constraint_malformed_ip_display(run_cli, tmp_path, size):
    der = seq(tlv(0xa0, seq(tlv(0x87, bytes(size)))))
    text = rendered(run_cli, tmp_path, "nameConstraints", der)
    assert "Permitted:\n" in text
    first = 16 if size >= 16 else min(size, 4)
    first_text = ("0:0:0:0:0:0:0:0" if first == 16 else "0.0.0.0" if first == 4
                  else f"<invalid length={first}>")
    assert f"IP:{first_text}/<invalid length={size - first}>\n" in text
