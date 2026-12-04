"""Offline OCSP responder and client commands exercise ASN.1 time conversion."""
import pytest

from test_r1_x509 import cert, ok
from test_r1_verify import CA_EXT, LEAF_EXT
from test_r2_verify import children, contents


@pytest.mark.parametrize("status", ["good", "revoked", "unknown"])
@pytest.mark.parametrize("with_next_update", [False, True])
def test_offline_ocsp_status_roundtrip(run_cli, tmp_path, status, with_next_update):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=3)
    request = tmp_path / "request.der"
    ok(run_cli, "ocsp", "-issuer", root[0], "-cert", leaf[0], "-no_nonce", "-reqout", request)
    index = tmp_path / "index.txt"
    if status == "good":
        index.write_text("V\t490101000000Z\t\t03\tunknown\t/CN=leaf\n")
    elif status == "revoked":
        index.write_text("R\t490101000000Z\t250101000000Z,keyCompromise\t03\tunknown\t/CN=leaf\n")
    else:
        index.write_text("")
    response = tmp_path / "response.der"
    result = ok(run_cli, "ocsp", "-reqin", request, "-index", index,
                "-CA", root[0], "-rsigner", root[0], "-rkey", root[1],
                "-respout", response, "-resp_text", *(["-ndays", "1"] if with_next_update else []))
    assert "OCSP Response Status: successful (0x0)" in result.stdout
    assert "Cert Status: " + status in result.stdout
    assert ("Next Update:" in result.stdout) == with_next_update
    if status == "revoked":
        assert "Revocation Time: Jan  1 00:00:00 2025 GMT" in result.stdout
        assert "Revocation Reason: keyCompromise (0x1)" in result.stdout
    # Check the wire responseStatus ENUMERATED independently of the text printer.
    assert children(response.read_bytes())[0] == bytes.fromhex("0a0100")
    basic = contents(children(children(response.read_bytes())[1])[0])
    assert basic.startswith(bytes.fromhex("06092b0601050507300101"))
    checked = ok(run_cli, "ocsp", "-respin", response, "-issuer", root[0], "-cert", leaf[0],
                 "-CAfile", root[0], "-no-CApath", "-no-CAstore", "-no_nonce", "-no_check_time")
    assert "Response verify OK" in checked.stderr
    assert str(leaf[0]) + ": " + status + "\n" in checked.stdout
