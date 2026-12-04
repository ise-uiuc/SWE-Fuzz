"""DANE trust at a non-self-signed intermediate and mixed TLSA usages."""
import hashlib

import pytest

from test_r1_verify import chain
from test_r2_verify import pem_der, children
from test_r4_tls_verify import tls_server, tls_client


def record(certificate, usage, selector=0, matching=1, wrong=False):
    data = pem_der(certificate[0])
    if selector:
        data = children(children(data)[0])[6]
    if matching:
        data = (hashlib.sha256 if matching == 1 else hashlib.sha512)(data).digest()
    if wrong:
        data = bytes(len(data))
    return f"{usage} {selector} {matching} " + data.hex()


@pytest.mark.parametrize("matching,send_intermediate", [(0, False), (0, True), (1, True), (2, True)])
def test_dane_intermediate_is_the_trust_anchor(run_cli, tmp_path, matching, send_intermediate):
    root, middle, leaf = chain(run_cli, tmp_path, leaf_extra="subjectAltName=DNS:example.test\n")
    with tls_server(run_cli, tmp_path, leaf, middle, include_chain=send_intermediate) as address:
        result = tls_client(run_cli, address, "-dane_tlsa_domain", "example.test",
                            "-dane_tlsa_rrdata", record(middle, 2, matching=matching))
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "Verify return code: 0 (ok)" in result.stdout
    assert f"DANE TLSA 2 0 {matching} " in result.stdout
    assert "matched the TA certificate at depth 1" in result.stdout


@pytest.mark.parametrize("mode,usage,depth", [
    ("pkix-ee-and-wrong-dane-ta", 1, 0),
    ("pkix-ta-and-wrong-dane-ta", 0, 2),
    ("dane-ta-and-wrong-pkix-ee", 2, 1),
    ("dane-ta-and-pkix-ee", 2, 1),
    ("pkix-ta-and-wrong-bare-ta", 0, 2),
])
def test_mixed_dane_and_pkix_associations(run_cli, tmp_path, mode, usage, depth):
    root, middle, leaf = chain(run_cli, tmp_path, leaf_extra="subjectAltName=DNS:example.test\n")
    if mode == "pkix-ee-and-wrong-dane-ta":
        records = [record(leaf, 1), record(middle, 2, wrong=True)]
    elif mode == "pkix-ta-and-wrong-dane-ta":
        records = [record(root, 0), record(middle, 2, wrong=True)]
    elif mode == "pkix-ta-and-wrong-bare-ta":
        records = [record(root, 0), record(leaf, 2, selector=1, matching=0)]
    else:
        records = [record(middle, 2), record(leaf, 1, wrong=mode.endswith("wrong-pkix-ee"))]
    options = []
    for rr in records:
        options += ["-dane_tlsa_rrdata", rr]
    bundle = tmp_path / "server-chain.pem"
    bundle.write_bytes(middle[0].read_bytes() + root[0].read_bytes())
    with tls_server(run_cli, tmp_path, leaf, (bundle, root[1])) as address:
        result = tls_client(run_cli, address, "-CAfile", root[0],
                            "-dane_tlsa_domain", "example.test", *options)
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "Verify return code: 0 (ok)" in result.stdout
    assert f"DANE TLSA {usage} 0 1 " in result.stdout
    assert ("matched the EE certificate at depth 0" if depth == 0 else
            f"matched the TA certificate at depth {depth}") in result.stdout


@pytest.mark.parametrize("mode,code,message", [
    ("untrusted", 1, "Raw public key untrusted, no trusted keys configured"),
    ("wrong-digest", 1, "no matching DANE TLSA records"),
    ("weak", 1, "EE certificate key too weak"),
    ("expected-public", 0, "Verify return code: 0 (ok)"),
    ("expected-cert", 0, "Verify return code: 0 (ok)"),
])
def test_raw_peer_key_verification_paths(run_cli, tmp_path, mode, code, message):
    from test_r1_x509 import ok
    root, middle, leaf = chain(run_cli, tmp_path)
    options = ["-enable_server_rpk"]
    if mode == "wrong-digest":
        options += ["-dane_tlsa_domain", "example.test", "-dane_tlsa_rrdata", record(leaf, 3, selector=1, wrong=True)]
    elif mode == "weak":
        options += ["-auth_level", "5", "-dane_tlsa_domain", "example.test",
                    "-dane_tlsa_rrdata", record(leaf, 3, selector=1)]
    elif mode.startswith("expected"):
        trusted = leaf[0]
        if mode == "expected-public":
            trusted = tmp_path / "public.pem"
            ok(run_cli, "pkey", "-in", leaf[1], "-pubout", "-out", trusted)
        options += ["-expected-rpks", trusted]
    with tls_server(run_cli, tmp_path, leaf, middle, "-enable_server_rpk") as address:
        result = tls_client(run_cli, address, *options, protocol="-tls1_3")
    assert result.exit_code == code, result.stdout + result.stderr
    assert message in result.stdout + result.stderr
    if code == 0:
        assert "matched the peer raw public key" in result.stdout
