"""CMP's TLS identity policy opts in to CN checks under DNS constraints."""
import pytest

from test_r1_x509 import cert
from test_r1_verify import CA_EXT, LEAF_EXT, NOW
from test_r1_der_extensions import seq, aset, CN, tlv
from test_r2_verify import change_cert
from test_r4_tls_verify import tls_server


@pytest.mark.parametrize("name,message", [
    (b"outside.other.test", "permitted subtree violation"),
    (b"bad\x00.example.test", "unsupported or invalid name syntax"),
    (b"valid.example.test", "transfer timeout"),
    (b"ABC09_.example.test", "transfer timeout"),
    (b"a-b.example.test", "transfer timeout"),
    (b"valid.example.test\x00\x00", "transfer timeout"),
    (b"singlelabel", "transfer timeout"),
    (b".outside.test", "transfer timeout"),
    (b"outside.test.", "transfer timeout"),
    (b"outside..test", "transfer timeout"),
    (b"outside-.test", "transfer timeout"),
    (b"outside.-test", "transfer timeout"),
    (b"-outside.test", "transfer timeout"),
    (b"outside.test-", "transfer timeout"),
    (b"outside.*test", "transfer timeout"),
    ("é.other.test".encode(), "transfer timeout"),
    (b"", "transfer timeout"),
])
def test_tls_common_name_constraints(run_cli, tmp_path, name, message):
    root = cert(run_cli, tmp_path, "root", CA_EXT + "nameConstraints=permitted;DNS:.example.test\n")
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT + "subjectAltName=DNS:server.example.test\n",
                issuer=root, seed=2)
    def mutate(tbs):
        tbs[5] = seq(aset(seq(CN, tlv(12, name))))
    leaf = change_cert(run_cli, tmp_path, leaf, root, mutate)
    with tls_server(run_cli, tmp_path, leaf, root) as address:
        result = run_cli("cmp", "-config", "", "-cmd", "genm", "-ref", "client", "-secret", "pass:secret",
            "-server", address, "-tls_used", "-tls_trusted", str(root[0]), "-tls_host", "server.example.test",
            "-attime", NOW, "-msg_timeout", "2", "-no_proxy", "127.0.0.1", timeout=10)
    assert result.exit_code == 1
    assert message in result.stdout + result.stderr, result.stdout + result.stderr
