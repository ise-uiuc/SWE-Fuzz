"""Trust and CRL lookups with broken links and multiple hashed candidates."""
import pytest

from test_r1_x509 import cert, ok
from test_r1_verify import CA_EXT, LEAF_EXT, NOW
from test_r1_crl import make_crl


def verify_args(leaf):
    return ["verify", "-no-CAfile", "-no-CApath", "-no-CAstore", "-attime", NOW]


@pytest.mark.parametrize("trailing_bad", [False, True])
def test_hashed_cert_directory_skips_bad_candidates(run_cli, tmp_path, trailing_bad):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=3)
    expired = cert(run_cli, tmp_path, "expired", CA_EXT, subject="/CN=root", serial=2,
                   after="20290101000000Z")
    trust = tmp_path / "trust"
    trust.mkdir()
    empty = tmp_path / "empty"
    empty.mkdir()
    hash_name = ok(run_cli, "x509", "-in", root[0], "-subject_hash", "-noout").stdout.strip()
    (trust / (hash_name + ".0")).symlink_to(trust / "missing.pem")
    (trust / (hash_name + ".1")).write_text("-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n")
    (trust / (hash_name + ".2")).write_bytes(expired[0].read_bytes())
    bad = b"-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n" if trailing_bad else b""
    (trust / (hash_name + ".3")).write_bytes(root[0].read_bytes() + bad)
    # Empty path segments and repeated directories are ignored.
    directories = str(empty) + ":" + str(trust) + "::" + str(trust)
    result = run_cli("verify", "-no-CAfile", "-no-CAstore", "-attime", NOW,
                     str(leaf[0]), env={"SSL_CERT_DIR": directories})
    assert result.exit_code == 0, result.stderr
    assert result.stdout == str(leaf[0]) + ": OK\n"


@pytest.mark.parametrize("lookup", ["CApath", "CAstore"])
def test_hashed_crl_lookup_cache_and_invalid_files(run_cli, tmp_path, lookup):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    first = cert(run_cli, tmp_path, "first", LEAF_EXT, issuer=root, seed=2, serial=2)
    second = cert(run_cli, tmp_path, "second", LEAF_EXT, issuer=root, seed=3, serial=4)
    crl = make_crl(run_cli, tmp_path, root)
    trust = tmp_path / "trust"
    trust.mkdir()
    hash_name = ok(run_cli, "x509", "-in", root[0], "-subject_hash", "-noout").stdout.strip()
    (trust / (hash_name + ".0")).write_bytes(root[0].read_bytes())
    (trust / (hash_name + ".r0")).write_text("-----BEGIN X509 CRL-----\nAAAA\n-----END X509 CRL-----\n")
    (trust / (hash_name + ".r1")).write_bytes(crl.read_bytes())
    (trust / (hash_name + ".r2")).write_bytes(crl.read_bytes())
    result = run_cli(*verify_args(first), "-" + lookup, str(trust), "-crl_check", str(first[0]), str(second[0]))
    assert result.exit_code == 0, result.stderr
    assert result.stdout == str(first[0]) + ": OK\n" + str(second[0]) + ": OK\n"


def test_store_file_loads_certs_crls_and_ignores_keys(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=3)
    crl = make_crl(run_cli, tmp_path, root)
    bundle = tmp_path / "store.pem"
    bundle.write_bytes(root[1].read_bytes() + root[0].read_bytes() + crl.read_bytes())
    result = run_cli(*verify_args(leaf), "-CAstore", str(bundle), "-crl_check", str(leaf[0]))
    assert result.exit_code == 0, result.stderr
    assert result.stdout == str(leaf[0]) + ": OK\n"


@pytest.mark.parametrize("mode", ["empty", "malformed", "irrelevant"])
def test_store_without_matching_issuer(run_cli, tmp_path, mode):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=3)
    path = tmp_path / "store.pem"
    if mode == "irrelevant":
        other = cert(run_cli, tmp_path, "other", CA_EXT, seed=2)
        path.write_bytes(other[0].read_bytes())
    else:
        path.write_text("" if mode == "empty" else "-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n")
    result = run_cli(*verify_args(leaf), "-CAstore", str(path), str(leaf[0]))
    assert result.exit_code == 2
    assert "error 20 at 0 depth lookup: unable to get local issuer certificate" in result.stderr


@pytest.mark.parametrize("mode", ["file", "directory"])
def test_default_trust_locations_from_environment(run_cli, tmp_path, mode):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=3)
    trust = tmp_path / "trust"
    trust.mkdir()
    empty = tmp_path / "empty.pem"
    empty.write_text("")
    hash_name = ok(run_cli, "x509", "-in", root[0], "-subject_hash", "-noout").stdout.strip()
    if mode == "directory":
        (trust / (hash_name + ".0")).write_bytes(root[0].read_bytes())
    env = {"SSL_CERT_FILE": str(root[0] if mode == "file" else empty), "SSL_CERT_DIR": str(trust)}
    result = run_cli("verify", "-no-CAstore", "-attime", NOW, str(leaf[0]), env=env)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == str(leaf[0]) + ": OK\n"
