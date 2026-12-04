"""DNS wildcard grammar and identity comparisons through x509 and verify."""
import pytest

from test_r1_x509 import cert, ok
from test_r1_verify import CA_EXT, LEAF_EXT, NOW


@pytest.mark.parametrize("pattern,host,match", [
    ("*.example.test", "a.example.test", True),
    ("*.example.test", "a.b.example.test", False),
    ("*.example.test", "example.test", False),
    ("*.example.test", "xn--abc.example.test", True),
    ("w*.example.test", "www.example.test", True),
    ("*w.example.test", "www.example.test", True),
    ("w*.example.test", "xn--w.example.test", False),
    ("w*w.example.test", "www.example.test", False),
    ("**.example.test", "www.example.test", False),
    ("www.*.test", "www.example.test", False),
    ("xn--*.example.test", "xn--abc.example.test", False),
    ("*.test", "www.test", False),
    ("*.example.test.", "www.example.test", False),
    ("*.example-.test", "www.example.test", False),
    ("*.-example.test", "www.example.test", False),
    ("*..example.test", "www.example.test", False),
    ("-*.example.test", "www.example.test", False),
    ("*_.example.test", "www_.example.test", False),
    ("*.exam_ple.test", "www.exam_ple.test", False),
    ("W*.EXAMPLE.TEST", "www.example.test", True),
    ("www.example.test", "WWW.EXAMPLE.TEST", True),
    ("*.example.test", ".example.test", True),
    ("www.example.test", ".example.test", True),
    ("www.example.test", ".test", True),
    ("www.example.test", ".other.test", False),
    ("a*.example.test", "a.example.test", True),
    ("*a.example.test", "a.example.test", True),
])
def test_dns_identity_grammar(run_cli, tmp_path, pattern, host, match):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT + "subjectAltName=DNS:" + pattern + "\n",
                issuer=root, seed=2)
    result = run_cli("x509", "-in", str(leaf[0]), "-noout", "-checkhost", host)
    assert result.exit_code == (0 if match else 1), result.stderr
    prefix = "" if match else "Certificate may not verify: error hostname mismatch\n"
    assert result.stdout == prefix + "Hostname " + host + (" does" if match else " does NOT") + " match certificate\n"
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore",
                     "-attime", NOW, "-verify_hostname", host, str(leaf[0]))
    assert result.exit_code == (0 if match else 2), result.stderr
    if match:
        assert result.stdout == str(leaf[0]) + ": OK\n"
    else:
        assert "error 62 at 0 depth lookup: hostname mismatch" in result.stderr


@pytest.mark.parametrize("options", [
    ["-verify_hostname", "wrong.test", "-verify_hostname", "example.test"],
    ["-verify_email", "wrong@example.test", "-verify_email", "user@example.test"],
    ["-verify_ip", "192.0.2.2", "-verify_ip", "192.0.2.1"],
])
def test_identity_replacement(run_cli, tmp_path, options):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT +
                "subjectAltName=DNS:example.test,email:user@example.test,IP:192.0.2.1\n",
                issuer=root, seed=2)
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore",
                     "-attime", NOW, *options, str(leaf[0]))
    assert result.exit_code == 0, result.stderr
    assert result.stdout == str(leaf[0]) + ": OK\n"
