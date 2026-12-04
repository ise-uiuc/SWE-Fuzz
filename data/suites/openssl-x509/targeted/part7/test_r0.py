import base64
import pytest
from test_r1_der_extensions import CN, DNS, OID, aset, exp, seq, tlv, utf
from test_r2_asn1_templates import integer


import resource
import subprocess
from test_r1_verify import CA_EXT, LEAF_EXT, NOW
from test_r1_x509 import cert
# ---- targeted: x509_vpm__X509_VERIFY_PARAM_inherit ----
# Exercise verification parameter inheritance through the openssl CLI.
@pytest.mark.parametrize("options", [
    [],
    ["-verify_name", "ssl_server", "-verify_depth", "2", "-auth_level", "0",
     "-attime", NOW, "-policy", "1.2.3.4", "-policy_check",
     "-explicit_policy", "-verify_hostname", "example.test",
     "-verify_ip", "192.0.2.1", "-verify_email", "user@example.test"],
], ids=["defaults", "explicit-parameters"])
def test_verify_inherits_parameters(run_cli, tmp_path, options):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT
                + "extendedKeyUsage=serverAuth\n"
                + "certificatePolicies=1.2.3.4\n"
                + "subjectAltName=DNS:example.test,IP:192.0.2.1,email:user@example.test\n",
                issuer=root, seed=2, serial=2)
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath",
                     "-no-CAstore", *options, str(leaf[0]))
    assert result.exit_code == 0, result.stderr
    assert result.stdout == str(leaf[0]) + ": OK\n"
    assert result.stderr == ""


@pytest.mark.parametrize("option,value,message", [
    ("-auth_level", "5", "EE certificate key too weak"),
    ("-attime", "0", "certificate is not yet valid"),
    ("-verify_hostname", "wrong.test", "hostname mismatch"),
    ("-verify_ip", "192.0.2.2", "IP address mismatch"),
    ("-verify_email", "wrong@example.test", "email address mismatch"),
])
def test_verify_preserves_rejecting_parameters(run_cli, tmp_path, option, value, message):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT
                + "subjectAltName=DNS:example.test,IP:192.0.2.1,email:user@example.test\n",
                issuer=root, seed=2, serial=2)
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath",
                     "-no-CAstore", "-attime", NOW, option, value, str(leaf[0]))
    assert result.exit_code == 2, result.stderr
    assert message in result.stderr
    assert ": OK" not in result.stdout


def test_cmp_root_update_without_trust_store_parameters(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    output = tmp_path / "updated.pem"
    # The explicit old root supplies the anchor, with no CMP trust store.
    # verify_ss_cert_trans consequently copies a NULL source parameter.
    result = run_cli("cmp", "-config", "", "-cmd", "genm", "-infotype", "rootCaCert", "-use_mock_srv",
        "-ref", "client", "-secret", "pass:shared", "-srv_ref", "server",
        "-srv_secret", "pass:shared", "-oldwithold", str(root[0]),
        "-rsp_newwithnew", str(root[0]), "-newwithnew", str(output))
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "received GENP" in result.stdout + result.stderr
    assert output.read_bytes() == root[0].read_bytes()


def test_verify_inherits_utf8_email_mismatch(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT
                + "subjectAltName=otherName:1.3.6.1.5.5.7.8.9;UTF8:é@example.test\n",
                issuer=root, seed=2, serial=2)
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore",
                     "-attime", NOW, "-verify_email", "è@example.test", str(leaf[0]))
    assert result.exit_code == 2, result.stderr
    assert "error 63 at 0 depth lookup: email address mismatch" in result.stderr


def test_verify_policy_inheritance_under_memory_limit(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    # Like a shell ulimit: enough memory to parse and store the policies,
    # but not enough for their third copy into the verification context.
    def limit_memory():
        resource.setrlimit(resource.RLIMIT_AS, (25 * 1024**2,) * 2)

    result = subprocess.run(
        [str(run_cli.binary), "verify", "-CAfile", str(root[0]), "-no-CApath",
         "-no-CAstore", *(["-policy", "1.2.3.4"] * 50000), str(root[0])],
        preexec_fn=limit_memory, capture_output=True, text=True, timeout=5,
    )
    assert result.returncode == 2, result.stderr
    assert result.stdout == ""
    assert "X.509 store context initialization failed" in result.stderr
    assert "malloc failure" in result.stderr

import os
from test_r1_containers import RSA_KEY
from test_r1_x509 import key_file, ok
from test_r2_algorithms import ec_key


# ---- targeted: a_sign__ASN1_item_sign_ctx_and1 ----
# Exercise ASN.1 signing through certificate, request and CMS commands.
def req_config(directory):
    config = directory / "req.cnf"
    config.write_text("[req]\ndistinguished_name=dn\n[dn]\n")
    return config


@pytest.mark.parametrize("digest", ["md5", "blake2b512", "blake2s256"])
def test_ecdsa_digest_without_signature_oid(run_cli, tmp_path, digest):
    key = ec_key(tmp_path, "P256", "ec")
    output = tmp_path / "unsupported.pem"
    result = run_cli("req", "-new", "-key", str(key), "-config",
                     str(req_config(tmp_path)), "-subj", "/CN=unsupported-digest",
                     "-" + digest, "-out", str(output))
    assert result.exit_code == 1, result.stderr
    # An empty provider algorithm ID is rejected by the parameter setter
    # before the signer can inspect its return_size.
    assert "OSSL_PARAM_set_octet_string:passed a null parameter" in result.stderr
    assert not output.exists() or output.stat().st_size == 0


def test_slh_dsa_signature_buffer_allocation_failure(run_cli, tmp_path):
    key = tmp_path / "slh.pem"
    ok(run_cli, "genpkey", "-algorithm", "SLH-DSA-SHA2-256f", "-out", key)
    config = tmp_path / "large.cnf"
    config.write_text("[ext]\n" + "".join(
        "1.2.3.%d=ASN1:UTF8:%s\n" % (i + 1, "a" * 1024**2)
        for i in range(8)))
    env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="1")
    failures = []
    # Page-sized mappings make the 49 KB SLH-DSA output allocation visible
    # to ulimit. The range allows for the two binaries' different sizes.
    for limit_kb in range(73500, 76501, 16):
        def limit_memory():
            resource.setrlimit(resource.RLIMIT_AS, (limit_kb * 1024,) * 2)

        result = subprocess.run(
            [str(run_cli.binary), "x509", "-new", "-key", str(key), "-subj", "/CN=large",
             "-extfile", str(config), "-extensions", "ext", "-outform", "DER",
             "-out", str(tmp_path / "limited.der")],
            env=env, preexec_fn=limit_memory, capture_output=True, text=True, timeout=30)
        if "crypto/asn1/a_sign.c:275:" in result.stderr:
            assert result.returncode == 1, result.stderr
            assert "malloc failure" in result.stderr
            assert not (tmp_path / "limited.der").exists() or (tmp_path / "limited.der").stat().st_size == 0
            return
        failures.append((limit_kb, result.returncode, result.stderr[-500:]))
    pytest.fail("Did not reach signature output allocation failure: " + repr(failures[-8:]))


@pytest.mark.parametrize("mode", ["provider", "provider-pss", "legacy"])
def test_provider_algorithm_construction_under_memory_pressure(run_cli, tmp_path, mode):
    key = signing_key(run_cli, tmp_path, "RSA")
    config = tmp_path / "medium.cnf"
    config.write_text("[ext]\n" + "".join(
        "1.2.3.%d=ASN1:UTF8:%s\n" % (i + 1, "a" * (128 * 1024))
        for i in range(8)))
    env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="1")
    reached_encoding = False
    limits = range(36900, 39201, 4) if mode == "legacy" else range(41800, 44201, 4)
    for limit_kb in limits:
        def limit_memory():
            resource.setrlimit(resource.RLIMIT_AS, (limit_kb * 1024,) * 2)

        args = [str(run_cli.binary), "x509", "-new", "-key", str(key), "-subj", "/CN=large",
             "-extfile", str(config), "-extensions", "ext", "-set_serial", "1",
             "-outform", "DER", "-out", str(tmp_path / "limited.der")]
        if mode == "legacy":
            args += ["-propquery", "input!=der"]
        elif mode == "provider-pss":
            args += ["-sigopt", "rsa_padding_mode:pss"]
        try:
            result = subprocess.run(args, env=env, preexec_fn=limit_memory,
                                    capture_output=True, text=True, timeout=3)
        except subprocess.TimeoutExpired:
            # Some severely starved provider setup paths cannot report an
            # error promptly. Later limits must still produce the explicit
            # TBS-encoding error asserted below.
            continue
        assert result.returncode == 1, (limit_kb, result.stderr)
        if "crypto/asn1/a_sign.c:265:" in result.stderr:
            assert "malloc failure" in result.stderr
            reached_encoding = True
    assert reached_encoding, "Memory limits never reached TBS encoding"


@pytest.mark.parametrize("mode", ["request", "certificate"])
def test_rsa_pss_salt_exceeds_key_capacity(run_cli, tmp_path, mode):
    key = tmp_path / "rsa.pem"
    key.write_text(RSA_KEY)
    output = tmp_path / "oversized-salt.pem"
    args = ["req", "-new", "-key", str(key), "-config",
            str(req_config(tmp_path)), "-subj", "/CN=oversized-salt", "-sha256",
            "-sigopt", "rsa_padding_mode:pss", "-sigopt", "rsa_pss_saltlen:200",
            "-out", str(output)]
    if mode == "certificate":
        args.append("-x509")
    result = run_cli(*args)
    assert result.exit_code == 1, result.stderr
    assert "data too large for key size" in result.stderr
    assert "ASN1_item_sign_ctx:EVP lib" in result.stderr
    assert not output.exists() or output.stat().st_size == 0


def test_ed25519_certificate_request_and_cms(run_cli, tmp_path):
    certificate, key = cert(run_cli, tmp_path, "signer")
    request = tmp_path / "request.pem"
    ok(run_cli, "x509", "-in", certificate, "-x509toreq", "-signkey", key,
       "-out", request)
    checked = ok(run_cli, "req", "-in", request, "-verify", "-text", "-noout")
    assert "Certificate request self-signature verify OK" in checked.stdout
    assert "Signature Algorithm: ED25519" in checked.stdout
    message = tmp_path / "message.txt"
    message.write_bytes(b"ASN.1 signing through the openssl command line\n")
    signed = tmp_path / "signed.der"
    ok(run_cli, "cms", "-sign", "-binary", "-nodetach", "-in", message,
       "-signer", certificate, "-inkey", key, "-outform", "DER", "-out", signed)
    recovered = tmp_path / "recovered.txt"
    checked = ok(run_cli, "cms", "-verify", "-binary", "-inform", "DER",
                 "-in", signed, "-noverify", "-out", recovered)
    assert "CMS Verification successful" in checked.stderr
    assert recovered.read_bytes() == message.read_bytes()


@pytest.mark.parametrize("algorithm,digest,signature", [
    ("RSA", "sha256", "sha256WithRSAEncryption"),
    ("EC", "sha256", "ecdsa-with-SHA256"),
    ("SM2", "sm3", "SM2-with-SM3"),
    ("ED25519", None, "ED25519"),
])
@pytest.mark.parametrize("mode", ["request", "certificate"])
def test_legacy_pkcs8_signing(run_cli, tmp_path, algorithm, digest, signature, mode):
    key = signing_key(run_cli, tmp_path, algorithm)
    output = tmp_path / "signed.pem"
    args = ["req", "-new", "-key", key, "-config", req_config(tmp_path),
            "-subj", "/CN=legacy", "-propquery", "input!=der", "-out", output]
    if digest:
        args.append("-" + digest)
    if mode == "certificate":
        args += ["-x509", "-not_before", "20200101000000Z",
                 "-not_after", "20490101000000Z"]
    ok(run_cli, *args)
    if mode == "request":
        result = ok(run_cli, "req", "-in", output, "-verify", "-text", "-noout")
        assert "Certificate request self-signature verify OK" in result.stdout
    else:
        result = ok(run_cli, "x509", "-in", output, "-text", "-noout")
        verified = ok(run_cli, "verify", "-CAfile", output, "-check_ss_sig",
                      "-attime", "1800000000", output)
        assert verified.stdout == str(output) + ": OK\n"
    assert "Signature Algorithm: " + signature in result.stdout


def signing_key(run_cli, directory, algorithm):
    key = directory / "signing-key.pem"
    if algorithm == "RSA":
        key.write_text(RSA_KEY)
    elif algorithm == "ED25519":
        key = key_file(directory)
    elif algorithm == "EC":
        raw = ec_key(directory, "P256", "ec")
        ok(run_cli, "pkcs8", "-topk8", "-nocrypt", "-in", raw, "-out", key)
    else:
        ok(run_cli, "genpkey", "-algorithm", "SM2", "-out", key)
    return key


@pytest.mark.parametrize("digest", ["md5", "blake2b512"])
def test_legacy_ecdsa_unsupported_signature_oid(run_cli, tmp_path, digest):
    key = signing_key(run_cli, tmp_path, "EC")
    result = run_cli("req", "-new", "-key", str(key), "-config",
                     str(req_config(tmp_path)), "-subj", "/CN=legacy-unsupported",
                     "-propquery", "input!=der", "-" + digest)
    assert result.exit_code == 1, result.stderr
    assert "ASN1_item_sign_ctx:digest and key type not supported" in result.stderr


@pytest.mark.parametrize("mgf_digest,success", [("sha256", True), ("md5", False), ("sm3", False)])
def test_legacy_rsa_item_sign_padding(run_cli, tmp_path, mgf_digest, success):
    key = signing_key(run_cli, tmp_path, "RSA")
    output = tmp_path / "padding.pem"
    result = run_cli("req", "-new", "-key", str(key), "-config",
                     str(req_config(tmp_path)), "-subj", "/CN=legacy-padding",
                     "-propquery", "input!=der", "-sha256", "-sigopt",
                     "rsa_padding_mode:pss", "-sigopt", "rsa_mgf1_md:" + mgf_digest,
                     "-out", str(output))
    assert result.exit_code == (0 if success else 1), result.stderr
    if success:
        checked = ok(run_cli, "req", "-in", output, "-verify", "-text", "-noout")
        assert "Certificate request self-signature verify OK" in checked.stdout
        assert "Signature Algorithm: rsassaPss" in checked.stdout
    else:
        assert "rsa_generate_signature_aid:internal error" in result.stderr
        assert "ASN1_item_sign_ctx:EVP lib" in result.stderr


@pytest.mark.parametrize("limit_mb,message", [
    (40, "ASN1_item_sign_ctx:internal error"),
    (48, "ASN1_item_sign_ctx:ASN1 lib"),
])
def test_signing_large_extensions_under_memory_limit(run_cli, tmp_path, limit_mb, message):
    key = signing_key(run_cli, tmp_path, "RSA")
    config = tmp_path / "large.cnf"
    # Separate values keep the temporary copies made while adding each
    # extension smaller than the full TBS encoding and its saved copy.
    config.write_text("[ext]\n" + "".join(
        "1.2.3.%d=ASN1:UTF8:%s\n" % (i + 1, "a" * 1024**2)
        for i in range(8)))

    def limit_memory():
        resource.setrlimit(resource.RLIMIT_AS, (limit_mb * 1024**2,) * 2)

    output = tmp_path / "limited.der"
    result = subprocess.run(
        [str(run_cli.binary), "x509", "-new", "-key", str(key), "-subj", "/CN=large",
         "-extfile", str(config), "-extensions", "ext", "-out", str(output),
         "-outform", "DER"],
        preexec_fn=limit_memory, capture_output=True, text=True, timeout=30)
    assert result.returncode == 1, result.stderr
    assert "malloc failure" in result.stderr
    assert message in result.stderr
    assert not output.exists() or output.stat().st_size == 0

import socket
import threading
from contextlib import contextmanager
from test_r1_verify import chain, verify
from test_r4_tls_verify import tls_server, tls_client
from test_r7_dane import record
from test_r2_verify import change_cert, children, pem_der


# ---- targeted: x509_vfy__build_chain_and1 ----
# Exercise chain building and DANE verification through openssl commands.
@pytest.mark.parametrize("mode,code,message", [
    ("pkix-ee", 0, "Verify return code: 0 (ok)"),
    ("dane-ee", 0, "Verify return code: 0 (ok)"),
    ("wrong-name", 1, "hostname mismatch"),
    ("skip-name", 0, "Verify return code: 0 (ok)"),
    ("matched-suiteb", 1, "Suite B: invalid public key algorithm"),
    ("unmatched-suiteb", 1, "Suite B: invalid public key algorithm"),
    ("unmatched-ee", 1, "no matching DANE TLSA records"),
    ("unmatched-ta", 1, "no matching DANE TLSA records"),
    ("pkix-ta-without-trust", 1, "self-signed certificate in certificate chain"),
    ("pkix-ta-with-trust", 1, "no matching DANE TLSA records"),
    ("full-dane-ta", 0, "Verify return code: 0 (ok)"),
])
def test_dane_leaf_and_chain_decisions(run_cli, tmp_path, mode, code, message):
    root, middle, leaf = chain(run_cli, tmp_path,
        leaf_extra="subjectAltName=DNS:example.test\n")
    bundle = tmp_path / "peer-chain.pem"
    bundle.write_bytes(middle[0].read_bytes() + root[0].read_bytes())
    options = []
    domain = "wrong.test" if mode in ("wrong-name", "skip-name") else "example.test"
    usage = 1 if mode == "pkix-ee" else 3
    reference = leaf
    wrong = mode in ("unmatched-ee", "unmatched-suiteb", "unmatched-ta") or mode.startswith("pkix-ta")
    matching = 1
    if mode == "unmatched-ta":
        usage, reference = 2, root
    if mode.startswith("pkix-ta"):
        usage, reference = 0, root
    if mode == "full-dane-ta":
        usage, reference, matching = 2, middle, 0
    if mode in ("pkix-ee", "pkix-ta-with-trust"):
        options += ["-CAfile", root[0]]
    if mode == "skip-name":
        options += ["-dane_ee_no_namechecks"]
    if "suiteb" in mode:
        options += ["-suiteB_128"]
    with tls_server(run_cli, tmp_path, leaf, (bundle, root[1]),
                    include_chain=mode != "full-dane-ta") as address:
        result = tls_client(run_cli, address, "-dane_tlsa_domain", domain,
            "-dane_tlsa_rrdata", record(reference, usage, matching=matching, wrong=wrong),
            *options)
    assert result.exit_code == code, result.stdout + result.stderr
    assert message in result.stdout + result.stderr
    if code == 0:
        assert f"DANE TLSA {usage} 0 {matching}" in result.stdout
        assert "HTTP/1.0 200 ok" in result.stdout


def unknown_public_key(fields):
    spki = children(fields[6])
    spki[0] = seq(bytes.fromhex("06032a0304"))  # private, unsupported OID
    fields[6] = seq(*spki)


def test_trusted_issuer_for_leaf_with_unsupported_key(run_cli, tmp_path):
    root, middle, leaf = chain(run_cli, tmp_path)
    damaged = change_cert(run_cli, tmp_path, leaf, middle, unknown_public_key)
    result = run_cli("verify", "-trusted", str(middle[0]), "-partial_chain",
        "-auth_level", "0", "-no-CAfile", "-no-CApath", "-no-CAstore",
        "-attime", NOW, str(damaged[0]))
    assert result.exit_code == 2, result.stderr
    assert "unable to get certs public key" in result.stderr, result.stderr
    assert "internal error" in result.stderr


def test_undecodable_trusted_issuer_is_filtered(run_cli, tmp_path):
    root, middle, leaf = chain(run_cli, tmp_path)
    damaged = change_cert(run_cli, tmp_path, middle, root, unknown_public_key)
    result = run_cli("verify", "-trusted", str(damaged[0]), "-partial_chain",
        "-auth_level", "0", "-no-CAfile", "-no-CApath", "-no-CAstore",
        "-attime", NOW, str(leaf[0]))
    assert result.exit_code == 2, result.stderr
    assert "unable to get local issuer certificate" in result.stderr


@pytest.mark.parametrize("mode,message", [
    ("depth", "certificate chain too long"),
    ("weak", "EE certificate key too weak"),
    ("rejected-root", "certificate rejected"),
])
def test_tls_continues_after_chain_errors(run_cli, tmp_path, mode, message):
    root, middle, leaf = chain(run_cli, tmp_path)
    bundle = tmp_path / "peer-chain.pem"
    bundle.write_bytes(middle[0].read_bytes() + root[0].read_bytes())
    options = ["-verify_depth", "0"] if mode == "depth" else ["-auth_level", "5"]
    if mode == "rejected-root":
        trusted = tmp_path / "rejected.pem"
        ok(run_cli, "x509", "-in", root[0], "-addreject", "serverAuth",
           "-trustout", "-out", trusted)
        options = ["-CAfile", str(trusted)]
    with tls_server(run_cli, tmp_path, leaf, (bundle, root[1])) as address:
        result = run_cli("s_client", "-connect", address, "-tls1_2",
            "-no-CAfile", "-no-CApath", "-no-CAstore", "-attime", NOW,
            "-verify", "5", "-ign_eof", *options,
            stdin="GET / HTTP/1.0\r\n\r\n", timeout=10)
    assert result.exit_code == 0, result.stdout + result.stderr
    assert message in result.stderr
    assert "HTTP/1.0 200 ok" in result.stdout


@pytest.mark.parametrize("mode,code,message", [
    ("complete", 0, ": OK"),
    ("depth", 2, "certificate chain too long"),
    ("no-trust", 2, "unable to get local issuer certificate"),
    ("no-alt", 0, ": OK"),
    ("expired-untrusted", 2, "unable to get local issuer certificate"),
])
def test_chain_search_and_limits(run_cli, tmp_path, mode, code, message):
    root, middle, leaf = chain(run_cli, tmp_path)
    options = []
    if mode == "depth":
        options += ["-verify_depth", "0"]
    if mode == "no-alt":
        options += ["-no_alt_chains"]
    if mode in ("no-trust", "expired-untrusted"):
        if mode == "expired-untrusted":
            options += ["-attime", "2556144000"]
        result = run_cli("verify", "-no-CAfile", "-no-CApath", "-no-CAstore",
            "-attime", NOW, "-untrusted", str(middle[0]), *options, str(leaf[0]))
    else:
        result = verify(run_cli, root, middle, leaf, *options)
    assert result.exit_code == code, result.stderr
    assert message in result.stdout + result.stderr


@pytest.mark.parametrize("usage,error", [(3, "out of memory"), (2, "unspecified certificate verification error")])
def test_dane_digest_provider_unavailable(run_cli, tmp_path, usage, error):
    root, middle, leaf = chain(run_cli, tmp_path,
        leaf_extra="subjectAltName=DNS:example.test\n")
    config = tmp_path / "digest.cnf"
    config.write_text("openssl_conf=init\n[init]\nalg_section=alg\n[alg]\n"
                      "default_properties=provider=unavailable\n")
    # TLS uses the application's separate library context; the legacy DANE
    # digest call fetches from the default context configured above.
    env = dict(os.environ, OPENSSL_CONF=str(config), OPENSSL_TEST_LIBCTX="1")
    with tls_server(run_cli, tmp_path, leaf, middle) as address:
        result = run_cli("s_client", "-connect", address, "-tls1_2",
            "-provider", "default", "-no-CAfile", "-no-CApath", "-no-CAstore",
            "-attime", NOW, "-verify_return_error", "-dane_tlsa_domain", "example.test",
            "-dane_tlsa_rrdata", record(leaf if usage == 3 else middle, usage), env=env, timeout=10)
    assert result.exit_code == 1, result.stdout + result.stderr
    assert "certificate verify failed" in result.stderr
    assert error in result.stdout + result.stderr
    assert "Algorithm (SHA256" in result.stderr


@contextmanager
def certificate_peer(certificate):
    """Send a TLS 1.2 certificate flight; verification rejects it before KEX."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    listener.settimeout(10)
    errors = []

    def serve():
        try:
            with listener.accept()[0] as connection:
                connection.settimeout(5)
                header = connection.recv(5, socket.MSG_WAITALL)
                assert len(header) == 5
                connection.recv(int.from_bytes(header[3:], "big"), socket.MSG_WAITALL)

                def handshake(kind, body):
                    return bytes([kind]) + len(body).to_bytes(3, "big") + body

                # Empty session ID, ECDHE_ECDSA AES128 GCM, null compression,
                # and the RFC 5746 renegotiation_info extension.
                hello = b"\x03\x03" + bytes(range(32)) + b"\x00\xc0\x2b\x00\x00\x05\xff\x01\x00\x01\x00"
                entry = len(certificate).to_bytes(3, "big") + certificate
                flight = handshake(2, hello) + handshake(11, len(entry).to_bytes(3, "big") + entry)
                connection.sendall(b"\x16\x03\x03" + len(flight).to_bytes(2, "big") + flight)
                connection.recv(4096)  # client's fatal verification alert
        except Exception as error:
            errors.append(error)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        yield "127.0.0.1:" + str(listener.getsockname()[1])
    finally:
        listener.close()
        thread.join(timeout=10)
        assert not thread.is_alive()
        assert not errors, errors


def test_dane_match_with_undecodable_leaf_public_key(run_cli, tmp_path):
    root, middle, leaf = chain(run_cli, tmp_path,
        leaf_extra="subjectAltName=DNS:example.test\n")

    damaged = change_cert(run_cli, tmp_path, leaf, middle, unknown_public_key)
    with certificate_peer(pem_der(damaged[0])) as address:
        result = tls_client(run_cli, address, "-auth_level", "0", "-cipher",
            "ECDHE-ECDSA-AES128-GCM-SHA256", "-dane_tlsa_domain", "example.test",
            "-dane_tlsa_rrdata", record(damaged, 3))
    assert result.exit_code == 1, result.stdout + result.stderr
    assert "unable to get certs public key" in result.stderr
    assert "certificate verify failed" in result.stderr

from test_r1_der_extensions import integer as integer_d2i_pu__d2i_PublicKey


# ---- targeted: d2i_pu__d2i_PublicKey ----
# Public-key CLI paths audited for d2i_PublicKey reachability.
# 
# These commands use provider/algorithm-specific decoders in this build;
# the generic d2i_PublicKey API has no caller in the openssl executable.
RSA_PUBLIC = seq(integer_d2i_pu__d2i_PublicKey(3233), integer_d2i_pu__d2i_PublicKey(17))
RSA_ALGORITHM = seq(bytes.fromhex("06092a864886f70d010101"), tlv(5))
RSA_SPKI = seq(RSA_ALGORITHM, tlv(3, b"\x00" + RSA_PUBLIC))
DSA_PARAMS = seq(integer_d2i_pu__d2i_PublicKey(23), integer_d2i_pu__d2i_PublicKey(11), integer_d2i_pu__d2i_PublicKey(2))
DSA_PUBLIC = seq(integer_d2i_pu__d2i_PublicKey(8), integer_d2i_pu__d2i_PublicKey(23), integer_d2i_pu__d2i_PublicKey(11), integer_d2i_pu__d2i_PublicKey(2))
DSA_ALGORITHM = seq(bytes.fromhex("06072a8648ce380401"), DSA_PARAMS)
DSA_SPKI = seq(DSA_ALGORITHM, tlv(3, b"\x00" + integer_d2i_pu__d2i_PublicKey(8)))
EC_ALGORITHM = seq(bytes.fromhex("06072a8648ce3d0201"),
                   bytes.fromhex("06082a8648ce3d030107"))
EC_POINT = bytes.fromhex(
    "046b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296"
    "4fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5"
)
EC_SPKI = seq(EC_ALGORITHM, tlv(3, b"\x00" + EC_POINT))
ED25519_SPKI = seq(seq(bytes.fromhex("06032b6570")),
                   tlv(3, b"\x00" + bytes.fromhex(
                       "d75a980182b10ab7d54bfed3c964073a"
                       "0ee172f3daa62325af021a68f707511a")))


def pem(label, der):
    return (f"-----BEGIN {label}-----\n" + base64.b64encode(der).decode()
            + f"\n-----END {label}-----\n")


@pytest.mark.parametrize("command,option,der,expected", [
    ("rsa", "-RSAPublicKey_in", RSA_PUBLIC, RSA_SPKI),
    ("rsa", "-pubin", RSA_SPKI, RSA_SPKI),
    ("pkey", "-pubin", RSA_PUBLIC, RSA_SPKI),
    ("dsa", "-pubin", DSA_PUBLIC, DSA_SPKI),
    ("dsa", "-pubin", DSA_SPKI, DSA_SPKI),
    ("pkey", "-pubin", DSA_PUBLIC, DSA_SPKI),
    ("ec", "-pubin", EC_SPKI, EC_SPKI),
    ("pkey", "-pubin", EC_SPKI, EC_SPKI),
    ("pkey", "-pubin", ED25519_SPKI, ED25519_SPKI),
])
def test_der_public_key_round_trip(run_cli, tmp_path, command, option, der, expected):
    source = tmp_path / "public.der"
    source.write_bytes(der)
    output = tmp_path / "normalized.der"
    result = run_cli(command, option, "-inform", "DER", "-in", str(source),
                     "-pubout", "-outform", "DER", "-out", str(output))
    assert result.exit_code == 0, result.stderr
    assert output.read_bytes() == expected


@pytest.mark.parametrize("command,option,label,der,expected", [
    ("rsa", "-RSAPublicKey_in", "RSA PUBLIC KEY", RSA_PUBLIC, RSA_SPKI),
    ("pkey", "-pubin", "RSA PUBLIC KEY", RSA_PUBLIC, RSA_SPKI),
    ("dsa", "-pubin", "DSA PUBLIC KEY", DSA_PUBLIC, DSA_SPKI),
    ("ec", "-pubin", "PUBLIC KEY", EC_SPKI, EC_SPKI),
])
def test_pem_public_key_from_stdin(run_cli, tmp_path, command, option, label, der, expected):
    output = tmp_path / "normalized.der"
    result = run_cli(command, option, "-pubout", "-outform", "DER",
                     "-out", str(output), stdin=pem(label, der))
    assert result.exit_code == 0, result.stderr
    assert output.read_bytes() == expected


@pytest.mark.parametrize("command,option,der,error", [
    ("rsa", "-RSAPublicKey_in", seq(integer_d2i_pu__d2i_PublicKey(3233)), "Could not"),
    ("rsa", "-RSAPublicKey_in", RSA_PUBLIC[:-1], "Could not"),
    # Two INTEGERs form an RSA public key; the DSA command rejects its type.
    ("dsa", "-pubin", seq(integer_d2i_pu__d2i_PublicKey(8), integer_d2i_pu__d2i_PublicKey(23)), "Not a DSA key"),
    ("ec", "-pubin", seq(EC_ALGORITHM, tlv(3, b"\x00\x04" + b"\x00" * 64)), "Could not"),
    ("ec", "-pubin", EC_POINT, "Could not"),
    ("pkey", "-pubin", seq(seq(bytes.fromhex("06032a0304")),
                           tlv(3, b"\x00" + RSA_PUBLIC)), "Could not"),
])
def test_rejected_public_key_has_no_output(run_cli, tmp_path, command, option, der, error):
    source = tmp_path / "invalid.der"
    source.write_bytes(der)
    result = run_cli(command, option, "-inform", "DER", "-in", str(source),
                     "-text", "-noout")
    assert result.exit_code == 1, result.stderr
    assert result.stdout == ""
    assert error in result.stderr and "key" in result.stderr.lower()

# ---- targeted: a_sign__ASN1_sign_and1 ----
# Exercise ASN.1 signing through the SPKAC command.
@pytest.mark.parametrize("key_kind,digest", [("ed25519", "SHA256"), ("rsa", "SHAKE128")])
def test_spkac_rejects_incompatible_digest(run_cli, tmp_path, key_kind, digest):
    if key_kind == "ed25519":
        key = key_file(tmp_path)
    else:
        key = tmp_path / "rsa.pem"
        key.write_text(RSA_KEY)
    result = run_cli("spkac", "-key", str(key), "-digest", digest,
                     "-challenge", "asn1-sign-branch")
    assert result.exit_code == 1
    assert result.stderr == "Error signing SPKAC\n"
    assert result.stdout == ""


def test_spkac_sha256_signature_round_trip(run_cli, tmp_path):
    key = tmp_path / "rsa.pem"
    key.write_text(RSA_KEY)
    signed = run_cli("spkac", "-key", str(key), "-digest", "SHA256",
                     "-challenge", "asn1-sign-branch")
    assert signed.exit_code == 0, signed.stderr
    assert signed.stdout.startswith("SPKAC=")
    verified = run_cli("spkac", "-verify", stdin=signed.stdout)
    assert verified.exit_code == 0, verified.stderr
    assert "Signature OK" in verified.stderr
    assert "Challenge String: asn1-sign-branch" in verified.stdout
    assert "sha256WithRSAEncryption" in verified.stdout


@pytest.mark.parametrize("default_properties,exit_code", [("input!=der", 0), ("input=pem", 1)])
def test_spkac_context_creation_with_provider_properties(
        run_cli, tmp_path, default_properties, exit_code):
    key = tmp_path / "rsa.pem"
    key.write_text(RSA_KEY)
    config = tmp_path / "providers.cnf"
    config.write_text("openssl_conf = init\n[init]\nalg_section = algorithms\n"
                      "[algorithms]\ndefault_properties = " + default_properties + "\n")
    # The CLI query permits SHA256 and falls back to legacy RSA decoding.
    # NETSCAPE_SPKI_sign creates its context with no explicit property query,
    # so input=pem prevents its RSA key-management fetch from succeeding.
    result = run_cli("spkac", "-key", str(key), "-digest", "SHA256",
                     "-propquery", "input!=der", "-challenge", "asn1-sign-branch",
                     env=dict(os.environ, OPENSSL_CONF=str(config)))
    assert result.exit_code == exit_code, result.stderr
    if exit_code == 1:
        assert result.stderr == "Error signing SPKAC\n"
        assert result.stdout == ""
    else:
        assert result.stderr == ""
        assert result.stdout.startswith("SPKAC=")
        verified = run_cli("spkac", "-verify", stdin=result.stdout,
                           env=dict(os.environ, OPENSSL_CONF="/dev/null"))
        assert verified.exit_code == 0, verified.stderr
        assert "Signature OK" in verified.stderr
        assert "Challenge String: asn1-sign-branch" in verified.stdout

# ---- targeted: x509_txt__X509_verify_cert_error_string ----
# Saved TLS session diagnostics through the openssl sess_id command.
@pytest.mark.parametrize("error,message", [
    (4, "unable to decrypt certificate's signature"),
    (5, "unable to decrypt CRL's signature"),
    (6, "unable to decode issuer public key"),
    (24, "issuer certificate doesn't have a public key"),
    (27, "certificate not trusted"),
    (29, "subject issuer mismatch"),
    (30, "authority and subject key identifier mismatch"),
    (31, "authority and issuer serial number mismatch"),
    (33, "unable to get CRL issuer certificate"),
    (45, "unsupported extension feature"),
    (50, "application verification failure"),
    (52, "unsupported or invalid name constraint syntax"),
    (55, "path loop"),
    (69, "invalid certificate verification context"),
    (70, "issuer certificate lookup error"),
    (71, "Certificate Transparency required, but no valid SCTs found"),
    (73, "OCSP verification needed"),
    (75, "OCSP unknown cert"),
    (96, "OCSP response(s) invalid"),
    (97, "OCSP response signature verification failure"),
    (98, "OCSP response not yet valid (contains a date in the future)"),
    (99, "OCSP response has expired"),
    (100, "no OCSP response available for certificate"),
    (76, "Cannot find certificate signature algorithm"),
    (77, "subject signature algorithm and issuer public key algorithm mismatch"),
    (89, "Basic Constraints of CA cert not marked critical"),
    (88, "Subject empty and Subject Alt Name extension not critical"),
    (90, "Authority Key Identifier marked critical"),
    (91, "Subject Key Identifier marked critical"),
    (2147483647, "unknown certificate verification error"),
])
def test_saved_session_verification_diagnostic(run_cli, tmp_path, error, message):
    # SSL_SESSION: ASN.1 version, TLS version, cipher, session ID, master
    # secret, then the optional [5] saved certificate verification result.
    session = seq(
        integer(1), integer(0x0303), tlv(4, bytes.fromhex("c02f")),
        tlv(4, b"\x01" * 32), tlv(4, b"\x02" * 48),
        exp(5, integer(error)),
    )
    path = tmp_path / "session.der"
    path.write_bytes(session)
    result = run_cli("sess_id", "-inform", "DER", "-in", str(path),
                     "-text", "-noout")
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert "SSL-Session:\n" in result.stdout
    assert "Protocol  : TLSv1.2\n" in result.stdout
    assert f"    Verify return code: {error} ({message})\n" in result.stdout

# ---- targeted: x509_obj__X509_NAME_oneline ----
# Exercise legacy X509 name rendering through openssl's CLI.
@pytest.mark.parametrize("value", [
    b"\x00\x00\x00A\x00\x00\x00/\x00\x00\x00+",
    b"A\x00\x00B",
    b"\x00" * 8,
    b"abc",
    b"",
], ids=["four-byte-characters", "mixed-columns", "all-zero", "unaligned", "empty"])
def test_generalstring_name_is_rejected_before_rendering(run_cli, tmp_path, value):
    path = tmp_path / "name.der"
    path.write_bytes(seq(aset(seq(CN, tlv(27, value)))))
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path),
                     "-item", "X509_NAME")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "mstring wrong tag" in result.stderr
    assert "Type=ASN1_PRINTABLE" in result.stderr


def test_unknown_oid_and_escaped_multivalued_name(run_cli, tmp_path):
    path = tmp_path / "name.der"
    path.write_bytes(seq(aset(seq(OID, tlv(12, b"v")),
                             seq(CN, tlv(20, b"a/+\x01\xff")))))
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path),
                     "-item", "X509_NAME")
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert result.stdout == r"X509_NAME: 1.2.3.4=v+CN=a\/\+\x01\xFF" + "\n"


def test_registered_oid_without_short_name(run_cli, tmp_path):
    # asn1parse -oid accepts a numeric OID without either name, assigning
    # a NID whose short-name lookup returns NULL.
    oids = tmp_path / "oids.txt"
    oids.write_text("1.2.3.4\n")
    path = tmp_path / "name.der"
    path.write_bytes(seq(aset(seq(OID, tlv(12, b"registered")))))
    result = run_cli("asn1parse", "-oid", str(oids), "-inform", "DER",
                     "-in", str(path), "-item", "X509_NAME")
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert result.stdout == "X509_NAME: 1.2.3.4=registered\n"


def test_oversized_configured_name_is_rejected_during_copy(run_cli, tmp_path):
    from test_r1_x509 import key_file

    config = tmp_path / "req.cnf"
    config.write_text("oid_section=oids\n[oids]\nlargeName=1.2.3.4\n"
                      "[req]\nprompt=no\ndistinguished_name=dn\n"
                      "[dn]\nlargeName=" + "A" * (1024 * 1024 + 1) + "\n")
    result = run_cli("req", "-new", "-key", str(key_file(tmp_path)),
                     "-config", str(config), "-subject", "-noout",
                     "-nameopt", "compat")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "Error: Can't set subject name" in result.stderr
    assert "ASN1_get_object:too long" in result.stderr


def test_legacy_name_buffer_growth_under_memory_limit(run_cli, tmp_path):
    # Like a shell ulimit: decoding fits, but expanding each NUL to four
    # characters needs a larger allocation for the legacy output buffer.
    path = tmp_path / "large-name.der"
    path.write_bytes(seq(aset(seq(CN, tlv(20, bytes(240000))))))
    env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="1")
    failures = []
    for limit_kb in range(23000, 60001, 128):
        def limit_memory():
            resource.setrlimit(resource.RLIMIT_AS, (limit_kb * 1024,) * 2)

        try:
            result = subprocess.run(
                [str(run_cli.binary), "asn1parse", "-inform", "DER",
                 "-in", str(path), "-item", "X509_NAME"],
                preexec_fn=limit_memory, env=env, capture_output=True,
                text=True, timeout=1,
            )
        except subprocess.TimeoutExpired:
            continue
        if result.returncode == 0 and result.stdout == "X509_NAME: ":
            assert result.stderr == ""
            return
        failures.append((limit_kb, result.returncode, len(result.stdout),
                         result.stderr[-120:]))
    pytest.fail("No legacy rendering allocation failure: " + repr(failures[-8:]))


def test_empty_name_initial_buffer_allocations_under_memory_limit(run_cli, tmp_path):
    path = tmp_path / "empty-name.der"
    path.write_bytes(seq())
    env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="1")

    def invoke(limit_kb):
        def limit_memory():
            resource.setrlimit(resource.RLIMIT_AS, (limit_kb * 1024,) * 2)

        try:
            return subprocess.run(
                [str(run_cli.binary), "asn1parse", "-inform", "DER",
                 "-in", str(path), "-item", "X509_NAME"],
                preexec_fn=limit_memory, env=env, capture_output=True,
                text=True, timeout=0.2,
            )
        except subprocess.TimeoutExpired:
            return None

    # Find this binary's decoding threshold, then sweep by KiB across the
    # page-sized allocations of the BUF_MEM and its initial data buffer.
    normal = invoke(60000)
    assert normal is not None
    assert (normal.returncode, normal.stdout, normal.stderr) == (0, "X509_NAME: \n", "")
    # Allocation outcomes need not be monotonic: initialization can take
    # a different path when an optional allocation fails. Scan upward to
    # find the first interval that decodes successfully.
    for high in range(16000, 60001, 128):
        result = invoke(high)
        if result is not None and result.returncode == 0:
            break
    else:
        pytest.fail("No successful empty-name decoding under memory limits")

    suppressed = []
    for limit_kb in range(high - 256, high + 129):
        result = invoke(limit_kb)
        if result is not None and result.returncode == 0 and result.stdout == "X509_NAME: ":
            assert result.stderr == ""
            suppressed.append(limit_kb)
    assert suppressed, "No initial legacy buffer allocation failure near " + str(high)

from test_r1_crl import make_crl


# ---- targeted: x509_vfy__check_crl_and6 ----
# Exercise verifier decisions through certificate tools and local TLS peers.
@pytest.mark.parametrize("field,message", [
    (0, "format error in certificate's notBefore field"),
    (1, "format error in certificate's notAfter field"),
])
def test_certificate_malformed_validity(run_cli, tmp_path, field, message):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    def mutate(tbs):
        times = children(tbs[4])
        times[field] = tlv(23, b"300230000000Z")
        tbs[4] = seq(*times)
    changed = change_cert(run_cli, tmp_path, root, root, mutate)
    result = run_cli("x509", "-in", str(changed[0]), "-noout", "-dates", "-checkend", "0")
    assert result.exit_code == 0, result.stderr
    assert "Bad time value" in result.stdout
    assert "Certificate will not expire" not in result.stdout
    verified = run_cli("verify", "-CAfile", str(changed[0]), "-no-CApath", "-no-CAstore", str(changed[0]))
    assert verified.exit_code == 2, verified.stderr
    assert message in verified.stderr


def test_certificate_without_expiration(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT, after="99991231235959Z")
    result = run_cli("x509", "-in", str(root[0]), "-noout", "-checkend", "253402300799")
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "Certificate will not expire\n"


def test_disable_validity_time_checks(run_cli, tmp_path):
    from test_r3_cmp import cmp_enroll
    root = cert(run_cli, tmp_path, "root", CA_EXT, after="20210101000000Z")
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=3, serial=3)
    out = tmp_path / "enrolled.pem"
    result = cmp_enroll(run_cli, root, leaf, out, "-no_check_time", "-cert", root[0], "-key", root[1])
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "received PKICONF" in result.stdout + result.stderr
    assert out.read_bytes() == leaf[0].read_bytes()


@pytest.mark.parametrize("mode", ["no_idp_name", "default_issuer", "issuer_alt_name"])
def test_crl_default_distribution_point(run_cli, tmp_path, mode):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf_extra = ""
    if mode == "no_idp_name":
        leaf_extra = "crlDistributionPoints=URI:http://crl.example.test/list\n"
        extra = "issuingDistributionPoint=critical,onlyuser:TRUE\n"
    elif mode == "default_issuer":
        extra = "issuingDistributionPoint=critical,@idp\n[idp]\nfullname=dirName:idp_issuer\n[idp_issuer]\nCN=root\n"
    else:
        leaf_extra = "issuerAltName=URI:http://crl.example.test/list\n"
        extra = "issuingDistributionPoint=critical,@idp\n[idp]\nfullname=URI:http://crl.example.test/list\n"
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT + leaf_extra, issuer=root, seed=3, serial=3)
    crl = make_crl(run_cli, tmp_path, root, extra=extra)
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore",
                     "-CRLfile", str(crl), "-crl_check", "-attime", NOW, str(leaf[0]))
    assert result.exit_code == 0, result.stderr
    assert result.stdout == str(leaf[0]) + ": OK\n"


def tls_crl_client(run_cli, address, root, crl, *options):
    return run_cli("s_client", "-connect", address, "-tls1_2", "-CAfile", str(root[0]),
                   "-no-CApath", "-no-CAstore", "-attime", NOW, "-verify", "5",
                   "-CRL", str(crl), "-crl_check", "-ign_eof", *map(str, options),
                   stdin="GET / HTTP/1.0\r\n\r\n", timeout=10)


def test_tls_near_match_crl_is_retained(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=3, serial=3)
    crl = make_crl(run_cli, tmp_path, root, next="20290101000000Z")
    checked = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore",
                      "-CRLfile", str(crl), "-crl_download", "-crl_check", "-attime", NOW, str(leaf[0]))
    assert checked.exit_code == 2, checked.stderr
    assert "CRL has expired" in checked.stderr
    with tls_server(run_cli, tmp_path, leaf, root) as address:
        result = tls_crl_client(run_cli, address, root, crl)
    assert result.exit_code == 0, result.stderr
    assert "verify error:num=12:CRL has expired" in result.stderr
    assert "HTTP/1.0 200 ok" in result.stdout


@pytest.mark.parametrize("mode", ["same_anchor", "different_anchor", "bad_key"])
def test_indirect_crl_issuer_path_and_policy(run_cli, tmp_path, mode):
    other_anchor = mode == "different_anchor"
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    alternate = cert(run_cli, tmp_path, "alternate", CA_EXT, seed=4) if other_anchor else root
    crl_issuer = cert(run_cli, tmp_path, "crl-issuer", CA_EXT + "authorityKeyIdentifier=keyid:always\n",
                      issuer=alternate, seed=2, serial=2, subject="/CN=root")
    points = "crlDistributionPoints=point\n[point]\nCRLissuer=dirName:issuer\n[issuer]\nCN=root\n"
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT + points, issuer=root, seed=3, serial=3)
    crl = make_crl(run_cli, tmp_path, crl_issuer, extra="authorityKeyIdentifier=keyid:always,issuer:always\n"
                   "issuingDistributionPoint=critical,indirectCRL:TRUE\n")
    if mode == "bad_key":
        def mutate(tbs):
            tbs[6] = seq(seq(bytes.fromhex("06032a0304")), children(tbs[6])[1])
        crl_issuer = change_cert(run_cli, tmp_path, crl_issuer, alternate, mutate)
    bundle = tmp_path / "server-chain.pem"
    bundle.write_bytes(root[0].read_bytes() + crl_issuer[0].read_bytes() +
                       (alternate[0].read_bytes() if other_anchor else b""))
    trust = tmp_path / "trust.pem"
    trust.write_bytes(root[0].read_bytes() + (alternate[0].read_bytes() if other_anchor else b""))
    server_options = ["-cipher", "DEFAULT:@SECLEVEL=0"] if mode == "bad_key" else []
    with tls_server(run_cli, tmp_path, leaf, (bundle, root[1]), *server_options) as address:
        result = tls_crl_client(run_cli, address, (trust, root[1]), crl,
                                "-extended_crl", "-policy_check", "-policy_print")
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "HTTP/1.0 200 ok" in result.stdout
    if other_anchor:
        assert "verify error:num=54:CRL path validation error" in result.stderr, result.stderr
    elif mode == "bad_key":
        assert "verify error:num=6:unable to decode issuer public key" in result.stderr, result.stderr
    else:
        assert "Verify return code: 0 (ok)" in result.stdout


def test_tls_suite_b_crl_error_can_be_reported(run_cli, tmp_path):
    from test_r2_algorithms import ec_certificate
    root = ec_certificate(run_cli, tmp_path, "root", "P256", CA_EXT)
    leaf = ec_certificate(run_cli, tmp_path, "leaf", "P256", LEAF_EXT, issuer=root)
    crl = make_crl(run_cli, tmp_path, root, md="sha384")
    with tls_server(run_cli, tmp_path, leaf, root) as address:
        result = tls_crl_client(run_cli, address, root, crl, "-suiteB_128")
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "Suite B: invalid signature algorithm" in result.stderr
    assert "HTTP/1.0 200 ok" in result.stdout


@pytest.mark.parametrize("certificate_relative,crl_bad", [(False, True), (True, True), (True, False)])
def test_relative_distribution_point_name_encoding_failure(run_cli, tmp_path, certificate_relative, crl_bad):
    from test_r5_crl_decode import signed_crl, extension, IDP
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    relative = tlv(0xa1, seq(CN, tlv(12, b"\xff")))
    valid_relative = tlv(0xa1, seq(CN, utf("point")))
    full = tlv(0xa0, tlv(0x86, b"http://crl.example.test/list"))
    certificate_dp = (valid_relative if crl_bad else relative) if certificate_relative else full
    points = seq(seq(exp(0, certificate_dp)))
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT + "crlDistributionPoints=DER:" + points.hex() + "\n",
                issuer=root, seed=3, serial=3)
    crl = signed_crl(run_cli, tmp_path, root,
                     extensions=[extension(IDP, seq(exp(0, relative if crl_bad else full)), critical=True)])
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore",
                     "-CRLfile", str(crl), "-crl_check", "-attime", NOW, str(leaf[0]))
    assert result.exit_code == 2, result.stderr
    assert "error 44 at 0 depth lookup: different CRL scope" in result.stderr


def test_indirect_crl_without_a_matching_certificate_point(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    crl_issuer = cert(run_cli, tmp_path, "crl-issuer", CA_EXT, issuer=root, seed=2, serial=2)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=3, serial=3)
    crl = make_crl(run_cli, tmp_path, crl_issuer, extra="issuingDistributionPoint=critical,indirectCRL:TRUE\n")
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore",
                     "-untrusted", str(crl_issuer[0]), "-CRLfile", str(crl), "-crl_check",
                     "-extended_crl", "-attime", NOW, str(leaf[0]))
    assert result.exit_code == 2, result.stderr
    assert "error 44 at 0 depth lookup: different CRL scope" in result.stderr




def test_dane_policy_with_a_bare_anchor_and_four_certificates(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    parent = root
    issuers = []
    for i in range(3):
        parent = cert(run_cli, tmp_path, "intermediate-" + str(i),
                      CA_EXT + "authorityKeyIdentifier=keyid:always\n",
                      issuer=parent, seed=i + 2, serial=i + 2)
        issuers.insert(0, parent[0])
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT + "subjectAltName=DNS:example.test\n",
                issuer=parent, seed=5, serial=5)
    bundle = tmp_path / "chain.pem"
    bundle.write_bytes(b"".join(path.read_bytes() for path in issuers))
    record = "2 1 0 " + children(children(pem_der(root[0]))[0])[6].hex()
    def args(address):
        return ["s_client", "-connect", address, "-tls1_2", "-no-CAfile", "-no-CApath",
                "-no-CAstore", "-attime", NOW, "-verify_return_error", "-ign_eof",
                "-policy_check", "-dane_tlsa_domain", "example.test", "-dane_tlsa_rrdata", record]
    with tls_server(run_cli, tmp_path, leaf, (bundle, root[1])) as address:
        normal = run_cli(*args(address), stdin="GET / HTTP/1.0\r\n\r\n", timeout=10)
    assert normal.exit_code == 0, normal.stdout + normal.stderr
    assert "signed the peer certificate at depth 3" in normal.stdout, normal.stdout
    assert "Verify return code: 0 (ok)" in normal.stdout

# ---- targeted: x509_trust__X509_TRUST_add_and7 ----
# Exercise explicit OCSP root trust through offline openssl commands.
@pytest.mark.parametrize(
    "trust,reject,accepted",
    [
        ([], [], False),
        (["anyExtendedKeyUsage"], [], False),
        ([], ["anyExtendedKeyUsage"], False),
        (["OCSPSigning"], [], True),
        (["anyExtendedKeyUsage", "OCSPSigning"], [], True),
        (["OCSPSigning"], ["anyExtendedKeyUsage"], True),
        (["OCSPSigning"], ["OCSPSigning"], False),
    ],
    ids=["no-explicit-trust", "wildcard-trust", "wildcard-reject",
         "explicit-trust", "wildcard-before-explicit-trust",
         "wildcard-reject-with-explicit-trust", "explicit-reject"],
)
def test_ocsp_unrelated_responder_requires_explicit_root_trust(
    run_cli, tmp_path, trust, reject, accepted
):
    issuer = cert(run_cli, tmp_path, "issuer", CA_EXT, seed=1)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT,
                issuer=issuer, seed=2, serial=3)
    # A distinct self-signed responder cannot match the requested issuer.
    # Its valid chain reaches OCSP_basic_verify's explicit root-trust check.
    responder = cert(run_cli, tmp_path, "responder", CA_EXT, seed=3)
    anchor = tmp_path / "trusted-responder.pem"
    attributes = []
    for oid in trust:
        attributes += ["-addtrust", oid]
    for oid in reject:
        attributes += ["-addreject", oid]
    ok(run_cli, "x509", "-in", responder[0], "-trustout", "-out", anchor,
       *attributes)
    assert "-----BEGIN TRUSTED CERTIFICATE-----" in anchor.read_text()

    request = tmp_path / "request.der"
    ok(run_cli, "ocsp", "-issuer", issuer[0], "-cert", leaf[0],
       "-no_nonce", "-reqout", request)
    index = tmp_path / "index.txt"
    index.write_text("V\t490101000000Z\t\t03\tunknown\t/CN=leaf\n")
    response = tmp_path / "response.der"
    ok(run_cli, "ocsp", "-reqin", request, "-index", index,
       "-CA", issuer[0], "-rsigner", responder[0], "-rkey", responder[1],
       "-respout", response, "-ndays", "1")
    assert response.stat().st_size > 0

    result = run_cli(
        "ocsp", "-respin", str(response), "-issuer", str(issuer[0]),
        "-cert", str(leaf[0]), "-CAfile", str(anchor),
        "-no-CApath", "-no-CAstore", "-no_nonce", "-no_check_time",
    )
    assert str(leaf[0]) + ": good\n" in result.stdout
    if accepted:
        assert result.exit_code == 0, result.stderr
        assert "Response verify OK" in result.stderr
        assert "Response Verify Failure" not in result.stderr
    else:
        assert result.exit_code == 1, result.stderr
        assert "Response Verify Failure" in result.stderr
        assert "root ca not trusted" in result.stderr
        assert "Response verify OK" not in result.stderr

# ---- targeted: t_bitst__ASN1_BIT_STRING_name_print_and2 ----
# Exercise the CLI bit-name paths closest to the deprecated t_bitst APIs.
# 
# The CLI converters live in crypto/x509/v3_bitst.c; neither converter calls
# ASN1_BIT_STRING_name_print, ASN1_BIT_STRING_set_asc, or num_asc.
def make_bitstring_document(run_cli, directory, command, extension):
    config = directory / "bits.cnf"
    config.write_text(
        "[req]\ndistinguished_name=dn\n[dn]\n[bits]\n" + extension + "\n"
    )
    output = directory / "bits.pem"
    args = [command, "-new", "-key", str(key_file(directory)),
            "-subj", "/CN=bit-name-cli", "-out", str(output)]
    if command == "req":
        args += ["-config", str(config), "-reqexts", "bits"]
    else:
        args += ["-extfile", str(config), "-extensions", "bits",
                 "-set_serial", "1"]
    return run_cli(*args), output


@pytest.mark.parametrize("command", ["req", "x509"])
@pytest.mark.parametrize("extension,heading,expected", [
    ("keyUsage=digitalSignature", "X509v3 Key Usage", "Digital Signature"),
    ("keyUsage=contentCommitment,nonRepudiation,Content Commitment",
     "X509v3 Key Usage", "Non Repudiation"),
    ("keyUsage=Digital Signature,Non Repudiation,Key Encipherment,"
     "Data Encipherment,Key Agreement,Certificate Sign,CRL Sign,"
     "Encipher Only,Decipher Only", "X509v3 Key Usage",
     "Digital Signature, Non Repudiation, Key Encipherment, Data Encipherment, "
     "Key Agreement, Certificate Sign, CRL Sign, Encipher Only, Decipher Only"),
    ("nsCertType=client,SSL Server,email,Object Signing,reserved,"
     "SSL CA,emailCA,Object Signing CA", "Netscape Cert Type",
     "SSL Client, SSL Server, S/MIME, Object Signing, Unused, "
     "SSL CA, S/MIME CA, Object Signing CA"),
    ("keyUsage=DER:03:02:07:00", "X509v3 Key Usage", "...."),
])
def test_cli_bit_names_and_printing(run_cli, tmp_path, command,
                                    extension, heading, expected):
    created, path = make_bitstring_document(run_cli, tmp_path, command, extension)
    assert created.exit_code == 0, created.stderr
    assert path.read_text().startswith("-----BEGIN ")
    printed = run_cli(command, "-in", str(path), "-text", "-noout")
    assert printed.exit_code == 0, printed.stderr
    assert heading + ":" in printed.stdout
    assert expected in [line.strip() for line in printed.stdout.splitlines()]
    assert "Content Commitment" not in printed.stdout
    if command == "req":
        verified = run_cli("req", "-in", str(path), "-verify", "-noout")
        assert verified.exit_code == 0, verified.stderr
        assert verified.stdout == "Certificate request self-signature verify OK\n"


@pytest.mark.parametrize("command", ["req", "x509"])
@pytest.mark.parametrize("extension,invalid_name", [
    ("keyUsage=notABit", "notABit"),
    ("keyUsage=digitalSignature,DigitalSignature", "DigitalSignature"),
    ("nsCertType=client,notAType", "notAType"),
])
def test_cli_unknown_bit_name(run_cli, tmp_path, command, extension, invalid_name):
    result, path = make_bitstring_document(run_cli, tmp_path, command, extension)
    assert result.exit_code == 1, result.stderr
    assert "unknown bit string argument" in result.stderr
    assert invalid_name in result.stderr
    assert result.stdout == ""
    assert not path.exists() or path.stat().st_size == 0

from test_r2_algorithms import ec_certificate
from test_r5_crl_decode import crl_der, signed_crl, revoked, extension, IDP, CERT_ISSUER


# ---- targeted: x_crl__crl_cb_and11 ----
# CRL branches exercised exclusively through openssl commands.
def write_pem(path, der):
    path.write_text("-----BEGIN X509 CRL-----\n" + base64.b64encode(der).decode()
                    + "\n-----END X509 CRL-----\n")
    return path


def test_empty_idp_reason_bits(run_cli, tmp_path):
    path = tmp_path / "empty-reasons.der"
    path.write_bytes(crl_der(seq(), extensions=[extension(IDP, seq(tlv(0x83, b"\x00")), True)]))
    result = run_cli("crl", "-in", str(path), "-inform", "DER", "-text", "-noout")
    assert result.exit_code == 0, result.stderr
    assert "Only Some Reasons:" in result.stdout
    assert "No Revoked Certificates." in result.stdout


def test_cmp_crl_update_duplicates_crl(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    old = make_crl(run_cli, tmp_path, root, name="old", number="01")
    new = make_crl(run_cli, tmp_path, root, name="new", number="02", last="20250201000000Z")
    output = tmp_path / "updated.pem"
    result = run_cli("cmp", "-config", "", "-cmd", "genm", "-infotype", "crlStatusList",
                     "-use_mock_srv", "-ref", "client", "-secret", "pass:shared",
                     "-srv_ref", "server", "-srv_secret", "pass:shared",
                     "-oldcrl", str(old), "-rsp_crl", str(new), "-crlout", str(output),
                     "-crlform", "PEM")
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "received GENP" in result.stdout + result.stderr
    assert output.read_bytes() == new.read_bytes()


def test_indirect_crl_different_default_entry_issuer(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    middle = cert(run_cli, tmp_path, "middle", CA_EXT, issuer=root, seed=2, serial=2)
    root_name = children(children(pem_der(root[0]))[0])[5]
    points = seq(seq(tlv(0xa2, exp(4, root_name))))
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT + "crlDistributionPoints=DER:" + points.hex(),
                issuer=middle, seed=3, serial=3)
    path = signed_crl(run_cli, tmp_path, root, [revoked(3)],
                      [extension(IDP, seq(tlv(0x84, b"\xff")), True)])
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore",
                     "-untrusted", str(middle[0]), "-CRLfile", str(path), "-crl_check",
                     "-extended_crl", "-attime", NOW, str(leaf[0]))
    assert result.exit_code == 0, result.stderr
    assert result.stdout == str(leaf[0]) + ": OK\n"


def test_delta_lookup_uses_crl_issuer_for_indirect_entries(run_cli, tmp_path):
    root = ec_certificate(run_cli, tmp_path, "root", "P256", CA_EXT)
    extra = "issuingDistributionPoint=critical,indirectCRL:TRUE\n"
    base = make_crl(run_cli, tmp_path, root, name="base", revoked=True, extra=extra, md="sha256")
    newer = make_crl(run_cli, tmp_path, root, name="newer", revoked=True, number="02", extra=extra, md="sha256")
    fields = children(pem_der(base))
    info = children(fields[0])
    entries = children(info[5])
    entry = children(entries[0])
    root_name = children(children(pem_der(root[0]))[0])[5]
    entry[-1] = seq(*children(entry[-1]), extension(CERT_ISSUER, seq(exp(4, root_name)), True))
    info[5] = seq(seq(*entry))
    fields[0] = seq(*info)
    tbs, sig = tmp_path / "base-tbs.der", tmp_path / "base.sig"
    tbs.write_bytes(fields[0])
    ok(run_cli, "dgst", "-sha256", "-sign", root[1], "-out", sig, tbs)
    fields[2] = tlv(3, b"\x00" + sig.read_bytes())
    write_pem(base, seq(*fields))
    delta = tmp_path / "delta.pem"
    result = run_cli("crl", "-in", str(base), "-gendelta", str(newer), "-key", str(root[1]),
                     "-sha256", "-out", str(delta))
    assert result.exit_code == 0, result.stderr
    text = ok(run_cli, "crl", "-in", delta, "-text", "-noout", "-verify", "-CAfile", root[0])
    assert "verify OK" in text.stderr
    assert "No Revoked Certificates." in text.stdout
    assert "Delta CRL Indicator: critical" in text.stdout


def limited_cli(run_cli, kib, *args, mmap=False, recover=False, uncached=False):
    def limit():
        hard = resource.getrlimit(resource.RLIMIT_AS)[1] if recover else kib * 1024
        resource.setrlimit(resource.RLIMIT_AS, (kib * 1024, hard))
    env = {**os.environ, "MALLOC_ARENA_MAX": "1"}
    if mmap:
        env["MALLOC_MMAP_THRESHOLD_"] = "1"
    if uncached:
        env["GLIBC_TUNABLES"] = "glibc.malloc.tcache_count=0"
        env["MALLOC_TOP_PAD_"] = "0"
    with subprocess.Popen([run_cli.binary, *map(str, args)], stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True, env=env, preexec_fn=limit) as process:
        try:
            stdout, stderr = process.communicate(timeout=.2 if recover else 1)
        except subprocess.TimeoutExpired:
            if recover:
                # Let a stalled error printer allocate its diagnostic buffers
                # and exit after the command has encountered memory pressure.
                try:
                    hard = resource.prlimit(process.pid, resource.RLIMIT_AS)[1]
                    resource.prlimit(process.pid, resource.RLIMIT_AS, (hard, hard))
                except ProcessLookupError:
                    pass
                try:
                    stdout, stderr = process.communicate(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    stdout, stderr = process.communicate()
            else:
                process.kill()
                stdout, stderr = process.communicate()
        return subprocess.CompletedProcess(args, process.returncode, stdout, stderr)


def test_large_signature_crl_under_memory_limit(run_cli, tmp_path):
    fields = children(crl_der(seq()))
    fields[2] = tlv(3, b"\x00" + bytes(8 * 1024 * 1024))
    path = tmp_path / "large-signature.der"
    path.write_bytes(seq(*fields))
    args = ("crl", "-in", path, "-inform", "DER", "-noout", "-issuer")
    normal = ok(run_cli, *args)
    assert normal.stdout == "issuer=\n"
    # Decoding needs two large buffers; fingerprinting needs a third. The
    # command can still print the issuer when only that third allocation fails.
    results = [limited_cli(run_cli, kib, *args) for kib in range(38000, 50001, 512)]
    assert all(r.returncode == 0 and r.stdout == normal.stdout for r in results)


def test_indirect_crl_cache_under_memory_limit(run_cli, tmp_path):
    path = tmp_path / "indirect.der"
    path.write_bytes(crl_der(seq(),
                            [revoked(3, extension(CERT_ISSUER, seq(exp(4, seq())), True))],
                            [extension(IDP, seq(tlv(0x84, b"\xff")), True)]))
    args = ("asn1parse", "-inform", "DER", "-in", path, "-item", "X509_CRL")
    normal = ok(run_cli, *args)
    assert "X509v3 Certificate Issuer" in normal.stdout
    results = [limited_cli(run_cli, kib, *args, mmap=True, recover=True)
               for kib in range(22000, 23701, 4)]
    assert any(r.returncode == 0 and r.stdout == normal.stdout for r in results)
    assert any(r.returncode == 1 and "malloc failure" in r.stderr for r in results)


@pytest.mark.parametrize("entry_count", [1, 1000])
def test_ca_revoked_stack_under_memory_limit(run_cli, tmp_path, entry_count):
    root = ec_certificate(run_cli, tmp_path, "root", "P256", CA_EXT)
    database = tmp_path / "index"
    database.write_text("".join(
        f"R\t490101000000Z\t250101000000Z,keyCompromise\t{i:04X}\tunknown\t/CN=leaf-{i}\n"
        for i in range(3, 3 + entry_count)))
    config = tmp_path / "ca.cnf"
    config.write_text(f"[ca]\ndefault_ca=issuer\n[issuer]\ndatabase={database}\n"
                      f"certificate={root[0]}\nprivate_key={root[1]}\n"
                      "default_md=sha256\ndefault_crl_days=30\n")
    output = tmp_path / "generated.pem"
    args = ("ca", "-config", config, "-gencrl", "-crl_lastupdate", "20250101000000Z",
            "-crl_nextupdate", "20400101000000Z", "-out", output,
            "-propquery", "provider=default" + " " * 200)
    ok(run_cli, *args)
    limits = range(13000, 14501, 4) if entry_count == 1 else range(14000, 15501, 4)
    results = [limited_cli(run_cli, kib, *args, recover=True, uncached=True) for kib in limits]
    assert any(r.returncode == 1 and "malloc failure" in r.stderr for r in results)
    ok(run_cli, *args)
    text = ok(run_cli, "crl", "-in", output, "-text", "-noout", "-verify", "-CAfile", root[0])
    assert "Serial Number: 03" in text.stdout
    assert text.stdout.count("Serial Number:") == entry_count
    assert "Key Compromise" in text.stdout
    assert "verify OK" in text.stderr


def test_cmp_crl_property_copy_under_memory_limit(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    old = make_crl(run_cli, tmp_path, root, name="old", number="01")
    new = make_crl(run_cli, tmp_path, root, name="new", number="02", last="20250201000000Z")
    output = tmp_path / "updated.pem"
    # Whitespace pads a valid query without changing provider selection.
    args = ("cmp", "-config", "", "-cmd", "genm", "-infotype", "crlStatusList",
            "-use_mock_srv", "-ref", "client", "-secret", "pass:shared",
            "-srv_ref", "server", "-srv_secret", "pass:shared",
            "-oldcrl", old, "-rsp_crl", new, "-crlout", output, "-crlform", "PEM",
            "-propquery", "provider=default" + " " * 60000)
    result = ok(run_cli, *args)
    assert "received GENP" in result.stdout
    assert output.read_bytes() == new.read_bytes()
    results = [limited_cli(run_cli, kib, *args, mmap=True) for kib in range(37800, 39601, 8)]
    assert any(r.returncode == 1 and "malloc failure" in r.stdout + r.stderr for r in results)
    assert any(r.returncode == 0 and "received GENP" in r.stdout for r in results)

# ---- targeted: by_dir__get_cert_by_subject_ex_and3 ----
# Exercise hashed trust directories through openssl's command line.
def limited_cli_by_dir__get_cert_by_subject_ex_and3(run_cli, kib, *args, env=None, mmap=True):
    def limit():
        _, hard = resource.getrlimit(resource.RLIMIT_AS)
        resource.setrlimit(resource.RLIMIT_AS, (kib * 1024, hard))

    process_env = {**os.environ, "MALLOC_ARENA_MAX": "1",
                   "MALLOC_TOP_PAD_": "0", "GLIBC_TUNABLES": "glibc.malloc.tcache_count=0",
                   **(env or {})}
    if mmap:
        process_env["MALLOC_MMAP_THRESHOLD_"] = "1"
    with subprocess.Popen([str(run_cli.binary), *map(str, args)], stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True, env=process_env,
                          preexec_fn=limit) as process:
        try:
            stdout, stderr = process.communicate(timeout=0.2)
        except subprocess.TimeoutExpired:
            # Restore the soft limit so an error printer can finish allocating.
            try:
                _, hard = resource.prlimit(process.pid, resource.RLIMIT_AS)
                resource.prlimit(process.pid, resource.RLIMIT_AS, (hard, hard))
            except ProcessLookupError:
                pass
            try:
                stdout, stderr = process.communicate(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                stdout, stderr = process.communicate()
        return subprocess.CompletedProcess(args, process.returncode, stdout, stderr)


def trust_chain(run_cli, directory):
    root = cert(run_cli, directory, "root", CA_EXT)
    leaf = cert(run_cli, directory, "leaf", LEAF_EXT, issuer=root, seed=2, serial=2)
    trust = directory / "trust"
    trust.mkdir()
    subject_hash = ok(run_cli, "x509", "-in", root[0], "-subject_hash", "-noout").stdout.strip()
    (trust / (subject_hash + ".0")).write_bytes(root[0].read_bytes())
    return root, leaf, trust, subject_hash


@pytest.mark.parametrize("directories", ["explicit", "default", "empty", "separators"])
def test_directory_configuration(run_cli, tmp_path, directories):
    _, leaf, trust, _ = trust_chain(run_cli, tmp_path)
    options = ["verify", "-no-CAfile", "-no-CAstore", "-attime", NOW]
    env = None
    if directories == "explicit":
        options += ["-CApath", str(trust)]
    else:
        env = {"SSL_CERT_DIR": {"default": str(trust), "empty": "",
                               "separators": ":"}[directories]}
    result = run_cli(*options, str(leaf[0]), env=env)
    if directories in ("explicit", "default"):
        assert result.exit_code == 0, result.stderr
        assert result.stdout == str(leaf[0]) + ": OK\n"
    else:
        assert result.exit_code == 2, result.stderr
        assert "unable to get local issuer certificate" in result.stderr


def test_directory_hash_requires_available_sha1(run_cli, tmp_path):
    _, leaf, trust, _ = trust_chain(run_cli, tmp_path)
    result = run_cli("verify", "-no-CAfile", "-no-CAstore", "-CApath", str(trust),
                     "-attime", NOW, "-provider", "base", str(leaf[0]))
    assert result.exit_code == 2, result.stderr
    assert "unable to get local issuer certificate" in result.stderr
    assert "Algorithm (SHA1" in result.stderr


def test_crl_directory_discovers_new_suffix_after_cached_lookup(run_cli, tmp_path):
    root, leaf, trust, subject_hash = trust_chain(run_cli, tmp_path)
    second = cert(run_cli, tmp_path, "second", LEAF_EXT, issuer=root, seed=3, serial=3)
    initial = make_crl(run_cli, tmp_path, root, name="initial", number="01")
    updated = make_crl(run_cli, tmp_path, root, name="updated", number="02", revoked=True,
                       last="20290101000000Z")
    (trust / (subject_hash + ".r0")).write_bytes(initial.read_bytes())
    pending = tmp_path / "second.pem.fifo"
    os.mkfifo(pending)

    # verify opens each argument only after finishing the preceding certificate.
    # Opening the FIFO writer therefore waits until the first CRL was cached.
    def supply_second():
        with pending.open("wb", buffering=0) as stream:
            (trust / (subject_hash + ".r1")).write_bytes(updated.read_bytes())
            stream.write(second[0].read_bytes())

    writer = threading.Thread(target=supply_second, daemon=True)
    writer.start()
    result = subprocess.run(
        [str(run_cli.binary), "verify", "-no-CAfile", "-no-CAstore", "-CApath", str(trust),
         "-attime", NOW, "-crl_check", str(leaf[0]), str(pending)],
        capture_output=True, text=True, timeout=30,
    )
    writer.join(timeout=5)
    assert not writer.is_alive()
    assert result.returncode == 2, result.stderr
    assert result.stdout == str(leaf[0]) + ": OK\n"
    assert "error 23 at 0 depth lookup: certificate revoked" in result.stderr
    assert "error " + str(pending) + ": verification failed" in result.stderr


@pytest.mark.parametrize("path_kind", ["many", "long"])
def test_trust_directory_under_memory_pressure(run_cli, tmp_path, path_kind):
    _, leaf, trust, _ = trust_chain(run_cli, tmp_path)
    directories = (":".join("/absent/%05d" % i for i in range(2000))
                   if path_kind == "many" else "/absent/" + "x" * 100000)
    args = ["verify", "-no-CAfile", "-no-CAstore", "-attime", NOW, str(leaf[0])]
    env = {"SSL_CERT_DIR": directories}
    baseline = run_cli(*args, env=env)
    assert baseline.exit_code == 2
    assert "unable to get local issuer certificate" in baseline.stderr
    results = [limited_cli_by_dir__get_cert_by_subject_ex_and3(run_cli, kib, *args, env=env)
               for kib in range(12000, 45001, 128)]
    assert any(r.returncode in (1, 2) and "malloc failure" in r.stderr for r in results), [
        (r.returncode, r.stderr[-200:]) for r in results[::20]]


def test_crl_cache_under_memory_pressure(run_cli, tmp_path):
    root, leaf, trust, subject_hash = trust_chain(run_cli, tmp_path)
    crl = make_crl(run_cli, tmp_path, root)
    (trust / (subject_hash + ".r0")).write_bytes(crl.read_bytes())
    args = ["verify", "-CAfile", str(root[0]), "-CApath", str(trust), "-no-CAstore",
            "-attime", NOW, "-crl_check", str(leaf[0])]
    baseline = run_cli(*args)
    assert baseline.exit_code == 0, baseline.stderr
    assert baseline.stdout == str(leaf[0]) + ": OK\n"
    results = [limited_cli_by_dir__get_cert_by_subject_ex_and3(run_cli, kib, *args) for kib in range(21000, 35001, 16)]
    assert any(r.returncode in (1, 2) and "malloc failure" in r.stderr for r in results)


@pytest.mark.parametrize("width", [4, 32])
def test_short_directory_names_under_heap_pressure(run_cli, tmp_path, width):
    _, leaf, _, _ = trust_chain(run_cli, tmp_path)
    env = {"SSL_CERT_DIR": ":".join(str(i) if width == 4 else str(i).zfill(width)
                                   for i in range(2000))}
    args = ["verify", "-no-CAfile", "-no-CAstore", "-attime", NOW, str(leaf[0])]
    baseline = run_cli(*args, env=env)
    assert baseline.exit_code == 2, baseline.stderr
    assert "unable to get local issuer certificate" in baseline.stderr
    results = [limited_cli_by_dir__get_cert_by_subject_ex_and3(run_cli, kib, *args, env=env, mmap=False)
               for kib in range(12000, 16001, 4)]
    assert any(r.returncode in (1, 2) and "malloc failure" in r.stderr for r in results)

from datetime import datetime, timedelta
from test_r2_verify import write_pem as write_pem_a_time__ASN1_TIME_cmp_time_t_and10
from test_r13_output_limit import limited_output


# ---- targeted: a_time__ASN1_TIME_cmp_time_t_and10 ----
# ASN.1 time branches reached through certificate and ASN.1 CLI workflows.
@pytest.mark.parametrize("after,code", [
    ("20300102000000Z", 0),
    ("20300101000001Z", 0),
    ("20300101000000Z", 0),
    ("20291231000000Z", 1),
    ("20291231235959Z", 1),
])
def test_certificate_validity_comparison(run_cli, tmp_path, after, code):
    output = tmp_path / "certificate.pem"
    result = run_cli("x509", "-new", "-key", str(key_file(tmp_path)),
                     "-subj", "/CN=time", "-set_serial", "1",
                     "-not_before", "20300101000000Z", "-not_after", after,
                     "-out", str(output))
    assert result.exit_code == code, result.stderr
    if code:
        assert "Error: end date before start date" in result.stderr
        assert not output.exists() or output.stat().st_size == 0
    else:
        printed = ok(run_cli, "x509", "-in", output, "-noout", "-dates",
                     "-dateopt", "iso_8601")
        expected_after = datetime.strptime(after, "%Y%m%d%H%M%SZ").strftime("%Y-%m-%d %H:%M:%SZ")
        assert printed.stdout == ("notBefore=2030-01-01 00:00:00Z\n"
                                  + "notAfter=" + expected_after + "\n")


def test_certificate_rejects_wrong_time_length(run_cli, tmp_path):
    result = run_cli("x509", "-new", "-key", str(key_file(tmp_path)),
                     "-subj", "/CN=time", "-not_before", "20300101000Z",
                     "-out", str(tmp_path / "invalid.pem"))
    assert result.exit_code == 1
    assert 'start date is invalid, it should be "today" or have format [CC]YYMMDDHHMMSSZ' in result.stderr


@pytest.mark.parametrize("days,code", [(1, 0), (2147483647, 1)])
def test_certificate_day_adjustment(run_cli, tmp_path, days, code):
    output = tmp_path / "adjusted.pem"
    result = run_cli("x509", "-new", "-key", str(key_file(tmp_path)),
                     "-subj", "/CN=time", "-days", str(days), "-out", str(output))
    assert result.exit_code == code, result.stderr
    if code:
        assert "Error setting notAfter certificate field" in result.stderr
    else:
        printed = ok(run_cli, "x509", "-in", output, "-noout", "-dates", "-dateopt", "iso_8601")
        lines = printed.stdout.splitlines()
        assert len(lines) == 2
        before, after = (datetime.fromisoformat(line.split("=", 1)[1]) for line in lines)
        assert timedelta(days=1) <= after - before <= timedelta(days=1, seconds=5)


def test_bad_asn1_time_with_full_output_file(run_cli, tmp_path):
    path = tmp_path / "bad.der"
    path.write_bytes(tlv(23, b"300230000000Z"))
    result = ok(run_cli, "asn1parse", "-inform", "DER", "-in", path,
                "-item", "ASN1_TIME")
    assert result.stdout == "ASN1_TIME: Bad time value"
    output = tmp_path / "full.txt"
    failed = limited_output(run_cli, output, len("ASN1_TIME: "),
                            "asn1parse", "-inform", "DER", "-in", path,
                            "-item", "ASN1_TIME")
    assert output.read_bytes() == b"ASN1_TIME: "
    assert (failed.returncode, failed.stderr) == (0, b"")


@pytest.mark.parametrize("invalid_first", [False, True])
def test_invalid_expiration_in_issuer_candidates(run_cli, tmp_path, invalid_first):
    from test_r1_verify import CA_EXT, LEAF_EXT

    root = cert(run_cli, tmp_path, "root", CA_EXT)
    first = cert(run_cli, tmp_path, "first", CA_EXT, subject="/CN=issuer",
                 issuer=root, seed=2, serial=2, after="20210101000000Z")
    second = cert(run_cli, tmp_path, "second", CA_EXT, subject="/CN=issuer",
                  issuer=root, seed=2, serial=3, after="20220101000000Z")
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=first, seed=3)
    broken = first if invalid_first else second
    fields = children(pem_der(broken[0]))
    tbs = children(fields[0])
    validity = children(tbs[4])
    validity[1] = tlv(23, b"300230000000Z")
    tbs[4] = seq(*validity)
    fields[0] = seq(*tbs)
    write_pem_a_time__ASN1_TIME_cmp_time_t_and10(broken[0], seq(*fields))
    candidates = tmp_path / "issuers.pem"
    candidates.write_bytes(first[0].read_bytes() + second[0].read_bytes())
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore",
                     "-untrusted", str(candidates), "-attime", "1893456000", str(leaf[0]))
    assert result.exit_code == 2
    if invalid_first:
        assert "certificate signature failure" in result.stderr, result.stderr
    else:
        assert "error 10 at 1 depth lookup: certificate has expired" in result.stderr


def test_ocsp_minute_adjustment(run_cli, tmp_path):
    from test_r1_verify import CA_EXT

    root = cert(run_cli, tmp_path, "root", CA_EXT)
    request, response = tmp_path / "request.der", tmp_path / "response.der"
    ok(run_cli, "ocsp", "-issuer", root[0], "-serial", "3", "-no_nonce", "-reqout", request)
    index = tmp_path / "index.txt"
    index.write_text("V\t490101000000Z\t\t03\tunknown\t/CN=leaf\n")
    result = ok(run_cli, "ocsp", "-reqin", request, "-index", index,
                "-CA", root[0], "-rsigner", root[0], "-rkey", root[1],
                "-nmin", "1", "-respout", response, "-resp_text")
    assert "Cert Status: good" in result.stdout
    assert "Next Update:" in result.stdout
    assert children(response.read_bytes())[0] == bytes.fromhex("0a0100")


def test_ocsp_invalid_revocation_time(run_cli, tmp_path):
    from test_r1_verify import CA_EXT

    root = cert(run_cli, tmp_path, "root", CA_EXT)
    request, response = tmp_path / "request.der", tmp_path / "response.der"
    ok(run_cli, "ocsp", "-issuer", root[0], "-serial", "3", "-no_nonce", "-reqout", request)
    index = tmp_path / "index.txt"
    index.write_text("R\t490101000000Z\t300230000000Z,keyCompromise\t03\tunknown\t/CN=leaf\n")
    result = run_cli("ocsp", "-reqin", str(request), "-index", str(index),
                     "-CA", str(root[0]), "-rsigner", str(root[0]), "-rkey", str(root[1]),
                     "-respout", str(response), "-resp_text")
    assert result.exit_code == 1, result.stderr
    assert result.stderr == "invalid revocation date 300230000000Z\n"
    assert result.stdout == "Responder Error: internalerror (2)\n"
    assert children(response.read_bytes())[0] == bytes.fromhex("0a0102")


@pytest.mark.parametrize("revoked", [False, True])
def test_ocsp_time_allocation_under_memory_limit(run_cli, tmp_path, revoked):
    from test_r0 import limited_cli
    from test_r1_verify import CA_EXT

    root = cert(run_cli, tmp_path, "root", CA_EXT)
    request, response = tmp_path / "request.der", tmp_path / "response.der"
    serials = [arg for serial in range(1, 101) for arg in ("-serial", str(serial))]
    ok(run_cli, "ocsp", "-issuer", root[0], *serials, "-no_nonce", "-reqout", request)
    index = tmp_path / "index.txt"
    if revoked:
        index.write_text("".join(f"R\t490101000000Z\t250101000000Z,keyCompromise\t{serial:02X}\tunknown\t/CN=leaf{serial}\n"
                                 for serial in range(1, 101)))
    else:
        index.write_text("V\t490101000000Z\t\t03\tunknown\t/CN=leaf\n")
    args = ["ocsp", "-reqin", request, "-index", index, "-CA", root[0],
            "-rsigner", root[0], "-rkey", root[1], "-respout", response, "-resp_text"]
    if not revoked:
        args += ["-nmin", "1"]
    control = ok(run_cli, *args)
    expected = "Cert Status: revoked" if revoked else "Cert Status: good"
    assert expected in control.stdout
    assert control.stdout.count("Cert Status:") == 100
    results = [limited_cli(run_cli, kib, *args, mmap=True, recover=True, uncached=True)
               for kib in range(25000, 45001, 16)]
    if not revoked:
        assert any(r.returncode == 0 and expected in r.stdout for r in results)
    assert any("malloc failure" in r.stderr or "memory allocation" in r.stderr for r in results)

# ---- targeted: x509_v3__X509_EXTENSION_create_by_OBJ_and10 ----
# Exercise extension merging and allocation errors through openssl commands.
SAN_OID = bytes.fromhex("0603551d11")
BC_OID = bytes.fromhex("0603551d13")
CUSTOM_OID = bytes.fromhex("06032a0304")
EXTREQ_OID = bytes.fromhex("06092a864886f70d01090e")


def extension_x509_v3__X509_EXTENSION_create_by_OBJ_and10(oid, value, critical=False):
    return seq(oid, tlv(1, b"\xff") if critical else b"", tlv(4, value))


def request_with_extensions(run_cli, directory, extensions):
    """Use a real public key and sign a CSR containing the supplied DER list."""
    key = key_file(directory)
    public = directory / "public.der"
    ok(run_cli, "pkey", "-in", key, "-pubout", "-outform", "DER", "-out", public)
    info = seq(tlv(2, b"\x00"), seq(aset(seq(bytes.fromhex("0603550403"),
               tlv(12, b"extension-test")))), public.read_bytes(),
               tlv(0xa0, seq(EXTREQ_OID, aset(seq(*extensions)))))
    data = directory / "request-info.der"
    data.write_bytes(info)
    signature = directory / "signature.bin"
    ok(run_cli, "pkeyutl", "-sign", "-rawin", "-inkey", key,
       "-in", data, "-out", signature)
    der = seq(info, seq(bytes.fromhex("06032b6570")),
              tlv(3, b"\x00" + signature.read_bytes()))
    request = directory / "request.der"
    request.write_bytes(der)
    return request, key


@pytest.mark.parametrize("replace", [False, True], ids=["append", "replace"])
def test_request_merges_config_and_addext(run_cli, tmp_path, replace):
    conf = tmp_path / "req.cnf"
    conf.write_text("[req]\ndistinguished_name=dn\nreq_extensions=ext\n"
                    "[dn]\n[ext]\nsubjectAltName=DNS:old.test\n")
    output = tmp_path / "merged.der"
    added = "subjectAltName=DNS:new.test" if replace else "basicConstraints=critical,CA:FALSE"
    ok(run_cli, "req", "-new", "-config", conf, "-key", key_file(tmp_path),
       "-subj", "/CN=merge", "-addext", added, "-outform", "DER", "-out", output)
    expected = [extension_x509_v3__X509_EXTENSION_create_by_OBJ_and10(SAN_OID, seq(tlv(0x82, b"new.test" if replace else b"old.test")))]
    if not replace:
        expected.append(extension_x509_v3__X509_EXTENSION_create_by_OBJ_and10(BC_OID, seq(), critical=True))
    assert children(children(output.read_bytes())[0])[-1] == tlv(
        0xa0, seq(EXTREQ_OID, aset(seq(*expected))))
    checked = ok(run_cli, "req", "-config", conf, "-inform", "DER", "-in", output,
                 "-verify", "-noout")
    assert "Certificate request self-signature verify OK" in checked.stdout


@pytest.mark.parametrize("existing", [None, [], [
    extension_x509_v3__X509_EXTENSION_create_by_OBJ_and10(SAN_OID, seq(tlv(0x82, b"old-one.test"))),
    extension_x509_v3__X509_EXTENSION_create_by_OBJ_and10(SAN_OID, seq(tlv(0x82, b"old-two.test"))),
    extension_x509_v3__X509_EXTENSION_create_by_OBJ_and10(CUSTOM_OID, tlv(12, b"retained")),
]], ids=["null-stack", "empty-stack", "duplicate-oids"])
def test_cmp_merges_request_extensions(run_cli, tmp_path, existing):
    conf = tmp_path / "cmp.cnf"
    conf.write_text("[extensions]\nsubjectAltName=DNS:new.test\n"
                    "basicConstraints=critical,CA:FALSE\n")
    outgoing = tmp_path / "cmp.der"
    options = []
    if existing is not None:
        request, key = request_with_extensions(run_cli, tmp_path, existing)
        options = ["-csr", request]
    else:
        key = key_file(tmp_path)
    # The local mock rejects enrollment after the client writes its request.
    # No socket or external server is involved.
    result = run_cli(*map(str, ["cmp", "-config", conf, "-cmd", "ir", "-use_mock_srv",
        "-ref", "client", "-secret", "pass:shared", "-srv_ref", "server",
        "-srv_secret", "pass:shared", "-newkey", key, "-subject", "/CN=merge",
        "-reqexts", "extensions", "-reqout", outgoing, "-certout", tmp_path / "unused.pem",
        "-pkistatus", "2", *options]))
    assert result.exit_code == 1, result.stdout + result.stderr
    assert "received IP" in result.stdout + result.stderr
    parsed = ok(run_cli, "asn1parse", "-inform", "DER", "-in", outgoing)
    assert parsed.stdout.count("X509v3 Subject Alternative Name") == 1
    assert seq(tlv(0x82, b"new.test")).hex().upper() in parsed.stdout
    assert "6F6C642D6F6E652E74657374" not in parsed.stdout
    assert "6F6C642D74776F2E74657374" not in parsed.stdout
    assert ("72657461696E6564" in parsed.stdout) == bool(existing)


def limited_cli_x509_v3__X509_EXTENSION_create_by_OBJ_and10(run_cli, args, limit_kib):
    def limit_memory():
        resource.setrlimit(resource.RLIMIT_AS, (limit_kib * 1024,) * 2)

    try:
        return subprocess.run([str(run_cli.binary), *map(str, args)],
            env=dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="1"),
            preexec_fn=limit_memory, capture_output=True, text=True, timeout=1)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, -1, "", "timeout")


@pytest.mark.parametrize("existing", [False, True], ids=["new-stack", "existing-stack"])
def test_copy_extension_allocation_failure(run_cli, tmp_path, existing):
    extensions = [extension_x509_v3__X509_EXTENSION_create_by_OBJ_and10(BC_OID, seq())] if existing else []
    extensions.append(extension_x509_v3__X509_EXTENSION_create_by_OBJ_and10(CUSTOM_OID, tlv(12, b"x" * (2 * 1024**2))))
    request, key = request_with_extensions(run_cli, tmp_path, extensions)
    output = tmp_path / "limited.der"
    args = ["x509", "-req", "-inform", "DER", "-in", request, "-key", key, "-copy_extensions", "copyall",
            "-outform", "DER", "-out", output]
    seen = set()
    for limit in range(26000, 60001, 128):
        result = limited_cli_x509_v3__X509_EXTENSION_create_by_OBJ_and10(run_cli, args, limit)
        if "X509v3_add_ext:ASN1 lib:" in result.stderr:
            assert result.returncode == 1, result.stderr
            assert "malloc failure" in result.stderr
            assert not output.exists() or output.stat().st_size == 0
            print("dup failure", existing, limit, result.stderr[-1000:])
            return
        seen.update(line.split(":")[-3] for line in result.stderr.splitlines() if "error:" in line)
    pytest.fail("Did not reach extension duplication failure; errors: " + repr(seen))

from test_r2_verify import write_pem as write_pem_x509_vfy__X509_cmp_timeframe_and4
from test_r5_crl_delta import alter_crl


# ---- targeted: x509_vfy__X509_cmp_timeframe_and4 ----
# User-facing X.509 renewal, parameter inheritance and delta CRL checks.
DSA_OID = bytes.fromhex("06072a8648ce380401")
DSA_SHA256 = seq(bytes.fromhex("0609608648016503040302"))


def dsa_public_key(path, *, parameters=False, signature=False):
    fields = children(pem_der(path))
    tbs = children(fields[0])
    params = seq(integer(23), integer(11), integer(2)) if parameters else b""
    tbs[6] = seq(seq(DSA_OID, params), tlv(3, b"\x00" + integer(8)))
    if signature:
        tbs[2] = fields[1] = DSA_SHA256
    fields[0] = seq(*tbs)
    write_pem_x509_vfy__X509_cmp_timeframe_and4(path, seq(*fields))


@pytest.mark.parametrize("kind", ["inherited", "incompatible", "absent"])
def test_verify_rejects_dsa_without_parameters(run_cli, tmp_path, kind):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    if kind == "absent":
        dsa_public_key(root[0], signature=True)
        target = root[0]
    else:
        leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=2)
        dsa_public_key(leaf[0], signature=kind == "inherited")
        if kind == "inherited":
            dsa_public_key(root[0], parameters=True, signature=True)
        target = leaf[0]
    result = run_cli("verify", "-trusted", str(root[0]), "-partial_chain",
                     "-no-CAfile", "-no-CApath", "-no-CAstore", "-auth_level", "0",
                     "-attime", NOW, str(target))
    assert result.exit_code != 0, result.stdout + result.stderr
    assert result.exit_code == 2
    # The provider SPKI decoder rejects DSA keys missing p, q or g before
    # X509_get_pubkey_parameters can attempt legacy parameter inheritance.
    assert "decode error" in result.stderr
    if kind == "absent":
        assert "unable to get certs public key" in result.stderr
    else:
        assert "build_chain:internal error" in result.stderr



@pytest.mark.parametrize("after", ["20490101000000Z", "20510101000000Z"])
def test_renew_decoded_certificate_time_types(run_cli, tmp_path, after):
    path, key = cert(run_cli, tmp_path, "renew", after=after)
    renewed = tmp_path / "renewed.pem"
    ok(run_cli, "x509", "-in", path, "-key", key, "-days", "10", "-out", renewed)
    result = ok(run_cli, "x509", "-in", renewed, "-dates", "-noout", "-dateopt", "iso_8601")
    assert "notBefore=" in result.stdout and "notAfter=" in result.stdout
    assert after.encode() not in pem_der(renewed)
    result = ok(run_cli, "verify", "-trusted", renewed, "-check_ss_sig", renewed)
    assert result.stdout == str(renewed) + ": OK\n"


@pytest.mark.parametrize("digest", [None, "sha256", "shake128"])
def test_delta_crl_signing_digest(run_cli, tmp_path, digest):
    root = ec_certificate(run_cli, tmp_path, "root", "P256", CA_EXT)
    base = make_crl(run_cli, tmp_path, root, name="base", md="sha256")
    newer = make_crl(run_cli, tmp_path, root, name="newer", number="02", revoked=True, md="sha256")
    delta = tmp_path / "delta.pem"
    args = ["crl", "-in", str(base), "-gendelta", str(newer), "-key", str(root[1]), "-out", str(delta)]
    if digest:
        args.append("-" + digest)
    result = run_cli(*args)
    if digest == "shake128":
        assert result.exit_code == 1
        assert "Error creating delta CRL" in result.stderr
        assert "digest" in result.stderr.lower()
    else:
        assert result.exit_code == 0, result.stderr
        text = ok(run_cli, "crl", "-in", delta, "-text", "-noout", "-verify", "-CAfile", root[0])
        assert "verify OK" in text.stderr
        assert "X509v3 Delta CRL Indicator: critical" in text.stdout
        assert "Serial Number: 03" in text.stdout
        assert ("ecdsa-with-SHA256" if digest else "ecdsa-with-SHA1") in text.stdout


def resign_crl(run_cli, directory, path, key):
    fields = children(base64.b64decode("".join(path.read_text().splitlines()[1:-1])))
    tbs, sig = directory / "crl-tbs.der", directory / "crl-signature.der"
    tbs.write_bytes(fields[0])
    ok(run_cli, "dgst", "-sha256", "-sign", key, "-out", sig, tbs)
    fields[2] = tlv(3, b"\x00" + sig.read_bytes())
    path.write_text("-----BEGIN X509 CRL-----\n" + base64.b64encode(seq(*fields)).decode()
                    + "\n-----END X509 CRL-----\n")


@pytest.mark.parametrize("field,error_line", [
    ("extension", 2759), ("revoked", 2779), ("issuer", 2733),
    ("last", 2738), ("next", 2742), ("number", 2748),
])
def test_delta_crl_copy_under_memory_limit(run_cli, tmp_path, field, error_line):
    root = ec_certificate(run_cli, tmp_path, "root", "P256", CA_EXT)
    base = make_crl(run_cli, tmp_path, root, name="base", md="sha256")
    newer = make_crl(run_cli, tmp_path, root, name="newer", number="02", revoked=True, md="sha256")
    large = b"x" * (1024 * 1024)
    opaque = seq(bytes.fromhex("06032a0304"), tlv(4, large))

    def mutate(info, number):
        if field == "extension":
            info[-1] = tlv(0xa0, seq(*children(children(info[-1])[0]), opaque))
        elif field == "revoked":
            entry = children(children(info[5])[0])
            if len(entry) == 3:
                entry[2] = seq(*children(entry[2]), opaque)
            else:
                entry.append(seq(opaque))
            info[5] = seq(seq(*entry))
        elif field == "issuer":
            # A decoded Name permits a long value; stay below X509_NAME_MAX.
            info[2] = seq(tlv(0x31, seq(bytes.fromhex("0603550403"), tlv(12, large[:256*1024]))))
        elif field in ("last", "next"):
            # CRL signature verification does not validate date syntax.
            info[3 if field == "last" else 4] = tlv(23, large)
            info[2] = seq(tlv(0x31, seq(bytes.fromhex("0603550403"), tlv(12, large[:256*1024]))))
        elif field == "number":
            oid = bytes.fromhex("0603551d14")
            exts = children(children(info[-1])[0])
            encoded = tlv(2, b"\x01" + bytes(256*1024) + bytes([number]))
            info[-1] = tlv(0xa0, seq(*(seq(oid, tlv(4, encoded)) if children(e)[0] == oid else e for e in exts)))

    alter_crl(newer, lambda info: mutate(info, 2))
    resign_crl(run_cli, tmp_path, newer, root[1])
    if field in ("issuer", "number"):
        alter_crl(base, lambda info: mutate(info, 1))
        resign_crl(run_cli, tmp_path, base, root[1])
    elif field in ("last", "next"):
        alter_crl(base, lambda info: info.__setitem__(2,
            seq(tlv(0x31, seq(bytes.fromhex("0603550403"), tlv(12, large[:256*1024]))))))
        resign_crl(run_cli, tmp_path, base, root[1])
    args = [str(run_cli.binary), "crl", "-in", str(base), "-gendelta", str(newer),
            "-key", str(root[1]), "-noout"]
    baseline = run_cli(*args[1:])
    assert baseline.exit_code == 0, baseline.stderr
    env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="1")
    last_error = ""
    # A range accommodates the normal and coverage binaries. Each child has
    # its own limit; no memory limits or allocator settings affect pytest.
    for limit_kb in range(32*1024, 80*1024, 128):
        def limit_memory():
            resource.setrlimit(resource.RLIMIT_AS, (limit_kb*1024,) * 2)
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        try:
            result = subprocess.run(args, env=env, preexec_fn=limit_memory,
                                    capture_output=True, text=True, timeout=1)
        except subprocess.TimeoutExpired:
            continue
        last_error = result.stderr
        if f"crypto/x509/x509_vfy.c:{error_line}:" in result.stderr:
            assert result.returncode == 1, result.stderr
            assert "Error creating delta CRL" in result.stderr
            assert "malloc failure" in result.stderr
            return
    pytest.fail(f"Did not reach {field} copy failure: {last_error[-1500:]}")

from test_r4_tls_verify import ocsp_staple


# ---- targeted: x509_vfy__X509_STORE_CTX_init_and10 ----
# Exercise verification contexts through local openssl CLI conversations.
@pytest.mark.parametrize("mode", ["same-digest", "full-length", "bare-key", "pkix"])
def test_dane_record_search(run_cli, tmp_path, mode):
    root, middle, leaf = chain(run_cli, tmp_path,
                              leaf_extra="subjectAltName=DNS:example.test\n")
    if mode == "same-digest":
        # The second record reuses the selector and digest cached for the first.
        # Equal-priority records are inserted ahead of earlier records.
        records = [record(leaf, 3, selector=1), "3 1 1 " + "00" * 32,
                   "3 1 1 " + "ff" * 32]
        expected = "matched the EE certificate at depth 0"
    elif mode == "full-length":
        # Both records decode as certificates, with distinct DER lengths.
        records = [record(root, 3, matching=0), record(middle, 3, matching=0)]
        expected = "no matching DANE TLSA records"
    elif mode == "bare-key":
        records = [record(middle, 2, selector=1, matching=0),
                   record(middle, 2, selector=1, wrong=True)]
        expected = "signed the peer certificate at depth 0"
    else:
        records = [record(leaf, 1), record(middle, 2, wrong=True)]
        expected = "matched the EE certificate at depth 0"
    options = ["-propquery", "provider=default"]
    if mode == "pkix":
        options += ["-CAfile", root[0]]
    for rr in records:
        options += ["-dane_tlsa_rrdata", rr]
    with tls_server(run_cli, tmp_path, leaf, middle,
                    include_chain=mode != "bare-key") as address:
        result = tls_client(run_cli, address, "-dane_tlsa_domain", "example.test", *options)
    assert result.exit_code == (1 if mode == "full-length" else 0), result.stdout + result.stderr
    assert expected in result.stdout + result.stderr
    if mode != "full-length":
        assert "Verify return code: 0 (ok)" in result.stdout


def test_dane_bare_anchor_prunes_incomplete_pkix_chain(run_cli, tmp_path):
    root, middle, leaf = chain(run_cli, tmp_path,
                              leaf_extra="subjectAltName=DNS:example.test\n")
    # The store can supply an issuer but cannot reach a trusted root. The
    # bare key authenticates the leaf and discards that extra issuer.
    with tls_server(run_cli, tmp_path, leaf, middle, include_chain=False) as address:
        result = tls_client(run_cli, address, "-CAfile", middle[0],
                            "-dane_tlsa_domain", "example.test",
                            "-dane_tlsa_rrdata", record(leaf, 1, wrong=True),
                            "-dane_tlsa_rrdata", record(middle, 2, selector=1, matching=0))
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "signed the peer certificate at depth 0" in result.stdout
    assert "Verify return code: 0 (ok)" in result.stdout


def test_ocsp_context_purpose_and_explicit_trust(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=3)
    response = ocsp_staple(run_cli, tmp_path, root, "good")
    with tls_server(run_cli, tmp_path, leaf, root, "-status_file", response) as address:
        result = tls_client(run_cli, address, "-CAfile", root[0], "-ocsp_check_leaf",
                            protocol="-tls1_3")
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "Verify return code: 0 (ok)" in result.stdout


def test_raw_public_key_context_initialization(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2)
    with tls_server(run_cli, tmp_path, leaf, root, "-enable_server_rpk") as address:
        result = tls_client(run_cli, address, "-enable_server_rpk",
                            "-dane_tlsa_domain", "example.test",
                            "-dane_tlsa_rrdata", record(leaf, 3, selector=1),
                            protocol="-tls1_3")
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "matched the peer raw public key" in result.stdout
    assert "Verify return code: 0 (ok)" in result.stdout


@pytest.mark.parametrize("option,value,message", [
    ("-purpose", "9999", "Invalid purpose 9999"),
    ("-verify_name", "missing-preset", "Invalid verify name missing-preset"),
])
def test_invalid_context_settings_rejected_by_cli(run_cli, option, value, message):
    result = run_cli("verify", option, value, stdin="")
    assert result.exit_code == 1, result.stdout + result.stderr
    assert message in result.stderr


def test_invalid_dane_selector_rejected_before_verification(run_cli):
    result = run_cli("s_client", "-dane_tlsa_domain", "example.test",
                     "-dane_tlsa_rrdata", "3 2 1 " + "00" * 32,
                     "-connect", "127.0.0.1:1", stdin="")
    assert result.exit_code == 1, result.stdout + result.stderr
    assert "dane tlsa bad selector" in result.stderr.lower()

from pathlib import Path
import time
from test_r2_verify import write_pem as write_pem_t_x509__X509_ocspid_print_and7
from test_r3_cmp import cmp_enroll
from test_r3_printing import test_certificate_ocsp_hashes as check_ocsp_hashes, test_certificate_unique_ids_and_unknown_version as check_unique_ids, test_trusted_certificate_auxiliary_data as check_auxiliary_data


# ---- targeted: t_x509__X509_ocspid_print_and7 ----
# X.509 printing and CMP verification diagnostics through openssl's CLI.
def test_ocsp_hashes(run_cli, tmp_path):
    check_ocsp_hashes(run_cli, tmp_path)


def test_unique_ids_and_unknown_version(run_cli, tmp_path):
    check_unique_ids(run_cli, tmp_path)


def test_auxiliary_data(run_cli, tmp_path):
    check_auxiliary_data(run_cli, tmp_path)


def test_ocsp_hash_without_sha1_provider(run_cli, tmp_path):
    path, _ = cert(run_cli, tmp_path, "no-sha1")
    result = run_cli("x509", "-in", str(path), "-noout", "-ocspid",
                     "-provider", "base")
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "        Subject OCSP hash: "
    assert "Public key OCSP hash:" not in result.stdout


def test_negative_certificate_version(run_cli, tmp_path):
    path, _ = cert(run_cli, tmp_path, "negative-version")
    fields = children(pem_der(path))
    info = children(fields[0])
    info[0] = exp(0, integer(-1))
    fields[0] = seq(*info)
    write_pem_t_x509__X509_ocspid_print_and7(path, seq(*fields))
    result = ok(run_cli, "x509", "-in", path, "-noout", "-text")
    assert "Version: Unknown (-1)" in result.stdout


@pytest.mark.parametrize("option,value,message", [
    ("-verify_hostname", "wrong.test", "Expected hostname(s) = wrong.test"),
    ("-verify_email", "wrong@example.test", "Expected email address = wrong@example.test"),
    ("-verify_ip", "192.0.2.2", "Expected IP address = 192.0.2.2"),
])
def test_cmp_identity_diagnostics(run_cli, tmp_path, option, value, message):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT
                + "subjectAltName=DNS:example.test,email:user@example.test,IP:192.0.2.1\n",
                issuer=root, seed=2, serial=2)
    result = cmp_enroll(run_cli, root, leaf, tmp_path / "enrolled.pem", option, value)
    assert result.exit_code == 1
    assert message in result.stdout + result.stderr
    assert "Certificate verification at depth =" in result.stdout + result.stderr


def test_cmp_untrusted_diagnostics(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    unrelated = cert(run_cli, tmp_path, "unrelated", CA_EXT, seed=3)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=2)
    result = cmp_enroll(run_cli, unrelated, leaf, tmp_path / "enrolled.pem")
    assert result.exit_code == 1
    text = result.stdout + result.stderr
    assert "unable to get local issuer certificate" in text
    assert "Non-trusted certs:" in text
    assert "Certs in trust store:" in text


def test_cmp_trusted_intermediate_missing_issuer(run_cli, tmp_path):
    root, middle, leaf = chain(run_cli, tmp_path)
    result = cmp_enroll(run_cli, middle, leaf, tmp_path / "enrolled.pem")
    assert result.exit_code == 1
    text = result.stdout + result.stderr
    assert "error = 2 (unable to get issuer certificate)" in text
    assert "Non-trusted certs:" in text
    assert "Certs in trust store:" in text


def test_signature_algorithm_without_signature_mapping(run_cli, tmp_path):
    path, _ = cert(run_cli, tmp_path, "signature-oid")
    fields = children(pem_der(path))
    info = children(fields[0])
    # SHA256 is a known OID, but is not a signature algorithm.
    algorithm = seq(bytes.fromhex("0609608648016503040201"), tlv(5))
    info[2] = algorithm
    fields[0] = seq(*info)
    fields[1] = algorithm
    write_pem_t_x509__X509_ocspid_print_and7(path, seq(*fields))
    result = ok(run_cli, "x509", "-in", path, "-text", "-noout")
    assert result.stdout.count("Signature Algorithm: sha256") == 2
    assert "Signature Value:" in result.stdout


@pytest.mark.parametrize("completed", [
    "",
    "        Subject OCSP hash: ",
    "        Subject OCSP hash: " + "0" * 40,
    "        Subject OCSP hash: " + "0" * 40 + "\n        Public key OCSP hash: ",
], ids=["subject-label", "subject-digest", "key-label", "key-digest"])
def test_ocsp_disk_full(run_cli, tmp_path, completed):
    path, _ = cert(run_cli, tmp_path, "disk-full")
    # The alias fills the stdio buffer up to each OCSP output operation.
    # /dev/full is a real failing output device; no BIOs are substituted.
    alias = "a" * (4096 - len("serial=01\n") - len(completed) - 1)
    normal = ok(run_cli, "x509", "-in", path, "-setalias", alias,
                "-alias", "-serial", "-ocspid", "-noout")
    assert normal.stdout.startswith(alias + "\nserial=01\n        Subject OCSP hash: ")
    assert "\n        Public key OCSP hash: " in normal.stdout
    result = run_cli("x509", "-in", str(path), "-setalias", alias,
                     "-alias", "-serial", "-ocspid", "-trustout", "-out", "/dev/full")
    assert result.exit_code == 1, result.stderr
    assert "Unable to write certificate" in result.stderr
    assert result.stdout == ""


@pytest.mark.parametrize("stage", ["version", "issuer-id", "subject-label", "subject-id"])
def test_text_printer_disk_full(run_cli, tmp_path, stage):
    path, _ = cert(run_cli, tmp_path, "text-disk-full")
    fields = children(pem_der(path))
    info = children(fields[0])
    info[0] = exp(0, integer(-1))
    index = len(info) - 1 if info[-1][0] == 0xa3 else len(info)
    info[index:index] = [tlv(0x81, b"\x00\x12\x34"), tlv(0x82, b"\x04\xf0")]
    fields[0] = seq(*info)
    write_pem_t_x509__X509_ocspid_print_and7(path, seq(*fields))
    issuer = "        Issuer Unique ID: " + " " * 12 + "12:34\n"
    prefixes = {
        "version": "",
        "issuer-id": "        Issuer Unique ID: ",
        "subject-label": issuer,
        "subject-id": issuer + "        Subject Unique ID: ",
    }
    flags = "no_header,no_serial,no_signame,no_issuer,no_validity,no_subject,no_pubkey,no_extensions,no_sigdump,no_aux"
    if stage != "version":
        flags += ",no_version"
    alias = "a" * (4096 - len("serial=01\n") - len(prefixes[stage]) - 1)
    normal = ok(run_cli, "x509", "-in", path, "-setalias", alias, "-alias",
                "-serial", "-text", "-certopt", flags, "-noout")
    if stage == "version":
        assert "Version: Unknown (-1)" in normal.stdout
    else:
        assert issuer in normal.stdout
    assert "Subject Unique ID:             f0" in normal.stdout
    result = run_cli("x509", "-in", str(path), "-setalias", alias, "-alias",
                     "-serial", "-text", "-certopt", flags,
                     "-trustout", "-out", "/dev/full")
    assert result.exit_code == 1, result.stderr
    assert "Unable to write certificate" in result.stderr
    assert result.stdout == ""


def test_oversized_signature_oid_output_failure(run_cli, tmp_path):
    path, _ = cert(run_cli, tmp_path, "oid-disk-full")
    fields = children(pem_der(path))
    info = children(fields[0])
    # The DER OID is valid, but exceeds OBJ_obj2txt's 586-byte limit.
    algorithm = seq(tlv(6, b"\x2a" + b"\x01" * 586))
    flags = "no_header,no_version,no_serial"
    info[2] = algorithm
    fields[1] = algorithm
    fields[0] = seq(*info)
    write_pem_t_x509__X509_ocspid_print_and7(path, seq(*fields))
    normal = ok(run_cli, "x509", "-in", path, "-text", "-certopt", flags, "-noout")
    assert "<INVALID>" in normal.stdout
    prefix = normal.stdout.split("<INVALID>", 1)[0]
    alias = "a" * (4096 - len("serial=01\n") - len(prefix) - 1)
    result = run_cli("x509", "-in", str(path), "-setalias", alias, "-alias",
                     "-serial", "-text", "-certopt", flags,
                     "-trustout", "-out", "/dev/full")
    assert result.exit_code == 1, result.stderr
    assert "Unable to write certificate" in result.stderr
    assert result.stdout == ""


def limited_output_t_x509__X509_ocspid_print_and7(run_cli, directory, path, slack, *printing, command=None, timeout=10):
    """Apply a shell-style address-space limit after the certificate is loaded.

    Opening the output FIFO waits for its reader. This keeps startup and input
    decoding out of the resource limit, without changing OpenSSL itself.
    """
    fifo = directory / "output.fifo"
    if not fifo.exists():
        os.mkfifo(fifo)
    env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="1")
    arguments = command or ["x509", "-in", str(path), "-noout", *printing, "-out"]
    process = subprocess.Popen(
        [str(run_cli.binary), *arguments, str(fifo)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
    )
    reader = None
    try:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            assert process.poll() is None, process.communicate()
            if Path(f"/proc/{process.pid}/wchan").read_text().strip() == "wait_for_partner":
                break
            time.sleep(0.01)
        else:
            pytest.fail("openssl did not reach the output FIFO")
        pages = int(Path(f"/proc/{process.pid}/statm").read_text().split()[0])
        virtual_size = pages * os.sysconf("SC_PAGE_SIZE")
        _, hard = resource.prlimit(process.pid, resource.RLIMIT_AS)
        resource.prlimit(process.pid, resource.RLIMIT_AS, (virtual_size + slack, hard))
        reader = os.open(fifo, os.O_RDONLY | os.O_NONBLOCK)
        stdout, stderr = process.communicate(timeout=timeout)
        output = os.read(reader, 8192).decode("latin1")
        return process.returncode, output, stdout.decode(), stderr.decode()
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
        if reader is not None:
            os.close(reader)


def test_ocsp_subject_allocation_failure(run_cli, tmp_path):
    path, _ = cert(run_cli, tmp_path, "large-subject")
    fields = children(pem_der(path))
    info = children(fields[0])
    info[5] = seq(aset(seq(CN, tlv(12, b"a" * (512 * 1024)))))
    fields[0] = seq(*info)
    write_pem_t_x509__X509_ocspid_print_and7(path, seq(*fields))
    normal = ok(run_cli, "x509", "-in", path, "-noout", "-ocspid")
    assert "Public key OCSP hash: " in normal.stdout
    code, output, stdout, stderr = limited_output_t_x509__X509_ocspid_print_and7(
        run_cli, tmp_path, path, 128 * 1024, "-ocspid")
    assert code == 0, stderr
    assert stdout == ""
    assert output == "        Subject OCSP hash: "


def test_cmp_replayed_untrusted_response(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    unrelated = cert(run_cli, tmp_path, "unrelated", CA_EXT, seed=3)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=2)
    response = tmp_path / "response.der"
    original = cmp_enroll(run_cli, unrelated, leaf, tmp_path / "unused.pem", "-rspout", str(response))
    assert original.exit_code == 1
    assert response.exists()
    result = cmp_enroll(run_cli, unrelated, leaf, tmp_path / "unused.pem", "-rspin", str(response))
    assert result.exit_code == 1
    assert "unable to get local issuer certificate" in result.stdout + result.stderr


def test_cmp_root_update_without_untrusted_certificates(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    unrelated = cert(run_cli, tmp_path, "unrelated", CA_EXT, seed=3)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=2)
    result = run_cli("cmp", "-config", "", "-cmd", "genm", "-infotype", "rootCaCert",
                     "-use_mock_srv", "-ref", "client", "-secret", "pass:shared",
                     "-srv_ref", "server", "-srv_secret", "pass:shared",
                     "-trusted", str(unrelated[0]), "-rsp_newwithnew", str(leaf[0]),
                     "-newwithnew", str(tmp_path / "updated.pem"))
    assert result.exit_code == 1
    text = result.stdout + result.stderr
    assert "unable to get local issuer certificate" in text
    assert "Non-trusted certs:\n    (no certificates)" in text
    assert "Certs in trust store:" in text


@pytest.mark.parametrize("large_field", ["subject", "issuer", "serial"])
def test_cmp_diagnostic_memory_limits(run_cli, tmp_path, large_field):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    unrelated = cert(run_cli, tmp_path, "unrelated", CA_EXT, seed=3)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=2)
    fields = children(pem_der(unrelated[0]))
    info = children(fields[0])
    if large_field in ("subject", "issuer"):
        info[5 if large_field == "subject" else 3] = seq(aset(seq(CN, tlv(12, b"a" * (128 * 1024)))))
    elif large_field == "serial":
        info[1] = tlv(2, b"\x01" * (128 * 1024))
    fields[0] = seq(*info)
    write_pem_t_x509__X509_ocspid_print_and7(unrelated[0], seq(*fields))
    command = ["cmp", "-config", "", "-cmd", "ir", "-use_mock_srv",
               "-ref", "client", "-secret", "pass:shared", "-srv_ref", "server",
               "-srv_secret", "pass:shared", "-newkey", str(leaf[1]), "-subject", "/CN=leaf",
               "-rsp_cert", str(leaf[0]), "-out_trusted", str(unrelated[0]),
               "-certout", str(tmp_path / "unused.pem"), "-rspout"]
    # These limits reach printing failures while leaving enough room for
    # allocation-error reporting and orderly process shutdown.
    for pages in (28, 32, 60, 64, 68, 72):
        code, output, stdout, stderr = limited_output_t_x509__X509_ocspid_print_and7(
            run_cli, tmp_path, None, pages * 4096, command=command)
        text = stdout + stderr
        assert code == 1, (pages, text)
        assert "malloc failure" in text, (pages, text)
        assert output.startswith("0"), "CMP response must be written before verification"
    assert not (tmp_path / "unused.pem").exists()

# ---- targeted: x509_d2__X509_STORE_load_locations_ex_and4 ----
# Exercise X509_STORE trust-source loaders through openssl TLS commands.
@pytest.mark.parametrize("option", ["-CAfile", "-CApath", "-CAstore",
                                     "-verifyCAfile", "-verifyCApath",
                                     "-verifyCAstore"])
def test_tls_trust_source_verifies_peer(run_cli, tmp_path, option):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2)
    source = root[0]
    if option.endswith("path"):
        source = tmp_path / "trust"
        source.mkdir()
        name = ok(run_cli, "x509", "-in", root[0], "-subject_hash", "-noout").stdout.strip()
        (source / (name + ".0")).write_bytes(root[0].read_bytes())
    elif option.endswith("store"):
        source = root[0].as_uri()
    with tls_server(run_cli, tmp_path, leaf, root, include_chain=False) as address:
        result = tls_client(run_cli, address, option, source)
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "Verify return code: 0 (ok)" in result.stdout
    assert "HTTP/1.0 200 ok" in result.stdout


@pytest.mark.parametrize("option", ["-CAfile", "-verifyCAfile"])
@pytest.mark.parametrize("kind", ["missing", "empty", "malformed"])
def test_tls_rejects_bad_ca_file(run_cli, tmp_path, option, kind):
    path = tmp_path / "bad.pem"
    if kind == "empty":
        path.write_text("")
    elif kind == "malformed":
        path.write_text("-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n")
    result = run_cli("s_client", "-connect", "127.0.0.1:0", "-no-CAfile",
                     "-no-CApath", "-no-CAstore", option, str(path))
    assert result.exit_code == 1, result.stderr
    assert ("Error loading trusted peer verification cert file" if option.startswith("-verify")
            else "Error setting default locations for trusted certificates") in result.stderr
    assert ("No such file or directory" if kind == "missing" else "no certificate or crl found"
            if kind == "empty" else "PEM lib") in result.stderr
    assert "CONNECTED" not in result.stdout


def fifo_limited(run_cli, directory, arguments, slack, data, env=None):
    """Apply an address-space limit while openssl opens an input FIFO."""
    fifo = directory / "password.fifo"
    if not fifo.exists():
        os.mkfifo(fifo)
    process = subprocess.Popen(
        [str(run_cli.binary), *(str(arg).replace("{fifo}", str(fifo)) for arg in arguments)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env=dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="1",
                 SSL_CERT_FILE=str(directory / "absent.pem"),
                 SSL_CERT_DIR=str(directory), **(env or {})),
    )
    writer = None
    try:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            assert process.poll() is None, process.communicate()
            if Path(f"/proc/{process.pid}/wchan").read_text().strip() == "wait_for_partner":
                break
            time.sleep(0.01)
        else:
            pytest.fail("openssl did not open the input FIFO")
        pages = int(Path(f"/proc/{process.pid}/statm").read_text().split()[0])
        _, hard = resource.prlimit(process.pid, resource.RLIMIT_AS)
        resource.prlimit(process.pid, resource.RLIMIT_AS,
                         (pages * os.sysconf("SC_PAGE_SIZE") + slack, hard))
        writer = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
        assert os.write(writer, data) == len(data)
        os.close(writer)
        writer = None
        stdout, stderr = process.communicate(timeout=2)
        return process.returncode, stdout.decode(), stderr.decode()
    except subprocess.TimeoutExpired:
        return -1, "", "timeout"
    finally:
        if writer is not None:
            os.close(writer)
        if process.poll() is None:
            process.kill()
            process.communicate()


@pytest.mark.parametrize("pages", [1, 2, 16, 18])
def test_default_trust_lookup_allocation_failure(run_cli, tmp_path, pages):
    # x509 reads -passin after creating its store, immediately before loading
    # default trust paths. Small limits fail the file, hash-dir or URI lookup.
    path, _ = cert(run_cli, tmp_path, "limited")
    code, stdout, stderr = fifo_limited(
        run_cli, tmp_path, ["x509", "-in", path, "-noout", "-subject",
                            "-passin", "file:{fifo}"], pages * 4096, b"password\n")
    assert code == 1, (stdout, stderr)
    assert stdout == ""
    assert stderr == "" or "malloc failure" in stderr
    assert "Error getting password" not in stderr


@pytest.mark.parametrize("kind,pages", [("File", 0), ("File", 1),
                                        ("Store", 0), ("Store", 1),
                                        ("Path", 11), ("Path", 12), ("Path", 13)])
def test_tls_chain_lookup_allocation_failure(run_cli, tmp_path, kind, pages):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    config = tmp_path / "openssl.cnf"
    source = {"File": str(root[0]), "Path": str(tmp_path), "Store": root[0].as_uri()}[kind]
    # For the single-allocation methods, create the chain store before the
    # FIFO pause so its own allocations cannot consume the memory allowance.
    initial = "" if kind == "Path" else "ChainCAPath = " + str(tmp_path) + "\n"
    config.write_text("openssl_conf = init\n[init]\nssl_conf = profiles\n"
                      "[profiles]\nlimited_trust = trust\n[trust]\n" + initial
                      + "VerifyCAFile = " + str(tmp_path / "password.fifo")
                      + "\nChainCA" + kind + " = " + source + "\n")
    # SSL configuration processes subsequent directives even when the empty
    # verification file fails. The following chain lookup then fails to allocate.
    code, stdout, stderr = fifo_limited(
        run_cli, tmp_path, ["s_client", "-connect", "127.0.0.1:0", "-no-CAfile",
                            "-no-CApath", "-no-CAstore", "-ssl_config", "limited_trust"],
        pages * 4096, b"", env={"OPENSSL_CONF": str(config),
                                "GLIBC_TUNABLES": "glibc.malloc.tcache_count=0"})
    assert code == 1, (stdout, stderr)
    assert stdout == ""
    assert 'Error using configuration "limited_trust"' in stderr
    assert "malloc failure" in stderr
    assert "X509 lib" in stderr or "CRYPTO lib::322:" in stderr


@pytest.mark.parametrize("directive", ["VerifyCAPath", "ChainCAPath"])
def test_tls_rejects_empty_ca_directory_name(run_cli, tmp_path, directive):
    # SSL configuration accepts an empty string; the command-line directory
    # option's earlier stat check would prevent reaching the store loader.
    config = tmp_path / "openssl.cnf"
    config.write_text("openssl_conf = init\n[init]\nssl_conf = profiles\n"
                      "[profiles]\nbad_trust = trust\n[trust]\n"
                      + directive + " = \"\"\n")
    result = run_cli("s_client", "-connect", "127.0.0.1:0", "-no-CAfile",
                     "-no-CApath", "-no-CAstore", "-ssl_config", "bad_trust",
                     env={"OPENSSL_CONF": str(config)})
    assert result.exit_code == 1, result.stderr
    assert "invalid directory" in result.stderr
    assert "CONNECTED" not in result.stdout


@pytest.mark.parametrize("option", ["-CAstore", "-verifyCAstore"])
@pytest.mark.parametrize("kind", ["missing", "unsupported-scheme", "empty"])
def test_tls_rejects_unopenable_ca_store(run_cli, tmp_path, option, kind):
    uri = {"missing": (tmp_path / "missing.pem").as_uri(),
           "unsupported-scheme": "no-such-store-scheme:trust",
           "empty": ""}[kind]
    result = run_cli("s_client", "-connect", "127.0.0.1:0", "-no-CAfile",
                     "-no-CApath", "-no-CAstore", option, uri)
    assert result.exit_code == 1, result.stderr
    assert ("Error adding trusted peer verification cert store file" if option.startswith("-verify")
            else "Error setting default locations for trusted certificates") in result.stderr
    assert "CONNECTED" not in result.stdout

# ---- targeted: pcy_node__ossl_policy_level_add_node_and2 ----
# Exercise policy-node lookup and matching through openssl verify.
@pytest.mark.parametrize("requested", ["1.2.3.4", "1.2.3.5"])
@pytest.mark.parametrize("shared_child", [False, True])
def test_mapped_parents_keep_distinct_expected_policy_sets(
    run_cli, tmp_path, requested, shared_child
):
    # Both parents have a concrete child and an absent expected policy.
    # anyPolicy supplies the absent children. Looking them up must skip
    # children belonging to the other parent, even when their OIDs coincide.
    second_child = "1.2.3.6" if shared_child else "1.2.3.8"
    root, middle, leaf = chain(
        run_cli,
        tmp_path,
        middle_extra=(
            "certificatePolicies=1.2.3.4,1.2.3.5\n"
            "policyMappings=1.2.3.4:1.2.3.6,1.2.3.4:1.2.3.7,"
            f"1.2.3.5:{second_child},1.2.3.5:1.2.3.9\n"
        ),
        leaf_extra=(
            "certificatePolicies=1.2.3.6,"
            + ("" if shared_child else "1.2.3.8,")
            + "2.5.29.32.0\n"
        ),
    )
    result = verify(
        run_cli, root, middle, leaf,
        "-explicit_policy", "-policy_print", "-policy", requested,
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout == str(leaf[0]) + ": OK\n"
    authority, user = result.stderr.split("User Policies:\n", 1)
    assert "Authority Policies:\n" in authority
    assert "Policy: 1.2.3.4\n" in authority
    assert "Policy: 1.2.3.5\n" in authority
    assert "Policy: " + requested + "\n" in user
    assert user.count("Policy:") == 1


@pytest.mark.parametrize("leaf_policy,expected_code", [
    ("1.2.3.6", 0),
    ("1.2.3.7", 0),
    ("1.2.3.8", 2),
])
def test_mapping_search_checks_every_expected_oid(
    run_cli, tmp_path, leaf_policy, expected_code
):
    root, middle, leaf = chain(
        run_cli, tmp_path,
        middle_extra=(
            "certificatePolicies=1.2.3.4\n"
            "policyMappings=1.2.3.4:1.2.3.6,1.2.3.4:1.2.3.7\n"
        ),
        leaf_extra="certificatePolicies=" + leaf_policy + "\n",
    )
    result = verify(
        run_cli, root, middle, leaf,
        "-explicit_policy", "-policy_print", "-policy", "1.2.3.4",
    )
    assert result.exit_code == expected_code, result.stderr
    if expected_code:
        assert result.stdout == ""
        assert "error 43 at 0 depth lookup: no explicit policy\n" in result.stderr
        assert "Authority Policies: <empty>\nUser Policies: <empty>\n" in result.stderr
    else:
        assert result.stdout == str(leaf[0]) + ": OK\n"
        assert "User Policies:\n  Policy: 1.2.3.4\n" in result.stderr


def test_any_policy_synthesizes_requested_user_nodes(run_cli, tmp_path):
    any_policy = "certificatePolicies=2.5.29.32.0\n"
    root, middle, leaf = chain(
        run_cli, tmp_path, middle_extra=any_policy, leaf_extra=any_policy,
    )
    result = verify(
        run_cli, root, middle, leaf, "-explicit_policy", "-policy_print",
        "-policy", "1.2.3.4", "-policy", "1.2.3.5",
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout == str(leaf[0]) + ": OK\n"
    authority, user = result.stderr.split("User Policies:\n", 1)
    assert "Authority Policies:\n  Policy: X509v3 Any Policy\n" in authority
    assert "Policy: 1.2.3.4\n" in user
    assert "Policy: 1.2.3.5\n" in user
    assert user.count("Policy:") == 2


@pytest.mark.parametrize("duplicate_at", ["middle", "leaf"])
def test_duplicate_any_policy_rejected_before_tree_construction(
    run_cli, tmp_path, duplicate_at
):
    extensions = {
        "middle_extra": "certificatePolicies=2.5.29.32.0\n",
        "leaf_extra": "certificatePolicies=2.5.29.32.0\n",
    }
    extensions[duplicate_at + "_extra"] = (
        "certificatePolicies=2.5.29.32.0,2.5.29.32.0\n"
    )
    root, middle, leaf = chain(run_cli, tmp_path, **extensions)
    result = verify(
        run_cli, root, middle, leaf,
        "-explicit_policy", "-policy", "1.2.3.4",
    )
    assert result.exit_code == 2, result.stderr
    assert result.stdout == ""
    depth = "1" if duplicate_at == "middle" else "0"
    assert (
        "error 42 at " + depth
        + " depth lookup: invalid or inconsistent certificate policy extension\n"
    ) in result.stderr

import select
from test_r1_der_extensions import integer as integer_v3_sxnet__SXNET_add_id_INTEGER_and4
from test_r2_extension_config import request
from test_r2_verify import write_pem as write_pem_v3_sxnet__SXNET_add_id_INTEGER_and4


# ---- targeted: v3_sxnet__SXNET_add_id_INTEGER_and4 ----
# SXNET construction and rendering through the openssl command line.
@pytest.mark.parametrize("value,entries", [
    ("0:alice", [("0", "alice")]),
    ("-1:negative,0x100:hex", [("-1", "negative"), ("256", "hex")]),
    ("1:" + "x" * 64 + ",2:bob", [("1", "x" * 64), ("2", "bob")]),
])
def test_sxnet_request_round_trip(run_cli, tmp_path, value, entries):
    result, path = request(run_cli, tmp_path, "SXNetID=" + value + "\n")
    assert result.exit_code == 0, result.stderr
    rendered = ok(run_cli, "req", "-in", path, "-noout", "-text").stdout
    assert "Strong Extranet ID:" in rendered
    assert "Version: 1 (0x0)" in rendered
    assert rendered.count("Zone: ") == len(entries)
    for zone, user in entries:
        assert "Zone: " + zone + ", User: " + user + "\n" in rendered
    verified = ok(run_cli, "req", "-in", path, "-noout", "-verify")
    assert verified.stdout == "Certificate request self-signature verify OK\n"


@pytest.mark.parametrize("value,message", [
    ("1", "invalid null argument"),
    ("1:alice,1:bob", "duplicate zone id"),
    ("1:alice,0x1:bob", "duplicate zone id"),
    ("1:" + "x" * 65, "user too long"),
    ("bogus:alice", "error converting zone"),
])
def test_sxnet_request_rejects_invalid_entry(run_cli, tmp_path, value, message):
    result, path = request(run_cli, tmp_path, "SXNetID=" + value + "\n")
    assert result.exit_code == 1, result.stderr
    assert message in result.stderr.lower()
    assert not path.exists() or path.stat().st_size == 0


def limited_render(run_cli, directory, path, slack, arguments=None):
    """Limit a CLI process once it has loaded its certificate and opens output."""
    fifo = directory / "output.fifo"
    os.mkfifo(fifo)
    arguments = arguments or ["x509", "-in", str(path), "-noout", "-text",
                             "-certopt", "no_header,no_version,no_serial,no_signame,no_issuer,"
                             "no_validity,no_subject,no_pubkey,no_sigdump,no_aux"]
    process = subprocess.Popen(
        [str(run_cli.binary), *map(str, arguments), "-out", str(fifo)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env=dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="1"),
    )
    reader = None
    try:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            assert process.poll() is None, process.communicate()
            if Path(f"/proc/{process.pid}/wchan").read_text().strip() == "wait_for_partner":
                break
            time.sleep(0.01)
        else:
            pytest.fail("openssl did not open its output FIFO")
        pages = int(Path(f"/proc/{process.pid}/statm").read_text().split()[0])
        _, hard = resource.prlimit(process.pid, resource.RLIMIT_AS)
        resource.prlimit(process.pid, resource.RLIMIT_AS,
                         (pages * os.sysconf("SC_PAGE_SIZE") + slack, hard))
        reader = os.open(fifo, os.O_RDONLY | os.O_NONBLOCK)
        output = bytearray()
        captured_stdout = bytearray()
        captured_stderr = bytearray()
        streams = {reader: output, process.stdout.fileno(): captured_stdout,
                   process.stderr.fileno(): captured_stderr}
        restore_at = time.monotonic() + 0.15
        while time.monotonic() < deadline:
            if restore_at is not None and time.monotonic() >= restore_at:
                if process.poll() is None:
                    try:
                        resource.prlimit(process.pid, resource.RLIMIT_AS, (hard, hard))
                    except ProcessLookupError:
                        pass
                restore_at = None
            ready = select.select(list(streams), [], [], 0.05)[0]
            for fd in ready:
                block = os.read(fd, 65536)
                if block:
                    streams[fd].extend(block)
                elif process.poll() is not None:
                    streams.pop(fd)
            if process.poll() is not None and not streams:
                break
        stdout, stderr = process.communicate(timeout=2)
        return (process.returncode, output.decode(),
                (captured_stdout + stdout).decode(), (captured_stderr + stderr).decode())
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
        if reader is not None:
            os.close(reader)


def test_sxnet_large_zone_limited_render(run_cli, tmp_path):
    path, _ = cert(run_cli, tmp_path, "sxnet", "SXNetID=1:alice")
    outer = children(pem_der(path))
    info = children(outer[0])
    zone = b"\x01" * (128 * 1024)
    sxnet = seq(integer_v3_sxnet__SXNET_add_id_INTEGER_and4(0), seq(seq(tlv(2, zone), tlv(4, b"alice"))))
    info[-1] = exp(3, seq(seq(tlv(6, bytes.fromhex("2b65010401")), tlv(4, sxnet))))
    outer[0] = seq(*info)
    write_pem_v3_sxnet__SXNET_add_id_INTEGER_and4(path, seq(*outer))
    control = ok(run_cli, "x509", "-in", path, "-noout", "-text")
    assert "Zone: 0x" + "01" * len(zone) + ", User: alice" in control.stdout
    code, output, stdout, stderr = limited_render(run_cli, tmp_path, path, 384 * 1024)
    assert code == 0, stderr
    assert "Strong Extranet ID: \n                Version: 1 (0x0)" in output
    assert "Zone:" not in output
    assert "malloc failure" in stderr
    assert "X509V3 lib" in stderr
    assert stdout == ""


@pytest.mark.parametrize("pages", range(1230, 1321))
def test_sxnet_limited_creation(run_cli, tmp_path, pages):
    path, key = cert(run_cli, tmp_path, "input")
    config = tmp_path / "extensions.cnf"
    config.write_text("[ext]\nSXNetID=@ids\n[ids]\n" +
                      "".join(f"{i}=" + "x" * 64 + "\n" for i in range(32)))
    code, output, stdout, stderr = limited_render(
        run_cli, tmp_path, path, pages * 4096,
        ["x509", "-in", path, "-key", key, "-setalias", "a" * 65536,
         "-extfile", config, "-extensions", "ext"])
    print("creation", pages, code, repr(stderr[-800:]))
    assert code == 1, stderr
    assert "malloc failure" in stderr

# ---- targeted: x509_req__X509_REQ_add_extensions_nid_and10 ----
# Exercise request attributes and certificate conversion through the CLI.
@pytest.mark.parametrize("attribute,value,error", [
    ("challengePassword", "secret", None),
    ("countryName", "USA", "string too long"),
    ("notARegisteredAttribute", "secret", "invalid field name"),
])
def test_automatic_request_attributes(run_cli, tmp_path, attribute, value, error):
    key = key_file(tmp_path)
    config = tmp_path / "request.cnf"
    config.write_text(
        "[req]\nprompt=no\ndistinguished_name=dn\nattributes=attrs\n"
        "[dn]\nCN=Attribute request\n[attrs]\n" + attribute + "=" + value + "\n"
    )
    request = tmp_path / "request.pem"
    result = run_cli("req", "-new", "-key", str(key), "-config", str(config),
                     "-out", str(request))
    if error is not None:
        assert result.exit_code == 1
        assert error in result.stderr
        assert "Error making certificate request" in result.stderr
    else:
        assert result.exit_code == 0, result.stderr
        printed = ok(run_cli, "req", "-in", request, "-verify", "-text", "-noout")
        assert "challengePassword        :secret" in printed.stdout
        assert "Certificate request self-signature verify OK" in printed.stdout


@pytest.mark.parametrize("length", [2, 3])
def test_prompted_request_attribute_length(run_cli, tmp_path, length):
    key = key_file(tmp_path)
    config = tmp_path / "request.cnf"
    # The prompt permits three bytes; the ASN.1 countryName bound rejects
    # that value inside X509_REQ_add1_attr_by_NID instead.
    config.write_text(
        "[req]\ndistinguished_name=dn\nattributes=attrs\n"
        "[dn]\nCN=Common Name\nCN_default=Prompted request\n"
        "[attrs]\ncountryName=Country attribute\n"
        "countryName_min=1\ncountryName_max=3\n"
    )
    request = tmp_path / "request.pem"
    result = run_cli("req", "-new", "-key", str(key), "-config", str(config),
                     "-out", str(request), stdin="\n" + "x" * length + "\n")
    if length == 3:
        assert result.exit_code == 1
        assert "string too long" in result.stderr
        assert "Error adding attribute" in result.stderr
    else:
        assert result.exit_code == 0, result.stderr
        printed = ok(run_cli, "req", "-in", request, "-text", "-verify", "-noout")
        assert "countryName              :xx" in printed.stdout
        assert "Certificate request self-signature verify OK" in printed.stdout


def test_request_extension_replacement(run_cli, tmp_path):
    key = key_file(tmp_path)
    config = tmp_path / "request.cnf"
    config.write_text(
        "[req]\nprompt=no\ndistinguished_name=dn\nreq_extensions=ext\n"
        "[dn]\nCN=Replacement request\n[ext]\n"
        "subjectAltName=DNS:old.example.test\nkeyUsage=digitalSignature\n"
    )
    request = tmp_path / "request.pem"
    ok(run_cli, "req", "-new", "-key", key, "-config", config, "-out", request,
       "-addext", "subjectAltName=DNS:new.example.test")
    printed = ok(run_cli, "req", "-in", request, "-text", "-verify", "-noout")
    assert "DNS:new.example.test" in printed.stdout
    assert "DNS:old.example.test" not in printed.stdout
    assert printed.stdout.count("X509v3 Subject Alternative Name:") == 1
    assert "Digital Signature" in printed.stdout
    assert "Certificate request self-signature verify OK" in printed.stdout


@pytest.mark.parametrize("extensions", ["", "subjectAltName=DNS:converted.example.test"])
def test_certificate_to_request(run_cli, tmp_path, extensions):
    certificate, key = cert(run_cli, tmp_path, "Converted", extensions)
    request = tmp_path / "converted.pem"
    ok(run_cli, "x509", "-in", certificate, "-x509toreq", "-signkey", key,
       "-copy_extensions", "copyall", "-out", request)
    printed = ok(run_cli, "req", "-in", request, "-text", "-verify", "-noout")
    assert "Subject: CN=Converted" in printed.stdout
    assert "Certificate request self-signature verify OK" in printed.stdout
    assert ("DNS:converted.example.test" in printed.stdout) == bool(extensions)
    expected = ok(run_cli, "x509", "-in", certificate, "-pubkey", "-noout")
    actual = ok(run_cli, "req", "-in", request, "-pubkey", "-noout")
    assert actual.stdout == expected.stdout


@pytest.mark.parametrize("algorithm", ["unknown", "wrong-key-length"])
def test_certificate_conversion_replaces_unusable_public_key(run_cli, tmp_path, algorithm):
    certificate, key = cert(run_cli, tmp_path, "Unusable key")
    der = base64.b64decode("".join(certificate.read_text().splitlines()[1:-1]))
    # Replace only the SubjectPublicKeyInfo, preserving valid certificate DER.
    public = tmp_path / "public.der"
    ok(run_cli, "pkey", "-in", key, "-pubout", "-outform", "DER", "-out", public)
    spki = public.read_bytes()
    if algorithm == "unknown":
        # Same-width OID replacement: 1.3.101.112 -> unregistered 1.3.101.127.
        replacement = spki.replace(bytes.fromhex("06032b6570"), bytes.fromhex("06032b657f"))
    else:
        # Ed448 needs 57 bytes, whereas this SPKI contains a 32-byte key.
        replacement = spki.replace(bytes.fromhex("06032b6570"), bytes.fromhex("06032b6571"))
    assert len(replacement) == len(spki)
    assert replacement != spki
    assert der.count(spki) == 1
    invalid = tmp_path / "unusable.der"
    invalid.write_bytes(der.replace(spki, replacement))
    # Parsing succeeds, but extracting the original public key must fail.
    parsed = ok(run_cli, "x509", "-inform", "DER", "-in", invalid, "-subject", "-noout")
    assert "CN=Unusable key" in parsed.stdout
    rejected = run_cli("x509", "-inform", "DER", "-in", str(invalid), "-pubkey", "-noout")
    assert rejected.exit_code == 1
    assert "Error getting public key" in rejected.stderr
    # -signkey installs its own public key before X509_to_X509_REQ is called.
    request = tmp_path / "replaced.pem"
    ok(run_cli, "x509", "-inform", "DER", "-in", invalid, "-x509toreq",
       "-signkey", key, "-out", request)
    verified = ok(run_cli, "req", "-in", request, "-verify", "-noout")
    assert "Certificate request self-signature verify OK" in verified.stdout
    expected = ok(run_cli, "pkey", "-in", key, "-pubout")
    actual = ok(run_cli, "req", "-in", request, "-pubkey", "-noout")
    assert actual.stdout == expected.stdout

from test_r2_verify import write_pem as write_pem_x_all__X509_digest_sig_and11


# ---- targeted: x_all__X509_digest_sig_and11 ----
# Exercise x_all wrappers through the openssl command line.
PSS = bytes.fromhex("06092a864886f70d01010a")
MD4 = bytes.fromhex("06082a864886f70d0204")


@pytest.mark.parametrize("algorithm,message", [
    (seq(bytes.fromhex("06032a0304")), "unknown sigid algs"),
    (seq(PSS, tlv(5)), "unsupported algorithm"),
    (seq(PSS, seq(exp(0, seq(bytes.fromhex("06032a0304"))))), "unsupported algorithm"),
    (seq(PSS, seq(exp(0, seq(MD4, tlv(5))))), "Algorithm (MD4"),
    (seq(bytes.fromhex("06092a864886f70d010103"), tlv(5)), "unsupported algorithm"),
], ids=["unknown-signature", "missing-pss-parameters", "unknown-pss-hash",
        "unavailable-pss-hash", "unavailable-signature-hash"])
def test_cmp_confirmation_rejects_signature_digest(run_cli, tmp_path, algorithm, message):
    certificate, key = cert(run_cli, tmp_path, "root", CA_EXT)
    fields = children(pem_der(certificate))
    tbs = children(fields[0])
    tbs[2] = algorithm
    fields[0] = seq(*tbs)
    fields[1] = algorithm
    write_pem_x_all__X509_digest_sig_and11(certificate, seq(*fields))
    output = tmp_path / "enrolled.pem"
    # Trust the certificate itself: confirmation can examine its algorithm
    # without requiring a valid self-signature for this local trust anchor.
    result = cmp_enroll(run_cli, (certificate, key), (certificate, key), output,
                        "-auth_level", "0")
    assert result.exit_code == 1, result.stdout + result.stderr
    assert "error creating certconf" in result.stdout + result.stderr
    assert message in result.stdout + result.stderr
    assert not output.exists()


@pytest.mark.parametrize("payload", [b"", b"\x30\x82\x01", b"\x30\x00"])
def test_timestamp_rejects_invalid_der_token(run_cli, tmp_path, payload):
    token = tmp_path / "token.der"
    token.write_bytes(payload)
    result = run_cli("ts", "-reply", "-token_in", "-in", str(token), "-text")
    assert result.exit_code == 1
    assert "asn1" in result.stderr.lower()
    assert "Status: Granted" not in result.stdout

from test_r2_verify import contents


# ---- targeted: i2d_evp__i2d_PrivateKey_impl_and3 ----
# Exercise key serialization through openssl command-line conversions.
def pem_der_i2d_evp__i2d_PrivateKey_impl_and3(text):
    return base64.b64decode("".join(text.splitlines()[1:-1]))


def pkcs8_key(algorithm):
    if algorithm == "RSA-PSS":
        fields = children(pem_der_i2d_evp__i2d_PrivateKey_impl_and3(RSA_KEY))
        return seq(fields[0], seq(bytes.fromhex("06092a864886f70d01010a")), fields[2])
    if algorithm == "DH":
        # RFC 2409's first MODP group; private exponent 3 is deterministic.
        prime = int("FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD1"
                    "29024E088A67CC74020BBEA63B139B22514A08798E3404DD"
                    "EF9519B3CD3A431B302B0A6DF25F14374FE1356D6D51C245"
                    "E485B576625E7EC6F44C42E9A63A3620FFFFFFFFFFFFFFFF", 16)
        return seq(integer(0),
                   seq(bytes.fromhex("06092a864886f70d010301"),
                       seq(integer(prime), integer(2))),
                   tlv(4, integer(3)))
    raise ValueError(algorithm)


@pytest.mark.parametrize("encoding", ["PEM", "DER"])
def test_dsa_parameter_der_roundtrip(run_cli, tmp_path, encoding):
    der = seq(integer(23), integer(11), integer(2))
    source = tmp_path / "params.in"
    if encoding == "PEM":
        source.write_text("-----BEGIN DSA PARAMETERS-----\n"
                          + base64.b64encode(der).decode()
                          + "\n-----END DSA PARAMETERS-----\n")
    else:
        source.write_bytes(der)
    output = tmp_path / "params.der"
    result = run_cli("dsaparam", "-inform", encoding, "-in", str(source),
                     "-outform", "DER", "-out", str(output))
    assert result.exit_code == 0, result.stderr
    assert output.read_bytes() == der


@pytest.mark.parametrize("algorithm", ["RSA", "ED25519", "DH", "RSA-PSS"])
def test_provided_traditional_der_roundtrip(run_cli, tmp_path, algorithm):
    if algorithm == "RSA":
        source = tmp_path / "key.pem"
        source.write_text(RSA_KEY)
    elif algorithm == "ED25519":
        source = key_file(tmp_path)
    else:
        source = tmp_path / "key.der"
        source.write_bytes(pkcs8_key(algorithm))
    output = tmp_path / "traditional.der"
    result = run_cli("pkey", "-in", str(source), "-traditional",
                     "-outform", "DER", "-out", str(output))
    assert result.exit_code == 0, result.stderr
    encoded = output.read_bytes()
    if algorithm == "RSA":
        assert encoded == contents(children(pem_der_i2d_evp__i2d_PrivateKey_impl_and3(RSA_KEY))[2])
    elif algorithm == "ED25519":
        assert encoded == pem_der_i2d_evp__i2d_PrivateKey_impl_and3(source.read_text())
    else:
        assert encoded == pkcs8_key(algorithm)
    checked = run_cli("pkey", "-inform", "DER", "-in", str(output),
                      "-text", "-noout")
    assert checked.exit_code == 0, checked.stderr
    assert "Private-Key:" in checked.stdout


@pytest.mark.parametrize("algorithm", ["DH", "RSA-PSS"])
def test_legacy_pkcs8_fallback(run_cli, tmp_path, algorithm):
    der = pkcs8_key(algorithm)
    source = tmp_path / "private.der"
    source.write_bytes(der)
    output = tmp_path / "legacy.der"
    config = tmp_path / "legacy.cnf"
    config.write_text("openssl_conf = init\n[init]\nalg_section = algorithms\n"
                      "[algorithms]\ndefault_properties = input=pem\n")
    # pkcs8 calls EVP_PKCS82PKEY without the command's explicit property query.
    # Global defaults therefore select its legacy fallback for DER input.
    result = run_cli("pkcs8", "-nocrypt", "-inform", "DER", "-in", str(source),
                     "-outform", "DER", "-out", str(output),
                     env={"OPENSSL_CONF": str(config)})
    assert result.exit_code == 0, result.stderr
    assert output.read_bytes() == der

from test_r1_verify import AKID


# ---- targeted: x509_vfy__check_cert_ocsp_resp_and9 ----
# Certificate verification regressions through openssl commands and local TLS.
@pytest.mark.parametrize("mode", ["wrong_id", "revoked", "no_basic", "unsuccessful"])
def test_stapled_response_rejected(run_cli, tmp_path, mode):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=3)
    response = ocsp_staple(run_cli, tmp_path, root, mode)
    if mode == "no_basic":
        response.write_bytes(seq(tlv(10, b"\x03")))
    elif mode == "unsuccessful":
        fields = children(response.read_bytes())
        fields[0] = tlv(10, b"\x03")
        response.write_bytes(seq(*fields))
    with tls_server(run_cli, tmp_path, leaf, root, "-status_file", response,
                    include_chain=False) as address:
        result = tls_client(run_cli, address, "-CAfile", root[0], "-ocsp_check_leaf",
                            protocol="-tls1_3")
    assert result.exit_code == 1, result.stdout + result.stderr
    assert "OCSP verification failed" in result.stdout + result.stderr


@pytest.mark.parametrize("crl_mode", ["good", "revoked", "missing"])
def test_ocsp_unknown_falls_back_to_crl(run_cli, tmp_path, crl_mode):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=3)
    response = ocsp_staple(run_cli, tmp_path, root, "unknown")
    options = []
    if crl_mode != "missing":
        options = ["-CRL", make_crl(run_cli, tmp_path, root, revoked=crl_mode == "revoked")]
    with tls_server(run_cli, tmp_path, leaf, root, "-status_file", response) as address:
        result = tls_client(run_cli, address, "-CAfile", root[0], "-ocsp_check_leaf",
                            "-crl_check", *options, protocol="-tls1_3")
    assert result.exit_code == (0 if crl_mode == "good" else 1), result.stdout + result.stderr
    expected = {"good": "Verify return code: 0 (ok)", "revoked": "certificate revoked",
                "missing": "unable to get certificate CRL"}[crl_mode]
    assert expected in result.stdout + result.stderr


def test_missing_intermediate_staple(run_cli, tmp_path):
    root, middle, leaf = chain(run_cli, tmp_path)
    response = ocsp_staple(run_cli, tmp_path, middle, "good")
    with tls_server(run_cli, tmp_path, leaf, middle, "-status_file", response) as address:
        result = tls_client(run_cli, address, "-CAfile", root[0], "-ocsp_check_all",
                            protocol="-tls1_3")
    assert result.exit_code == 1, result.stdout + result.stderr
    assert "OCSP verification failed" in result.stdout + result.stderr


def test_proxy_leaf_is_exempt_from_crl_lookup(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT + "subjectKeyIdentifier=hash\n",
                issuer=root, seed=2)
    proxy = cert(run_cli, tmp_path, "proxy",
                 "proxyCertInfo=critical,language:id-ppl-inheritAll\n" + AKID,
                 issuer=leaf, subject="/CN=leaf/CN=proxy", seed=3)
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore",
                     "-untrusted", str(leaf[0]), "-allow_proxy_certs", "-crl_check",
                     "-attime", NOW, str(proxy[0]))
    assert result.exit_code == 0, result.stderr
    assert result.stdout == str(proxy[0]) + ": OK\n"


@pytest.mark.parametrize("mode", ["future", "expired", "bad_last", "bad_next"])
def test_tls_reporting_callback_accepts_crl_time_errors(run_cli, tmp_path, mode):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2)
    crl = make_crl(run_cli, tmp_path, root,
                   last="20310101000000Z" if mode == "future" else "20250101000000Z",
                   next="20290101000000Z" if mode == "expired" else "20400101000000Z")
    if mode.startswith("bad_"):
        # Retain a parseable ASN.1 time with an invalid calendar month.
        index = 3 if mode == "bad_last" else 4
        alter_crl(crl, lambda fields: fields.__setitem__(index, tlv(23, b"251301000000Z")))
        fields = children(base64.b64decode("".join(crl.read_text().splitlines()[1:-1])))
        data, signature = tmp_path / "tbs.der", tmp_path / "signature"
        data.write_bytes(fields[0])
        ok(run_cli, "pkeyutl", "-sign", "-rawin", "-inkey", root[1], "-in", data, "-out", signature)
        fields[2] = tlv(3, b"\x00" + signature.read_bytes())
        crl.write_text("-----BEGIN X509 CRL-----\n" + base64.b64encode(seq(*fields)).decode()
                       + "\n-----END X509 CRL-----\n")
    code, message = {
        "future": (11, "CRL is not yet valid"), "expired": (12, "CRL has expired"),
        "bad_last": (15, "format error in CRL's lastUpdate field"),
        "bad_next": (16, "format error in CRL's nextUpdate field"),
    }[mode]
    with tls_server(run_cli, tmp_path, leaf, root) as address:
        result = run_cli("s_client", "-connect", address, "-tls1_2", "-CAfile", str(root[0]),
                         "-no-CApath", "-no-CAstore", "-attime", NOW, "-verify", "5",
                         "-CRL", str(crl), "-crl_check", "-ign_eof",
                         stdin="GET / HTTP/1.0\r\n\r\n", timeout=10)
    assert result.exit_code == 0, result.stdout + result.stderr
    assert f"verify error:num={code}:{message}" in result.stderr
    assert "HTTP/1.0 200 ok" in result.stdout


@pytest.mark.parametrize("mode", ["newer", "invalid_time", "no_check_time"])
def test_equal_score_crl_selection(run_cli, tmp_path, mode):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=3)
    first = make_crl(run_cli, tmp_path, root, name="first", last="20250101000000Z")
    second = make_crl(run_cli, tmp_path, root, name="second", last="20250101120000Z", revoked=True)
    if mode == "invalid_time":
        alter_crl(second, lambda fields: fields.__setitem__(3, tlv(23, b"251301000000Z")))
    bundle = tmp_path / "crls.pem"
    bundle.write_bytes(first.read_bytes() + second.read_bytes())
    options = ["-attime", NOW] if mode == "newer" else ["-no_check_time"]
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore",
                     "-CRLfile", str(bundle), "-crl_check", *options, str(leaf[0]))
    assert result.exit_code == (0 if mode == "invalid_time" else 2), result.stderr
    assert (": OK" if mode == "invalid_time" else "certificate revoked") in result.stdout + result.stderr


@pytest.mark.parametrize("usage", [0, 2])
def test_dane_trust_anchor_with_pkix_chain(run_cli, tmp_path, usage):
    root, middle, leaf = chain(run_cli, tmp_path, leaf_extra="subjectAltName=DNS:example.test\n")
    bundle = tmp_path / "chain.pem"
    bundle.write_bytes(middle[0].read_bytes() + root[0].read_bytes())
    with tls_server(run_cli, tmp_path, leaf, (bundle, root[1])) as address:
        result = tls_client(run_cli, address, "-CAfile", root[0], "-dane_tlsa_domain", "example.test",
                            "-dane_tlsa_rrdata", record(root if usage == 0 else middle, usage))
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "Verify return code: 0 (ok)" in result.stdout
    assert f"DANE TLSA {usage} 0 1 " in result.stdout


@pytest.mark.parametrize("mode", ["future", "expired", "bad_signature"])
def test_strict_crl_verification_errors(run_cli, tmp_path, mode):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2)
    crl = make_crl(run_cli, tmp_path, root,
                   last="20310101000000Z" if mode == "future" else "20250101000000Z",
                   next="20290101000000Z" if mode == "expired" else "20400101000000Z")
    if mode == "bad_signature":
        bad = tmp_path / "bad.pem"
        ok(run_cli, "crl", "-in", crl, "-badsig", "-out", bad)
        crl = bad
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore",
                     "-CRLfile", str(crl), "-crl_check", "-attime", NOW, str(leaf[0]))
    assert result.exit_code == 2, result.stderr
    assert {"future": "CRL is not yet valid", "expired": "CRL has expired",
            "bad_signature": "CRL signature failure"}[mode] in result.stderr


def test_equal_score_crl_from_store(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2)
    first = make_crl(run_cli, tmp_path, root, name="first", last="20310101000000Z")
    second = make_crl(run_cli, tmp_path, root, name="second", number="02", last="20320101000000Z")
    store = tmp_path / "store.pem"
    store.write_bytes(root[0].read_bytes() + second.read_bytes())
    result = run_cli("verify", "-CAfile", str(store), "-no-CApath", "-no-CAstore",
                     "-CRLfile", str(first), "-crl_check", "-attime", NOW, str(leaf[0]))
    assert result.exit_code == 2, result.stderr
    assert "CRL is not yet valid" in result.stderr


@pytest.mark.parametrize("which", ["base", "newer"])
def test_delta_rejects_duplicate_authority_key_identifier(run_cli, tmp_path, which):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    base = make_crl(run_cli, tmp_path, root, name="base")
    newer = make_crl(run_cli, tmp_path, root, name="newer", number="02")
    def duplicate(fields):
        extensions = children(children(fields[-1])[0])
        akid = next(e for e in extensions if children(e)[0] == bytes.fromhex("0603551d23"))
        fields[-1] = exp(0, seq(*extensions, akid))
    alter_crl(base if which == "base" else newer, duplicate)
    result = run_cli("crl", "-in", str(base), "-gendelta", str(newer),
                     "-key", str(root[1]), "-out", str(tmp_path / "delta.pem"))
    assert result.exit_code == 1, result.stderr
    assert "akid mismatch" in result.stderr

from http.server import BaseHTTPRequestHandler, HTTPServer
from test_r1_der_extensions import integer as integer_x_all__X509_sign_and8


# ---- targeted: x_all__X509_sign_and8 ----
# Exercise X.509 signing validation and HTTP loading through openssl.
def certificate_der(run_cli, directory, oid, value):
    """Load a raw extension without the config builder's empty-ID filtering."""
    key = key_file(directory)
    public = directory / "public.der"
    ok(run_cli, "pkey", "-in", key, "-pubout", "-outform", "DER", "-out", public)
    algorithm = seq(bytes.fromhex("06032b6570"))  # Ed25519
    name = seq(aset(seq(CN, utf("raw-keyid"))))
    info = seq(
        exp(0, integer_x_all__X509_sign_and8(2)), integer_x_all__X509_sign_and8(7), algorithm, name,
        seq(tlv(23, b"200101000000Z"), tlv(23, b"490101000000Z")),
        name, public.read_bytes(),
        exp(3, seq(seq(bytes.fromhex(oid), tlv(4, value)))),
    )
    path = directory / "input.der"
    path.write_bytes(seq(info, algorithm, tlv(3, b"\x00" + bytes(64))))
    return path, key


@pytest.mark.parametrize("oid,name", [
    ("0603551d0e", "subjectKeyIdentifier"),
    ("0603551d23", "authorityKeyIdentifier"),
])
@pytest.mark.parametrize("empty_value", [b"\x04\x00", b"\x30\x00"],
                         ids=["empty-octet-string", "empty-sequence"])
def test_resigning_rejects_empty_key_identifier(run_cli, tmp_path, oid, name, empty_value):
    source, key = certificate_der(run_cli, tmp_path, oid, empty_value)
    output = tmp_path / "signed.pem"
    result = run_cli("x509", "-inform", "DER", "-in", str(source),
                     "-key", str(key), "-out", str(output),
                     env=dict(os.environ, OPENSSL_CONF=os.devnull))
    assert result.exit_code == 1, result.stderr
    assert "Invalid empty X.509 " + name + " extension" in result.stderr
    assert output.read_bytes() == b""


@pytest.mark.parametrize("name", ["subjectKeyIdentifier", "authorityKeyIdentifier"])
@pytest.mark.parametrize("value", ["0400", "3000"])
def test_request_builder_filters_empty_key_identifiers(run_cli, tmp_path, name, value):
    key = key_file(tmp_path)
    config = tmp_path / "request.cnf"
    config.write_text("[req]\ndistinguished_name=dn\n[dn]\n")
    request = tmp_path / "request.pem"
    ok(run_cli, "req", "-new", "-key", key, "-config", config,
       "-subj", "/CN=request-keyid", "-addext", name + "=DER:" + value,
       "-addext", "subjectAltName=DNS:request.example", "-out", request)
    result = ok(run_cli, "req", "-in", request, "-verify", "-text", "-noout")
    assert "Certificate request self-signature verify OK" in result.stdout
    assert "DNS:request.example" in result.stdout
    assert "X509v3 Subject Key Identifier" not in result.stdout
    assert "X509v3 Authority Key Identifier" not in result.stdout


def test_extensions_upgrade_requested_v1_certificate(run_cli, tmp_path):
    key = key_file(tmp_path)
    config = tmp_path / "request.cnf"
    config.write_text("[req]\ndistinguished_name=dn\n[dn]\n")
    output = tmp_path / "upgraded.pem"
    # force_v1 skips the app's initial X509_set_version. The signing helper
    # must allocate the version field itself because extensions are present.
    ok(run_cli, "req", "-new", "-x509v1", "-key", key, "-config", config,
       "-subj", "/CN=version-upgrade", "-addext", "basicConstraints=CA:FALSE",
       "-out", output)
    result = ok(run_cli, "x509", "-in", output, "-text", "-noout")
    assert "Version: 3 (0x2)" in result.stdout
    assert "CA:FALSE" in result.stdout


@contextmanager
def certificate_server(body, status=200):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            self.send_response(status)
            self.send_header("Content-Type", "application/pkix-cert")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/certificate.der", requests
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.mark.parametrize("response", ["certificate", "malformed", "missing"])
def test_load_certificate_over_http(run_cli, tmp_path, response):
    source, _ = cert(run_cli, tmp_path, "http-certificate")
    der = tmp_path / "certificate.der"
    ok(run_cli, "x509", "-in", source, "-outform", "DER", "-out", der)
    body = der.read_bytes() if response == "certificate" else b"\x30\x00"
    env = dict(os.environ, no_proxy="127.0.0.1", NO_PROXY="127.0.0.1",
               http_proxy="", HTTP_PROXY="", https_proxy="", HTTPS_PROXY="")
    with certificate_server(body, 404 if response == "missing" else 200) as (url, requests):
        result = run_cli("x509", "-in", url, "-noout", "-subject", "-serial",
                         env=env, timeout=10)
    assert requests == ["/certificate.der"]
    if response == "certificate":
        assert result.exit_code == 0, result.stderr
        assert result.stdout == "subject=CN=http-certificate\nserial=01\n"
        assert result.stderr == ""
    else:
        assert result.exit_code == 1, result.stderr
        assert result.stdout == ""
        assert "Unable to load certificate" in result.stderr
        assert ("404" if response == "missing" else "asn1") in result.stderr

# ---- targeted: p5_pbe__PKCS5_pbe_set0_algor_ex_and1 ----
# User-facing regression checks for legacy PKCS#8 PBE parameters.
@pytest.mark.parametrize("saltlen,iterations", [(None, None), (1, 1), (16, 7)])
def test_legacy_pkcs8_round_trip(run_cli, tmp_path, saltlen, iterations):
    key = key_file(tmp_path)
    encrypted = tmp_path / "encrypted.der"
    options = []
    if saltlen is not None:
        options += ["-saltlen", saltlen]
    if iterations is not None:
        options += ["-iter", iterations]
    ok(run_cli, "pkcs8", "-topk8", "-in", key, "-v1", "PBE-SHA1-3DES",
       "-passout", "pass:regression", "-outform", "DER", "-out", encrypted,
       *options)
    algorithm, ciphertext = children(encrypted.read_bytes())
    oid, parameters = children(algorithm)
    salt, count = children(parameters)
    assert contents(oid) == bytes.fromhex("2a864886f70d010c0103")
    assert salt[0] == 4
    assert len(contents(salt)) == (8 if saltlen is None else saltlen)
    assert count[0] == 2
    assert int.from_bytes(contents(count), "big") == (
        2048 if iterations is None else iterations)
    assert ciphertext[0] == 4 and len(contents(ciphertext)) > 0
    restored = tmp_path / "restored.pem"
    ok(run_cli, "pkcs8", "-inform", "DER", "-in", encrypted,
       "-passin", "pass:regression", "-out", restored)
    assert restored.read_bytes() == key.read_bytes()


@pytest.mark.parametrize("option,value", [
    ("-iter", "0"), ("-iter", "-1"), ("-saltlen", "0"), ("-saltlen", "-1"),
])
def test_pkcs8_rejects_nonpositive_parameters(run_cli, tmp_path, option, value):
    result = run_cli("pkcs8", "-topk8", "-in", str(key_file(tmp_path)),
                     "-v1", "PBE-SHA1-3DES", "-passout", "pass:regression",
                     option, value)
    assert result.exit_code == 1
    assert "Non-positive number" in result.stderr
    assert option in result.stderr
    assert "BEGIN ENCRYPTED PRIVATE KEY" not in result.stdout


def test_pkcs8_reports_unavailable_random_generator(run_cli, tmp_path):
    config = tmp_path / "random.cnf"
    config.write_text(
        "openssl_conf = init\n"
        "[init]\nrandom = random_settings\n"
        "[random_settings]\nrandom = unavailable-regression-drbg\n")
    env = dict(os.environ, OPENSSL_CONF=str(config))
    output = tmp_path / "encrypted.pem"
    result = run_cli("pkcs8", "-topk8", "-in", str(key_file(tmp_path)),
                     "-v1", "PBE-SHA1-3DES", "-passout", "pass:regression",
                     "-out", str(output), env=env)
    assert result.exit_code == 1
    assert "unavailable-regression-drbg" in result.stderr
    assert "unsupported" in result.stderr.lower()
    assert not output.exists() or output.read_bytes() == b""

# ---- targeted: t_pkey__ASN1_bn_print_and1 ----
# Exercise ASN.1 key text printers through the openssl command line.
def legacy_config(directory):
    # Exclude DER provider decoders so PKCS#8 loading falls back to the
    # legacy key methods, whose text output uses ASN1_bn_print.
    config = directory / "legacy.cnf"
    config.write_text("openssl_conf=init\n[init]\nalg_section=algorithms\n"
                      "[algorithms]\ndefault_properties=input!=der\n")
    return {"OPENSSL_CONF": str(config)}


def private_pem(directory, der):
    path = directory / "key.pem"
    path.write_text("-----BEGIN PRIVATE KEY-----\n"
                    + base64.b64encode(der).decode()
                    + "\n-----END PRIVATE KEY-----\n")
    return path


@pytest.mark.parametrize("value", [0, 1, -1, -(2**128 + 1)])
def test_legacy_dh_private_text(run_cli, tmp_path, value):
    algorithm = seq(bytes.fromhex("06092a864886f70d010301"),
                    seq(integer(2**512 - 569), integer(5)))
    path = private_pem(tmp_path, seq(integer(0), algorithm, tlv(4, integer(value))))
    result = run_cli("pkey", "-in", str(path), "-text", "-noout",
                     env=legacy_config(tmp_path))
    assert result.exit_code == 0, result.stderr
    assert "DH Private-Key: (512 bit)" in result.stdout
    assert "private-key:" in result.stdout
    assert "generator G: 5 (0x5)" in result.stdout
    if value == 0:
        assert "private-key: 0\n" in result.stdout
    elif abs(value) < 2**64:
        assert f"private-key: {value} ({'-' if value < 0 else ''}0x1)" in result.stdout
    else:
        assert "private-key: (Negative)\n" in result.stdout
        assert "01:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:\n" in result.stdout
    public = run_cli("pkey", "-in", str(path), "-text_pub", "-noout",
                     env=legacy_config(tmp_path))
    assert public.exit_code == 0, public.stderr
    assert "DH Public-Key: (512 bit)" in public.stdout
    assert "private-key:" not in public.stdout


def test_legacy_rsa_zero_components(run_cli, tmp_path):
    key = seq(*(integer(n) for n in [0, 3233, 17, 2753, 61, 53, 0, 0, 0]))
    algorithm = seq(bytes.fromhex("06092a864886f70d010101"), tlv(5))
    path = private_pem(tmp_path, seq(integer(0), algorithm, tlv(4, key)))
    result = run_cli("pkey", "-in", str(path), "-text", "-noout",
                     env=legacy_config(tmp_path))
    assert result.exit_code == 0, result.stderr
    assert "modulus: 3233 (0xca1)" in result.stdout
    assert "exponent1: 0\nexponent2: 0\ncoefficient: 0\n" in result.stdout


def closed_pipe(run_cli, path, env):
    reader, writer = os.pipe()
    os.close(reader)
    try:
        # Retain Python's ignored SIGPIPE so openssl reports a write failure
        # instead of being killed before the BIO error checks run.
        return subprocess.run([str(run_cli.binary), "pkey", "-in", str(path),
                               "-text", "-noout"], stdout=writer,
                              stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                              env=dict(os.environ, **env), restore_signals=False,
                              timeout=30)
    finally:
        os.close(writer)


# Align the first stdio buffer flush with a particular printer write. These
# are decoded for display only; pkey -text does not check RSA key consistency.
LARGE = 2**128 + 1


@pytest.mark.parametrize("kind,size,components", [
    ("zero", 1161, [None, LARGE, LARGE, 61, 53, 0, 0, 0]),
    ("final-newline", 1176, [None, LARGE, LARGE, 61, 53, 0, 0, 0]),
    ("small", 1176, [None, LARGE, 2**60, 61, 53, 0, 0, 0]),
    ("indent", 1177, [None, LARGE, LARGE, 61, 53, 0, 0, 0]),
    ("hex", 1177, [3233, LARGE, 10**18, None, 53, 0, 0, 0]),
    ("wrap-newline", 1185, [None, 10**15, LARGE, 61, 53, 0, 0, 0]),
    ("label", 1204, [None, 10**19, LARGE, 61, 53, 0, 0, 0]),
])
def test_rsa_print_closed_pipe(run_cli, tmp_path, kind, size, components):
    large = int.from_bytes(b"\x01" * size, "big")
    numbers = [large if n is None else n for n in components]
    key = seq(integer(0), *(integer(n) for n in numbers))
    algorithm = seq(bytes.fromhex("06092a864886f70d010101"), tlv(5))
    path = private_pem(tmp_path, seq(integer(0), algorithm, tlv(4, key)))
    env = legacy_config(tmp_path)
    control = run_cli("pkey", "-in", str(path), "-text", "-noout", env=env)
    assert control.exit_code == 0, control.stderr
    assert control.stdout.startswith("RSA Private-Key:")
    assert control.stdout.endswith("coefficient: 0\n")
    assert len(control.stdout) > 4096
    failed = closed_pipe(run_cli, path, env)
    assert failed.returncode == 1, (kind, failed.stderr)


def test_dh_print_closed_pipe_indent(run_cli, tmp_path):
    prime = int.from_bytes(b"\x01" * 1114, "big")
    algorithm = seq(bytes.fromhex("06092a864886f70d010301"),
                    seq(integer(prime), integer(10**19)))
    path = private_pem(tmp_path, seq(integer(0), algorithm, tlv(4, integer(1))))
    env = legacy_config(tmp_path)
    control = run_cli("pkey", "-in", str(path), "-text", "-noout", env=env)
    assert control.exit_code == 0, control.stderr
    assert control.stdout.index("    generator G:") == 4094
    assert "public-key: 10000000000000000000" in control.stdout
    failed = closed_pipe(run_cli, path, env)
    assert failed.returncode == 1
    assert b"BUF lib" in failed.stderr

from test_r1_der_extensions import integer as integer_by_file__X509_load_crl_file_and3


# ---- targeted: by_file__X509_load_crl_file_and3 ----
# File-backed trust-store behavior through the openssl command line.
@pytest.mark.parametrize("encoding", ["PEM", "DER"])
def test_verify_ca_file_encoding(run_cli, tmp_path, encoding):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2)
    trust = tmp_path / "trust.cert"
    ok(run_cli, "x509", "-in", root[0], "-outform", encoding, "-out", trust)
    result = run_cli("verify", "-CAfile", str(trust), "-no-CApath", "-no-CAstore",
                     "-attime", NOW, str(leaf[0]))
    assert result.exit_code == 0, result.stderr
    assert result.stdout == f"{leaf[0]}: OK\n"


@pytest.mark.parametrize("contents", [None, b"not a certificate\n", b"\x30\x03\x02\x01\x00"])
def test_verify_rejects_unusable_ca_file(run_cli, tmp_path, contents):
    path = tmp_path / "bad-ca.cert"
    if contents is not None:
        path.write_bytes(contents)
    result = run_cli("verify", "-CAfile", str(path), "-no-CApath", "-no-CAstore")
    assert result.exit_code == 1
    assert f"Error loading file {path}" in result.stderr
    if contents is None:
        assert "No such file or directory" in result.stderr
    else:
        assert "no certificate found" in result.stderr


def test_verify_hashed_certificates_and_crls(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=3)
    crl = make_crl(run_cli, tmp_path, root)
    trust = tmp_path / "trust"
    trust.mkdir()
    name = ok(run_cli, "x509", "-in", root[0], "-subject_hash", "-noout").stdout.strip()
    (trust / f"{name}.0").write_bytes(root[0].read_bytes() * 2)
    (trust / f"{name}.r0").write_text("-----BEGIN X509 CRL-----\nAAAA\n-----END X509 CRL-----\n")
    (trust / f"{name}.r1").write_bytes(crl.read_bytes() * 2)
    result = run_cli("verify", "-no-CAfile", "-no-CAstore", "-CApath", str(trust),
                     "-attime", NOW, "-crl_check", str(leaf[0]))
    assert result.exit_code == 0, result.stderr
    assert result.stdout == f"{leaf[0]}: OK\n"


def test_verify_ca_bundle_contains_crl(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=3)
    crl = make_crl(run_cli, tmp_path, root, revoked=True)
    bundle = tmp_path / "bundle.pem"
    bundle.write_bytes(root[0].read_bytes() * 2 + crl.read_bytes() * 2)
    result = run_cli("verify", "-CAfile", str(bundle), "-no-CApath", "-no-CAstore",
                     "-attime", NOW, "-crl_check", str(leaf[0]))
    assert result.exit_code == 2
    assert "error 23 at 0 depth lookup: certificate revoked" in result.stderr
    assert f"error {leaf[0]}: verification failed" in result.stderr


def _pem(label, data):
    return (f"-----BEGIN {label}-----\n".encode() + base64.b64encode(data)
            + f"\n-----END {label}-----\n".encode())


def _limited_verify(run_cli, args, limit):
    def limit_memory():
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))

    return subprocess.run([str(run_cli.binary), *map(str, args)],
                          capture_output=True, text=True, timeout=15,
                          env={**os.environ, "MALLOC_ARENA_MAX": "1"},
                          preexec_fn=limit_memory)


@pytest.mark.parametrize("mode", ["cert-many", "crl-dir", "cert-file", "crl-file"])
def test_memory_limited_trust_loading(run_cli, tmp_path, mode):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=3)
    trust = tmp_path / "trust"
    trust.mkdir()
    name = ok(run_cli, "x509", "-in", root[0], "-subject_hash", "-noout").stdout.strip()
    args = ["verify", "-no-CAfile", "-no-CApath", "-no-CAstore", "-attime", NOW]
    if mode.startswith("cert"):
        fields = children(pem_der(root[0]))
        tbs = children(fields[0])
        objects = bytearray(root[0].read_bytes())
        for serial in range(10, 2058):
            tbs[1] = integer_by_file__X509_load_crl_file_and3(serial)
            if mode == "cert-many":
                tbs[5] = seq(aset(seq(CN, utf(f"other-{serial}"))))
            fields[0] = seq(*tbs)
            objects.extend(_pem("CERTIFICATE", seq(*fields)))
        suffix = ".0"
    else:
        crl = make_crl(run_cli, tmp_path, root)
        fields = children(pem_der(crl))
        crl_info = children(fields[0])
        objects = bytearray() if mode == "crl-dir" else bytearray(crl.read_bytes())
        for serial in range(10, 2058):
            if mode == "crl-dir":
                # Load unrelated issuers first, so an incomplete directory
                # load cannot pass using an already cached matching CRL.
                crl_info[2] = seq(aset(seq(CN, utf(f"other-{serial}"))))
                fields[0] = seq(*crl_info)
            fields[2] = tlv(3, b"\x00" + serial.to_bytes(64, "big"))
            objects.extend(_pem("X509 CRL", seq(*fields)))
        if mode == "crl-dir":
            objects.extend(crl.read_bytes())
        suffix = ".r0"
        args += ["-crl_check"]
    if mode.endswith(("dir", "many")):
        if mode == "crl-dir":
            (trust / f"{name}.0").write_bytes(root[0].read_bytes())
        if mode.endswith("many"):
            marker = b"-----BEGIN "
            for index, block in enumerate(bytes(objects).split(marker)[1:]):
                (trust / f"{name}.{index}").write_bytes(marker + block)
        else:
            path = trust / (name + suffix)
            path.write_bytes(objects)
        args += ["-CApath", trust]
    else:
        path = tmp_path / "bundle.pem"
        path.write_bytes(root[0].read_bytes() + objects)
        args += ["-CAfile", path]
    args += [leaf[0]]
    control = run_cli(*map(str, args))
    assert control.exit_code == 0, control.stderr
    assert control.stdout == f"{leaf[0]}: OK\n"
    failures = 0
    for kib in range(14 * 1024, 24 * 1024, 64):
        result = _limited_verify(run_cli, args, kib * 1024)
        if result.returncode == 127:
            assert "error while loading shared libraries" in result.stderr
            continue
        # Under the same shell-style memory limit, loading may either finish
        # or report an error; a signal or timeout is never an acceptable result.
        assert result.returncode in (0, 1, 2), (kib, result.stderr)
        if result.returncode == 0:
            assert result.stdout == f"{leaf[0]}: OK\n"
        else:
            failures += 1
            assert result.stderr, kib
    assert failures > 0, "the memory limit did not exercise a rejected load"

# ---- targeted: v3_attrmap__i2r_ATTRIBUTE_MAPPING ----
# Attribute mapping text output, including failures at individual writes.
CERTOPT = (
    "no_header,no_version,no_serial,no_signame,no_validity,no_subject,"
    "no_issuer,no_pubkey,no_sigdump,no_aux"
)
# The ASN.1 decoder accepts this encoding, but OBJ_obj2txt refuses OIDs
# longer than 586 content octets. i2a_ASN1_OBJECT then writes <INVALID>.
LONG_OID = tlv(6, b"\x2a" + b"\x01" * 586)


@pytest.mark.parametrize(
    "line,kind,local,remote,before,marker",
    [
        (56, "type", LONG_OID, OID, "", "<INVALID>"),
        (58, "type", OID, OID, "1.2.3.4", "1.2.3.4 == 1.2.3.4"),
        (68, "value", LONG_OID, OID, "", "<INVALID>"),
        (70, "value", OID, OID, "1.2.3.4", "1.2.3.4:one == 1.2.3.4:two"),
        (74, "value", OID, OID, "1.2.3.4:one", "1.2.3.4:one == 1.2.3.4:two"),
        (76, "value", OID, LONG_OID, "1.2.3.4:one == ", "1.2.3.4:one == <INVALID>"),
        (78, "value", OID, OID, "1.2.3.4:one == 1.2.3.4", "1.2.3.4:one == 1.2.3.4:two"),
    ],
    ids=["line-56", "line-58", "line-68", "line-70", "line-74", "line-76", "line-78"],
)
def test_mapping_output_failure(run_cli, tmp_path, line, kind, local, remote, before, marker):
    if kind == "type":
        # Implicit tagging preserves the OID's length and content octets.
        mapping = tlv(0xA0, bytes([0x80]) + local[1:] + bytes([0x81]) + remote[1:])
    else:
        mapping = tlv(0xA1, tlv(0xA0, local + utf("one")) + tlv(0xA1, remote + utf("two")))
    path, _ = cert(run_cli, tmp_path, "mapping", "attributeMappings=DER:" + aset(mapping).hex())
    args = ("x509", "-in", path, "-noout", "-text", "-certopt", CERTOPT)
    control = ok(run_cli, *args)
    assert marker in control.stdout
    assert control.stderr == ""
    lines = control.stdout.splitlines(keepends=True)
    assert lines[0] == "        X509v3 extensions:\n"
    assert "Attribute Mappings" in lines[1]
    prefix = (lines[0] + lines[1] + " " * 16 + before).encode()
    assert control.stdout.encode().startswith(prefix)

    # Leave exactly enough output capacity for the preceding writes. The
    # next write fails on a sealed file descriptor without timing a pipe.
    output = tmp_path / ("stopped-at-%d.txt" % line)
    failed = limited_output(run_cli, output, len(prefix), *args)
    assert output.read_bytes() == prefix
    assert (failed.returncode, failed.stderr) == (0, b"")


@pytest.mark.parametrize("tag,raw", [(0xA2, "1..."), (0x30, "1.0."), (0x05, "1...")])
def test_mapping_undeclared_choice_is_raw_text(run_cli, tmp_path, tag, raw):
    # Unknown choices must fail extension decoding before the switch.
    der = aset(tlv(tag))
    path, _ = cert(run_cli, tmp_path, "unknown-choice", "attributeMappings=DER:" + der.hex())
    result = ok(run_cli, "x509", "-in", path, "-noout", "-text", "-certopt", CERTOPT)
    assert "Attribute Mappings" in result.stdout
    assert result.stdout.endswith("                " + raw + "\n")
    assert " == " not in result.stdout
    assert "no matching choice type:" in result.stderr
    assert "Type=OSSL_ATTRIBUTE_MAPPING" in result.stderr

# ---- targeted: x509_v3__X509v3_get_ext_by_critical_and3 ----
# CLI extension lookup boundaries; API-only branches are in unreachable.md.
@pytest.mark.parametrize("extensions", [
    "subjectKeyIdentifier=none\nauthorityKeyIdentifier=none\n",
    "basicConstraints=critical,CA:FALSE\nkeyUsage=digitalSignature\n"
    "subjectAltName=DNS:boundary.example\n",
])
def test_clear_extensions_stops_at_the_last_valid_index(run_cli, tmp_path, extensions):
    original, key = cert(run_cli, tmp_path, "boundary", extensions)
    config = tmp_path / "no-key-identifiers.cnf"
    config.write_text("[ext]\nsubjectKeyIdentifier=none\nauthorityKeyIdentifier=none\n")
    cleared = tmp_path / "cleared.pem"
    ok(run_cli, "x509", "-in", original, "-clrext", "-signkey", key,
       "-extfile", config, "-extensions", "ext", "-out", cleared)
    text = ok(run_cli, "x509", "-in", cleared, "-noout", "-text",
              "-nameopt", "RFC2253").stdout
    assert "Subject: CN=boundary" in text
    assert "X509v3 extensions:" not in text
    assert "DNS:boundary.example" not in text
    result = ok(run_cli, "x509", "-in", cleared, "-noout", "-subject",
                "-nameopt", "RFC2253")
    assert result.stdout == "subject=CN=boundary\n"


@pytest.mark.parametrize("has_san", [False, True])
def test_copy_issuer_alt_name_checks_search_result(run_cli, tmp_path, has_san):
    extensions = "basicConstraints=critical,CA:TRUE\n"
    if has_san:
        extensions += "subjectAltName=DNS:issuer.example\n"
    issuer = cert(run_cli, tmp_path, "issuer", extensions)
    leaf, _ = cert(run_cli, tmp_path, "leaf", "issuerAltName=issuer:copy\n",
                   issuer=issuer, seed=2, serial=2)
    text = ok(run_cli, "x509", "-in", leaf, "-noout", "-text").stdout
    assert "X509v3 Issuer Alternative Name:" in text
    if has_san:
        assert "DNS:issuer.example" in text
    else:
        assert "<EMPTY>" in text
        assert "DNS:issuer.example" not in text


@pytest.mark.parametrize("copy_mode", ["copy", "copyall"])
def test_copy_custom_oid_and_known_extensions(run_cli, tmp_path, copy_mode):
    result, csr = request(run_cli, tmp_path,
                          "1.2.3.98765=ASN1:UTF8:custom-value\n"
                          "basicConstraints=critical,CA:FALSE\n"
                          "subjectAltName=DNS:copied.example\n")
    assert result.exit_code == 0, result.stderr
    output = tmp_path / "copied.pem"
    ok(run_cli, "x509", "-req", "-in", csr, "-key", key_file(tmp_path),
       "-copy_extensions", copy_mode, "-set_serial", "42", "-out", output)
    text = ok(run_cli, "x509", "-in", output, "-noout", "-text").stdout
    assert text.count("1.2.3.98765:") == 1
    assert "custom-value" in text
    assert text.count("X509v3 Basic Constraints: critical") == 1
    assert "CA:FALSE" in text
    assert "DNS:copied.example" in text


@pytest.mark.parametrize("critical", [False, True])
def test_timestamp_purpose_uses_the_found_eku_index(run_cli, tmp_path, critical):
    extensions = ("basicConstraints=CA:FALSE\n"
                  "keyUsage=digitalSignature\n"
                  "extendedKeyUsage=" + ("critical," if critical else "")
                  + "timeStamping\n")
    path, _ = cert(run_cli, tmp_path, "timestamp", extensions)
    text = ok(run_cli, "x509", "-in", path, "-noout", "-purpose").stdout
    assert "Time Stamp signing : " + ("Yes" if critical else "No") + "\n" in text


def test_unregistered_extension_name_fails_before_nid_search(run_cli, tmp_path):
    result, _ = request(run_cli, tmp_path, "noSuchExtensionForLookup=DER:0500\n")
    assert result.exit_code == 1
    assert "extension name error" in result.stderr
    assert "name=noSuchExtensionForLookup" in result.stderr

# ---- targeted: x509_vfy__X509_STORE_CTX_verify_and11 ----
# CLI regression checks for normal, valid certificate-chain verification.
@pytest.mark.parametrize("trust_option", ["-CAfile", "-trusted"])
@pytest.mark.parametrize("certificate_input", ["file", "stdin"])
def test_valid_chain_cli(run_cli, tmp_path, trust_option, certificate_input):
    root, middle, leaf = chain(run_cli, tmp_path)
    args = [
        "verify", "-no-CAfile", "-no-CApath", "-no-CAstore",
        trust_option, str(root[0]), "-untrusted", str(middle[0]),
        "-attime", NOW, "-show_chain",
    ]
    if certificate_input == "file":
        args.append(str(leaf[0]))
        result = run_cli(*args)
        label = str(leaf[0])
    else:
        result = run_cli(*args, stdin=leaf[0].read_text())
        label = "stdin"

    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines()[0] == label + ": OK"
    assert "depth=0: CN=leaf (untrusted)" in result.stdout
    assert "depth=1: CN=middle (untrusted)" in result.stdout
    assert "depth=2: CN=root" in result.stdout

# ---- targeted: x509_vpm__X509_VERIFY_PARAM_add0_table_and10 ----
# User-facing verification profile listing and identity diagnostics.
def test_verify_help_lists_builtin_profiles(run_cli):
    result = run_cli("verify", "-help")
    assert result.exit_code == 0, result.stderr
    heading = "Recognized certificate policy names:\n"
    assert heading in result.stderr
    assert result.stderr.split(heading, 1)[1].split() == [
        "code_sign", "default", "pkcs7", "smime_encrypt", "smime_sign",
        "ssl_client", "ssl_server",
    ]


@pytest.mark.parametrize("option,value,diagnostic", [
    ("-verify_email", "other@example.test", "Expected email address = other@example.test"),
    ("-verify_email", "é@example.test", "Expected email address = é@example.test"),
    ("-verify_ip", "192.0.2.2", "Expected IP address = 192.0.2.2"),
    ("-verify_ip", "2001:db8::2", "Expected IP address = 2001:DB8:0:0:0:0:0:2"),
])
def test_cmp_identity_mismatch_diagnostics(run_cli, tmp_path, option, value, diagnostic):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT
                + "subjectAltName=email:user@example.test,IP:192.0.2.1,IP:2001:db8::1\n",
                issuer=root, seed=2, serial=2)
    output = tmp_path / "enrolled.pem"
    result = cmp_enroll(run_cli, root, leaf, output, option, value)
    assert result.exit_code == 1, result.stdout + result.stderr
    assert diagnostic + "\n" in result.stdout + result.stderr
    mismatch = "email address mismatch" if option == "-verify_email" else "IP address mismatch"
    assert "(" + mismatch + ")" in result.stdout + result.stderr
    assert not output.exists()

# ---- targeted: a_time__ossl_asn1_time_to_tm ----
# Exercise ASN.1 time parsing through openssl's public asn1parse command.
@pytest.mark.parametrize("tag,value,expected", [
    (23, b"300101000042Z", "Jan  1 00:00:42 2030 GMT\n"),
    (24, b"20300101000042Z", "Jan  1 00:00:42 2030 GMT\n"),
    (23, b"3001010000+0130", "Dec 31 22:30:00 2029 GMT\n"),
    (24, b"203001010000-0130", "Jan  1 01:30:00 2030 GMT\n"),
    # Enough bytes to pass the length guard, but Z ends the fields early.
    (23, b"3001010000Zxx", "Bad time value"),
    (24, b"203001010000Zxx", "Bad time value"),
])
def test_time_fields_and_omitted_seconds(run_cli, tmp_path, tag, value, expected):
    path = tmp_path / "time.der"
    path.write_bytes(tlv(tag, value))
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path),
                     "-item", "ASN1_TIME")
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "ASN1_TIME: " + expected
    assert result.stderr == ""


@pytest.mark.parametrize("tag,value,error", [
    (4, b"20300101000000Z", "mstring wrong tag"),
    (22, b"20300101000000Z", "mstring wrong tag"),
    (23, b"30010100000", "utctime is too short"),
    (23, b"300101000000", "utctime is too short"),
    (24, b"2030010100000", "generalizedtime is too short"),
    (24, b"20300101000000", "generalizedtime is too short"),
])
def test_invalid_time_tag_and_truncation(run_cli, tmp_path, tag, value, error):
    path = tmp_path / "invalid-time.der"
    path.write_bytes(tlv(tag, value))
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path),
                     "-item", "ASN1_TIME")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "Error parsing item ASN1_TIME\n" in result.stderr
    assert error in result.stderr

# ---- targeted: x509_vpm__X509_VERIFY_PARAM_add1_host_and11 ----
# Exercise verification-parameter inputs through the openssl command line.
def test_empty_hostname_clears_previous_identity(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2)
    result = run_cli(
        "verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore",
        "-attime", NOW, "-verify_hostname", "wrong.example.test",
        "-verify_hostname", "", str(leaf[0]),
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout == f"{leaf[0]}: OK\n"


@pytest.mark.parametrize("email,valid", [
    ("", False),
    ("user@exa!mple.test", False),
    ("user@exa-mple.test", True),
    ("é@exa-mple.test", True),
    ("é@exa!mple.test", True),
    ("é@é.test", True),
])
def test_email_input_validation(run_cli, tmp_path, email, valid):
    path, _ = cert(run_cli, tmp_path, "identity")
    result = run_cli("x509", "-in", str(path), "-noout", "-checkemail", email)
    assert result.exit_code == 1, result.stderr
    if valid:
        assert result.stdout == (
            "Certificate may not verify: error email address mismatch\n"
            f"Email {email} does NOT match certificate\n"
        )
        assert "Invalid email address" not in result.stderr
    else:
        assert f"Invalid email address: {email}\n" in result.stderr


@pytest.mark.parametrize("ip", ["192.0.2.1", "2001:db8::1"])
def test_binary_ip_validation_after_text_parsing(run_cli, tmp_path, ip):
    path, _ = cert(run_cli, tmp_path, "ip", "subjectAltName=IP:" + ip)
    result = run_cli("x509", "-in", str(path), "-noout", "-checkip", ip)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == f"IP {ip} does match certificate\n"


def test_policy_stack_creation_and_parameter_copy(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT + "certificatePolicies=1.2.3.4\n",
                issuer=root, seed=2)
    result = run_cli(
        "verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore",
        "-attime", NOW, "-verify_name", "ssl_server",
        "-policy", "1.2.3.5", "-policy", "1.2.3.4", "-explicit_policy",
        "-policy_print", str(leaf[0]),
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout == f"{leaf[0]}: OK\n"
    assert "Policy: 1.2.3.4" in result.stderr
    assert "User Policies:" in result.stderr


def test_ech_public_name_uses_add_host_with_implicit_length(run_cli, tmp_path):
    path = tmp_path / "ech.pem"
    generated = run_cli("ech", "-public_name", "public.example.test", "-out", str(path))
    assert generated.exit_code == 0, generated.stderr
    assert "-----BEGIN ECHCONFIG-----" in path.read_text()
    loaded = run_cli("ech", "-in", str(path), "-text", "-verbose")
    assert loaded.exit_code == 0, loaded.stderr
    assert "ECH entry: 0 public_name: public.example.test" in loaded.stderr
    assert "Success reading 1 files" in loaded.stderr


def test_verify_parameter_allocation_under_memory_limit(run_cli):
    env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="1")
    graceful = []
    successful = []
    # Both ordinary and coverage binaries are supported; small mappings make
    # the final parameter allocation fail at a page-sized boundary.
    for kib in [*range(22000, 22401, 4), *range(23000, 23401, 4)]:
        def limit_memory():
            resource.setrlimit(resource.RLIMIT_AS, (kib * 1024,) * 2)
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

        try:
            result = subprocess.run(
                [str(run_cli.binary), "verify", "-help"],
                env=env, preexec_fn=limit_memory, capture_output=True,
                text=True, timeout=0.15,
            )
        except subprocess.TimeoutExpired:
            continue
        if result.returncode == 1 and not result.stdout and not result.stderr:
            graceful.append(kib)
        if result.returncode == 0:
            assert "Usage: verify" in result.stdout + result.stderr
            successful.append(kib)
    assert graceful, "No graceful allocation failure was observed"
    assert successful, "No memory limit allowed normal help output"


@pytest.mark.parametrize("policy", ["1.2.3.4", "anyPolicy"])
def test_policy_addition_reports_memory_failure(run_cli, policy):
    env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="1")
    failures = []
    for kib in [*range(22000, 22481, 4), *range(23000, 23481, 4)]:
        def limit_memory():
            resource.setrlimit(resource.RLIMIT_AS, (kib * 1024,) * 2)
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

        try:
            result = subprocess.run(
                [str(run_cli.binary), "verify"] + ["-policy", policy] * 128 + ["-help"],
                env=env, preexec_fn=limit_memory, capture_output=True,
                text=True, timeout=0.15,
            )
        except subprocess.TimeoutExpired:
            continue
        if f"Internal error adding Policy {policy}" in result.stderr:
            assert result.returncode == 1, result.stderr
            assert result.stdout == ""
            failures.append(kib)
    assert failures, "No policy insertion failure was observed"

# ---- targeted: a_utf8__ossl_utf8_putc_internal_and2 ----
# Exercise UTF-8 conversion through the openssl ASN.1 printer.
@pytest.mark.parametrize(
    "item,tag,raw,expected",
    [
        ("ASN1_BMPSTRING", 30, "d800", ""),
        ("ASN1_BMPSTRING", 30, "dfff", ""),
        ("ASN1_UNIVERSALSTRING", 28, "0000d800", ""),
        ("ASN1_UNIVERSALSTRING", 28, "0000dfff", ""),
        ("ASN1_UNIVERSALSTRING", 28, "00110000", ""),
        ("ASN1_UNIVERSALSTRING", 28, "ffffffff", ""),
        ("ASN1_BMPSTRING", 30, "004100e920ac", r"A\C3\A9\E2\82\AC"),
        ("ASN1_UNIVERSALSTRING", 28, "000100000010ffff", r"\F0\90\80\80\F4\8F\BF\BF"),
    ],
)
def test_asn1_wide_string_utf8_printing(run_cli, tmp_path, item, tag, raw, expected):
    path = tmp_path / "string.der"
    path.write_bytes(tlv(tag, bytes.fromhex(raw)))
    result = run_cli(
        "asn1parse", "-inform", "DER", "-in", str(path), "-item", item
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout == item + ": " + expected + "\n"
    assert result.stderr == ""
_drop_fail_cases = ['test_asn1_wide_string_utf8_printing[ASN1_BMPSTRING-30-004100e920ac-A\\\\C3\\\\A9\\\\E2\\\\82\\\\AC]', 'test_asn1_wide_string_utf8_printing[ASN1_BMPSTRING-30-d800-]', 'test_asn1_wide_string_utf8_printing[ASN1_BMPSTRING-30-dfff-]', 'test_asn1_wide_string_utf8_printing[ASN1_UNIVERSALSTRING-28-0000d800-]', 'test_asn1_wide_string_utf8_printing[ASN1_UNIVERSALSTRING-28-0000dfff-]', 'test_asn1_wide_string_utf8_printing[ASN1_UNIVERSALSTRING-28-000100000010ffff-\\\\F0\\\\90\\\\80\\\\80\\\\F4\\\\8F\\\\BF\\\\BF]', 'test_timestamp_rejects_invalid_der_token[]']   # drop-fail: failing cases whose other cases passed, deselected

# ---- targeted: x509_vpm__buffer_cmp_and5 ----
# Exercise verification identity buffers through the openssl command line.
@pytest.mark.parametrize("option,value", [
    ("-verify_hostname", "example.test"),
    ("-verify_email", "user@example.test"),
    ("-verify_ip", "192.0.2.1"),
    ("-verify_ip", "2001:db8::1"),
])
def test_identity_stack_is_copied_for_verification(run_cli, tmp_path, option, value):
    certificate, _ = cert(
        run_cli, tmp_path, "identity", CA_EXT
        + "subjectAltName=DNS:example.test,email:user@example.test,"
        "IP:192.0.2.1,IP:2001:db8::1\n",
    )
    result = run_cli(
        "verify", "-no-CApath", "-no-CAstore", "-CAfile", str(certificate),
        "-attime", NOW, option, value, str(certificate),
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout == f"{certificate}: OK\n"


def _limited_cli(run_cli, args, kib):
    def limit_memory():
        _, hard = resource.getrlimit(resource.RLIMIT_AS)
        resource.setrlimit(resource.RLIMIT_AS, (kib * 1024, hard))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="1")
    with subprocess.Popen(
        [str(run_cli.binary), *args], stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, errors="replace", env=env, preexec_fn=limit_memory,
    ) as process:
        try:
            stdout, stderr = process.communicate(timeout=0.1)
        except subprocess.TimeoutExpired:
            # Leave memory for error formatting and exit-time gcov flushing
            # after the constrained command has attempted its allocations.
            try:
                _, hard = resource.prlimit(process.pid, resource.RLIMIT_AS)
                resource.prlimit(process.pid, resource.RLIMIT_AS, (hard, hard))
            except ProcessLookupError:
                pass
            try:
                stdout, stderr = process.communicate(timeout=0.5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()
                return None
        return subprocess.CompletedProcess(process.args, process.returncode, stdout, stderr)


@pytest.mark.parametrize("option,value", [
    ("-verify_hostname", "example.test"),
    ("-verify_email", "user@example.test"),
    ("-verify_ip", "192.0.2.1"),
])
def test_identity_option_handles_memory_exhaustion(run_cli, option, value):
    args = ["verify", option, value, "-help"]
    baseline = run_cli(*args)
    assert baseline.exit_code == 0, baseline.stderr
    assert "Usage: verify" in baseline.stdout + baseline.stderr

    rejected = []
    succeeded = []
    # Page-sized malloc mappings expose consecutive small allocations without
    # replacing the allocator. Include both plain and coverage build ranges.
    for kib in range(22000, 23601, 4):
        result = _limited_cli(run_cli, args, kib)
        if result is None:
            continue
        if result.returncode == 1 and not result.stdout and not result.stderr:
            rejected.append(kib)
        if result.returncode == 0:
            assert "Usage: verify" in result.stdout + result.stderr
            succeeded.append(kib)
    assert rejected, "Expected a graceful failure with insufficient memory"
    assert succeeded, "Expected identity option parsing and help to succeed"


def test_copy_identity_stacks_under_memory_limit(run_cli, tmp_path):
    # verify copies its CLI parameter stacks into the store before opening the
    # certificate. A missing input gives a deterministic end to this path.
    missing = tmp_path / "absent-certificate.pem"
    args = [
        "verify", "-no-CAfile", "-no-CApath", "-no-CAstore",
        "-verify_hostname", "example.test", "-verify_ip", "192.0.2.1",
        "-verify_email", "user@example.test", str(missing),
    ]
    baseline = run_cli(*args)
    assert baseline.exit_code == 2, baseline.stderr
    assert "Could not open file or uri for loading certificate file" in baseline.stderr
    assert str(missing) in baseline.stderr

    diagnosed = []
    for kib in range(22000, 25001, 4):
        result = _limited_cli(run_cli, args, kib)
        if result is None:
            continue
        if "Could not open file or uri for loading certificate file" in result.stderr:
            assert result.returncode == 2, result.stderr
            assert str(missing) in result.stderr
            assert result.stdout == ""
            diagnosed.append(kib)
    assert diagnosed, "Expected a completed store setup and missing-file diagnostic"

from test_r1_der_extensions import integer as integer_p8_pkey__PKCS8_pkey_set0_and3


# ---- targeted: p8_pkey__PKCS8_pkey_set0_and3 ----
# Small PKCS#8 format checks and ordinary CLI key round trips.
@pytest.mark.parametrize("version", [0, 1])
@pytest.mark.parametrize("with_public_key", [False, True])
def test_pkcs8_version_and_optional_public_key(
    run_cli, tmp_path, version, with_public_key
):
    key = key_file(tmp_path)
    public = tmp_path / "public.der"
    ok(run_cli, "pkey", "-in", key, "-pubout", "-outform", "DER",
       "-out", public)
    public_der = public.read_bytes()
    assert public_der[:12] == bytes.fromhex("302a300506032b6570032100")
    assert len(public_der) == 44

    # RFC 5958: [1] IMPLICIT BIT STRING is allowed only with version 1.
    public_field = tlv(0x81, b"\x00" + public_der[12:]) if with_public_key else b""
    encoded = seq(integer_p8_pkey__PKCS8_pkey_set0_and3(version), seq(bytes.fromhex("06032b6570")),
                  tlv(4, tlv(4, b"\x01" * 32)), public_field)
    source = tmp_path / "private.der"
    source.write_bytes(encoded)
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(source),
                     "-item", "PKCS8_PRIV_KEY_INFO")
    if version == 0 and with_public_key:
        assert result.exit_code == 1
        assert "Error parsing item PKCS8_PRIV_KEY_INFO" in result.stderr
        assert "aux error" in result.stderr
    else:
        assert result.exit_code == 0, result.stderr
        assert result.stderr == ""
        assert "PKCS8_PRIV_KEY_INFO:" in result.stdout
        assert f"version: {version}\n" in result.stdout
        assert "ED25519" in result.stdout
        if with_public_key:
            assert "kpub:" in result.stdout
        else:
            assert "kpub: <ABSENT>" in result.stdout


@pytest.mark.parametrize("encrypted", [False, True])
def test_pkcs8_private_key_round_trip(run_cli, tmp_path, encrypted):
    key = key_file(tmp_path)
    encoded = tmp_path / "encoded.der"
    options = (["-v2", "aes-256-cbc", "-iter", "2", "-passout", "pass:test"]
               if encrypted else ["-nocrypt"])
    ok(run_cli, "pkcs8", "-topk8", "-in", key, "-outform", "DER",
       "-out", encoded, *options)
    restored = tmp_path / "restored.pem"
    options = ["-passin", "pass:test"] if encrypted else ["-nocrypt"]
    ok(run_cli, "pkcs8", "-inform", "DER", "-in", encoded,
       "-out", restored, *options)
    original_der = base64.b64decode("".join(key.read_text().splitlines()[1:-1]))
    restored_der = base64.b64decode("".join(restored.read_text().splitlines()[1:-1]))
    assert restored_der == original_der
    if not encrypted:
        assert encoded.read_bytes() == original_der
    checked = ok(run_cli, "pkey", "-in", restored, "-check", "-noout")
    assert "Key is valid" in checked.stdout


@pytest.mark.parametrize("usage", ["-keyex", "-keysig"])
def test_pkcs12_key_usage_round_trip(run_cli, tmp_path, usage):
    certificate, key = cert(run_cli, tmp_path, "sample")
    archive = tmp_path / "key.p12"
    ok(run_cli, "pkcs12", "-export", "-in", certificate, "-inkey", key,
       "-out", archive, "-passout", "pass:test", "-iter", "2", usage)
    restored = tmp_path / "restored.pem"
    ok(run_cli, "pkcs12", "-in", archive, "-passin", "pass:test",
       "-noenc", "-nocerts", "-out", restored)
    text = restored.read_text()
    expected = "10" if usage == "-keyex" else "80"
    assert f"X509v3 Key Usage: {expected}" in text
    assert "-----BEGIN PRIVATE KEY-----" in text
    checked = ok(run_cli, "pkey", "-in", restored, "-check", "-noout")
    assert "Key is valid" in checked.stdout

# ---- targeted: pcy_data__ossl_policy_data_new ----
# Exercise policy-data construction through certificate verification.
@pytest.mark.parametrize("mapped", [False, True])
def test_policy_data_verification(run_cli, tmp_path, mapped):
    middle_ext = "certificatePolicies=2.5.29.32.0\n"
    if mapped:
        middle_ext += "policyMappings=1.2.3.4:1.2.3.5\n"
    root, middle, leaf = chain(
        run_cli, tmp_path, middle_extra=middle_ext,
        leaf_extra="certificatePolicies=" + ("1.2.3.5" if mapped else "2.5.29.32.0") + "\n",
    )
    result = verify(run_cli, root, middle, leaf, "-explicit_policy", "-policy", "1.2.3.4", "-policy_print")
    assert result.exit_code == 0, result.stderr
    assert result.stdout == f"{leaf[0]}: OK\n"
    assert "User Policies:\n  Policy: 1.2.3.4\n" in result.stderr


def _limited_verify_pcy_data__ossl_policy_data_new(run_cli, args, kib):
    def limit():
        _, hard = resource.getrlimit(resource.RLIMIT_AS)
        resource.setrlimit(resource.RLIMIT_AS, (kib * 1024, hard))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="1")
    with subprocess.Popen(
        [str(run_cli.binary), *args], stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, errors="replace", env=env, preexec_fn=limit,
    ) as process:
        try:
            stdout, stderr = process.communicate(timeout=0.2)
        except subprocess.TimeoutExpired:
            try:
                _, hard = resource.prlimit(process.pid, resource.RLIMIT_AS)
                resource.prlimit(process.pid, resource.RLIMIT_AS, (hard, hard))
            except ProcessLookupError:
                pass
            try:
                stdout, stderr = process.communicate(timeout=1)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()
                return None
        return subprocess.CompletedProcess(process.args, process.returncode, stdout, stderr)


def test_policy_data_under_memory_pressure(run_cli, tmp_path):
    mappings = ",".join(f"1.2.3.{i}:1.2.4.{i}" for i in range(1, 257))
    root, middle, leaf = chain(
        run_cli, tmp_path,
        middle_extra="certificatePolicies=2.5.29.32.0\npolicyMappings=" + mappings + "\n",
        leaf_extra="certificatePolicies=1.2.4.1\n",
    )
    args = ["verify", "-no-CApath", "-no-CAstore", "-CAfile", str(root[0]),
            "-untrusted", str(middle[0]), "-attime", NOW, "-explicit_policy",
            "-policy", "1.2.3.1", str(leaf[0])]
    control = run_cli(*args)
    assert control.exit_code == 0, control.stderr
    assert control.stdout == f"{leaf[0]}: OK\n"
    failures = []
    for kib in range(28000, 44001, 32):
        result = _limited_verify_pcy_data__ossl_policy_data_new(run_cli, args, kib)
        if result is not None and "malloc failure" in result.stderr:
            assert result.returncode != 0, result.stderr
            assert result.stdout == "", result.stdout
            failures.append(kib)
    assert failures, "Expected constrained verification to report an allocation failure"

# ---- targeted: v3_pcons__v2i_POLICY_CONSTRAINTS ----
# Policy-constraint configuration errors exercised through openssl req.
@pytest.mark.parametrize(
    "extension,diagnostic",
    [
        (
            "policyConstraints=inhibitPolicyMapping:0,inhibitPolicyMapping:1\n",
            "duplicate field",
        ),
        ("policyConstraints=inhibitPolicyMapping:not-an-integer\n", "bn dec2bn error"),
        ("policyConstraints=@empty\n[empty]\n", "invalid extension string"),
    ],
    ids=["duplicate-mapping", "invalid-mapping-integer", "empty-section"],
)
def test_policy_constraints_reject_invalid_configuration(run_cli, tmp_path, extension, diagnostic):
    result, output = request(run_cli, tmp_path, extension)
    assert result.exit_code == 1, result.stderr
    assert diagnostic in result.stderr.lower()
    assert "name=policyConstraints" in result.stderr
    assert not output.exists() or output.stat().st_size == 0


@pytest.mark.parametrize(
    "constraint,printed",
    [
        ("requireExplicitPolicy:0", "Require Explicit Policy:0"),
        ("inhibitPolicyMapping:1", "Inhibit Policy Mapping:1"),
    ],
)
def test_policy_constraints_single_field_round_trip(run_cli, tmp_path, constraint, printed):
    result, output = request(run_cli, tmp_path, "policyConstraints=" + constraint + "\n")
    assert result.exit_code == 0, result.stderr
    decoded = run_cli("req", "-in", str(output), "-text", "-noout", "-verify")
    assert decoded.exit_code == 0, decoded.stderr
    assert "Certificate request self-signature verify OK" in decoded.stdout
    assert "X509v3 Policy Constraints:" in decoded.stdout
    assert printed in decoded.stdout

import array
import fcntl
import termios


# ---- targeted: x_crl__X509_CRL_METHOD_free_and1 ----
# Exercise CRL construction failure through the CA command.
def _limited_ca(binary, args, prefix, extra_pages):
    # Hold the verbose "making CRL" write in a full stderr pipe. All key,
    # certificate, database and CRL-number loading has completed at this point.
    env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TOP_PAD_="0",
               MALLOC_TRIM_THRESHOLD_="0", MALLOC_ARENA_MAX="1",
               GLIBC_TUNABLES="glibc.malloc.tcache_count=0")
    reader, writer = os.pipe()
    capacity = fcntl.fcntl(writer, fcntl.F_SETPIPE_SZ, 4096)
    padding = b" " * (capacity - len(prefix.encode()))
    os.write(writer, padding)
    with os.fdopen(reader, "r") as error_pipe, subprocess.Popen(
            [str(binary), *map(str, args)], stdout=subprocess.PIPE,
            stderr=writer, text=True, env=env) as process:
        os.close(writer)
        try:
            deadline = time.monotonic() + 5
            while True:
                available = array.array("i", [0])
                fcntl.ioctl(reader, termios.FIONREAD, available, True)
                waiting = Path(f"/proc/{process.pid}/wchan").read_text().strip()
                if available[0] == capacity and waiting == "pipe_write":
                    break
                assert process.poll() is None, "ca exited before making its CRL"
                if time.monotonic() >= deadline:
                    raise TimeoutError("ca did not reach its making CRL message")
                time.sleep(.005)
            pages = int(Path(f"/proc/{process.pid}/statm").read_text().split()[0])
            hard = resource.prlimit(process.pid, resource.RLIMIT_AS)[1]
            limit = (pages + extra_pages) * os.sysconf("SC_PAGE_SIZE")
            resource.prlimit(process.pid, resource.RLIMIT_AS, (limit, hard))
            # Release the blocked write only after applying the limit.
            initial = os.read(reader, capacity)
            assert initial == padding + prefix.encode()
            process.stderr = error_pipe
            try:
                stdout, stderr = process.communicate(timeout=.25)
            except subprocess.TimeoutExpired:
                # Permit a stalled error printer and gcov shutdown to finish.
                try:
                    resource.prlimit(process.pid, resource.RLIMIT_AS, (hard, hard))
                except ProcessLookupError:
                    pass
                stdout, stderr = process.communicate(timeout=5)
            stderr = prefix + stderr
            return subprocess.CompletedProcess(args, process.returncode, stdout, stderr)
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()


def test_ca_crl_constructor_memory_failure(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    index = tmp_path / "index"
    index.write_text("")
    number = tmp_path / "number"
    number.write_text("01\n")
    config = tmp_path / "ca.cnf"
    config.write_text(
        f"[ca]\ndefault_ca=issuer\n[issuer]\ndatabase={index}\n"
        f"certificate={root[0]}\nprivate_key={root[1]}\ncrlnumber={number}\n"
        "default_md=default\ndefault_crl_days=30\n")
    output = tmp_path / "crl.pem"
    args = ("ca", "-config", config, "-gencrl", "-verbose",
            "-crl_lastupdate", "20250101000000Z",
            "-crl_nextupdate", "20400101000000Z", "-out", output)
    baseline = ok(run_cli, *args)
    assert "making CRL\n" in baseline.stderr
    prefix = baseline.stderr.split("making CRL\n", 1)[0]
    results = [_limited_ca(run_cli.binary, args, prefix, pages)
               for pages in range(5)]
    failures = [r for r in results if r.returncode == 1 and "malloc failure" in r.stderr]
    assert failures, [(r.returncode, r.stderr[-300:]) for r in results]
    assert any("making CRL" in r.stderr for r in failures)
    number.write_text("01\n")
    ok(run_cli, *args)
    parsed = ok(run_cli, "crl", "-in", output, "-noout", "-issuer", "-crlnumber",
                "-verify", "-CAfile", root[0])
    assert "issuer=CN=root\n" in parsed.stdout
    assert "crlNumber=0x01\n" in parsed.stdout
    assert "verify OK" in parsed.stderr

from test_r2_verify import write_pem as write_pem_t_x509__ossl_serial_number_print


# ---- targeted: t_x509__ossl_serial_number_print ----
# CLI boundaries that prevent an empty serial reaching the text printer.
@pytest.mark.parametrize("content", [b"", b"\x00"], ids=["empty", "zero"])
def test_integer_decoder_distinguishes_empty_from_zero(run_cli, tmp_path, content):
    path = tmp_path / "integer.der"
    path.write_bytes(tlv(2, content))
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path),
                     "-item", "ASN1_INTEGER")
    if content:
        assert result.exit_code == 0, result.stderr
        assert result.stdout == "ASN1_INTEGER: 0\n"
        assert result.stderr == ""
    else:
        assert result.exit_code == 1
        assert "illegal zero content" in result.stderr


@pytest.mark.parametrize("encoding", ["DER", "PEM"])
def test_x509_rejects_empty_serial_before_text_printing(run_cli, tmp_path, encoding):
    certificate, _ = cert(run_cli, tmp_path, "empty-serial")
    outer = children(pem_der(certificate))
    info = children(outer[0])
    # The optional explicit version precedes the required serial INTEGER.
    serial_index = int(info[0][0] == 0xA0)
    info[serial_index] = tlv(2)
    outer[0] = seq(*info)
    der = seq(*outer)
    path = tmp_path / "empty-serial.cert"
    if encoding == "DER":
        path.write_bytes(der)
    else:
        write_pem_t_x509__ossl_serial_number_print(path, der)
    result = run_cli("x509", "-inform", encoding, "-in", str(path),
                     "-text", "-noout")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "Could not" in result.stderr and "certificate" in result.stderr
    # The item decoder exposes the specific error hidden by the CLI loader.
    raw = tmp_path / "empty-serial.der"
    raw.write_bytes(der)
    decoded = run_cli("asn1parse", "-inform", "DER", "-in", str(raw),
                      "-item", "X509")
    assert decoded.exit_code == 1
    assert "illegal zero content" in decoded.stderr
    assert "Field=serialNumber" in decoded.stderr


@pytest.mark.parametrize("content", [None, b"", b"\x00"],
                         ids=["absent", "empty", "zero"])
def test_role_serial_absent_empty_and_zero(run_cli, tmp_path, content):
    serial = b"" if content is None else tlv(0x82, content)
    extension = seq(seq(exp(0, DNS), exp(1, DNS), serial))
    path, _ = cert(run_cli, tmp_path, "role-serial",
                   "roleSpecCertIdentifier=DER:" + extension.hex())
    result = ok(run_cli, "x509", "-in", path, "-text", "-noout")
    assert "Serial Number: 1 (0x1)\n" in result.stdout
    assert "(Empty)" not in result.stdout
    if content == b"":
        # The extension decoder fails and the CLI falls back to raw bytes.
        assert "Role Specification Certificate Identifier #1:" not in result.stdout
        assert "Role Name:" not in result.stdout
        assert "example.test" in result.stdout
    else:
        assert "Role Name: DNS:example.test\n" in result.stdout
        if content is None:
            assert "Role Certificate Serial Number:" not in result.stdout
        else:
            assert "Role Certificate Serial Number: 0 (0x0)\n" in result.stdout


def test_set_serial_zero_is_a_nonempty_integer(run_cli, tmp_path):
    key = key_file(tmp_path)
    result = ok(run_cli, "x509", "-new", "-key", key, "-subj", "/CN=zero",
                "-set_serial", "0", "-text", "-noout")
    assert "Serial Number: 0 (0x0)\n" in result.stdout
    assert "(Empty)" not in result.stdout


def test_ca_serial_file_zero_is_incremented_before_printing(run_cli, tmp_path):
    root, key = cert(run_cli, tmp_path, "root", "basicConstraints=critical,CA:TRUE")
    public = tmp_path / "public.pem"
    ok(run_cli, "pkey", "-in", key, "-pubout", "-out", public)
    serial = tmp_path / "root.srl"
    # a2i_ASN1_INTEGER strips the leading 00, but x509_load_serial converts
    # through a BIGNUM and increments it before installing the certificate serial.
    serial.write_text("00\n")
    result = ok(run_cli, "x509", "-new", "-force_pubkey", public, "-subj", "/CN=leaf",
                "-CA", root, "-CAkey", key, "-CAserial", serial,
                "-text", "-noout")
    assert "Serial Number: 1 (0x1)\n" in result.stdout
    assert "(Empty)" not in result.stdout
    assert serial.read_text() == "01\n"

# ---- targeted: v3_pmaps__v2i_POLICY_MAPPINGS ----
# Policy mapping configuration through the public openssl commands.
@pytest.mark.parametrize(
    "extension,expected,critical",
    [
        ("policyMappings=1.2.3.4:1.2.3.5\n",
         ["1.2.3.4:1.2.3.5"], False),
        ("policyMappings=1.2.3.4:1.2.3.5,1.2.3.6:1.2.3.7\n",
         ["1.2.3.4:1.2.3.5", "1.2.3.6:1.2.3.7"], False),
        ("policyMappings=critical,@mappings\n[mappings]\n"
         "1.2.3.4=1.2.3.5\n1.2.3.6=1.2.3.7\n",
         ["1.2.3.4:1.2.3.5", "1.2.3.6:1.2.3.7"], True),
    ],
    ids=["inline-single", "inline-multiple", "critical-section"],
)
def test_policy_mapping_request_round_trip(run_cli, tmp_path, extension,
                                         expected, critical):
    created, path = request(run_cli, tmp_path, extension)
    assert created.exit_code == 0, created.stderr
    parsed = run_cli("req", "-in", str(path), "-verify", "-text", "-noout")
    assert parsed.exit_code == 0, parsed.stderr
    assert "Certificate request self-signature verify OK" in parsed.stdout
    assert parsed.stderr == ""
    heading = "X509v3 Policy Mappings:" + (" critical" if critical else "")
    assert heading in [line.strip() for line in parsed.stdout.splitlines()]
    for mapping in expected:
        assert mapping in parsed.stdout
    assert parsed.stdout.index(expected[0]) <= parsed.stdout.index(expected[-1])


def test_policy_mapping_requires_a_value(run_cli, tmp_path):
    result, _ = request(run_cli, tmp_path, "policyMappings=1.2.3.4\n")
    assert result.exit_code == 1, result.stderr
    assert "invalid object identifier" in result.stderr.lower()
    assert "name=policyMappings, value=1.2.3.4" in result.stderr
    assert "-----BEGIN CERTIFICATE REQUEST-----" not in result.stdout

# ---- targeted: v3_utf8__i2s_ASN1_UTF8STRING_and1 ----
# Exercise the Subject Sign Tool UTF8String through certificate commands.
@pytest.mark.parametrize("value", ["", "CLI signer", "Signé 工具"])
def test_subject_sign_tool_roundtrip(run_cli, tmp_path, value):
    certificate, _ = cert(
        run_cli, tmp_path, "utf8-tool", "subjectSignTool=" + value + "\n"
    )
    result = run_cli(
        "x509", "-in", str(certificate), "-noout", "-ext", "subjectSignTool"
    )
    assert result.exit_code == 0, result.stderr
    assert "Signing Tool of Subject:" in result.stdout
    if value:
        assert result.stdout.splitlines()[-1].strip() == value
        assert result.stderr == ""
    else:
        # An empty decoded UTF8String makes the extension printer fall back
        # to rendering its two DER octets (0c 00) as dots.
        assert result.stdout.splitlines()[-1].strip() == ".."
        assert "passed a null parameter" in result.stderr

    parsed = run_cli("asn1parse", "-in", str(certificate))
    assert parsed.exit_code == 0, parsed.stderr
    encoded = value.encode("utf-8")
    utf8_der = bytes([12, len(encoded)]) + encoded
    assert "[HEX DUMP]:" + utf8_der.hex().upper() in parsed.stdout

    der = tmp_path / "tool.der"
    converted = run_cli(
        "x509", "-in", str(certificate), "-outform", "DER", "-out", str(der)
    )
    assert converted.exit_code == 0, converted.stderr
    reread = run_cli(
        "x509", "-inform", "DER", "-in", str(der),
        "-noout", "-ext", "subjectSignTool"
    )
    assert reread.exit_code == 0, reread.stderr
    assert reread.stdout == result.stdout


def test_subject_sign_tool_wrong_asn1_type_uses_raw_fallback(run_cli, tmp_path):
    certificate, _ = cert(
        run_cli, tmp_path, "wrong-type", "subjectSignTool=DER:02:01:01\n"
    )
    result = run_cli(
        "x509", "-in", str(certificate), "-noout", "-ext", "subjectSignTool"
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "Signing Tool of Subject: \n    ...\n"


def test_subject_sign_tool_missing_assignment_is_rejected(run_cli, tmp_path):
    key = key_file(tmp_path)
    config = tmp_path / "missing-value.cnf"
    config.write_text(
        "[req]\ndistinguished_name=dn\nreq_extensions=ext\n"
        "[dn]\n[ext]\nsubjectSignTool\n"
    )
    result = run_cli(
        "req", "-new", "-key", str(key), "-subj", "/CN=missing-value",
        "-config", str(config), "-out", str(tmp_path / "request.pem")
    )
    assert result.exit_code == 1
    assert "missing equal sign" in result.stderr
    assert "Error on line 6" in result.stderr
    assert result.stdout == ""

# ---- targeted: x_int64__uint64_i2c_and5 ----
# Fixed-width ASN.1 integers through the public openssl commands.
@pytest.mark.parametrize("item,value", [
    ("INT32", -(2**31)), ("UINT32", 2**32 - 1),
    ("INT64", -(2**63)), ("UINT64", 2**64 - 1),
])
def test_fixed_width_integer_print(run_cli, tmp_path, item, value):
    source = tmp_path / "integer.der"
    source.write_bytes(integer(value))
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(source),
                     "-item", item)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == f"{item}: {value}\n"
    assert result.stderr == ""


@pytest.mark.parametrize("verify_result", [-1, -(2**31)])
def test_session_preserves_negative_verification_result(run_cli, tmp_path, verify_result):
    source = tmp_path / "session.der"
    source.write_bytes(seq(
        integer(1), integer(0x0303), tlv(4, bytes.fromhex("c02f")),
        tlv(4, b"\x01" * 32), tlv(4, b"\x02" * 48),
        exp(1, integer(1700000000)), exp(2, integer(300)),
        exp(5, integer(verify_result)),
    ))
    output = tmp_path / "roundtrip.der"
    result = run_cli("sess_id", "-inform", "DER", "-in", str(source),
                     "-outform", "DER", "-out", str(output))
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert exp(5, integer(verify_result)) in output.read_bytes()
    decoded = run_cli("sess_id", "-inform", "DER", "-in", str(output),
                      "-text", "-noout")
    assert decoded.exit_code == 0, decoded.stderr
    assert f"Verify return code: {verify_result} (unknown certificate verification error)" in decoded.stdout
    assert "Timeout   : 300 (sec)" in decoded.stdout


@pytest.mark.parametrize("value,encoded_seconds", [
    (-1, 18446744072), (-(2**63), 0),
])
def test_session_negative_times_are_normalized_before_encoding(
    run_cli, tmp_path, value, encoded_seconds,
):
    source = tmp_path / "negative-time.der"
    source.write_bytes(seq(
        integer(1), integer(0x0303), tlv(4, bytes.fromhex("c02f")),
        tlv(4, b"\x01" * 32), tlv(4, b"\x02" * 48),
        exp(1, integer(value)), exp(2, integer(value)),
    ))
    output = tmp_path / "normalized.der"
    result = run_cli("sess_id", "-inform", "DER", "-in", str(source),
                     "-outform", "DER", "-out", str(output))
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    encoded = output.read_bytes()
    # Session storage uses unsigned nanosecond ticks. Signed input is accepted
    # on decode, but cannot reach the negative int64 encoding branch.
    for tag in (1, 2):
        assert exp(tag, integer(value)) not in encoded
        if encoded_seconds:
            assert exp(tag, integer(encoded_seconds)) in encoded
        else:
            assert exp(tag, integer(0)) not in encoded  # zero-default omission


def _decode_with_memory_limit(binary, item, data, extra_pages):
    # Pause at stdin after startup and input-buffer allocation. With each
    # malloc mapped separately, the next small allocation can hit RLIMIT_AS.
    env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TOP_PAD_="0",
               MALLOC_TRIM_THRESHOLD_="0", MALLOC_ARENA_MAX="1",
               GLIBC_TUNABLES="glibc.malloc.tcache_count=0")
    with subprocess.Popen(
        [str(binary), "asn1parse", "-inform", "DER", "-item", item],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env=env,
    ) as process:
        try:
            deadline = time.monotonic() + 5
            while True:
                assert process.poll() is None, "openssl exited before reading stdin"
                waiting = Path(f"/proc/{process.pid}/wchan").read_text().strip()
                if waiting in ("pipe_read", "anon_pipe_read"):
                    break
                assert time.monotonic() < deadline, "openssl did not read stdin"
                time.sleep(.005)
            pages = int(Path(f"/proc/{process.pid}/statm").read_text().split()[0])
            hard = resource.prlimit(process.pid, resource.RLIMIT_AS)[1]
            limit = (pages + extra_pages) * os.sysconf("SC_PAGE_SIZE")
            resource.prlimit(process.pid, resource.RLIMIT_AS, (limit, hard))
            process.stdin.write(data)
            process.stdin.close()
            process.stdin = None
            try:
                stdout, stderr = process.communicate(timeout=.25)
            except subprocess.TimeoutExpired:
                # Restore room for diagnostics and gcov's exit-time output.
                try:
                    resource.prlimit(process.pid, resource.RLIMIT_AS, (hard, hard))
                except ProcessLookupError:
                    pass
                stdout, stderr = process.communicate(timeout=5)
            return process.returncode, stdout.decode(), stderr.decode()
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()


@pytest.mark.parametrize("item", ["INT32", "INT64"])
def test_integer_decode_reports_allocation_failure(run_cli, item):
    results = [_decode_with_memory_limit(run_cli.binary, item, integer(42), pages)
               for pages in range(4)]
    failures = [result for result in results
                if result[0] == 1 and f"Error parsing item {item}" in result[2]
                and "malloc failure" in result[2]]
    assert failures, results
    assert all(stdout == "" for _, stdout, _ in failures)

# ---- targeted: v3_extku__v2i_EXTENDED_KEY_USAGE ----
# Exercise extended-key-usage configuration through the openssl CLI.
@pytest.mark.parametrize("eku", [
    "@purposes\n[purposes]\nserver=serverAuth\nclient=clientAuth\ncustom=1.2.3.4",
    "server:serverAuth,client:clientAuth,custom:1.2.3.4",
])
def test_extended_key_usage_named_values(run_cli, tmp_path, eku):
    certificate, _ = cert(
        run_cli, tmp_path, "named-eku", "extendedKeyUsage=critical," + eku + "\n"
    )
    result = run_cli("x509", "-in", str(certificate), "-noout",
                     "-ext", "extendedKeyUsage")
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert result.stdout == (
        "X509v3 Extended Key Usage: critical\n"
        "    TLS Web Server Authentication, TLS Web Client Authentication, 1.2.3.4\n"
    )


def test_extended_key_usage_reservation_failure(run_cli, tmp_path):
    key = key_file(tmp_path)
    config = tmp_path / "large-eku.cnf"
    config.write_text(
        "oid_file=/dev/stdin\n"
        "[req]\ndistinguished_name=dn\nreq_extensions=ext\n"
        "[dn]\n[ext]\nextendedKeyUsage=@purposes\n[purposes]\n"
        + "".join(f"purpose{i}=serverAuth\n" for i in range(65536))
    )
    output = tmp_path / "request.pem"
    env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="65536",
               MALLOC_TOP_PAD_="0", MALLOC_TRIM_THRESHOLD_="0",
               MALLOC_ARENA_MAX="1")
    # req reads oid_file after loading the configuration but before checking
    # extensions. Hold that read until there is insufficient address space
    # for the 512 KiB EKU pointer array; the parsed configuration stays intact.
    with subprocess.Popen(
        [str(run_cli.binary), "req", "-new", "-config", str(config),
         "-key", str(key), "-subj", "/CN=limited-eku", "-out", str(output)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env=env, text=True,
    ) as process:
        try:
            deadline = time.monotonic() + 10
            while True:
                assert process.poll() is None, "openssl exited before reading oid_file"
                waiting = Path(f"/proc/{process.pid}/wchan").read_text().strip()
                if waiting in ("pipe_read", "anon_pipe_read"):
                    break
                assert time.monotonic() < deadline, "openssl did not read oid_file"
                time.sleep(.005)
            pages = int(Path(f"/proc/{process.pid}/statm").read_text().split()[0])
            hard = resource.prlimit(process.pid, resource.RLIMIT_AS)[1]
            limit = (pages + 16) * os.sysconf("SC_PAGE_SIZE")
            resource.prlimit(process.pid, resource.RLIMIT_AS, (limit, hard))
            process.stdin.close()
            process.stdin = None
            try:
                stdout, stderr = process.communicate(timeout=1)
            except subprocess.TimeoutExpired:
                # Leave room for error reporting and coverage-file shutdown.
                resource.prlimit(process.pid, resource.RLIMIT_AS, (hard, hard))
                stdout, stderr = process.communicate(timeout=5)
            assert process.returncode == 1, stderr
            assert stdout == ""
            assert "Error checking request extension section ext" in stderr
            assert "v2i_EXTENDED_KEY_USAGE" in stderr
            assert "malloc failure" in stderr
            assert not output.exists() or output.stat().st_size == 0
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()

# ---- targeted: x509_req__X509_REQ_set0_signature_and1 ----
# CLI evidence for the request-signature and TBS-encoding caller audit.
def make_request(run_cli, directory, algorithm="ed25519"):
    key = key_file(directory)
    if algorithm == "rsa":
        key.write_text(RSA_KEY)
    config = directory / "req.cnf"
    config.write_text("[req]\ndistinguished_name=dn\n[dn]\n")
    request = directory / "request.der"
    ok(run_cli, "req", "-new", "-batch", "-config", config, "-key", key,
       "-subj", "/CN=original.example", "-outform", "DER", "-out", request)
    return request


@pytest.mark.parametrize("algorithm", ["ed25519", "rsa"])
def test_request_sign_verify_and_reencode(run_cli, tmp_path, algorithm):
    request = make_request(run_cli, tmp_path, algorithm)
    verified = ok(run_cli, "req", "-inform", "DER", "-in", request,
                  "-verify", "-noout")
    assert "Certificate request self-signature verify OK" in verified.stdout

    pem = tmp_path / "request.pem"
    restored = tmp_path / "restored.der"
    ok(run_cli, "req", "-inform", "DER", "-in", request, "-out", pem)
    assert pem.read_text().startswith("-----BEGIN CERTIFICATE REQUEST-----")
    ok(run_cli, "req", "-in", pem, "-outform", "DER", "-out", restored)
    assert restored.read_bytes() == request.read_bytes()

    # Updating the TBS subject re-encodes it without replacing the signature.
    changed = tmp_path / "changed.der"
    ok(run_cli, "req", "-inform", "DER", "-in", request,
       "-subj", "/CN=changed.example", "-outform", "DER", "-out", changed)
    before, after = children(request.read_bytes()), children(changed.read_bytes())
    assert before[0] != after[0]
    assert before[1:] == after[1:]
    subject = ok(run_cli, "req", "-inform", "DER", "-in", changed,
                 "-subject", "-noout")
    assert "CN=changed.example" in subject.stdout.replace(" ", "")
    invalid = run_cli("req", "-inform", "DER", "-in", str(changed),
                      "-verify", "-noout")
    assert invalid.exit_code == 1
    assert "Certificate request self-signature verify failure" in invalid.stderr


@pytest.mark.parametrize("signature", ["absent", "empty"])
def test_request_signature_is_a_required_asn1_field(run_cli, tmp_path, signature):
    request = make_request(run_cli, tmp_path)
    fields = children(request.read_bytes())
    malformed = tmp_path / "signature.der"
    malformed.write_bytes(seq(*fields[:2], *([tlv(3, b"\x00")]
                                           if signature == "empty" else [])))
    result = run_cli("req", "-inform", "DER", "-in", str(malformed),
                     "-verify", "-noout")
    assert result.exit_code == 1
    assert result.stdout == ""
    if signature == "absent":
        assert "Unable to load X509 request" in result.stderr
    else:
        # An empty BIT STRING still allocates a non-NULL signature object.
        assert "Certificate request self-signature verify failure" in result.stderr


@pytest.mark.parametrize("payload", [b"", b"\x30\x00"],
                         ids=["empty-input", "empty-sequence"])
def test_failed_request_read_stops_before_encoding(run_cli, tmp_path, payload):
    request = tmp_path / "invalid.der"
    request.write_bytes(payload)
    result = run_cli("req", "-inform", "DER", "-in", str(request),
                     "-outform", "PEM")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "Unable to load X509 request" in result.stderr

from test_r1_der_extensions import ALGOR, DN, integer as integer_t_acert__X509_ACERT_print_ex_p2of2


# ---- targeted: t_acert__X509_ACERT_print_ex_p2of2 ----
# Check the CLI's available attribute-certificate decoding/printing paths.
def attribute_certificate_content(issuer_kind="directory", populated=True):
    """Return the outer SEQUENCE contents so CMS can implicitly tag them."""
    if issuer_kind == "v1":
        issuer = seq(DNS)
    elif issuer_kind == "empty":
        issuer = exp(0, b"")
    else:
        name = exp(4, DN) if issuer_kind == "directory" else DNS
        issuer = exp(0, seq(name))
    holder = seq(exp(1, DNS)) if populated else seq()
    validity = seq(tlv(24, b"20200101000000Z"), tlv(24, b"20490101000000Z"))
    attributes = seq(seq(OID, aset(utf("Role")))) if populated else seq()
    optional = b""
    if populated:
        optional = tlv(3, b"\x00\x80") + seq(
            seq(bytes.fromhex("0603551d0f"), tlv(1, b"\xff"), tlv(4, tlv(3, b"\x07\x80"))),
            seq(OID, tlv(4, b"unknown-extension")),
        )
    info = seq(integer_t_acert__X509_ACERT_print_ex_p2of2(1), holder, issuer, ALGOR, integer_t_acert__X509_ACERT_print_ex_p2of2(42), validity, attributes, optional)
    return info + ALGOR + tlv(3, b"\x00\xab")


@pytest.mark.parametrize("issuer_kind,populated,expected", [
    ("directory", True, "CN=Alice"),
    ("dns", True, "example.test"),
    ("v1", True, "v1Form:"),
    ("empty", False, "v2Form:"),
])
def test_asn1parse_attribute_certificate(run_cli, tmp_path, issuer_kind, populated, expected):
    path = tmp_path / "attribute.der"
    path.write_bytes(seq(attribute_certificate_content(issuer_kind, populated)))
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path), "-item", "X509_ACERT")
    assert result.exit_code == 0, result.stderr
    assert "X509_ACERT:" in result.stdout
    assert "serialNumber: 42" in result.stdout
    assert "Jan  1 00:00:00 2020 GMT" in result.stdout
    assert "Jan  1 00:00:00 2049 GMT" in result.stdout
    assert expected in result.stdout
    assert "Attribute Certificate:" not in result.stdout
    if populated:
        assert "Role" in result.stdout
        assert "critical: TRUE" in result.stdout
    else:
        assert "attributes:\n" in result.stdout
        assert "<EMPTY>" in result.stdout


@pytest.mark.parametrize("inform", ["DER", "PEM"])
def test_x509_rejects_attribute_certificate(run_cli, tmp_path, inform):
    der = seq(attribute_certificate_content())
    path = tmp_path / "attribute.cert"
    if inform == "DER":
        path.write_bytes(der)
    else:
        path.write_bytes(b"-----BEGIN ATTRIBUTE CERTIFICATE-----\n"
                         + base64.encodebytes(der)
                         + b"-----END ATTRIBUTE CERTIFICATE-----\n")
    result = run_cli("x509", "-inform", inform, "-in", str(path), "-text", "-noout")
    assert result.exit_code == 1
    assert "Could not find" in result.stderr
    assert "certificate" in result.stderr
    assert result.stdout == ""


@pytest.mark.parametrize("choice", [1, 2], ids=["v1AttrCert", "v2AttrCert"])
def test_cms_attribute_certificate_choices(run_cli, tmp_path, choice):
    # RFC 5652 SignedData, with no signatures: only inspect the certificate choice.
    data_oid = bytes.fromhex("06092a864886f70d010701")
    signed_data_oid = bytes.fromhex("06092a864886f70d010702")
    signed = seq(integer_t_acert__X509_ACERT_print_ex_p2of2(4), aset(), seq(data_oid),
                 exp(0, exp(choice, attribute_certificate_content())), aset())
    path = tmp_path / "attribute-cms.der"
    path.write_bytes(seq(signed_data_oid, exp(0, signed)))
    result = run_cli("cms", "-cmsout", "-print", "-inform", "DER", "-in", str(path))
    assert result.exit_code == 0, result.stderr
    assert "contentType: pkcs7-signedData" in result.stdout
    assert f"d.v{choice}AttrCert:" in result.stdout
    assert "GENERALIZEDTIME" in result.stdout
    assert "UTF8STRING" in result.stdout and "Role" in result.stdout
    assert "Attribute Certificate:" not in result.stdout

from test_r1_der_extensions import integer as integer_t_acert__X509_ACERT_print_ex_p1of2


# ---- targeted: t_acert__X509_ACERT_print_ex_p1of2 ----
# Exercise the CLI paths that can consume attribute-certificate encodings.
# 
# The specialized X509_ACERT text printer has no caller in the openssl app.
# These cases distinguish successful generic decoding from that missing path.
def attribute_certificate_content_t_acert__X509_ACERT_print_ex_p1of2(version=1, holder_kind="both", uid=True):
    """Outer SEQUENCE contents, also usable for CMS implicit tagging."""
    base_id = exp(0, seq(exp(4, DN)) + integer_t_acert__X509_ACERT_print_ex_p1of2(99)
                  + (tlv(3, b"\x00\x80") if uid else b""))
    entities = exp(1, DNS + exp(4, DN))
    holder = seq(
        base_id if holder_kind in ("both", "base") else b"",
        entities if holder_kind in ("both", "entity") else b"",
    )
    issuer = exp(0, seq(exp(4, DN)))
    validity = seq(tlv(24, b"20200101000000Z"), tlv(24, b"20490101000000Z"))
    attributes = seq(seq(OID, aset(utf("Role"))))
    info = seq(integer_t_acert__X509_ACERT_print_ex_p1of2(version), holder, issuer, ALGOR, integer_t_acert__X509_ACERT_print_ex_p1of2(42),
               validity, attributes)
    return info + ALGOR + tlv(3, b"\x00\xab")


@pytest.mark.parametrize("version,holder_kind,uid", [
    (1, "both", True),
    (7, "empty", False),
    (1, "entity", False),
    (1, "base", False),
])
def test_asn1parse_decodes_attribute_certificate(run_cli, tmp_path, version, holder_kind, uid):
    path = tmp_path / "attribute.der"
    path.write_bytes(seq(attribute_certificate_content_t_acert__X509_ACERT_print_ex_p1of2(version, holder_kind, uid)))
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(path),
                     "-item", "X509_ACERT")
    assert result.exit_code == 0, result.stderr
    assert "X509_ACERT:" in result.stdout
    assert f"version: {version}" in result.stdout
    assert "serialNumber: 42" in result.stdout
    assert "Role" in result.stdout
    assert "Jan  1 00:00:00 2049 GMT" in result.stdout
    assert "Attribute Certificate:" not in result.stdout
    if holder_kind in ("both", "base"):
        assert "serial: 99" in result.stdout
        assert "issuerUID: " in result.stdout
    if holder_kind in ("both", "entity"):
        assert "example.test" in result.stdout
    if uid:
        assert "80" in result.stdout


@pytest.mark.parametrize("inform", ["DER", "PEM"])
def test_x509_rejects_attribute_certificate_before_printing(run_cli, tmp_path, inform):
    der = seq(attribute_certificate_content_t_acert__X509_ACERT_print_ex_p1of2())
    path = tmp_path / "attribute.cert"
    path.write_bytes(der if inform == "DER" else
                     b"-----BEGIN ATTRIBUTE CERTIFICATE-----\n"
                     + base64.encodebytes(der)
                     + b"-----END ATTRIBUTE CERTIFICATE-----\n")
    result = run_cli("x509", "-inform", inform, "-in", str(path),
                     "-text", "-noout", "-nameopt", "multiline")
    assert result.exit_code == 1
    assert "Could not find" in result.stderr
    assert "certificate" in result.stderr
    assert result.stdout == ""


@pytest.mark.parametrize("choice", [1, 2], ids=["v1AttrCert", "v2AttrCert"])
def test_cms_prints_attribute_certificate_as_generic_sequence(run_cli, tmp_path, choice):
    data_oid = bytes.fromhex("06092a864886f70d010701")
    signed_data_oid = bytes.fromhex("06092a864886f70d010702")
    signed = seq(integer_t_acert__X509_ACERT_print_ex_p1of2(4), aset(), seq(data_oid),
                 exp(0, exp(choice, attribute_certificate_content_t_acert__X509_ACERT_print_ex_p1of2())), aset())
    path = tmp_path / "attribute-cms.der"
    path.write_bytes(seq(signed_data_oid, exp(0, signed)))
    result = run_cli("cms", "-cmsout", "-print", "-inform", "DER", "-in", str(path))
    assert result.exit_code == 0, result.stderr
    assert "contentType: pkcs7-signedData" in result.stdout
    assert f"d.v{choice}AttrCert:" in result.stdout
    assert "GENERALIZEDTIME" in result.stdout
    assert "UTF8STRING" in result.stdout and "Role" in result.stdout
    assert "Attribute Certificate:" not in result.stdout

# ---- targeted: a_int__i2c_ibuf_and6 ----
# Exercise ASN.1 integer boundaries through the openssl command line.
@pytest.mark.parametrize("expression,wire", [
    ("INTEGER:0", "020100"),
    ("INTEGER:128", "02020080"),
    ("INTEGER:-128", "020180"),
    ("INTEGER:-129", "0202ff7f"),
    ("ENUMERATED:0", "0a0100"),
])
def test_integer_encoding_boundaries(run_cli, tmp_path, expression, wire):
    output = tmp_path / "integer.der"
    result = run_cli("asn1parse", "-genstr", expression, "-out", str(output))
    assert result.exit_code == 0, result.stderr
    assert output.read_bytes() == bytes.fromhex(wire)


@pytest.mark.parametrize("item,wire", [
    ("ASN1_INTEGER", "0200"),
    ("ASN1_ENUMERATED", "0a00"),
])
def test_empty_integer_content_is_rejected(run_cli, tmp_path, item, wire):
    source = tmp_path / "empty.der"
    source.write_bytes(bytes.fromhex(wire))
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(source), "-item", item)
    assert result.exit_code == 1
    assert "illegal zero content" in result.stderr


def test_ocsp_responder_changes_certid_digest(run_cli, tmp_path):
    root, key = cert(run_cli, tmp_path, "root", "basicConstraints=critical,CA:TRUE\n")
    request = tmp_path / "request.der"
    result = run_cli("ocsp", "-issuer", str(root), "-serial", "3", "-no_nonce",
                     "-reqout", str(request))
    assert result.exit_code == 0, result.stderr
    index = tmp_path / "index.txt"
    index.write_text("V\t490101000000Z\t\t03\tunknown\t/CN=leaf\n")
    response = tmp_path / "response.der"
    # -rcid builds a CertID for just the issuer, leaving its embedded
    # serial INTEGER empty until the duplicate's DER encoding normalizes it.
    result = run_cli("ocsp", "-reqin", str(request), "-index", str(index),
                     "-CA", str(root), "-rsigner", str(root), "-rkey", str(key),
                     "-rcid", "sha256", "-respout", str(response), "-resp_text")
    assert result.exit_code == 0, result.stderr
    assert "OCSP Response Status: successful (0x0)" in result.stdout
    assert "Hash Algorithm: sha256" in result.stdout
    assert "Serial Number: 00" in result.stdout
    assert "Cert Status: good" in result.stdout


@pytest.mark.parametrize("wire,error", [
    ("3000", "field missing"),
    ("3003020100", "wrong tag"),
    ("30020a00", "illegal zero content"),
])
def test_ocsp_rejects_missing_empty_or_integer_status(run_cli, tmp_path, wire, error):
    response = tmp_path / "bad-response.der"
    response.write_bytes(bytes.fromhex(wire))
    result = run_cli("ocsp", "-respin", str(response), "-resp_text", "-noverify")
    assert result.exit_code == 1
    assert "Error reading OCSP response" in result.stderr
    assert error in result.stderr
    assert "OCSP Response Status:" not in result.stdout


def test_omitted_ocsp_request_version_uses_default(run_cli, tmp_path):
    request = tmp_path / "request.der"
    request.write_bytes(bytes.fromhex("300430023000"))
    result = run_cli("ocsp", "-reqin", str(request), "-req_text", "-no_nonce")
    assert result.exit_code == 0, result.stderr
    assert "Version: 1 (0x0)" in result.stdout
    assert "Requestor List:" in result.stdout


def test_timestamp_status_under_memory_pressure(run_cli, tmp_path):
    signer, key = cert(run_cli, tmp_path, "tsa",
                       "extendedKeyUsage=critical,timeStamping\n")
    query = tmp_path / "bad-query.der"
    query.write_bytes(bytes.fromhex("3000"))
    serial = tmp_path / "serial"
    serial.write_text("01\n")
    config = tmp_path / "tsa.cnf"
    config.write_text(
        "[tsa]\ndefault_tsa=server\n[server]\n"
        f"serial={serial}\nsigner_cert={signer}\nsigner_key={key}\n"
        "signer_digest=sha256\ness_cert_id_alg=sha256\n"
        "default_policy=1.2.3.4\nother_policies=1.2.3.5\ndigests=sha256\n"
        "accuracy=secs:1\nclock_precision_digits=0\nordering=no\n"
        "tsa_name=no\ness_cert_id_chain=no\n")
    output = tmp_path / "response.der"
    args = [str(run_cli.binary), "ts", "-reply", "-config", str(config),
            "-queryfile", str(query), "-out", str(output)]
    env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="1")
    attempts = []
    # Page-sized mmap allocations expose failure of status replacement.
    # The original response then keeps its newly allocated, empty INTEGER;
    # status inspection returns -1, and DER writing encodes it as zero.
    # Sweep both binaries' memory requirements, with short timeouts for
    # severely starved startup paths that cannot finish reporting errors.
    for limit_kb in range(18000, 50001, 128):
        def limit_memory():
            resource.setrlimit(resource.RLIMIT_AS, (limit_kb * 1024,) * 2)

        output.unlink(missing_ok=True)
        try:
            result = subprocess.run(args, env=env, preexec_fn=limit_memory,
                                    capture_output=True, text=True, timeout=0.3)
        except subprocess.TimeoutExpired:
            continue
        if "Response has been generated." in result.stderr:
            attempts.append((limit_kb, result.returncode, result.stderr[-1200:],
                             output.read_bytes().hex() if output.exists() else ""))
        if output.exists() and output.read_bytes() in (
                bytes.fromhex("30053003020100"),
                bytes.fromhex("3009300702010003020204")):
            assert "malloc failure" in result.stderr
            assert result.returncode == 0, result.stderr
            return
    pytest.fail("No empty timestamp status: " + repr(attempts[:6]))

from test_r1_containers import rsa_material
from test_r1_der_extensions import integer as integer_bio_ndef__BIO_new_NDEF_and3


# ---- targeted: bio_ndef__BIO_new_NDEF_and3 ----
# Exercise ASN.1 NDEF streaming through the CMS and S/MIME commands.
DATA_OID = bytes.fromhex("06092a864886f70d010701")
SIGNED_OID = bytes.fromhex("06092a864886f70d010702")


@pytest.mark.parametrize("operation,extract", [
    ("data_create", "data_out"),
    ("digest_create", "digest_verify"),
])
@pytest.mark.parametrize("format", ["DER", "PEM", "SMIME"])
def test_cms_stream_content_roundtrip(run_cli, tmp_path, operation, extract, format):
    payload = bytes(range(256)) * 40 + b"\r\nNDEF trailer\x00\xff"
    source = tmp_path / "payload.bin"
    source.write_bytes(payload)
    encoded = tmp_path / "content.cms"
    restored = tmp_path / "restored.bin"
    ok(run_cli, "cms", "-" + operation, "-stream", "-binary", "-in", source,
       "-outform", format, "-out", encoded)
    if format == "DER":
        assert encoded.read_bytes().startswith(b"\x30\x80")
        assert encoded.read_bytes().endswith(b"\x00\x00\x00\x00")
    result = ok(run_cli, "cms", "-" + extract, "-binary", "-inform", format,
                "-in", encoded, "-out", restored)
    assert restored.read_bytes() == payload
    if extract == "digest_verify":
        assert "Verification successful" in result.stderr


@pytest.mark.parametrize("command", ["cms", "smime"])
@pytest.mark.parametrize("detached", [False, True])
def test_stream_signed_content(run_cli, tmp_path, command, detached):
    key, certificate = rsa_material(run_cli, tmp_path)
    payload = b"streaming signed content\r\n" * 400
    source = tmp_path / "payload.bin"
    source.write_bytes(payload)
    encoded = tmp_path / "signed.der"
    restored = tmp_path / "restored.bin"
    ok(run_cli, command, "-sign", "-stream", "-binary", "-md", "sha256",
       "-in", source, "-signer", certificate, "-inkey", key,
       "-outform", "DER", "-out", encoded, *([] if detached else ["-nodetach"]))
    # The smime command only streams detached signatures in S/MIME format.
    if command == "smime" and detached:
        assert encoded.read_bytes().startswith(b"\x30\x82")
    else:
        assert encoded.read_bytes().startswith(b"\x30\x80")
    result = ok(run_cli, command, "-verify", "-binary", "-noverify",
                "-inform", "DER", "-in", encoded, "-out", restored,
                *(["-content", source] if detached else []))
    assert "Verification successful" in result.stderr
    assert restored.read_bytes() == payload


@pytest.mark.parametrize("command,cipher", [
    ("cms", "aes-128-cbc"),
    ("cms", "aes-128-gcm"),
    ("smime", "aes-128-cbc"),
])
@pytest.mark.parametrize("empty", [False, True])
def test_stream_encrypted_content(run_cli, tmp_path, command, cipher, empty):
    key, certificate = rsa_material(run_cli, tmp_path)
    payload = b"" if empty else bytes(range(256)) * 40
    source = tmp_path / "payload.bin"
    source.write_bytes(payload)
    encoded = tmp_path / "encrypted.der"
    restored = tmp_path / "restored.bin"
    result = run_cli(command, "-encrypt", "-stream", "-binary", "-" + cipher,
                     "-in", str(source), "-outform", "DER", "-out", str(encoded),
                     str(certificate))
    if empty and cipher == "aes-128-gcm":
        # GCM emits no final ciphertext block to start the ASN.1 BIO.
        assert result.exit_code == 6
        assert "Error writing CMS output" in result.stderr
        assert encoded.read_bytes() == b""
        return
    assert result.exit_code == 0, result.stderr
    assert encoded.read_bytes().startswith(b"\x30\x80")
    ok(run_cli, command, "-decrypt", "-binary", "-inform", "DER", "-in", encoded,
       "-recip", certificate, "-inkey", key, "-out", restored)
    assert restored.read_bytes() == payload


@pytest.mark.parametrize("operation", ["data_create", "digest_create"])
def test_empty_unencrypted_stream_rejects_unstarted_bio(run_cli, tmp_path, operation):
    source = tmp_path / "empty.bin"
    source.write_bytes(b"")
    encoded = tmp_path / "empty.der"
    result = run_cli("cms", "-" + operation, "-stream", "-binary", "-in", str(source),
                     "-outform", "DER", "-out", str(encoded))
    assert result.exit_code == 6
    assert "Error writing CMS output" in result.stderr
    assert encoded.read_bytes() == b""


@pytest.mark.parametrize("content", [
    seq(DATA_OID, exp(0, tlv(4))),
    seq(SIGNED_OID, exp(0, seq(integer_bio_ndef__BIO_new_NDEF_and3(1), aset(ALGOR), seq(DATA_OID), aset()))),
], ids=["empty-data", "detached-signed-data"])
def test_cms_restream_empty_or_detached_content(run_cli, tmp_path, content):
    source = tmp_path / "input.der"
    # cmsout reads one ASN.1 object, then streams the remaining file bytes.
    payload = b"new streaming content\r\n"
    source.write_bytes(content + payload)
    encoded = tmp_path / "restreamed.der"
    ok(run_cli, "cms", "-cmsout", "-stream", "-binary", "-inform", "DER",
       "-in", source, "-outform", "DER", "-out", encoded)
    assert encoded.read_bytes().startswith(b"\x30\x80")
    result = ok(run_cli, "cms", "-cmsout", "-print", "-inform", "DER", "-in", encoded)
    assert "pkcs7-data" in result.stdout
    assert "new streaming c" in result.stdout


@pytest.mark.parametrize("content", [
    seq(OID, exp(0, tlv(4))),  # an unknown content OID with an OCTET STRING
    seq(SIGNED_OID, exp(0, seq(integer_bio_ndef__BIO_new_NDEF_and3(1), aset(), seq(DATA_OID), aset()))),
], ids=["unsupported-content-type", "no-digest-bio"])
def test_cms_stream_preconditions_reject_content(run_cli, tmp_path, content):
    source = tmp_path / "input.der"
    source.write_bytes(content + b"payload to start the BIO")
    encoded = tmp_path / "output.der"
    # First establish that the ASN.1 container itself can be decoded.
    result = ok(run_cli, "cms", "-cmsout", "-print", "-inform", "DER", "-in", source)
    assert "CMS_ContentInfo:" in result.stdout
    result = run_cli("cms", "-cmsout", "-stream", "-binary", "-inform", "DER",
                     "-in", str(source), "-outform", "DER", "-out", str(encoded))
    assert result.exit_code == 6
    assert "Error writing CMS output" in result.stderr
    assert "i2d_ASN1_bio_stream:BUF lib" in result.stderr
    assert encoded.read_bytes() == b""


def test_stream_key_options_fail_before_prefix_encoding(run_cli, tmp_path):
    key, certificate = rsa_material(run_cli, tmp_path)
    source = tmp_path / "payload.bin"
    source.write_bytes(b"sign this streamed content\r\n" * 200)
    encoded = tmp_path / "incomplete.der"
    result = run_cli("cms", "-sign", "-stream", "-binary", "-nodetach", "-md", "sha256",
                     "-in", str(source), "-signer", str(certificate), "-inkey", str(key),
                     "-keyopt", "rsa_padding_mode:pss", "-keyopt", "rsa_pss_saltlen:500",
                     "-outform", "DER", "-out", str(encoded))
    assert result.exit_code == 6
    assert "Error writing CMS output" in result.stderr
    assert "asn1_template_ex_i2d:illegal zero content" in result.stderr
    assert encoded.read_bytes() == b""


def test_stream_signature_failure_precedes_suffix_encoding(run_cli, tmp_path):
    key = tmp_path / "small-key.pem"
    certificate = tmp_path / "small-cert.pem"
    ok(run_cli, "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:512",
       "-out", key)
    ok(run_cli, "req", "-new", "-x509", "-key", key, "-subj", "/CN=Small signer",
       "-sha256", "-out", certificate)
    source = tmp_path / "payload.bin"
    source.write_bytes(b"sign this streamed content\r\n" * 200)
    encoded = tmp_path / "incomplete.der"
    result = run_cli("cms", "-sign", "-stream", "-binary", "-nodetach", "-md", "sha512",
                     "-in", str(source), "-signer", str(certificate), "-inkey", str(key),
                     "-outform", "DER", "-out", str(encoded))
    assert result.exit_code == 6
    assert "Error writing CMS output" in result.stderr
    assert "RSA_sign:digest too big for rsa key" in result.stderr
    assert encoded.read_bytes().startswith(b"\x30\x80")
    parsed = run_cli("cms", "-cmsout", "-inform", "DER", "-in", str(encoded), "-noout")
    assert parsed.exit_code == 2
    assert "not enough data" in parsed.stderr

from test_r2_verify import write_pem as write_pem_x509_vfy__X509_cmp_timeframe_and5


# ---- targeted: x509_vfy__X509_cmp_timeframe_and5 ----
# Verification and delta-CRL behavior through the openssl executable.
@pytest.mark.parametrize("kind", ["inherited", "incompatible", "absent"])
def test_missing_dsa_parameters(run_cli, tmp_path, kind):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2)

    def dsa_key(path, complete=False):
        fields = children(pem_der(path))
        tbs = children(fields[0])
        params = seq(integer(23), integer(11), integer(2)) if complete else b""
        tbs[6] = seq(seq(bytes.fromhex("06072a8648ce380401"), params),
                     tlv(3, b"\x00" + integer(8)))
        if kind != "incompatible":
            tbs[2] = fields[1] = seq(bytes.fromhex("0609608648016503040302"))
        fields[0] = seq(*tbs)
        write_pem_x509_vfy__X509_cmp_timeframe_and5(path, seq(*fields))

    target = root[0] if kind == "absent" else leaf[0]
    dsa_key(target)
    if kind == "inherited":
        dsa_key(root[0], complete=True)
    result = run_cli("verify", "-trusted", str(root[0]), "-partial_chain",
                     "-no-CAfile", "-no-CApath", "-no-CAstore", "-auth_level", "0",
                     "-attime", NOW, str(target))
    assert result.exit_code == 2, result.stderr
    assert "decode error" in result.stderr
    assert "unable to get certs public key" in result.stderr


@pytest.mark.parametrize("after", ["20490101000000Z", "20510101000000Z"])
def test_renew_certificate_time_types(run_cli, tmp_path, after):
    path, key = cert(run_cli, tmp_path, "renew", after=after)
    renewed = tmp_path / "renewed.pem"
    ok(run_cli, "x509", "-in", path, "-key", key, "-days", "10", "-out", renewed)
    result = ok(run_cli, "x509", "-in", renewed, "-dates", "-noout", "-dateopt", "iso_8601")
    assert "notBefore=" in result.stdout and "notAfter=" in result.stdout
    assert after.encode() not in pem_der(renewed)
    verified = ok(run_cli, "verify", "-trusted", renewed, "-check_ss_sig", renewed)
    assert verified.stdout == str(renewed) + ": OK\n"


@pytest.mark.parametrize("digest", [None, "sha256", "shake128"])
def test_delta_crl_digest(run_cli, tmp_path, digest):
    root = ec_certificate(run_cli, tmp_path, "root", "P256", CA_EXT)
    base = make_crl(run_cli, tmp_path, root, name="base", md="sha256")
    newer = make_crl(run_cli, tmp_path, root, name="newer", number="02", revoked=True, md="sha256")
    delta = tmp_path / "delta.pem"
    result = run_cli("crl", "-in", str(base), "-gendelta", str(newer), "-key", str(root[1]),
                     "-out", str(delta), *(["-" + digest] if digest else []))
    if digest == "shake128":
        assert result.exit_code == 1
        assert "Error creating delta CRL" in result.stderr
        assert "digest" in result.stderr.lower()
    else:
        assert result.exit_code == 0, result.stderr
        text = ok(run_cli, "crl", "-in", delta, "-text", "-noout", "-verify", "-CAfile", root[0])
        assert "verify OK" in text.stderr
        assert "X509v3 Delta CRL Indicator: critical" in text.stdout
        assert "Serial Number: 03" in text.stdout


def test_tls_missing_issuer_continues_verification(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2)
    with tls_server(run_cli, tmp_path, leaf, root, include_chain=False) as address:
        result = run_cli("s_client", "-connect", address, "-tls1_2", "-no-CAfile", "-no-CApath",
                         "-no-CAstore", "-attime", NOW, "-verify", "5", "-ign_eof",
                         stdin="GET / HTTP/1.0\r\n\r\n", timeout=10)
    assert result.exit_code == 0, result.stderr
    assert "verify error:num=21:unable to verify the first certificate" in result.stderr
    assert "HTTP/1.0 200 ok" in result.stdout


@pytest.mark.parametrize("soft", [False, True])
def test_undecodable_issuer_key(run_cli, tmp_path, soft):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2)
    def bad_key(tbs):
        tbs[6] = seq(seq(bytes.fromhex("06032a0304")), children(tbs[6])[1])
    root = change_cert(run_cli, tmp_path, root, root, bad_key)
    if soft:
        with tls_server(run_cli, tmp_path, leaf, root, "-cipher", "DEFAULT:@SECLEVEL=0") as address:
            result = run_cli("s_client", "-connect", address, "-tls1_2", "-CAfile", str(root[0]),
                             "-no-CApath", "-no-CAstore", "-attime", NOW, "-auth_level", "0",
                             "-partial_chain", "-verify", "5", "-ign_eof", "-cipher", "DEFAULT:@SECLEVEL=0",
                             stdin="GET / HTTP/1.0\r\n\r\n", timeout=10)
        assert result.exit_code == 0, result.stderr
        assert "verify error:num=20:unable to get local issuer certificate" in result.stderr
        assert "HTTP/1.0 200 ok" in result.stdout
    else:
        result = run_cli("verify", "-trusted", str(root[0]), "-partial_chain", "-auth_level", "0",
                         "-no-CAfile", "-no-CApath", "-no-CAstore", "-attime", NOW, str(leaf[0]))
        assert result.exit_code == 2, result.stderr
        assert "error 20 at 0 depth lookup: unable to get local issuer certificate" in result.stderr


def test_delta_crl_revocation_stack_allocation_failure(run_cli, tmp_path):
    root = ec_certificate(run_cli, tmp_path, "root", "P256", CA_EXT)
    base = make_crl(run_cli, tmp_path, root, name="base", md="sha256")
    newer = make_crl(run_cli, tmp_path, root, name="newer", number="02", revoked=True, md="sha256")
    entries = seq(*(seq(integer(i + 1), tlv(23, b"250101000000Z")) for i in range(2048)))
    alter_crl(newer, lambda info: info.__setitem__(5, entries))
    fields = children(pem_der(newer))
    tbs, signature = tmp_path / "crl-tbs.der", tmp_path / "crl.sig"
    tbs.write_bytes(fields[0])
    ok(run_cli, "dgst", "-sha256", "-sign", root[1], "-out", signature, tbs)
    fields[2] = tlv(3, b"\x00" + signature.read_bytes())
    newer.write_text("-----BEGIN X509 CRL-----\n" + base64.b64encode(seq(*fields)).decode()
                     + "\n-----END X509 CRL-----\n")
    args = [str(run_cli.binary), "crl", "-in", str(base), "-gendelta", str(newer),
            "-key", str(root[1]), "-sha256", "-noout"]
    baseline = run_cli(*args[1:])
    assert baseline.exit_code == 0, baseline.stderr
    env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="1")
    seen = set()
    # This is a per-child address-space limit, equivalent to a shell ulimit.
    # Page-sized allocations make expansion of the 1,484-entry pointer array
    # fail after the revoked entry itself has been duplicated successfully.
    def limited(limit_kb):
        def limit_memory():
            resource.setrlimit(resource.RLIMIT_AS, (limit_kb * 1024,) * 2)
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        try:
            return subprocess.run(args, env=env, preexec_fn=limit_memory,
                                  capture_output=True, text=True, timeout=1)
        except subprocess.TimeoutExpired:
            return None

    # Find the memory threshold for copying all entries, so the same test
    # accommodates both the regular and the instrumented executable.
    low, high = 40000, 140000
    while high - low > 4:
        middle = ((low + high) // 8) * 4
        result = limited(middle)
        copied = result is not None and (result.returncode == 0
                  or "crypto/x509/x509_vfy.c:2791:" in result.stderr)
        if copied:
            high = middle
        else:
            low = middle
    # Each duplicate retains four pages. Stack growth after entry 1,484
    # precedes completion by 563 duplicates; allow for signing temporaries.
    center = high - 563 * 16
    for limit_kb in range(center - 512, center + 513, 4):
        result = limited(limit_kb)
        if result is None:
            continue
        if "Error creating delta CRL" in result.stderr:
            for line in result.stderr.splitlines():
                if "crypto/x509/x509_vfy.c:" in line:
                    site = line.split("crypto/x509/x509_vfy.c:", 1)[1].split(":", 1)[0]
                    seen.add(site)
                    if site == "2784":
                        assert result.returncode == 1
                        assert "malloc failure" in result.stderr
                        return
    pytest.fail("Revocation stack insertion did not fail; observed CRL errors: " + repr(seen))


def test_cmp_transition_with_undecodable_old_root(run_cli, tmp_path):
    new = cert(run_cli, tmp_path, "new", CA_EXT, seed=2, serial=2)
    old = cert(run_cli, tmp_path, "old", CA_EXT, issuer=new, seed=1, serial=1)
    transition = cert(run_cli, tmp_path, "transition", CA_EXT, issuer=old,
                      subject="/CN=new", seed=2, serial=3)
    def bad_key(tbs):
        tbs[6] = seq(seq(bytes.fromhex("06032a0304")), children(tbs[6])[1])
    old = change_cert(run_cli, tmp_path, old, new, bad_key)
    output = tmp_path / "updated.pem"
    result = run_cli("cmp", "-config", "", "-cmd", "genm", "-infotype", "rootCaCert",
                     "-use_mock_srv", "-ref", "client", "-secret", "pass:shared",
                     "-srv_ref", "server", "-srv_secret", "pass:shared", "-trusted", str(old[0]),
                     "-rsp_newwithnew", str(new[0]),
                     "-rsp_newwithold", str(transition[0]), "-newwithnew", str(output),
                     "-auth_level", "0", "-attime", NOW)
    assert result.exit_code == 1, result.stdout + result.stderr
    assert "invalid rootcakeyupdate" in result.stdout + result.stderr
    assert "decode error" in result.stdout + result.stderr
    assert not output.exists()

# ---- targeted: x509_vfy__check_cert_ocsp_resp_and11 ----
# User-facing verification, OCSP stapling, CRL, proxy, and DANE cases.
def soft_client(run_cli, address, root, *options):
    return run_cli("s_client", "-connect", address, "-tls1_3", "-CAfile", str(root[0]),
                   "-no-CApath", "-no-CAstore", "-attime", NOW, "-verify", "5",
                   "-ign_eof", *map(str, options),
                   stdin="GET / HTTP/1.0\r\n\r\n", timeout=10)


@pytest.mark.parametrize("mode,success", [("good", True), ("wrong_id", False),
                                        ("revoked", False), ("unknown", False)])
def test_stapled_response_selection(run_cli, tmp_path, mode, success):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=3)
    staple = ocsp_staple(run_cli, tmp_path, root, mode)
    # With no transmitted issuer, s_server sends the sole response unchanged.
    with tls_server(run_cli, tmp_path, leaf, root, "-status_file", staple,
                    include_chain=False) as address:
        result = tls_client(run_cli, address, "-CAfile", root[0], "-ocsp_check_leaf",
                            protocol="-tls1_3")
    assert result.exit_code == (0 if success else 1), result.stdout + result.stderr
    assert ("Verify return code: 0 (ok)" if success else "OCSP verification failed") in result.stdout + result.stderr


def test_revoked_staple_after_identity_error(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=3)
    staple = ocsp_staple(run_cli, tmp_path, root, "revoked")
    with tls_server(run_cli, tmp_path, leaf, root, "-status_file", staple) as address:
        result = soft_client(run_cli, address, root, "-verify_email", "wrong@example.test",
                             "-verify_ip", "192.0.2.9", "-ocsp_check_leaf")
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "email address mismatch" in result.stderr
    assert "IP address mismatch" in result.stderr
    assert "HTTP/1.0 200 ok" in result.stdout


def test_ocsp_unknown_falls_back_to_leaf_crl(run_cli, tmp_path):
    root, middle, leaf = chain(run_cli, tmp_path)
    crl = make_crl(run_cli, tmp_path, middle)
    staple = ocsp_staple(run_cli, tmp_path, middle, "unknown")
    # Check all OCSP entries but only the leaf CRL: at depth one no fallback applies.
    with tls_server(run_cli, tmp_path, leaf, middle, "-status_file", staple) as address:
        result = soft_client(run_cli, address, root, "-ocsp_check_all", "-crl_check", "-CRL", crl)
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "OCSP verification failed" in result.stderr
    assert "HTTP/1.0 200 ok" in result.stdout


def test_ocsp_missing_issuer_with_reporting_callback(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=3)
    with tls_server(run_cli, tmp_path, leaf, root, include_chain=False) as address:
        result = run_cli("s_client", "-connect", address, "-tls1_3", "-no-CAfile",
                         "-no-CApath", "-no-CAstore", "-verify", "5", "-ocsp_check_all",
                         "-attime", NOW, "-ign_eof", stdin="GET / HTTP/1.0\r\n\r\n", timeout=10)
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "unable to verify the first certificate" in result.stderr
    assert "OCSP verification failed" in result.stderr
    assert "HTTP/1.0 200 ok" in result.stdout


@pytest.mark.parametrize("mode,message", [("future", "CRL is not yet valid"),
                                          ("expired", "CRL has expired"),
                                          ("bad_signature", "CRL signature failure")])
def test_strict_crl_rejections(run_cli, tmp_path, mode, message):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=3)
    crl = make_crl(run_cli, tmp_path, root,
                   last="20310101000000Z" if mode == "future" else "20250101000000Z",
                   next="20290101000000Z" if mode == "expired" else "20400101000000Z")
    if mode == "bad_signature":
        damaged = tmp_path / "damaged.pem"
        ok(run_cli, "crl", "-in", crl, "-badsig", "-out", damaged)
        crl = damaged
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore",
                     "-attime", NOW, "-crl_check", "-CRLfile", str(crl), str(leaf[0]))
    assert result.exit_code == 2, result.stderr
    assert message in result.stderr


def test_certificate_and_crl_time_checks_disabled(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2,
                before="20000101000000Z", after="20010101000000Z")
    crl = make_crl(run_cli, tmp_path, root, last="20000101000000Z", next="20010101000000Z")
    result = ok(run_cli, "verify", "-CAfile", root[0], "-no-CApath", "-no-CAstore",
                "-no_check_time", "-crl_check", "-CRLfile", crl, leaf[0])
    assert result.stdout == str(leaf[0]) + ": OK\n"


@pytest.mark.parametrize("valid", [False, True])
def test_proxy_subject_with_reporting_callback(run_cli, tmp_path, valid):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    signer = cert(run_cli, tmp_path, "signer", LEAF_EXT + "subjectKeyIdentifier=hash\n", issuer=root,
                  seed=2, serial=2, subject="/CN=signer")
    proxy = cert(run_cli, tmp_path, "proxy", "proxyCertInfo=critical,language:id-ppl-inheritAll\n" + AKID,
                 issuer=signer, seed=3, serial=3,
                 subject="/CN=" + ("signer" if valid else "other") + "/CN=proxy")
    bundle = tmp_path / "chain.pem"
    bundle.write_bytes(signer[0].read_bytes() + root[0].read_bytes())
    with tls_server(run_cli, tmp_path, proxy, (bundle, root[1])) as address:
        result = soft_client(run_cli, address, root, "-allow_proxy_certs")
    assert result.exit_code == 0, result.stdout + result.stderr
    assert ("proxy subject name violation" in result.stderr) == (not valid)
    assert "HTTP/1.0 200 ok" in result.stdout


def test_constraints_after_reported_name_error(run_cli, tmp_path):
    root, middle, leaf = chain(run_cli, tmp_path,
        root_extra="nameConstraints=critical,permitted;DNS:.example.test\n",
        leaf_extra="subjectAltName=DNS:outside.test\n")
    bundle = tmp_path / "chain.pem"
    bundle.write_bytes(middle[0].read_bytes() + root[0].read_bytes())
    with tls_server(run_cli, tmp_path, leaf, (bundle, root[1])) as address:
        result = soft_client(run_cli, address, root)
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "permitted subtree violation" in result.stderr
    assert "HTTP/1.0 200 ok" in result.stdout


@pytest.mark.parametrize("mode", ["ta", "pkix", "direct"])
def test_dane_trust_transitions(run_cli, tmp_path, mode):
    root, middle, leaf = chain(run_cli, tmp_path, leaf_extra="subjectAltName=DNS:example.test\n")
    bundle = tmp_path / "chain.pem"
    bundle.write_bytes(middle[0].read_bytes() + root[0].read_bytes())
    records = [record(middle, 2)] if mode == "ta" else [record(middle, 2, wrong=True), record(leaf, 1)]
    options = ["-dane_tlsa_domain", "example.test", "-CAfile", leaf[0] if mode == "direct" else root[0]]
    if mode == "direct":
        options += ["-partial_chain"]
    for rr in records:
        options += ["-dane_tlsa_rrdata", rr]
    with tls_server(run_cli, tmp_path, leaf, (bundle, root[1])) as address:
        result = tls_client(run_cli, address, *options)
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "Verify return code: 0 (ok)" in result.stdout
    assert ("matched the TA certificate at depth 1" if mode == "ta" else
            "matched the EE certificate at depth 0") in result.stdout


@pytest.mark.parametrize("mode,message", [("future", "CRL is not yet valid"),
                                          ("expired", "CRL has expired")])
def test_crl_time_error_accepted_by_tls_callback(run_cli, tmp_path, mode, message):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=3)
    crl = make_crl(run_cli, tmp_path, root,
                   last="20310101000000Z" if mode == "future" else "20250101000000Z",
                   next="20290101000000Z" if mode == "expired" else "20400101000000Z")
    with tls_server(run_cli, tmp_path, leaf, root) as address:
        result = soft_client(run_cli, address, root, "-crl_check", "-CRL", crl)
    assert result.exit_code == 0, result.stdout + result.stderr
    assert message in result.stderr
    assert "HTTP/1.0 200 ok" in result.stdout


@pytest.mark.parametrize("mode,message", [("future", "CRL is not yet valid"),
                                          ("expired", "CRL has expired")])
def test_tls_aborts_on_crl_time_error(run_cli, tmp_path, mode, message):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=3)
    crl = make_crl(run_cli, tmp_path, root,
                   last="20310101000000Z" if mode == "future" else "20250101000000Z",
                   next="20290101000000Z" if mode == "expired" else "20400101000000Z")
    with tls_server(run_cli, tmp_path, leaf, root) as address:
        result = tls_client(run_cli, address, "-CAfile", root[0], "-crl_check", "-CRL", crl,
                            protocol="-tls1_3")
    assert result.exit_code == 1, result.stdout + result.stderr
    assert message in result.stderr


def test_bad_delta_crl_signature(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=3)
    base = make_crl(run_cli, tmp_path, root, name="base", number="01",
                    extra="freshestCRL=URI:http://example.test/delta\n")
    delta = make_crl(run_cli, tmp_path, root, name="delta", number="02",
                     extra="2.5.29.27=critical,ASN1:INTEGER:1\n")
    damaged = tmp_path / "damaged.pem"
    ok(run_cli, "crl", "-in", delta, "-badsig", "-out", damaged)
    bundle = tmp_path / "crls.pem"
    bundle.write_bytes(base.read_bytes() + damaged.read_bytes())
    result = run_cli("verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore",
                     "-attime", NOW, "-crl_check", "-use_deltas", "-CRLfile", str(bundle), str(leaf[0]))
    assert result.exit_code == 2, result.stderr
    assert "CRL signature failure" in result.stderr


def test_dane_store_anchor_is_not_a_dane_ta_match(run_cli, tmp_path):
    root, middle, leaf = chain(run_cli, tmp_path, leaf_extra="subjectAltName=DNS:example.test\n")
    with tls_server(run_cli, tmp_path, leaf, middle, include_chain=False) as address:
        result = tls_client(run_cli, address, "-CAfile", middle[0], "-dane_tlsa_domain", "example.test",
                            "-dane_tlsa_rrdata", record(middle, 2),
                            "-dane_tlsa_rrdata", record(leaf, 1))
    assert result.exit_code == 1, result.stdout + result.stderr
    assert "unable to get issuer certificate" in result.stderr


def test_untrusted_store_certificate_without_partial_chain(run_cli, tmp_path):
    root, middle, leaf = chain(run_cli, tmp_path)
    result = run_cli("verify", "-CAfile", str(middle[0]), "-no-CApath", "-no-CAstore",
                     "-attime", NOW, str(leaf[0]))
    assert result.exit_code == 2, result.stderr
    assert "unable to get issuer certificate" in result.stderr


def test_intermediate_staple_without_leaf_staple(run_cli, tmp_path):
    root, middle, leaf = chain(run_cli, tmp_path)
    # The intermediate has serial 2. Use a responder request for that certificate.
    request = tmp_path / "request.der"
    ok(run_cli, "ocsp", "-issuer", root[0], "-cert", middle[0], "-no_nonce", "-reqout", request)
    index = tmp_path / "index.txt"
    index.write_text("V\t490101000000Z\t\t02\tunknown\t/CN=middle\n")
    response = tmp_path / "intermediate.der"
    ok(run_cli, "ocsp", "-reqin", request, "-index", index, "-CA", root[0],
        "-rsigner", root[0], "-rkey", root[1], "-respout", response, "-ndays", "1")
    bundle = tmp_path / "chain.pem"
    bundle.write_bytes(middle[0].read_bytes() + root[0].read_bytes())
    with tls_server(run_cli, tmp_path, leaf, (bundle, root[1]), "-status_all", "-status_file", response) as address:
        result = tls_client(run_cli, address, "-CAfile", root[0], "-ocsp_check_all", protocol="-tls1_3")
    assert result.exit_code == 1, result.stdout + result.stderr
    assert "OCSP verification failed" in result.stderr


def test_cmp_ca_certificates_without_time_parameters(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    output = tmp_path / "ca-certs.pem"
    result = run_cli("cmp", "-config", "", "-cmd", "genm", "-infotype", "caCerts", "-use_mock_srv",
                     "-ref", "client", "-secret", "pass:shared", "-srv_ref", "server",
                     "-srv_secret", "pass:shared", "-rsp_capubs", str(root[0]), "-cacertsout", str(output))
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "received GENP" in result.stdout + result.stderr
    assert output.read_bytes() == root[0].read_bytes()


def test_dane_pkix_ta_does_not_match_a_depth_zero_peer(run_cli, tmp_path):
    peer = cert(run_cli, tmp_path, "peer", CA_EXT + "subjectAltName=DNS:example.test\n")
    with tls_server(run_cli, tmp_path, peer, peer, include_chain=False) as address:
        result = tls_client(run_cli, address, "-CAfile", peer[0], "-dane_tlsa_domain", "example.test",
                            "-dane_tlsa_rrdata", record(peer, 0))
    assert result.exit_code == 1, result.stdout + result.stderr
    assert "no matching DANE TLSA records" in result.stderr


def test_crl_retrieved_from_store_after_unusable_local_crl(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=3)
    wrong = cert(run_cli, tmp_path, "other", CA_EXT, seed=3)
    local = make_crl(run_cli, tmp_path, wrong, name="local")
    valid = make_crl(run_cli, tmp_path, root, name="valid")
    store = tmp_path / "store"
    store.mkdir()
    (store / "crl.pem").write_bytes(valid.read_bytes())
    ok(run_cli, "rehash", store)
    result = ok(run_cli, "verify", "-CAfile", root[0], "-CApath", store, "-no-CAstore",
                "-CRLfile", local, "-crl_check", "-attime", NOW, leaf[0])
    assert result.stdout == str(leaf[0]) + ": OK\n"


def test_equal_scoring_crl_scope_mismatch_in_store(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=3)
    extra = "issuingDistributionPoint=critical,onlyCA:TRUE\n"
    local = make_crl(run_cli, tmp_path, root, name="local", extra=extra)
    stored = make_crl(run_cli, tmp_path, root, name="stored", number="02", extra=extra)
    store = tmp_path / "store"
    store.mkdir()
    (store / "crl.pem").write_bytes(stored.read_bytes())
    ok(run_cli, "rehash", store)
    result = run_cli("verify", "-CAfile", str(root[0]), "-CApath", str(store), "-no-CAstore",
                     "-CRLfile", str(local), "-crl_check", "-attime", NOW, str(leaf[0]))
    assert result.exit_code == 2, result.stderr
    assert "different CRL scope" in result.stderr


def test_indirect_crl_path_rechecks_identity_and_skips_ocsp(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    crl_issuer = cert(run_cli, tmp_path, "crl-issuer",
        CA_EXT + AKID + "subjectAltName=DNS:example.test\n", issuer=root,
        seed=2, serial=2, subject="/CN=root")
    points = "crlDistributionPoints=point\n[point]\nCRLissuer=dirName:issuer\n[issuer]\nCN=root\n"
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT + "subjectAltName=DNS:example.test\n" + points,
                issuer=root, seed=3, serial=3)
    crl = make_crl(run_cli, tmp_path, crl_issuer,
                   extra="authorityKeyIdentifier=keyid:always,issuer:always\n"
                         "issuingDistributionPoint=critical,indirectCRL:TRUE\n")
    bundle = tmp_path / "chain.pem"
    bundle.write_bytes(root[0].read_bytes() + crl_issuer[0].read_bytes())
    with tls_server(run_cli, tmp_path, leaf, (bundle, root[1])) as address:
        result = soft_client(run_cli, address, root, "-verify_hostname", "example.test",
                             "-ocsp_check_leaf", "-crl_check", "-extended_crl", "-CRL", crl)
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "Verified peername: example.test" in result.stdout
    assert "Verify return code: 0 (ok)" in result.stdout
    assert "HTTP/1.0 200 ok" in result.stdout


def test_dane_rechecks_pkix_trust_at_successive_anchors(run_cli, tmp_path):
    root, middle, leaf = chain(run_cli, tmp_path, leaf_extra="subjectAltName=DNS:example.test\n")
    trusted_middle = tmp_path / "trusted-middle.pem"
    ok(run_cli, "x509", "-in", middle[0], "-addtrust", "serverAuth", "-trustout", "-out", trusted_middle)
    trust = tmp_path / "trust.pem"
    trust.write_bytes(trusted_middle.read_bytes() + root[0].read_bytes())
    with tls_server(run_cli, tmp_path, leaf, middle, include_chain=False) as address:
        result = tls_client(run_cli, address, "-CAfile", trust, "-dane_tlsa_domain", "example.test",
                            "-dane_tlsa_rrdata", record(root, 0, wrong=True))
    assert result.exit_code == 1, result.stdout + result.stderr
    assert "no matching DANE TLSA records" in result.stderr


def test_proxy_name_duplication_under_memory_pressure(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    signer = cert(run_cli, tmp_path, "signer", LEAF_EXT + "subjectKeyIdentifier=hash\n",
                  issuer=root, seed=2, serial=2)
    name = seq(aset(seq(bytes.fromhex("060355040a"), tlv(12, b"A" * (512 * 1024)))),
               aset(seq(CN, tlv(12, b"signer"))))
    signer = change_cert(run_cli, tmp_path, signer, root, lambda tbs: tbs.__setitem__(5, name))
    renamed = tmp_path / "large-signer.pem"
    signer[0].rename(renamed)
    signer = renamed, signer[1]
    proxy = cert(run_cli, tmp_path, "proxy", "proxyCertInfo=critical,language:id-ppl-inheritAll\n" + AKID,
                 issuer=signer, seed=3, serial=3, subject="/CN=signer/CN=proxy")
    proxy_name = seq(*children(name), aset(seq(CN, tlv(12, b"proxy"))))
    proxy = change_cert(run_cli, tmp_path, proxy, signer, lambda tbs: tbs.__setitem__(5, proxy_name))
    args = [str(run_cli.binary), "verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore",
            "-untrusted", str(signer[0]), "-attime", NOW, "-allow_proxy_certs", str(proxy[0])]
    baseline = run_cli(*args[1:])
    assert baseline.exit_code == 0, baseline.stderr
    env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="131072", MALLOC_TRIM_THRESHOLD_="0",
               MALLOC_TOP_PAD_="0", GLIBC_TUNABLES="glibc.malloc.tcache_count=0")
    seen = set()
    for kib in range(14000, 70001, 128):
        def limit_memory():
            resource.setrlimit(resource.RLIMIT_AS, (kib * 1024,) * 2)
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        try:
            result = subprocess.run(args, env=env, preexec_fn=limit_memory,
                                    capture_output=True, text=True, timeout=2)
        except subprocess.TimeoutExpired:
            continue
        if "crypto/x509/x509_vfy.c:846:" in result.stderr:
            assert result.returncode == 2
            assert "check_name_constraints:ASN1 lib" in result.stderr
            return
        seen.add(result.returncode)
    pytest.fail("Proxy duplication did not fail at the requested check; exit codes: " + repr(seen))


@pytest.mark.parametrize("encoded_cn", [tlv(3, b"\x00server.example.test"), seq(tlv(12, b"server.example.test"))])
def test_cmp_constraint_cn_that_cannot_convert_to_utf8(run_cli, tmp_path, encoded_cn):
    root = cert(run_cli, tmp_path, "root", CA_EXT + "nameConstraints=permitted;DNS:.example.test\n")
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT + "subjectAltName=DNS:server.example.test\n",
                issuer=root, seed=2, serial=3)
    leaf = change_cert(run_cli, tmp_path, leaf, root,
                       lambda tbs: tbs.__setitem__(5, seq(aset(seq(CN, encoded_cn)))))
    with tls_server(run_cli, tmp_path, leaf, root) as address:
        result = run_cli("cmp", "-config", "", "-cmd", "genm", "-ref", "client", "-secret", "pass:secret",
            "-server", address, "-tls_used", "-tls_trusted", str(root[0]), "-tls_host", "server.example.test",
            "-attime", NOW, "-msg_timeout", "2", "-no_proxy", "127.0.0.1", timeout=10)
    assert result.exit_code == 1, result.stdout + result.stderr
    assert "certificate verify failed" in result.stdout + result.stderr


def test_ocsp_digest_without_legacy_nid(run_cli, tmp_path, monkeypatch):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2, serial=3)
    config = tmp_path / "openssl.cnf"
    config.write_text("openssl_conf=init\n[init]\noid_section=oids\n[oids]\nKECCAK-256=1.2.3.4.100\n")
    monkeypatch.setenv("OPENSSL_CONF", str(config))
    root_fields = children(children(pem_der(root[0]))[0])
    name = root_fields[5]
    public = contents(children(root_fields[6])[1])[1:]
    def digest(value, label):
        source, output = tmp_path / (label + ".der"), tmp_path / (label + ".hash")
        source.write_bytes(value)
        ok(run_cli, "dgst", "-KECCAK-256", "-binary", "-out", output, source)
        return output.read_bytes()
    identifier = seq(seq(tlv(6, bytes.fromhex("2a030464")), tlv(5)),
                     tlv(4, digest(name, "name")), tlv(4, digest(public, "public")), integer(3))
    single = seq(identifier, tlv(0x80), tlv(24, b"20200101000000Z"),
                 exp(0, tlv(24, b"20490101000000Z")))
    data = seq(exp(1, name), tlv(24, b"20200101000000Z"), seq(single))
    source, signature = tmp_path / "ocsp-tbs.der", tmp_path / "ocsp.sig"
    source.write_bytes(data)
    ok(run_cli, "pkeyutl", "-sign", "-rawin", "-inkey", root[1], "-in", source, "-out", signature)
    basic = seq(data, seq(bytes.fromhex("06032b6570")), tlv(3, b"\x00" + signature.read_bytes()))
    response = tmp_path / "keccak-ocsp.der"
    response.write_bytes(seq(tlv(10, b"\x00"), exp(0,
        seq(bytes.fromhex("06092b0601050507300101"), tlv(4, basic)))))
    with tls_server(run_cli, tmp_path, leaf, root, "-status_file", response, include_chain=False) as address:
        result = run_cli("s_client", "-connect", address, "-tls1_3", "-CAfile", str(root[0]),
                         "-no-CApath", "-no-CAstore", "-attime", NOW, "-verify_return_error",
                         "-ocsp_check_leaf", "-ign_eof", stdin="GET / HTTP/1.0\r\n\r\n",
                         env={"OPENSSL_CONF": str(config)}, timeout=10)
    assert result.exit_code == 1, result.stdout + result.stderr
    assert "OCSP verification failed" in result.stderr

import hashlib
import hmac


# ---- targeted: d2i_pr__d2i_PrivateKey_decoder_and2 ----
# Private-key decoding through PEM trust bundles and CLI key loading.
def pem_d2i_pr__d2i_PrivateKey_decoder_and2(label, der):
    return (f"-----BEGIN {label}-----\n"
            + base64.b64encode(der).decode()
            + f"\n-----END {label}-----\n")


RSA_PKCS8 = base64.b64decode("".join(RSA_KEY.splitlines()[1:-1]))
RSA_TRADITIONAL = contents(children(RSA_PKCS8)[2])
ED25519_PKCS8 = bytes.fromhex("302e020100300506032b657004220420") + bytes([1]) * 32


@pytest.mark.parametrize("label,der,legacy,valid", [
    ("RSA PRIVATE KEY", RSA_TRADITIONAL, False, True),
    ("PRIVATE KEY", ED25519_PKCS8, False, True),
    ("RSA PRIVATE KEY", RSA_TRADITIONAL, True, True),
    ("PRIVATE KEY", RSA_PKCS8, True, True),
    ("ED25519 PRIVATE KEY", ED25519_PKCS8, True, False),
    ("RSA PRIVATE KEY", seq(), False, False),
    ("EC PRIVATE KEY", seq(), True, False),
    ("HMAC PRIVATE KEY", seq(), True, False),
    ("UNKNOWN PRIVATE KEY", seq(), False, False),
    ("PRIVATE KEY", seq(integer(2), seq(bytes.fromhex("06032b6570")),
                        tlv(4, tlv(4, bytes(32)))), False, False),
    ("PRIVATE KEY", seq(integer(2**64), seq(bytes.fromhex("06032b6570")),
                        tlv(4, tlv(4, bytes(32)))), False, False),
], ids=["rsa", "ed25519", "legacy-rsa", "legacy-pkcs8", "legacy-ed25519",
        "empty-rsa", "empty-ec", "hmac", "unknown", "bad-version", "huge-version"])
def test_private_key_in_trust_bundle(run_cli, tmp_path, label, der, legacy, valid):
    certificate, _ = cert(run_cli, tmp_path, "anchor")
    bundle = tmp_path / "bundle.pem"
    bundle.write_text(pem_d2i_pr__d2i_PrivateKey_decoder_and2(label, der) + certificate.read_text())
    # The base provider has serialization but no key management, forcing
    # legacy decoding for private keys embedded in the certificate bundle.
    options = ["-provider", "base"] if legacy else []
    result = run_cli("crl2pkcs7", "-nocrl", "-certfile", str(bundle), *options)
    if valid:
        assert result.exit_code == 0, result.stdout + result.stderr
        assert result.stdout.startswith("-----BEGIN PKCS7-----\n")
        container = tmp_path / "container.pem"
        container.write_text(result.stdout)
        printed = run_cli("pkcs7", "-in", str(container), "-print_certs", "-quiet")
        assert printed.exit_code == 0, printed.stderr
        assert printed.stdout.strip() == certificate.read_text().strip()
    else:
        assert result.exit_code == 1, result.stdout + result.stderr
        assert "error reading the file, " + str(bundle) in result.stderr
        assert "asn1" in result.stderr.lower()


@pytest.mark.parametrize("valid", [True, False], ids=["legacy-key", "invalid-key"])
def test_timestamp_loads_legacy_signing_key(run_cli, tmp_path, valid):
    source = tmp_path / "source.pem"
    source.write_text(RSA_KEY)
    signer = tmp_path / "signer.pem"
    request_config = tmp_path / "request.cnf"
    request_config.write_text("[req]\ndistinguished_name=dn\n[dn]\n")
    ok(run_cli, "req", "-new", "-x509", "-key", source, "-subj", "/CN=TSA",
       "-config", request_config, "-addext", "extendedKeyUsage=critical,timeStamping",
       "-out", signer)
    key = tmp_path / "signing-key.pem"
    fields = children(RSA_TRADITIONAL)
    fields[3] = integer(2**1100)
    key.write_text(pem_d2i_pr__d2i_PrivateKey_decoder_and2("RSA PRIVATE KEY", seq(*fields) if valid else seq()))
    config = tmp_path / "tsa.cnf"
    config.write_text("[tsa]\ndefault_tsa=server\n[server]\n"
                      f"serial={tmp_path / 'serial'}\nsigner_cert={signer}\nsigner_key={key}\n")
    query = tmp_path / "query.der"
    query.write_bytes(b"")
    result = run_cli("ts", "-reply", "-config", str(config), "-queryfile", str(query))
    assert result.exit_code == 1, result.stdout + result.stderr
    assert "Response is not generated" in result.stderr
    if valid:
        # Key loading succeeded and configuration advanced to default_policy.
        assert "server::default_policy" in result.stderr
        assert "cannot load private key" not in result.stderr.lower()
    else:
        assert "cannot load private key" in result.stderr.lower()
        assert "server::default_policy" not in result.stderr


def test_cmp_decrypts_legacy_pkcs8_key(run_cli, tmp_path):
    """Read a password-protected CMP reply carrying an RSA EncryptedValue."""
    key = tmp_path / "recipient.pem"
    key.write_text(RSA_KEY)
    config = tmp_path / "req.cnf"
    config.write_text("[req]\ndistinguished_name=dn\n[dn]\n")
    certificate = tmp_path / "issued.pem"
    ok(run_cli, "req", "-new", "-x509", "-key", key, "-subj", "/CN=issued",
       "-config", config, "-out", certificate)
    cert_der = base64.b64decode("".join(certificate.read_text().splitlines()[1:-1]))

    # The old rsa OID maps to the legacy RSA method but is not accepted by
    # the provider's PKCS#8 decoder, which expects rsaEncryption.
    private_key = seq(integer(0), seq(bytes.fromhex("060455080101"), tlv(5)),
                      tlv(4, RSA_TRADITIONAL))
    plaintext = tmp_path / "private.der"
    plaintext.write_bytes(private_key + bytes((-len(private_key)) % 16))
    secret_key = tmp_path / "aes.key"
    secret_key.write_bytes(bytes([1]) * 16)
    wrapped = tmp_path / "wrapped-key.bin"
    ciphertext = tmp_path / "ciphertext.bin"
    ok(run_cli, "pkeyutl", "-encrypt", "-inkey", key, "-in", secret_key, "-out", wrapped)
    ok(run_cli, "enc", "-aes-128-cbc", "-nopad", "-K", "01" * 16, "-iv", "02" * 16,
       "-in", plaintext, "-out", ciphertext)
    encrypted_value = seq(
        tlv(0xa1, bytes.fromhex("0609608648016503040102") + tlv(4, bytes([2]) * 16)),
        tlv(0x82, b"\x00" + wrapped.read_bytes()),
        tlv(3, b"\x00" + ciphertext.read_bytes()))
    certified_key_pair = seq(exp(0, cert_der), exp(0, encrypted_value))
    body = exp(1, seq(seq(seq(integer(0), seq(integer(0)), certified_key_pair))))
    salt = b"decoder-test-salt"
    sha256 = seq(bytes.fromhex("0609608648016503040201"), tlv(5))
    hmac_sha256 = seq(bytes.fromhex("06082a864886f70d0209"), tlv(5))
    parameters = seq(tlv(4, salt), sha256, integer(1000), hmac_sha256)
    protection_algorithm = seq(bytes.fromhex("06092a864886f67d07420d"), parameters)
    header = seq(integer(2), exp(4, seq()), exp(4, seq()), exp(1, protection_algorithm),
                 exp(2, tlv(4, b"server")), exp(4, tlv(4, bytes([3]) * 16)),
                 exp(5, tlv(4, bytes([4]) * 16)), exp(6, tlv(4, bytes([5]) * 16)))
    mac_key = b"shared" + salt
    for _ in range(1000):
        mac_key = hashlib.sha256(mac_key).digest()
    mac = hmac.new(mac_key, seq(header, body), hashlib.sha256).digest()
    response = tmp_path / "response.der"
    response.write_bytes(seq(header, body, exp(0, tlv(3, b"\x00" + mac))))
    key_out = tmp_path / "received-key.pem"
    cert_out = tmp_path / "received-cert.pem"
    result = run_cli("cmp", "-config", "", "-cmd", "ir", "-centralkeygen",
                     "-ref", "client", "-secret", "pass:shared", "-key", str(key),
                     "-subject", "/CN=issued", "-rspin", str(response),
                     "-out_trusted", str(certificate), "-newkeyout", str(key_out),
                     "-certout", str(cert_out), "-disable_confirm")
    assert result.exit_code == 0, result.stdout + result.stderr
    assert cert_out.read_bytes() == certificate.read_bytes()
    actual = tmp_path / "received-key.der"
    ok(run_cli, "pkey", "-in", key_out, "-outform", "DER", "-out", actual)
    assert actual.read_bytes() == RSA_PKCS8


@pytest.mark.parametrize("provider", ["default", "base"])
def test_private_key_decoding_under_memory_limit(run_cli, tmp_path, provider):
    key = tmp_path / "keys.pem"
    key.write_text(pem_d2i_pr__d2i_PrivateKey_decoder_and2("RSA PRIVATE KEY", RSA_TRADITIONAL) * 4)
    env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="1",
               MALLOC_TOP_PAD_="0", MALLOC_ARENA_MAX="1")
    failures = []
    limits = range(29000, 32001, 4) if provider == "default" else range(27000, 30001, 4)
    for limit_kb in limits:
        def limit_memory():
            resource.setrlimit(resource.RLIMIT_AS, (limit_kb * 1024,) * 2)

        try:
            result = subprocess.run([str(run_cli.binary), "crl2pkcs7", "-nocrl",
                                     "-certfile", str(key), "-provider", provider],
                                    env=env, preexec_fn=limit_memory,
                                    capture_output=True, text=True, timeout=1)
        except subprocess.TimeoutExpired:
            continue
        if provider == "default":
            reached = "crypto/encode_decode/decoder_pkey.c:" in result.stderr
        else:
            reached = "crypto/asn1/d2i_pr.c:106:" in result.stderr
        if reached:
            assert result.returncode == 1, result.stderr
            assert "malloc failure" in result.stderr
            assert "error reading the file, " + str(key) in result.stderr
            assert result.stdout == ""
            print("D2I_MEMORY_REACHED", provider, limit_kb)
            return
        failures.append((limit_kb, result.returncode, result.stderr[-300:]))
    pytest.fail("No targeted allocation failure: " + repr(failures[-5:]))

import re


# ---- targeted: x509_vfy__X509_build_chain_and6 ----
# CLI coverage of certificate chain construction and security checks.
@contextmanager
def raw_key_server(run_cli, directory, leaf):
    log = directory / "server.log"
    with log.open("wb") as output:
        process = subprocess.Popen([str(run_cli.binary), "s_server", "-accept", "127.0.0.1:0",
                                    "-cert", str(leaf[0]), "-key", str(leaf[1]),
                                    "-enable_server_rpk", "-www", "-naccept", "10000"],
                                   stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 10
            while True:
                data = log.read_bytes()
                address = re.search(rb"ACCEPT (127\.0\.0\.1:\d+)", data)
                if address:
                    break
                assert process.poll() is None and time.monotonic() < deadline, data.decode(errors="replace")
                time.sleep(0.01)
            yield address[1].decode()
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


@pytest.mark.parametrize("level,code,message", [
    ("0", 0, ": OK"),
    ("1", 2, "CA signature digest algorithm too weak"),
])
def test_verify_sha1_signature_security_level(run_cli, tmp_path, level, code, message):
    root = ec_certificate(run_cli, tmp_path, "root", "P256", CA_EXT)
    leaf = ec_certificate(run_cli, tmp_path, "leaf", "P256", LEAF_EXT,
                          issuer=root, digest="sha1")
    result = run_cli("verify", "-no-CApath", "-no-CAstore", "-CAfile", str(root[0]),
                     "-attime", NOW, "-auth_level", level, str(leaf[0]))
    assert result.exit_code == code, result.stdout + result.stderr
    assert message in result.stdout + result.stderr


@pytest.mark.parametrize("trusted", [False, True])
def test_cmp_builds_signer_and_enrolled_chains(run_cli, tmp_path, trusted):
    root, middle, leaf = chain(run_cli, tmp_path)
    signer = tmp_path / "signer-chain.pem"
    signer.write_bytes(leaf[0].read_bytes() + middle[0].read_bytes() + root[0].read_bytes())
    response_chain = tmp_path / "response-chain.pem"
    response_chain.write_bytes(middle[0].read_bytes() + root[0].read_bytes())
    enrolled = tmp_path / "enrolled.pem"
    built_chain = tmp_path / "built-chain.pem"
    options = ["-own_trusted", str(root[0])] if trusted else []
    result = run_cli("cmp", "-config", "", "-cmd", "ir", "-use_mock_srv",
                     "-ref", "client", "-secret", "pass:shared",
                     "-srv_ref", "server", "-srv_secret", "pass:shared",
                     "-cert", str(signer), "-key", str(leaf[1]),
                     "-newkey", str(leaf[1]), "-subject", "/CN=leaf",
                     "-rsp_cert", str(leaf[0]), "-rsp_extracerts", str(response_chain),
                     "-attime", NOW, "-certout", str(enrolled),
                     "-chainout", str(built_chain), *options)
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "received PKICONF" in result.stdout + result.stderr
    assert enrolled.read_bytes() == leaf[0].read_bytes()
    assert built_chain.read_bytes() == middle[0].read_bytes()


def test_cmp_server_without_signer_cannot_wrap_private_key(run_cli, tmp_path):
    root = ec_certificate(run_cli, tmp_path, "root", "P256", CA_EXT)
    leaf = ec_certificate(run_cli, tmp_path, "leaf", "P256", LEAF_EXT, issuer=root)
    result = run_cli("cmp", "-config", "", "-cmd", "ir", "-use_mock_srv",
                     "-cert", str(leaf[0]), "-key", str(leaf[1]),
                     "-trusted", str(root[0]), "-untrusted", str(root[0]),
                     "-srv_ref", "server", "-srv_secret", "pass:shared",
                     "-srv_trusted", str(root[0]), "-attime", NOW,
                     "-centralkeygen", "-newkeyout", str(tmp_path / "received.key"),
                     "-subject", "/CN=leaf",
                     "-rsp_cert", str(leaf[0]), "-rsp_key", str(leaf[1]),
                     "-certout", str(tmp_path / "enrolled.pem"), "-verbosity", "8")
    assert result.exit_code == 1, result.stdout + result.stderr
    assert "could not build chain for own CMP signer cert" in result.stdout + result.stderr
    assert "passed a null parameter" in result.stdout + result.stderr


def memory_limited(run_cli, kib, args, mmap=True, stdin=""):
    def limit():
        hard = resource.getrlimit(resource.RLIMIT_AS)[1]
        resource.setrlimit(resource.RLIMIT_AS, (kib * 1024, hard))

    env = {**os.environ, "MALLOC_ARENA_MAX": "1", "MALLOC_TOP_PAD_": "0",
           "GLIBC_TUNABLES": "glibc.malloc.tcache_count=0"}
    if mmap:
        env["MALLOC_MMAP_THRESHOLD_"] = "1"
    with subprocess.Popen([str(run_cli.binary), *map(str, args)], env=env,
                          preexec_fn=limit, text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, stdin=subprocess.PIPE) as process:
        try:
            stdout, stderr = process.communicate(stdin, timeout=0.15)
        except subprocess.TimeoutExpired:
            # Release the limit so allocation-error reporting can finish.
            try:
                hard = resource.prlimit(process.pid, resource.RLIMIT_AS)[1]
                resource.prlimit(process.pid, resource.RLIMIT_AS, (hard, hard))
            except ProcessLookupError:
                pass
            try:
                stdout, stderr = process.communicate(timeout=1)
            except subprocess.TimeoutExpired:
                process.kill()
                stdout, stderr = process.communicate()
        return subprocess.CompletedProcess(args, process.returncode, stdout, stderr)


def memory_sweep(run_cli, args, low, high, stdin=""):
    results = []
    previous = None
    previous_limit = low
    successes = 0
    for kib in range(low, high + 1, 128):
        result = memory_limited(run_cli, kib, args, stdin=stdin)
        outcome = ((0,) if result.returncode == 0 else
                   (result.returncode,
                    re.sub(r"[0-9A-Fa-f]{8,}", "HEX", result.stdout[-200:]),
                    re.sub(r"[0-9A-Fa-f]{8,}", "HEX", result.stderr[-200:])))
        if previous is not None and (previous != outcome
                                     or "unspecified certificate verification error" in result.stderr
                                     or "CRL path validation error" in result.stderr
                                     or "build chain for own CMP signer" in result.stdout + result.stderr
                                     or "failed building own chain" in result.stdout + result.stderr):
            print("memory transition", kib, outcome)
            results.extend(memory_limited(run_cli, fine, args, stdin=stdin)
                           for fine in range(previous_limit + 4, kib, 4))
        results.append(result)
        previous, previous_limit = outcome, kib
        successes = successes + 1 if result.returncode == 0 else 0
        if successes == 2:
            break
    return results


@pytest.mark.parametrize("policy_count", [0, 512])
def test_cmp_chain_building_under_memory_pressure(run_cli, tmp_path, policy_count):
    root, middle, leaf = chain(run_cli, tmp_path)
    signer = tmp_path / "signer.pem"
    signer.write_bytes(leaf[0].read_bytes() + middle[0].read_bytes() + root[0].read_bytes())
    args = ["cmp", "-config", "", "-cmd", "genm", "-use_mock_srv",
            "-ref", "client", "-secret", "pass:shared", "-srv_ref", "server",
            "-srv_secret", "pass:shared", "-cert", str(signer), "-attime", NOW,
            "-propquery", "provider=default" + " " * 200]
    if policy_count:
        args += ["-own_trusted", str(root[0])]
        for number in range(policy_count):
            args += ["-policy", "1.2.3." + str(number + 1)]
    normal = run_cli(*args)
    assert normal.exit_code == 0, normal.stdout + normal.stderr
    assert "received GENP" in normal.stdout
    results = memory_sweep(run_cli, args, 28000, 100000 if policy_count else 52000)
    assert any(r.returncode == 1 and "malloc failure" in r.stdout + r.stderr for r in results)
    assert any(r.returncode == 0 and "received GENP" in r.stdout for r in results)


@pytest.mark.parametrize("policy_count", [0, 512])
def test_ec_verification_under_memory_pressure(run_cli, tmp_path, policy_count):
    root = ec_certificate(run_cli, tmp_path, "root", "P256", CA_EXT)
    leaf = ec_certificate(run_cli, tmp_path, "leaf", "P256", LEAF_EXT, issuer=root)
    args = ["verify", "-no-CApath", "-no-CAstore", "-CAfile", str(root[0]),
            "-attime", NOW, "-auth_level", "0", str(leaf[0])]
    for number in range(policy_count):
        args[-1:-1] = ["-policy", "1.2.3." + str(number + 1)]
    normal = run_cli(*args)
    assert normal.exit_code == 0, normal.stderr
    assert str(leaf[0]) + ": OK" in normal.stdout
    results = memory_sweep(run_cli, args, 28000, 100000 if policy_count else 45000)
    assert any(r.returncode in (1, 2) and "malloc failure" in r.stdout + r.stderr for r in results)
    assert any(r.returncode == 0 and ": OK" in r.stdout for r in results)


@pytest.mark.parametrize("policy_count", [0, 512])
def test_delegated_crl_path_under_memory_pressure(run_cli, tmp_path, policy_count):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    signer = cert(run_cli, tmp_path, "signer",
                  "basicConstraints=CA:FALSE\nkeyUsage=cRLSign\nsubjectKeyIdentifier=hash\n" + AKID,
                  issuer=root, seed=2, serial=2)
    dp = "crlDistributionPoints=point\n[point]\nCRLissuer=dirName:crlissuer\n[crlissuer]\nCN=signer\n"
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT + dp, issuer=root, seed=3, serial=3)
    crl = make_crl(run_cli, tmp_path, signer,
                   extra="issuingDistributionPoint=critical,indirectCRL:TRUE\n")
    args = ["verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore",
            "-attime", NOW, "-CRLfile", str(crl), "-crl_check", "-extended_crl",
            "-untrusted", str(signer[0]), str(leaf[0])]
    for number in range(policy_count):
        args[-1:-1] = ["-policy", "1.2.3." + str(number + 1)]
    normal = run_cli(*args)
    assert normal.exit_code == 0, normal.stdout + normal.stderr
    assert str(leaf[0]) + ": OK" in normal.stdout
    results = memory_sweep(run_cli, args, 28000, 100000 if policy_count else 45000)
    assert any(r.returncode in (1, 2) and "malloc failure" in r.stdout + r.stderr for r in results)
    assert any(r.returncode == 0 and ": OK" in r.stdout for r in results)


@pytest.mark.parametrize("policy_count", [0, 512])
def test_dane_raw_public_key_under_memory_pressure(run_cli, tmp_path, policy_count):
    root, middle, leaf = chain(run_cli, tmp_path)
    association = record(leaf, 3, selector=1)
    with raw_key_server(run_cli, tmp_path, leaf) as address:
        options = ["-enable_server_rpk", "-dane_tlsa_domain", "example.test",
                   "-dane_tlsa_rrdata", association]
        for number in range(policy_count):
            options += ["-policy", "1.2.3." + str(number + 1)]
        normal = tls_client(run_cli, address, *options, protocol="-tls1_3")
        assert normal.exit_code == 0, normal.stdout + normal.stderr
        assert "matched the peer raw public key" in normal.stdout
        args = ["s_client", "-connect", address, "-tls1_3", "-no-CAfile", "-no-CApath",
                "-no-CAstore", "-attime", NOW, "-verify_return_error", "-ign_eof", *options]
        results = memory_sweep(run_cli, args, 52000 if policy_count else 28000,
                               62000 if policy_count else 65000,
                               stdin="GET / HTTP/1.0\r\n\r\n")
    assert any(r.returncode == 1 and "malloc failure" in r.stdout + r.stderr for r in results)

from test_r1_der_extensions import URI, integer as integer_v3_ac_tgt__i2r_OBJECT_DIGEST_INFO_and3


# ---- targeted: v3_ac_tgt__i2r_OBJECT_DIGEST_INFO_and3 ----
# Exercise targeting-information printers through the openssl x509 CLI.
PRINT_OPTIONS = (
    "no_header,no_version,no_serial,no_signame,no_validity,no_subject,"
    "no_issuer,no_pubkey,no_sigdump,no_aux"
)


def target_certificate(*, digest=None, uid=None):
    issuer = seq(seq(DNS), integer_v3_ac_tgt__i2r_OBJECT_DIGEST_INFO_and3(42), *([] if uid is None else [uid]))
    return tlv(0xA2, issuer + (digest or b""))


def digest_info(algorithm=ALGOR):
    return seq(tlv(10, b"\x02"), OID, algorithm, tlv(3, b"\x00\xab\xcd"))


def certificate_args(run_cli, tmp_path, targets):
    der = seq(seq(*targets))
    path, _ = cert(run_cli, tmp_path, "target", "targetInformation=DER:" + der.hex())
    return ("x509", "-in", path, "-noout", "-text", "-certopt", PRINT_OPTIONS)


def test_target_certificate_without_optional_digest(run_cli, tmp_path):
    args = certificate_args(
        run_cli, tmp_path, [exp(0, DNS), exp(1, URI), target_certificate()]
    )
    result = ok(run_cli, *args)
    assert "Target Name: DNS:example.test" in result.stdout
    assert "Target Group: URI:https://example.test" in result.stdout
    assert "Target Cert:" in result.stdout
    assert "Issuer Serial: 2A" in result.stdout
    assert "Issuer UID: <none>" in result.stdout
    assert "Certificate Digest Info:" not in result.stdout


def test_target_digest_without_legacy_signature_method(run_cli, tmp_path):
    # ML-DSA-44 has a signature OID mapping, but no legacy ASN.1 method.
    algorithm = seq(bytes.fromhex("0609608648016503040311"))
    target = target_certificate(digest=digest_info(algorithm))
    result = ok(run_cli, *certificate_args(run_cli, tmp_path, [target]))
    assert "Digest Type: Other" in result.stdout
    assert "Digest Type Identifier: 1.2.3.4" in result.stdout
    assert "Signature Algorithm: ML-DSA-44" in result.stdout
    assert "Signature Value:" in result.stdout
    assert "ab:cd" in result.stdout


@pytest.mark.parametrize("field", ["issuer_uid", "digest_algorithm"])
def test_target_printer_output_write_failure(run_cli, tmp_path, field):
    # A decoded OID longer than OBJ_obj2txt's 586-byte limit reaches the
    # <INVALID> fallback, which checks BIO_write's result. The normal OID
    # printing path ignores write failures and returns the name's length.
    algorithm = seq(tlv(6, b"\x2a" + b"\x01" * 586)) if field == "digest_algorithm" else ALGOR
    target = target_certificate(digest=digest_info(algorithm), uid=tlv(3, b"\x00\x80"))
    args = certificate_args(run_cli, tmp_path, [target])
    control = ok(run_cli, *args)
    assert "Issuer UID: 80\n" in control.stdout
    expected_algorithm = "<INVALID>" if field == "digest_algorithm" else "sha256\n"
    assert "Signature Algorithm: " + expected_algorithm in control.stdout
    assert "ab:cd" in control.stdout

    # Let the preceding writes succeed, then fill stdout exactly before the
    # checked hex-string or algorithm-name write. stdbuf makes this immediate.
    marker = "Issuer UID: " if field == "issuer_uid" else "Signature Algorithm: "
    end = control.stdout.index(marker) + len(marker)
    prefix = control.stdout[:end].encode()
    output = tmp_path / "full-output.txt"
    failed = limited_output(run_cli, output, len(prefix), *args)
    assert failed.returncode == 0
    assert failed.stderr == b""
    assert output.read_bytes() == prefix


@pytest.mark.parametrize(
    "target",
    [
        tlv(0xA2),  # Missing mandatory targetCertificate.
        tlv(0xA2, seq(integer_v3_ac_tgt__i2r_OBJECT_DIGEST_INFO_and3(42))),  # Missing mandatory issuer GeneralNames.
        exp(3, DNS),  # No matching OSSL_TARGET choice.
        target_certificate(digest=seq()),  # Present but incomplete digest info.
    ],
    ids=["missing-certificate", "missing-issuer", "unknown-choice", "empty-digest"],
)
def test_invalid_target_is_rejected_before_printing(run_cli, tmp_path, target):
    args = certificate_args(run_cli, tmp_path, [target])
    result = ok(run_cli, *args[:-1], PRINT_OPTIONS + ",ext_error")
    assert "X509v3 AC Targeting:" in result.stdout
    assert "<Parse Error>" in result.stdout
    assert "Targets:" not in result.stdout
    assert "Target Cert:" not in result.stdout
    assert "Signature Value:" not in result.stdout


def test_empty_issuer_and_digest_are_present_objects(run_cli, tmp_path):
    issuer = seq(seq(), integer_v3_ac_tgt__i2r_OBJECT_DIGEST_INFO_and3(42))
    digest = seq(tlv(10, b"\x00"), ALGOR, tlv(3, b"\x00"))
    target = tlv(0xA2, issuer + digest)
    result = ok(run_cli, *certificate_args(run_cli, tmp_path, [target]))
    assert "Issuer Names:\n" in result.stdout
    assert "Issuer Names: <none>" not in result.stdout
    assert "Issuer Serial: 2A" in result.stdout
    assert "Digest Type: Public Key" in result.stdout
    assert "Signature Algorithm: sha256" in result.stdout
    assert "Signature Value:" in result.stdout
    assert "<Parse Error>" not in result.stdout

# ---- targeted: v3_san__do_othername ----
# Exercise otherName configuration through the openssl command line.
@pytest.mark.parametrize("oid", ["not-an-object", "3.1.2", "1.40.1"])
def test_othername_invalid_oid(run_cli, tmp_path, oid):
    result, output = request(
        run_cli, tmp_path, f"subjectAltName=otherName:{oid};UTF8:hello\n"
    )
    assert result.exit_code == 1, result.stderr
    assert "Error checking request extension section ext" in result.stderr
    assert "name=subjectAltName" in result.stderr
    assert not output.exists()


def test_othername_valid_oid(run_cli, tmp_path):
    result, output = request(
        run_cli, tmp_path, "subjectAltName=otherName:1.2.3.4;UTF8:hello\n"
    )
    assert result.exit_code == 0, result.stderr
    checked = run_cli("req", "-in", str(output), "-verify", "-text", "-noout")
    assert checked.exit_code == 0, checked.stderr
    assert "othername: 1.2.3.4:hello" in checked.stdout
    assert "Certificate request self-signature verify OK" in checked.stdout + checked.stderr


def _limited_extension(binary, key, config, extra_pages):
    """Limit memory after key loading and config parsing, before SAN creation."""
    env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TOP_PAD_="0",
               MALLOC_TRIM_THRESHOLD_="0", MALLOC_ARENA_MAX="1",
               GLIBC_TUNABLES="glibc.malloc.tcache_count=0")
    args = [str(binary), "x509", "-new", "-key", str(key), "-subj", "/CN=sample",
            "-extfile", "/dev/stdin", "-extensions", "ext", "-set_serial", "1"]
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=env) as process:
        try:
            process.stdin.write(config.encode())
            process.stdin.flush()
            deadline = time.monotonic() + 5
            while True:
                assert process.poll() is None, "openssl exited while loading config"
                remaining = array.array("i", [0])
                fcntl.ioctl(process.stdin.fileno(), termios.FIONREAD, remaining, True)
                waiting = Path(f"/proc/{process.pid}/wchan").read_text().strip()
                if remaining[0] == 0 and waiting in ("pipe_read", "anon_pipe_read"):
                    break
                assert time.monotonic() < deadline, "openssl did not finish reading config"
                time.sleep(.002)
            pages = int(Path(f"/proc/{process.pid}/statm").read_text().split()[0])
            hard = resource.prlimit(process.pid, resource.RLIMIT_AS)[1]
            limit = (pages + extra_pages) * os.sysconf("SC_PAGE_SIZE")
            resource.prlimit(process.pid, resource.RLIMIT_AS, (limit, hard))
            process.stdin.close()
            process.stdin = None
            try:
                stdout, stderr = process.communicate(timeout=.1)
            except subprocess.TimeoutExpired:
                try:
                    resource.prlimit(process.pid, resource.RLIMIT_AS, (hard, hard))
                except ProcessLookupError:
                    pass
                stdout, stderr = process.communicate(timeout=5)
            return process.returncode, stdout.decode(), stderr.decode()
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()


def test_othername_allocations_under_memory_limit(run_cli, tmp_path):
    key = key_file(tmp_path)
    config = "[ext]\nsubjectAltName=@names\n[names]\n" + "".join(
        f"otherName.{i}=1.2.3.4;UTF8:hello\n" for i in range(24)
    )
    path = tmp_path / "san.cnf"
    path.write_text(config)
    control = run_cli("x509", "-new", "-key", str(key), "-subj", "/CN=sample",
                      "-extfile", str(path), "-extensions", "ext", "-set_serial", "1")
    assert control.exit_code == 0, control.stderr
    results = [_limited_extension(run_cli.binary, key, config, pages)
               for pages in range(180)]
    failures = [r for r in results if r[0] == 1
                and "Error checking extension section ext" in r[2]
                and "malloc failure" in r[2]]
    assert failures, results
    assert all("BEGIN CERTIFICATE" not in r[1] for r in failures)

# ---- targeted: v3_bcons__v2i_BASIC_CONSTRAINTS ----
# Exercise basic-constraints construction through the openssl CLI.
CONFIG = "[ext]\nbasicConstraints=critical,@constraints\n[constraints]\nCA=TRUE\npathlen=2\n"


def _limited_constraints(binary, key, extra_pages):
    # Supply the config over stdin and apply the limit while its parser waits
    # for EOF. Named-section values are already allocated at this point.
    env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TOP_PAD_="0",
               MALLOC_TRIM_THRESHOLD_="0", MALLOC_ARENA_MAX="1",
               GLIBC_TUNABLES="glibc.malloc.tcache_count=0")
    args = [str(binary), "x509", "-new", "-key", str(key), "-subj", "/CN=constraints",
            "-extfile", "/dev/stdin", "-extensions", "ext", "-set_serial", "1"]
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=env) as process:
        try:
            process.stdin.write(CONFIG.encode())
            process.stdin.flush()
            deadline = time.monotonic() + 5
            while True:
                assert process.poll() is None, "openssl exited before reading config"
                remaining = array.array("i", [0])
                fcntl.ioctl(process.stdin.fileno(), termios.FIONREAD, remaining, True)
                waiting = Path(f"/proc/{process.pid}/wchan").read_text().strip()
                if remaining[0] == 0 and waiting in ("pipe_read", "anon_pipe_read"):
                    break
                assert time.monotonic() < deadline, "openssl did not finish reading config"
                time.sleep(.002)
            pages = int(Path(f"/proc/{process.pid}/statm").read_text().split()[0])
            hard = resource.prlimit(process.pid, resource.RLIMIT_AS)[1]
            limit = (pages + extra_pages) * os.sysconf("SC_PAGE_SIZE")
            resource.prlimit(process.pid, resource.RLIMIT_AS, (limit, hard))
            process.stdin.close()
            process.stdin = None
            try:
                stdout, stderr = process.communicate(timeout=.1)
            except subprocess.TimeoutExpired:
                # Release a stalled error printer or coverage-file writer.
                try:
                    resource.prlimit(process.pid, resource.RLIMIT_AS, (hard, hard))
                except ProcessLookupError:
                    pass
                stdout, stderr = process.communicate(timeout=5)
            return process.returncode, stdout.decode(), stderr.decode()
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()


def test_basic_constraints_constructor_allocation_failure(run_cli, tmp_path):
    key = key_file(tmp_path)
    config = tmp_path / "constraints.cnf"
    config.write_text(CONFIG)
    control = run_cli("x509", "-new", "-key", str(key), "-subj", "/CN=constraints",
                      "-extfile", str(config), "-extensions", "ext", "-set_serial", "1")
    assert control.exit_code == 0, control.stderr
    certificate = tmp_path / "certificate.pem"
    certificate.write_text(control.stdout)
    printed = run_cli("x509", "-in", str(certificate), "-noout", "-ext", "basicConstraints")
    assert printed.exit_code == 0, printed.stderr
    assert "X509v3 Basic Constraints: critical" in printed.stdout
    assert "CA:TRUE, pathlen:2" in printed.stdout

    failures = []
    for pages in range(-20, 31):
        code, stdout, stderr = _limited_constraints(run_cli.binary, key, pages)
        # Under memory pressure ERR_set_debug can lose its function/file
        # strings. The library/reason code and line number remain available.
        if re.search(r"error:1108000D:X509 V3 routines:[^\n]*:66:", stderr):
            assert code == 1, stderr
            assert "malloc failure" in stderr
            assert "Error checking extension section ext" in stderr
            assert "BEGIN CERTIFICATE" not in stdout
            print("BASIC_CONSTRAINTS allocation failed with extra pages:", pages)
            return
        failures.append((pages, code, stderr[-600:]))
    pytest.fail("No basic-constraints constructor failure: " + repr(failures))

# ---- targeted: v3_pcons__v2i_POLICY_CONSTRAINTS_t1 ----
# Exercise policy-constraints configuration through the openssl CLI.
POLICY_CONFIG = (
    "[ext]\npolicyConstraints=critical,@constraints\n"
    "[constraints]\nrequireExplicitPolicy=0\ninhibitPolicyMapping=1\n"
)


def _certificate_args(key, config):
    return ["x509", "-new", "-key", str(key), "-subj", "/CN=constraints",
            "-extfile", str(config), "-extensions", "ext", "-set_serial", "1"]


def test_require_explicit_policy_alone_is_not_empty(run_cli, tmp_path):
    key = key_file(tmp_path)
    config = tmp_path / "explicit.cnf"
    config.write_text("[ext]\npolicyConstraints=requireExplicitPolicy:0\n")
    created = run_cli(*_certificate_args(key, config))
    assert created.exit_code == 0, created.stderr
    certificate = tmp_path / "explicit.pem"
    certificate.write_text(created.stdout)
    result = run_cli("x509", "-in", str(certificate), "-noout", "-ext",
                     "policyConstraints")
    assert result.exit_code == 0, result.stderr
    assert "Require Explicit Policy:0" in result.stdout
    assert "Inhibit Policy Mapping" not in result.stdout


@pytest.mark.parametrize("value,section", [
    ("", ""),
    ("@constraints", "[constraints]\n"),
])
def test_empty_policy_constraints_rejected_before_conversion(
    run_cli, tmp_path, value, section
):
    key = key_file(tmp_path)
    config = tmp_path / "empty.cnf"
    config.write_text("[ext]\npolicyConstraints=" + value + "\n" + section)
    result = run_cli(*_certificate_args(key, config))
    assert result.exit_code == 1, result.stderr
    assert "invalid extension string" in result.stderr
    assert "name=policyConstraints,section=" + value in result.stderr
    assert "illegal empty extension" not in result.stderr
    assert "BEGIN CERTIFICATE" not in result.stdout


def _limited_policy(binary, key, extra_pages):
    # Stop at config EOF, after the named-section values have been allocated.
    # glibc's mmap settings make subsequent small allocations consume pages.
    env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TOP_PAD_="0",
               MALLOC_TRIM_THRESHOLD_="0", MALLOC_ARENA_MAX="1",
               GLIBC_TUNABLES="glibc.malloc.tcache_count=0")
    args = [str(binary), *_certificate_args(key, "/dev/stdin")]
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=env) as process:
        try:
            process.stdin.write(POLICY_CONFIG.encode())
            process.stdin.flush()
            deadline = time.monotonic() + 5
            while True:
                assert process.poll() is None, "openssl exited before config EOF"
                remaining = array.array("i", [0])
                fcntl.ioctl(process.stdin.fileno(), termios.FIONREAD, remaining, True)
                waiting = Path(f"/proc/{process.pid}/wchan").read_text().strip()
                if remaining[0] == 0 and waiting in ("pipe_read", "anon_pipe_read"):
                    break
                assert time.monotonic() < deadline, "openssl did not read config"
                time.sleep(.002)
            pages = int(Path(f"/proc/{process.pid}/statm").read_text().split()[0])
            hard = resource.prlimit(process.pid, resource.RLIMIT_AS)[1]
            limit = (pages + extra_pages) * os.sysconf("SC_PAGE_SIZE")
            resource.prlimit(process.pid, resource.RLIMIT_AS, (limit, hard))
            process.stdin.close()
            process.stdin = None
            try:
                stdout, stderr = process.communicate(timeout=.2)
            except subprocess.TimeoutExpired:
                # Release a stalled error printer or coverage-file writer.
                try:
                    resource.prlimit(process.pid, resource.RLIMIT_AS, (hard, hard))
                except ProcessLookupError:
                    pass
                stdout, stderr = process.communicate(timeout=5)
            return process.returncode, stdout.decode(), stderr.decode()
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()


def test_policy_constraints_constructor_allocation_failure(run_cli, tmp_path):
    key = key_file(tmp_path)
    config = tmp_path / "policy.cnf"
    config.write_text(POLICY_CONFIG)
    control = run_cli(*_certificate_args(key, config))
    assert control.exit_code == 0, control.stderr
    certificate = tmp_path / "certificate.pem"
    certificate.write_text(control.stdout)
    printed = run_cli("x509", "-in", str(certificate), "-noout", "-ext",
                      "policyConstraints")
    assert printed.exit_code == 0, printed.stderr
    assert "X509v3 Policy Constraints: critical" in printed.stdout
    assert "Require Explicit Policy:0, Inhibit Policy Mapping:1" in printed.stdout

    failures = []
    for pages in range(-32, 65):
        code, stdout, stderr = _limited_policy(run_cli.binary, key, pages)
        # ERR_set_debug may lose its file/function strings under memory pressure.
        # The ASN1_LIB error code and line 64 identify the constructor failure.
        if re.search(r"error:1108000D:X509 V3 routines:[^\n]*:64:", stderr):
            assert code == 1, stderr
            assert "malloc failure" in stderr
            assert "Error checking extension section ext" in stderr
            assert "BEGIN CERTIFICATE" not in stdout
            return
        failures.append((pages, code, stderr[-600:]))
    pytest.fail("No policy-constraints constructor failure: " + repr(failures))

# ---- targeted: x509_vfy__idp_check_issuer_n1 ----
# Verify CRLs against the certificate's implicit issuer distribution point.
def test_crl_matches_implicit_issuer_distribution_point(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=3, serial=3)
    crl = make_crl(
        run_cli, tmp_path, root,
        extra="issuingDistributionPoint=critical,@idp\n"
              "[idp]\nfullname=dirName:idp_issuer\n[idp_issuer]\nCN=root\n",
    )
    result = run_cli(
        "verify", "-CAfile", str(root[0]), "-no-CApath", "-no-CAstore",
        "-CRLfile", str(crl), "-crl_check", "-attime", NOW, str(leaf[0]),
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout == f"{leaf[0]}: OK\n"


def _limited_verify_x509_vfy__idp_check_issuer_n1(run_cli, args, kib):
    def limit():
        _, hard = resource.getrlimit(resource.RLIMIT_AS)
        resource.setrlimit(resource.RLIMIT_AS, (kib * 1024, hard))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="1",
               MALLOC_ARENA_MAX="1")
    with subprocess.Popen([str(run_cli.binary), *map(str, args)], env=env,
                          preexec_fn=limit, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True) as process:
        try:
            stdout, stderr = process.communicate(timeout=3)
        except subprocess.TimeoutExpired:
            try:
                _, hard = resource.prlimit(process.pid, resource.RLIMIT_AS)
                resource.prlimit(process.pid, resource.RLIMIT_AS, (hard, hard))
            except ProcessLookupError:
                pass
            try:
                stdout, stderr = process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                stdout, stderr = process.communicate()
        return subprocess.CompletedProcess(args, process.returncode, stdout, stderr)


@pytest.mark.parametrize("count", [928, 9721])
def test_implicit_issuer_distribution_point_under_memory_pressure(run_cli, tmp_path, count):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    names = seq(*(tlv(0x82, b"issuer.example.test") for _ in range(count)))
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT + "issuerAltName=DER:" + names.hex(),
                issuer=root, seed=3, serial=3)
    crl = make_crl(
        run_cli, tmp_path, root,
        extra="issuingDistributionPoint=critical,@idp\n"
              "[idp]\nfullname=DNS:issuer.example.test\n",
    )
    args = ["verify", "-CAfile", root[0], "-no-CApath", "-no-CAstore",
            "-CRLfile", crl, "-crl_check", "-attime", NOW, leaf[0]]
    normal = run_cli(*map(str, args))
    assert normal.exit_code == 0, normal.stderr
    assert normal.stdout == f"{leaf[0]}: OK\n"

    low, high = 20000, 300000
    while high - low > 4:
        middle = (low + high) // 8 * 4
        result = _limited_verify_x509_vfy__idp_check_issuer_n1(run_cli, args, middle)
        if result.returncode == 0 and result.stdout == normal.stdout:
            high = middle
        else:
            low = middle
    print("threshold", count, low, high, flush=True)
    failures = []
    for kib in range(high - 512, high + 65, 4):
        result = _limited_verify_x509_vfy__idp_check_issuer_n1(run_cli, args, kib)
        if "different CRL scope" in result.stderr:
            print("crl failure", count, kib, result.returncode, result.stderr[-2500:], flush=True)
            failures.append(result)
    assert failures, f"No CRL lookup failure near memory limit {high} KiB"
    assert all(result.returncode == 2 for result in failures)

# ---- targeted: by_file__X509_load_cert_file_ex_n1_and1 ----
# Exercise allocation failures in hashed trust-directory file loaders.
def _limited_lookup(binary, args, pem, extra_pages):
    env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TOP_PAD_="0",
               MALLOC_TRIM_THRESHOLD_="0", MALLOC_ARENA_MAX="1",
               GLIBC_TUNABLES="glibc.malloc.tcache_count=0")
    body, footer = pem.rsplit(b"-----END", 1)
    with subprocess.Popen([str(binary), *map(str, args)], env=env,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as process:
        try:
            process.stdin.write(body)
            process.stdin.flush()
            deadline = time.monotonic() + 5
            while True:
                assert process.poll() is None, "openssl exited before the PEM footer"
                remaining = array.array("i", [0])
                fcntl.ioctl(process.stdin.fileno(), termios.FIONREAD, remaining, True)
                waiting = Path(f"/proc/{process.pid}/wchan").read_text().strip()
                if remaining[0] == 0 and waiting in ("pipe_read", "anon_pipe_read"):
                    break
                assert time.monotonic() < deadline, "openssl did not read the PEM body"
                time.sleep(.002)
            pages = int(Path(f"/proc/{process.pid}/statm").read_text().split()[0])
            hard = resource.prlimit(process.pid, resource.RLIMIT_AS)[1]
            limit = (pages + extra_pages) * os.sysconf("SC_PAGE_SIZE")
            resource.prlimit(process.pid, resource.RLIMIT_AS, (limit, hard))
            process.stdin.write(b"-----END" + footer)
            process.stdin.close()
            process.stdin = None
            try:
                stdout, stderr = process.communicate(timeout=.2)
            except subprocess.TimeoutExpired:
                try:
                    resource.prlimit(process.pid, resource.RLIMIT_AS, (hard, hard))
                except ProcessLookupError:
                    pass
                stdout, stderr = process.communicate(timeout=5)
            return process.returncode, stdout.decode(), stderr.decode()
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()


@pytest.mark.parametrize("kind", ["certificate", "crl"])
def test_hashed_lookup_under_memory_pressure(run_cli, tmp_path, kind):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2)
    trust = tmp_path / "trust"
    trust.mkdir()
    name = ok(run_cli, "x509", "-in", root[0], "-subject_hash", "-noout").stdout.strip()
    args = ["verify", "-no-CAfile", "-no-CAstore", "-CApath", trust,
            "-attime", NOW]
    if kind == "crl":
        (trust / (name + ".0")).write_bytes(root[0].read_bytes())
        source = make_crl(run_cli, tmp_path, root)
        suffix = ".r0"
        args.append("-crl_check")
        diagnostic = "unable to get certificate CRL"
    else:
        source = root[0]
        suffix = ".0"
        diagnostic = "unable to get local issuer certificate"
    args.append(leaf[0])
    (trust / (name + suffix)).write_bytes(source.read_bytes())
    control = run_cli(*map(str, args))
    assert control.exit_code == 0, control.stderr
    assert control.stdout == str(leaf[0]) + ": OK\n"
    (trust / (name + suffix)).unlink()
    (trust / (name + suffix)).symlink_to("/dev/stdin")
    failures = []
    for extra_pages in range(0, 81):
        code, stdout, stderr = _limited_lookup(run_cli.binary, args, source.read_bytes(), extra_pages)
        print(kind, extra_pages, code, repr(stdout), repr(stderr[-500:]))
        if code == 0:
            assert stdout == str(leaf[0]) + ": OK\n"
        elif code == 2 and diagnostic in stderr:
            assert ": OK" not in stdout
            failures.append(extra_pages)
    assert failures, "No lookup failure with the expected verification diagnostic"


def _crl_bundle(pem, count):
    der = base64.b64decode(b"".join(pem.splitlines()[1:-1]))
    assert der.count(bytes.fromhex("02021234")) == 1
    assert der.count(b"250101000000Z") == 1
    earlier = der.replace(b"250101000000Z", b"240101000000Z")
    blocks = []
    for number in range(0x2000, 0x2000 + count):
        changed = earlier.replace(bytes.fromhex("02021234"), b"\x02\x02" + number.to_bytes(2, "big"))
        encoded = base64.b64encode(changed)
        blocks.append(b"-----BEGIN X509 CRL-----\n" + b"\n".join(
            encoded[i:i + 64] for i in range(0, len(encoded), 64))
            + b"\n-----END X509 CRL-----\n")
    return b"".join(blocks) + pem


def test_crl_store_growth_under_memory_pressure(run_cli, tmp_path):
    root = cert(run_cli, tmp_path, "root", CA_EXT)
    leaf = cert(run_cli, tmp_path, "leaf", LEAF_EXT, issuer=root, seed=2)
    crl = make_crl(run_cli, tmp_path, root, number="1234")
    trust = tmp_path / "trust"
    trust.mkdir()
    name = ok(run_cli, "x509", "-in", root[0], "-subject_hash", "-noout").stdout.strip()
    (trust / (name + ".0")).write_bytes(root[0].read_bytes())
    # Stack capacities grow by 8/5; the certificate occupies the first slot.
    bundle = _crl_bundle(crl.read_bytes(), 6075)
    path = trust / (name + ".r0")
    path.write_bytes(bundle)
    args = ["verify", "-no-CAfile", "-no-CAstore", "-CApath", trust,
            "-crl_check", "-attime", NOW, leaf[0]]
    control = run_cli(*map(str, args))
    assert control.exit_code == 0, control.stderr
    assert control.stdout == str(leaf[0]) + ": OK\n"
    path.unlink()
    path.symlink_to("/dev/stdin")
    failures = []
    for extra_pages in range(0, 81):
        code, stdout, stderr = _limited_lookup(run_cli.binary, args, bundle, extra_pages)
        print("growth", extra_pages, code, repr(stdout), repr(stderr[-500:]))
        if code == 2 and "CRL signature failure" in stderr:
            assert stdout == ""
            assert "verification failed" in stderr
            failures.append(extra_pages)
    assert failures, "No verification failure after limiting CRL store growth"
