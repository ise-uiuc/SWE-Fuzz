"""Offline TLS conversations reach DANE and stapled-status chain checks."""
import hashlib
import os
import re
import select
import subprocess
import time
from contextlib import contextmanager

import pytest

from test_r1_x509 import cert, ok
from test_r1_verify import CA_EXT, LEAF_EXT, NOW
from test_r1_der_extensions import seq, tlv, exp
from test_r2_verify import children, contents, pem_der
from test_r2_asn1_templates import integer


@contextmanager
def tls_server(run_cli, directory, leaf, root, *options, include_chain=True):
    # Port zero avoids port collisions when pytest runs cases concurrently.
    process = subprocess.Popen([str(run_cli.binary), "s_server", "-accept", "127.0.0.1:0",
        "-cert", str(leaf[0]), "-key", str(leaf[1]),
        *(["-cert_chain", str(root[0])] if include_chain else []),
        "-www", "-naccept", "1", *map(str, options)], cwd=directory,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        output = b""
        deadline = time.monotonic() + 10
        while b"ACCEPT " not in output:
            left = deadline - time.monotonic()
            assert left > 0, output.decode(errors="replace")
            assert select.select([process.stdout], [], [], left)[0], output
            chunk = os.read(process.stdout.fileno(), 4096)
            assert chunk, output.decode(errors="replace")
            output += chunk
        # ACCEPT is printed and flushed only after the listening socket exists.
        address = re.search(rb"ACCEPT (127\.0\.0\.1:\d+)", output)
        assert address, output
        yield address[1].decode()
    finally:
        process.terminate()
        try:
            process.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate(timeout=5)


def tls_client(run_cli, address, *options, protocol="-tls1_2"):
    return run_cli("s_client", "-connect", address, protocol, "-no-CAfile", "-no-CApath",
        "-no-CAstore", "-attime", NOW, "-verify_return_error", "-ign_eof", *map(str, options),
        stdin="GET / HTTP/1.0\r\n\r\n", timeout=10)


@pytest.mark.parametrize("usage", [0, 1, 2, 3])
@pytest.mark.parametrize("selector", [0, 1])
@pytest.mark.parametrize("matching", [0, 1, 2])
def test_dane_certificate_and_public_key_associations(run_cli, tmp_path, usage, selector, matching):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT + "subjectAltName=DNS:example.test\n",
                issuer=root, seed=2, serial=3)
    reference = root if usage in (0, 2) else leaf
    data = pem_der(reference[0])
    if selector:
        data = children(children(data)[0])[6]
    if matching:
        data = (hashlib.sha256 if matching == 1 else hashlib.sha512)(data).digest()
    record = f"{usage} {selector} {matching} {data.hex()}"
    with tls_server(run_cli, tmp_path, leaf, root) as address:
        result = tls_client(run_cli, address, "-CAfile", root[0], "-dane_tlsa_domain", "example.test",
                            "-dane_tlsa_rrdata", record)
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "Verify return code: 0 (ok)" in result.stdout
    assert f"DANE TLSA {usage} {selector} {matching} " in result.stdout
    assert ("matched the TA certificate at depth 1" if usage in (0, 2)
            else "matched the EE certificate at depth 0") in result.stdout


@pytest.mark.parametrize("usage", [0, 1, 2, 3])
def test_dane_association_mismatch(run_cli, tmp_path, usage):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT + "subjectAltName=DNS:example.test\n",
                issuer=root, seed=2)
    with tls_server(run_cli, tmp_path, leaf, root) as address:
        result = tls_client(run_cli, address, "-CAfile", root[0], "-dane_tlsa_domain", "example.test",
                            "-dane_tlsa_rrdata", f"{usage} 0 1 " + "00" * 32)
    assert result.exit_code == 1
    assert "verify error:num=65:no matching DANE TLSA records" in result.stderr, result.stderr


@pytest.mark.parametrize("check", ["-ocsp_check_leaf", "-ocsp_check_all"])
def test_required_ocsp_staple_missing(run_cli, tmp_path, check):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2)
    with tls_server(run_cli, tmp_path, leaf, root) as address:
        result = tls_client(run_cli, address, "-CAfile", root[0], check)
    assert result.exit_code == 1
    assert "OCSP verification failed" in result.stdout + result.stderr


def ocsp_staple(run_cli, directory, root, mode):
    root_fields = children(children(pem_der(root[0]))[0])
    name = root_fields[5]
    public = contents(children(root_fields[6])[1])[1:]
    sha1 = seq(bytes.fromhex("06052b0e03021a"), tlv(5))
    def response(serial, status):
        identifier = seq(sha1, tlv(4, hashlib.sha1(name).digest()),
                         tlv(4, hashlib.sha1(public).digest()), integer(serial))
        return seq(identifier, status, tlv(24, b"20200101000000Z"),
                   exp(0, tlv(24, b"20210101000000Z" if mode == "expired" else b"20490101000000Z")))
    status = tlv(0x80)
    if mode == "unknown":
        status = tlv(0x82)
    if mode == "revoked":
        status = tlv(0xa1, tlv(24, b"20200101000000Z") + exp(0, tlv(10, b"\x01")))
    responses = [] if mode == "empty" else [response(42 if mode == "wrong_id" else 3, status)]
    if mode == "multiple":
        responses.insert(0, response(42, tlv(0x80)))
    data = seq(exp(1, name), tlv(24, b"20200101000000Z"), seq(*responses))
    tbs, signature = directory / "ocsp-tbs.der", directory / "ocsp.sig"
    tbs.write_bytes(data)
    ok(run_cli, "pkeyutl", "-sign", "-rawin", "-inkey", root[1], "-in", tbs, "-out", signature)
    sig = signature.read_bytes()
    if mode == "bad_signature":
        sig = bytes([sig[0] ^ 1]) + sig[1:]
    basic = seq(data, seq(bytes.fromhex("06032b6570")), tlv(3, b"\x00" + sig))
    path = directory / "ocsp.der"
    path.write_bytes(seq(tlv(10, b"\x00"), exp(0,
        seq(bytes.fromhex("06092b0601050507300101"), tlv(4, basic)))))
    return path


@pytest.mark.parametrize("mode,success,message", [
    ("good", True, "Verify return code: 0 (ok)"),
    ("multiple", True, "Verify return code: 0 (ok)"),
    ("revoked", False, "OCSP verification failed"),
    ("unknown", False, "OCSP verification failed"),
    ("expired", False, "OCSP verification failed"),
    ("bad_signature", False, "OCSP verification failed"),
    ("empty", False, "OCSP verification failed"),
    ("wrong_id", False, "OCSP verification failed"),
])
def test_ocsp_stapled_status(run_cli, tmp_path, mode, success, message):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=3)
    response = ocsp_staple(run_cli, tmp_path, root, mode)
    with tls_server(run_cli, tmp_path, leaf, root, "-status_file", response,
                    include_chain=mode not in ("empty", "wrong_id")) as address:
        result = tls_client(run_cli, address, "-CAfile", root[0], "-ocsp_check_leaf", protocol="-tls1_3")
    assert result.exit_code == (0 if success else 1), result.stdout + result.stderr
    assert message in result.stdout + result.stderr


@pytest.mark.parametrize("wrong", [False, True])
def test_dane_bare_trust_anchor_key(run_cli, tmp_path, wrong):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT + "subjectAltName=DNS:example.test\n",
                issuer=root, seed=2)
    anchor = cert(run_cli, tmp_path, "other", CA_EXT, seed=3) if wrong else root
    spki = children(children(pem_der(anchor[0]))[0])[6]
    with tls_server(run_cli, tmp_path, leaf, root, include_chain=False) as address:
        result = tls_client(run_cli, address, "-dane_tlsa_domain", "example.test",
                            "-dane_tlsa_rrdata", "2 1 0 " + spki.hex())
    assert result.exit_code == int(wrong), result.stdout + result.stderr
    if wrong:
        assert "no matching DANE TLSA records" in result.stderr
    else:
        assert "signed the peer certificate at depth 0" in result.stdout
        assert "Verify return code: 0 (ok)" in result.stdout


@pytest.mark.parametrize("matching", [0, 1, 2])
def test_dane_raw_public_key(run_cli, tmp_path, matching):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2)
    data = children(children(pem_der(leaf[0]))[0])[6]
    if matching:
        data = (hashlib.sha256 if matching == 1 else hashlib.sha512)(data).digest()
    with tls_server(run_cli, tmp_path, leaf, root, "-enable_server_rpk") as address:
        result = tls_client(run_cli, address, "-enable_server_rpk", "-dane_tlsa_domain", "example.test",
                            "-dane_tlsa_rrdata", f"3 1 {matching} " + data.hex(), protocol="-tls1_3")
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "matched the peer raw public key" in result.stdout
    assert "Verify return code: 0 (ok)" in result.stdout


@pytest.mark.parametrize("fallback", [False, True])
def test_dane_digest_agility(run_cli, tmp_path, fallback):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT + "subjectAltName=DNS:example.test\n",
                issuer=root, seed=2)
    data = children(children(pem_der(leaf[0]))[0])[6]
    records = ["-dane_tlsa_rrdata", "3 1 2 " + "00" * 64,
               "-dane_tlsa_rrdata", "3 1 1 " + hashlib.sha256(data).hexdigest()]
    if fallback:
        records += ["-dane_tlsa_rrdata", "3 1 0 " + data.hex()]
    with tls_server(run_cli, tmp_path, leaf, root) as address:
        result = tls_client(run_cli, address, "-dane_tlsa_domain", "example.test", *records)
    assert result.exit_code == (0 if fallback else 1), result.stdout + result.stderr
    if fallback:
        assert "DANE TLSA 3 1 0 " in result.stdout
    else:
        assert "no matching DANE TLSA records" in result.stderr


@pytest.mark.parametrize("mode", ["missing", "unknown", "bad_signature", "revoked"])
@pytest.mark.parametrize("all_chain", [False, True])
def test_ocsp_with_crl_fallback(run_cli, tmp_path, mode, all_chain):
    from test_r1_crl import make_crl
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=3)
    crl = make_crl(run_cli, tmp_path, root)
    options = [] if mode == "missing" else ["-status_file", ocsp_staple(run_cli, tmp_path, root, mode)]
    with tls_server(run_cli, tmp_path, leaf, root, *options) as address:
        result = tls_client(run_cli, address, "-CAfile", root[0], "-CRL", crl,
            "-crl_check_all" if all_chain else "-crl_check",
            "-ocsp_check_all" if all_chain else "-ocsp_check_leaf", protocol="-tls1_3")
    assert result.exit_code == (1 if mode == "revoked" else 0), result.stdout + result.stderr
    assert ("OCSP verification failed" if mode == "revoked" else "Verify return code: 0 (ok)") in result.stdout + result.stderr
