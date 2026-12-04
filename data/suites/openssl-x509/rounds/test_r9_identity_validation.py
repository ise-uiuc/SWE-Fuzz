"""Validate CLI identity inputs and SMTPUTF8 mailbox verification."""
import pytest

from test_r1_der_extensions import seq, tlv, exp, utf
from test_r1_x509 import cert, ok
from test_r1_verify import CA_EXT, NOW


@pytest.mark.parametrize("host", ["a", "x" * 257, "a" * 64 + ".test", "a..test",
                                  "a-.test", "-a.test", "a.-test", "a.test.", "a.test-",
                                  "*.test", "a!.test", "é.test"])
def test_invalid_host_cli_diagnostic(run_cli, tmp_path, host):
    path, _ = cert(run_cli, tmp_path, "identity")
    result = run_cli("x509", "-in", str(path), "-noout", "-checkhost", host)
    assert result.exit_code == 1
    assert "Invalid host name: " + host + "\n" in result.stderr


@pytest.mark.parametrize("email", ["", "no-at-sign", "a" * 65 + "@example.test",
                                   "a" * 321, "a@x", "a@-example.test", "a@example-.test",
                                   "a@a..test", "a@example.test.", "a@exa!mple.test",
                                   "a@é.test", "é@-example.test"])
def test_invalid_email_cli_diagnostic(run_cli, tmp_path, email):
    path, _ = cert(run_cli, tmp_path, "identity")
    result = run_cli("x509", "-in", str(path), "-noout", "-checkemail", email)
    assert result.exit_code == 1
    assert "Invalid email address: " + email + "\n" in result.stderr


@pytest.mark.parametrize("mailbox,expected", [("é@example.test", "é@example.test"),
                                            ("é@é.test", "é@é.test"),
                                            ("é@example.test", "è@example.test"),
                                            ("é@example.test", "é@EXAMPLE.TEST")])
def test_smtputf8_mailbox_matching(run_cli, tmp_path, mailbox, expected):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    smtp_oid = bytes.fromhex("06082b06010505070809")
    san = seq(tlv(0xa0, smtp_oid + exp(0, utf(mailbox))))
    leaf = cert(run_cli, tmp_path, "leaf", "subjectAltName=DER:" + san.hex(), issuer=root, seed=2)
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore",
                     "-attime", NOW, "-verify_email", expected, str(leaf[0]))
    # SMTPUTF8 otherName values are compared as UTF-8 octets in v3_utl.c.
    match = mailbox == expected
    assert result.exit_code == (0 if match else 2), result.stderr
    if match:
        assert result.stdout == str(leaf[0]) + ": OK\n"
    else:
        assert "error 63 at 0 depth lookup: email address mismatch\n" in result.stderr


@pytest.mark.parametrize("email", ["@example.test", "a@b@example.test", "a@exam_ple.test"])
def test_permitted_email_input_syntax(run_cli, tmp_path, email):
    path, _ = cert(run_cli, tmp_path, "identity", "subjectAltName=email:" + email)
    result = ok(run_cli, "x509", "-in", path, "-noout", "-checkemail", email)
    assert result.stdout == "Email " + email + " does match certificate\n"
