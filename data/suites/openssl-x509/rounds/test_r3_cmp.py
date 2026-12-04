"""Offline CMP enrollment exercises certificate confirmation digests."""
import base64
import pytest

from test_r1_x509 import cert, ok
from test_r1_verify import CA_EXT, LEAF_EXT, NOW
from test_r1_containers import RSA_KEY
from test_r2_algorithms import ec_key
from test_r1_der_extensions import seq, tlv
from test_r2_asn1_templates import integer


def test_cmp_certificate_confirmation(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=2)
    output = tmp_path / "enrolled.pem"
    result = run_cli("cmp", "-config", "", "-cmd", "ir", "-use_mock_srv",
        "-ref", "client", "-secret", "pass:shared", "-srv_ref", "server", "-srv_secret", "pass:shared",
        "-newkey", str(leaf[1]), "-subject", "/CN=leaf", "-rsp_cert", str(leaf[0]),
        "-out_trusted", str(root[0]), "-attime", NOW, "-certout", str(output))
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "received PKICONF" in result.stdout + result.stderr
    assert output.read_bytes() == leaf[0].read_bytes()


def cmp_enroll(run_cli, root, leaf, output, *options):
    return run_cli("cmp", "-config", "", "-cmd", "ir", "-use_mock_srv",
        "-ref", "client", "-secret", "pass:shared", "-srv_ref", "server", "-srv_secret", "pass:shared",
        "-newkey", str(leaf[1]), "-subject", "/CN=leaf", "-rsp_cert", str(leaf[0]),
        "-out_trusted", str(root[0]), "-attime", NOW, "-certout", str(output), *options)


@pytest.mark.parametrize("option,value,message", [
    ("-verify_hostname", "wrong.test", "Expected hostname(s) = wrong.test"),
    ("-verify_email", "wrong@example.test", "Expected email address = wrong@example.test"),
    ("-verify_ip", "192.0.2.2", "Expected IP address = 192.0.2.2"),
])
def test_cmp_verification_diagnostics(run_cli, tmp_path, option, value, message):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT + "subjectAltName=DNS:example.test,email:user@example.test,IP:192.0.2.1\n",
                issuer=root, seed=2, serial=2)
    result = cmp_enroll(run_cli, root, leaf, tmp_path / "enrolled.pem", option, value)
    assert result.exit_code == 1
    assert message in result.stdout + result.stderr
    assert "Certificate verification at depth =" in result.stderr + result.stdout


def test_cmp_untrusted_diagnostics(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    unrelated = cert(run_cli, tmp_path, "unrelated", CA_EXT, seed=3)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=2)
    result = cmp_enroll(run_cli, unrelated, leaf, tmp_path / "enrolled.pem")
    assert result.exit_code == 1
    assert "unable to get local issuer certificate" in result.stdout + result.stderr
    assert "Non-trusted certs:" in result.stdout + result.stderr
    assert "Certs in trust store:" in result.stdout + result.stderr


@pytest.mark.parametrize("algorithm,options", [
    ("ed448", []), ("rsa", ["-sha384"]),
    ("rsa", ["-sha256", "-sigopt", "rsa_padding_mode:pss", "-sigopt", "rsa_pss_saltlen:32"]),
    ("ec", ["-sha256"]),
])
def test_cmp_confirmation_digest_algorithms(run_cli, tmp_path, algorithm, options):
    key = tmp_path / "key.pem"
    if algorithm == "rsa":
        key.write_text(RSA_KEY)
    elif algorithm == "ed448":
        der = seq(integer(0), seq(bytes.fromhex("06032b6571")), tlv(4, tlv(4, bytes([1])*57)))
        key.write_text("-----BEGIN PRIVATE KEY-----\n" + base64.b64encode(der).decode() + "\n-----END PRIVATE KEY-----\n")
    else:
        key = ec_key(tmp_path, "P256", "key")
    config = tmp_path / "ext.cnf"
    config.write_text("[req]\ndistinguished_name=dn\n[dn]\n[ext]\n" + CA_EXT)
    certificate = tmp_path / "leaf.pem"
    ok(run_cli, "req", "-new", "-x509", "-key", key, "-subj", "/CN=leaf", "-config", config,
        "-extensions", "ext", "-set_serial", "1", "-not_before", "20200101000000Z", "-not_after", "20490101000000Z",
        "-out", certificate, *options)
    output = tmp_path / "enrolled.pem"
    result = cmp_enroll(run_cli, (certificate, key), (certificate, key), output, "-auth_level", "0")
    if algorithm == "ed448":
        # SHAKE256 has no fixed EVP digest size for certConf in this build.
        assert result.exit_code == 1
        assert "error creating certconf" in result.stdout + result.stderr
        return
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "received PKICONF" in result.stdout + result.stderr
    assert output.read_bytes() == certificate.read_bytes()
