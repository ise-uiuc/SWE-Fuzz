"""Signed CRL lookups with negative serials and special integer encodings."""
import pytest

from test_r1_x509 import cert, ok
from test_r1_verify import CA_EXT, LEAF_EXT, NOW
from test_r1_der_extensions import seq, exp, tlv
from test_r2_asn1_templates import integer
from test_r5_crl_decode import signed_crl, revoked, extension, AKID, DELTA, CRL_NUMBER


@pytest.mark.parametrize("value", [-32768, -32769, -8388608, -8388609, -(2**127), -(2**127 + 1)])
def test_negative_integer_minimum_and_padding(run_cli, tmp_path, value):
    path = tmp_path / "integer.der"
    result = ok(run_cli, "asn1parse", "-genstr", f"INTEGER:{value}", "-out", path)
    assert path.read_bytes() == integer(value)
    digits = 2 * (((-value).bit_length() + 7) // 8)
    assert "prim: INTEGER           :-" + f"{-value:0{digits}X}" + "\n" in result.stdout


@pytest.mark.parametrize("serial,revoked_status", [(-9, True), (-2, True), (1, True), (8, True), (-7, False), (3, False)])
def test_crl_binary_search_mixed_signed_serials(run_cli, tmp_path, serial, revoked_status):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, serial=serial, seed=3)
    # Deliberately unsorted so the lookup must compare signs and order negative
    # magnitudes in the opposite direction to positive magnitudes.
    path = signed_crl(run_cli, tmp_path, root, [revoked(n) for n in (8, -2, 1, -9)])
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore", "-attime", NOW,
                     "-CRLfile", str(path), "-crl_check", str(leaf[0]))
    assert result.exit_code == (2 if revoked_status else 0), result.stderr
    if revoked_status:
        assert "error 23 at 0 depth lookup: certificate revoked\n" in result.stderr
    else:
        assert result.stdout == str(leaf[0]) + ": OK\n"


@pytest.mark.parametrize("kind", ["critical_akid", "freshest", "delta_without_number"])
def test_special_crl_extensions(run_cli, tmp_path, kind):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, serial=3, seed=3)
    if kind == "critical_akid":
        exts = [extension(AKID, seq(), critical=True)]
        expected = "X509v3 Authority Key Identifier: critical\n"
    elif kind == "freshest":
        point = seq(exp(0, exp(0, tlv(0x86, b"http://crl.test/delta"))))
        exts = [extension(bytes.fromhex("0603551d2e"), seq(point)), extension(CRL_NUMBER, integer(1))]
        expected = "URI:http://crl.test/delta\n"
    else:
        exts = [extension(DELTA, integer(1), critical=True)]
        expected = "X509v3 Delta CRL Indicator: critical\n            1\n"
    path = signed_crl(run_cli, tmp_path, root, extensions=exts)
    text = ok(run_cli, "crl", "-in", path, "-text", "-noout").stdout
    assert expected in text
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore", "-attime", NOW,
                     "-CRLfile", str(path), "-crl_check", str(leaf[0]))
    if kind == "delta_without_number":
        assert result.exit_code == 2
        assert "error 3 at 0 depth lookup: unable to get certificate CRL\n" in result.stderr
    else:
        assert result.exit_code == 0, result.stderr
        assert result.stdout == str(leaf[0]) + ": OK\n"
