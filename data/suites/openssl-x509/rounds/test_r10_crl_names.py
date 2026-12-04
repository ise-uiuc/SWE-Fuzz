"""Distribution-point GeneralNames are compared when selecting a CRL."""
import pytest

from test_r1_der_extensions import seq, tlv, exp, utf, OID, aset, CN
from test_r1_verify import CA_EXT, LEAF_EXT, NOW
from test_r1_x509 import cert, ok
from test_r3_printing import csr
from test_r5_crl_decode import signed_crl, extension, IDP


def edi(party, assigner=None, tag=12):
    return tlv(0xa5, (exp(0, utf(assigner)) if assigner is not None else b"")
               + exp(1, tlv(tag, party.encode())))


def other(value, oid=OID):
    return tlv(0xa0, oid + exp(0, value))


@pytest.mark.parametrize("certificate_name,crl_name,match", [
    (edi("party"), edi("party"), True),
    (edi("party", "assigner"), edi("party", "assigner"), True),
    (edi("party"), edi("party", "assigner"), False),
    (edi("party", "assigner"), edi("party"), False),
    (edi("party", "assigner"), edi("party", "different"), False),
    (edi("party"), edi("different"), False),
    (edi("party"), edi("party", tag=20), False),
    (tlv(0xa3, seq(utf("x400"))), tlv(0xa3, seq(utf("x400"))), True),
    (tlv(0xa3, seq(utf("x400"))), tlv(0xa3, seq(utf("different"))), False),
    (tlv(0x88, OID[2:]), tlv(0x88, OID[2:]), True),
    (tlv(0x88, OID[2:]), tlv(0x88, bytes.fromhex("2a0305")), False),
    (other(tlv(5)), other(tlv(5)), True),
    (other(OID), other(OID), True),
    (other(OID), other(tlv(6, bytes.fromhex("2a0305"))), False),
    (other(tlv(1, b"\xff")), other(tlv(1, b"\x00")), False),
    (other(tlv(1, b"\xff")), other(tlv(1, b"\xff")), True),
    (other(utf("value")), other(tlv(4, b"value")), False),
    (other(utf("value")), other(utf("value")), True),
    (other(seq(utf("value"))), other(seq(utf("value"))), True),
    (other(tlv(5)), other(tlv(5), tlv(6, bytes.fromhex("2a0305"))), False),
    (tlv(0x87, bytes([192, 0, 2, 1])), tlv(0x87, bytes([192, 0, 2, 1])), True),
    (tlv(0x87, bytes([192, 0, 2, 1])), tlv(0x87, bytes([192, 0, 2, 2])), False),
    (tlv(0x82, b"scope.test"), tlv(0x86, b"scope.test"), False),
])
def test_crl_distribution_point_name_comparison(run_cli, tmp_path, certificate_name, crl_name, match):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    points = seq(seq(exp(0, tlv(0xa0, certificate_name))))
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT + "crlDistributionPoints=DER:" + points.hex(),
                issuer=root, serial=3, seed=2)
    idp = seq(exp(0, tlv(0xa0, crl_name)))
    crl = signed_crl(run_cli, tmp_path, root, extensions=[extension(IDP, idp, critical=True)])
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore",
                     "-CRLfile", str(crl), "-crl_check", "-extended_crl", "-attime", NOW, str(leaf[0]))
    assert result.exit_code == (0 if match else 2), result.stderr
    if match:
        assert result.stdout == str(leaf[0]) + ": OK\n"
    else:
        assert "error 44 at 0 depth lookup: different CRL scope" in result.stderr


def test_legacy_name_prints_unknown_oid_and_multivalued_rdn(run_cli, tmp_path):
    name = seq(aset(seq(CN, utf("a/+")), seq(OID, utf("v"))))
    path = csr(run_cli, tmp_path, name=name)
    result = ok(run_cli, "req", "-inform", "DER", "-in", path,
                "-subject", "-noout", "-nameopt", "compat")
    # DER sorts the shorter unknown-OID entry before the commonName.
    assert result.stdout == "subject=/1.2.3.4=v+CN=a\\/\\+\n"


def test_large_verify_depth_is_clamped_without_overflow(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2)
    result = ok(run_cli, "verify", "-CAfile", root[0], "-no-CApath", "-no-CAstore",
                "-verify_depth", "2147483647", "-attime", NOW, leaf[0])
    assert result.stdout == str(leaf[0]) + ": OK\n"


def test_legacy_name_rejects_expanded_output_over_one_megabyte(run_cli, tmp_path):
    # The encoded Name is below the decoder's 1 MiB limit. Each NUL expands
    # to four characters (\\x00), crossing the legacy printer's output limit.
    name = seq(aset(seq(CN, tlv(12, bytes(262145)))))
    path = csr(run_cli, tmp_path, name=name)
    result = run_cli("req", "-inform", "DER", "-in", str(path), "-noout", "-text",
                     "-nameopt", "compat")
    assert result.exit_code == 0, result.stderr
    assert "Error printing certificate request\n" in result.stderr
    assert result.stdout == ("Certificate Request:\n    Data:\n"
                             "        Version: 1 (0x0)\n        Subject: ")
