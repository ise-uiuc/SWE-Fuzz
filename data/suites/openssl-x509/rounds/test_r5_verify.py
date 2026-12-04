"""Proxy chains and compatibility rules through the public verify command."""
import pytest

from test_r1_x509 import cert
from test_r1_verify import CA_EXT, LEAF_EXT, AKID, NOW
from test_r2_verify import change_cert


PROXY = "proxyCertInfo=critical,language:id-ppl-inheritAll"


def check(run_cli, root, leaf, *options):
    return run_cli("verify", "-no-CApath", "-no-CAstore", "-CAfile", str(root[0]),
                   "-attime", NOW, *options, str(leaf[0]))


@pytest.mark.parametrize("extensions,subject,message", [
    ("basicConstraints=critical,CA:TRUE,pathlen:0\nkeyUsage=digitalSignature\n" + AKID,
     "/CN=leaf", "Path length given without key usage keyCertSign"),
    ("basicConstraints=critical,CA:FALSE\nkeyUsage=cRLSign\nsubjectAltName=critical,DNS:example.test\n" + AKID,
     "/", "Subject name empty"),
])
def test_strict_path_length_and_crl_signing_subject(run_cli, tmp_path, extensions, subject, message):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", extensions, issuer=root, subject=subject, seed=2)
    result = check(run_cli, root, leaf, "-x509_strict")
    assert result.exit_code == 2, result.stderr
    assert message in result.stderr


def test_strict_empty_issuer(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT, subject="/")
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2)
    result = check(run_cli, root, leaf, "-x509_strict")
    assert result.exit_code == 2, result.stderr
    assert "Issuer name empty" in result.stderr


@pytest.mark.parametrize("length,code", [(0, 2), (1, 0), (None, 0)])
def test_two_proxy_path_length(run_cli, tmp_path, length, code):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    ee = cert(run_cli, tmp_path, "ee", LEAF_EXT + "subjectKeyIdentifier=hash\n", issuer=root, seed=2)
    pathlen = "" if length is None else ",pathlen:" + str(length)
    first = cert(run_cli, tmp_path, "first", PROXY + pathlen + "\n" + AKID + "subjectKeyIdentifier=hash\n",
                 issuer=ee, subject="/CN=ee/CN=first", seed=3)
    second = cert(run_cli, tmp_path, "second", PROXY + ",pathlen:0\n" + AKID,
                  issuer=first, subject="/CN=ee/CN=first/CN=second", seed=4)
    bundle = tmp_path / "untrusted.pem"
    bundle.write_bytes(first[0].read_bytes() + ee[0].read_bytes())
    result = check(run_cli, root, second, "-allow_proxy_certs", "-untrusted", str(bundle))
    assert result.exit_code == code, result.stderr
    if code:
        assert "proxy path length constraint exceeded" in result.stderr
    else:
        assert result.stdout == str(second[0]) + ": OK\n"


def test_proxy_cannot_be_signed_directly_by_ca(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    proxy = cert(run_cli, tmp_path, "proxy", PROXY + "\n" + AKID,
                 issuer=root, subject="/CN=root/CN=proxy", seed=2)
    result = check(run_cli, root, proxy, "-allow_proxy_certs")
    assert result.exit_code == 2, result.stderr
    assert "invalid non-CA certificate (has CA markings)" in result.stderr


@pytest.mark.parametrize("extra,pathlen", [
    ("basicConstraints=CA:TRUE\n", ""),
    ("subjectAltName=DNS:proxy.test\n", ""),
    ("issuerAltName=DNS:issuer.test\n", ""),
    ("", ",pathlen:-1"), ("", ",pathlen:256"), ("", ",pathlen:9223372036854775808"),
])
def test_invalid_proxy_extension_cache(run_cli, tmp_path, extra, pathlen):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    proxy = cert(run_cli, tmp_path, "proxy", PROXY + pathlen + "\n" + extra + AKID,
                 issuer=root, subject="/CN=root/CN=proxy", seed=2)
    result = check(run_cli, root, proxy, "-allow_proxy_certs")
    assert result.exit_code == 2, result.stderr
    assert "invalid certificate" in result.stderr


@pytest.mark.parametrize("kind", ["v1", "keyusage"])
@pytest.mark.parametrize("strict", [False, True])
def test_legacy_root_ca_compatibility(run_cli, tmp_path, kind, strict):
    root = cert(run_cli, tmp_path, "root", CA_EXT if kind == "v1" else
                "keyUsage=keyCertSign,cRLSign\nsubjectKeyIdentifier=hash\n")
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2)
    if kind == "v1":
        def v1(fields):
            fields.pop(0)
            fields.pop()
        root = change_cert(run_cli, tmp_path, root, root, v1)
    result = check(run_cli, root, leaf, *(["-x509_strict"] if strict else []))
    assert result.exit_code == (2 if strict else 0), result.stderr
    if strict:
        assert "invalid CA certificate" in result.stderr
    else:
        assert result.stdout == str(leaf[0]) + ": OK\n"
