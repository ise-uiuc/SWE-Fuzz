"""PEM trust bundles also decode embedded traditional and PKCS#8 keys."""
import base64

import pytest

from test_r1_containers import RSA_KEY
from test_r1_der_extensions import seq, tlv
from test_r1_x509 import cert, ok
from test_r1_verify import CA_EXT, LEAF_EXT, NOW
from test_r2_algorithms import ec_key
from test_r2_asn1_templates import integer
from test_r2_verify import pem_der


def pem(label, der):
    return "-----BEGIN " + label + "-----\n" + base64.b64encode(der).decode() + "\n-----END " + label + "-----\n"


def check(run_cli, bundle, leaf, *options):
    return run_cli("verify", "-no-CApath", "-no-CAstore", "-CAfile", str(bundle),
                   "-attime", NOW, *options, str(leaf[0]))


@pytest.mark.parametrize("kind", ["rsa", "ec", "rsa-pkcs8", "ec-pkcs8"])
def test_trust_bundle_decodes_private_keys(run_cli, tmp_path, kind):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2)
    source = tmp_path / "source.pem"
    if kind.startswith("rsa"):
        source.write_text(RSA_KEY)
    else:
        source = ec_key(tmp_path, "P256", "source")
    key = tmp_path / "key.pem"
    if kind.endswith("pkcs8"):
        ok(run_cli, "pkcs8", "-topk8", "-nocrypt", "-in", source, "-out", key)
    else:
        ok(run_cli, "pkey", "-in", source, "-traditional", "-out", key)
    bundle = tmp_path / "trust.pem"
    bundle.write_bytes(key.read_bytes() + root[0].read_bytes() + key.read_bytes())
    result = check(run_cli, bundle, leaf)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == str(leaf[0]) + ": OK\n"


@pytest.mark.parametrize("label,der", [
    ("RSA PRIVATE KEY", seq()),
    ("RSA PRIVATE KEY", tlv(5)),
    ("RSA PRIVATE KEY", seq(integer(0))),
    ("EC PRIVATE KEY", seq()),
    ("DSA PRIVATE KEY", seq()),
    ("UNKNOWN PRIVATE KEY", seq()),
    ("PRIVATE KEY", seq(integer(2), seq(bytes.fromhex("06032b6570")), tlv(4, tlv(4, bytes(32))))),
    ("PRIVATE KEY", seq(integer(2**64), seq(bytes.fromhex("06032b6570")), tlv(4, tlv(4, bytes(32))))),
])
def test_trust_bundle_invalid_private_keys(run_cli, tmp_path, label, der):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2)
    bundle = tmp_path / "trust.pem"
    bundle.write_text(pem(label, der) + root[0].read_text())
    result = check(run_cli, bundle, leaf)
    assert result.exit_code == 1
    assert "Error loading file " + str(bundle) in result.stderr
    assert "no certificate found" in result.stderr.lower()


@pytest.mark.parametrize("label", ["RSA PRIVATE KEY", "EC PRIVATE KEY", "DSA PRIVATE KEY"])
def test_traditional_pem_label_rejects_mismatched_pkcs8(run_cli, tmp_path, label):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2)
    bundle = tmp_path / "trust.pem"
    # A labelled traditional key first takes d2i_PrivateKey's type-specific
    # path. The PKCS#8 probe and legacy fallback must agree with that type.
    bundle.write_text(pem(label, pem_der(root[1])) + root[0].read_text())
    result = check(run_cli, bundle, leaf)
    assert result.exit_code == 1
    assert "Error loading file " + str(bundle) in result.stderr
    assert "no certificate found" in result.stderr.lower()


@pytest.mark.parametrize("kind", ["rsa", "ec", "rsa-pkcs8", "ec-pkcs8", "auto-rsa", "auto-ec"])
def test_base_provider_uses_legacy_private_key_decoder(run_cli, tmp_path, kind):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2)
    source = tmp_path / "source.pem"
    if "rsa" in kind:
        source.write_text(RSA_KEY)
    else:
        source = ec_key(tmp_path, "P256", "source")
    key = tmp_path / "key.pem"
    if kind.endswith("pkcs8"):
        ok(run_cli, "pkcs8", "-topk8", "-nocrypt", "-in", source, "-out", key)
    else:
        ok(run_cli, "pkey", "-in", source, "-traditional", "-out", key)
    if kind.startswith("auto"):
        key.write_text(pem("PRIVATE KEY", pem_der(key)))
    bundle = tmp_path / "trust.pem"
    bundle.write_bytes(key.read_bytes() + root[0].read_bytes())
    result = check(run_cli, bundle, leaf, "-provider", "base")
    if kind == "auto-ec":
        # The traditional EC key has three fields when its public key is
        # omitted. AutoPrivateKey's legacy field-count probe treats it as
        # PKCS#8, so the bundle is rejected before chain verification.
        assert result.exit_code == 1
        assert "Error loading file " + str(bundle) in result.stderr
        assert "no certificate found" in result.stderr
    else:
        assert result.exit_code == 2, result.stderr
        assert "error 20 at 0 depth lookup: unable to get local issuer certificate" in result.stderr
        assert "Error loading file" not in result.stderr
