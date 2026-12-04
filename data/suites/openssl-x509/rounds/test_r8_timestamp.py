"""Timestamp rejection responses exercise ASN.1 status-string aggregation."""
import pytest

from test_r1_der_extensions import seq, tlv, utf
from test_r2_asn1_templates import integer
from test_r1_x509 import cert, ok


@pytest.mark.parametrize("status,strings,label,joined", [
    (2, ["Denied"], "rejection", "Denied"),
    (3, ["Waiting", "for", "approval"], "waiting", "Waiting/for/approval"),
    (4, ["", "Warning", ""], "revocationWarning", "/Warning/"),
    (5, [""], "revocationNotification", ""),
    (-1, ["Negative"], "unknown code", "Negative"),
    (99, ["Future", "status"], "unknown code", "Future/status"),
])
def test_timestamp_response_status_text(run_cli, tmp_path, status, strings, label, joined):
    response = tmp_path / "response.der"
    response.write_bytes(seq(seq(integer(status), seq(*(utf(s) for s in strings)))))
    config = tmp_path / "openssl.cnf"
    config.write_text("[req]\ndistinguished_name=dn\n[dn]\n")
    root, _ = cert(run_cli, tmp_path, "root")
    result = run_cli("ts", "-verify", "-config", str(config), "-in", str(response),
                     "-digest", "00" * 32, "-CAfile", str(root))
    assert result.exit_code == 1
    assert result.stdout == "Verification: FAILED\n"
    assert ("status code: " + label + ", status text: " + joined +
            ", failure codes: unspecified") in result.stderr
    restored = tmp_path / "restored.der"
    ok(run_cli, "ts", "-reply", "-config", config, "-in", response, "-out", restored)
    assert restored.read_bytes() == response.read_bytes()


def test_timestamp_response_failure_bits(run_cli, tmp_path):
    # RFC 3161: badAlg=0, badRequest=2, badDataFormat=5, timeNotAvailable=14,
    # unacceptedPolicy=15, unacceptedExtension=16, addInfoNotAvailable=17,
    # systemFailure=25.
    bits = bytearray(4)
    for bit in [0, 2, 5, 14, 15, 16, 17, 25]:
        bits[bit // 8] |= 0x80 >> (bit % 8)
    response = tmp_path / "response.der"
    response.write_bytes(seq(seq(integer(2), seq(utf("Denied")), tlv(3, b"\x06" + bytes(bits)))))
    config = tmp_path / "openssl.cnf"
    config.write_text("[req]\ndistinguished_name=dn\n[dn]\n")
    root, _ = cert(run_cli, tmp_path, "root")
    result = run_cli("ts", "-verify", "-config", str(config), "-in", str(response),
                     "-digest", "00" * 32, "-CAfile", str(root))
    assert result.exit_code == 1
    assert "status code: rejection, status text: Denied, failure codes: " + (
        "badAlg,badRequest,badDataFormat,timeNotAvailable,unacceptedPolicy,"
        "unacceptedExtension,addInfoNotAvailable,systemFailure") in result.stderr


def test_timestamp_status_text_limit(run_cli, tmp_path):
    response = tmp_path / "response.der"
    response.write_bytes(seq(seq(integer(2), seq(utf("a" * 1048576), utf("b")))))
    config = tmp_path / "openssl.cnf"
    config.write_text("[req]\ndistinguished_name=dn\n[dn]\n")
    root, _ = cert(run_cli, tmp_path, "root")
    result = run_cli("ts", "-verify", "-config", str(config), "-in", str(response),
                     "-digest", "00" * 32, "-CAfile", str(root))
    assert result.exit_code == 1
    assert result.stdout == "Verification: FAILED\n"
    assert result.stderr == "Using configuration from " + str(config) + "\n"
